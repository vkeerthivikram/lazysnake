"""The lazysnake Textual application.

This module is the composition root: it owns the app class statement
(composed from the action mixins in :mod:`lazysnake.ui.actions`), layout,
keymap wiring, refresh orchestration, and the shared helpers every mixin
builds on (``run_git``, ``mutate``, ``confirm``, undo/redo, custom
commands). Panel actions live in the mixins; Textual resolves their
``action_*`` methods and ``@work`` workers through the MRO unchanged.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from functools import partial
from pkgutil import get_data
from typing import TYPE_CHECKING, Any, ClassVar

from textual import events, work
from textual.app import App, ComposeResult, ScreenStackError
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import ListView
from textual.worker import Worker, WorkerCancelled, WorkerState

from lazysnake.config import Config, CustomCommand, load_config
from lazysnake.git.branch import FORMAT as BRANCH_FORMAT
from lazysnake.git.branch import Branch, parse_branches
from lazysnake.git.index_undo import (
    IndexChange,
    Stamp,
    change_index,
    file_id,
    is_index_command,
    verify_index_head,
)
from lazysnake.git.log import GRAPH_FORMAT, Commit, GraphCommit, parse_log_graph
from lazysnake.git.merge import bisect_in_progress
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError, pump_lines, start_process, terminate_process
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.snapshot import IndexScope, Snapshot, capture, restore
from lazysnake.git.stash import FORMAT as STASH_FORMAT
from lazysnake.git.stash import StashEntry, StashRename, parse_stash
from lazysnake.git.status import parse_status, status_records
from lazysnake.git.submodule import submodule_paths
from lazysnake.git.tags import FORMAT as TAG_FORMAT
from lazysnake.git.tags import Tag, parse_tags
from lazysnake.git.upstream import UpstreamUpdate
from lazysnake.keymap import Keymap, bind
from lazysnake.ui.actions.application import ApplicationActions, ShellOutput
from lazysnake.ui.actions.bisect import BisectActions
from lazysnake.ui.actions.branch import BranchActions
from lazysnake.ui.actions.commits import CommitsActions
from lazysnake.ui.actions.conflicts import ConflictActions
from lazysnake.ui.actions.files import FilesActions
from lazysnake.ui.actions.files import build_editor_command as build_editor_command
from lazysnake.ui.actions.history import HistoryActions
from lazysnake.ui.actions.patch_editor import PatchEditorActions
from lazysnake.ui.actions.remote import RemoteActions
from lazysnake.ui.actions.search import SearchActions
from lazysnake.ui.actions.stash import StashActions
from lazysnake.ui.actions.tags import TagActions
from lazysnake.ui.actions.views import MainViewMixin, RecentDiffs
from lazysnake.ui.actions.worktree import WorktreeActions
from lazysnake.ui.commands import Command, CommandScreen, Shortcuts
from lazysnake.ui.panels import (
    DEFAULT_KEYMAP,
    BranchesPanel,
    CommandLog,
    CommitsPanel,
    DiffView,
    FilesPanel,
    MainView,
    StashPanel,
    StatusBar,
    TagsPanel,
)

if TYPE_CHECKING:
    from lazysnake.git.move_commits import MovedBranches

POLL_SECONDS = 2.0
REFRESH_REFS_SECONDS = 30.0
CUSTOM_COMMAND_TIMEOUT = 300.0  # user commands can be slow (builds, tests)


def _read_theme() -> str:
    # Use the package loader's existing zip index. Opening the whole archive
    # again just to locate the stylesheet delays the first usable frame.
    data = get_data("lazysnake.ui", "theme.tcss")
    if data is None:
        raise FileNotFoundError("lazysnake/ui/theme.tcss")
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


@bind("global", DEFAULT_KEYMAP)
class LazysnakeApp(
    ApplicationActions,
    FilesActions,
    PatchEditorActions,
    ConflictActions,
    HistoryActions,
    CommitsActions,
    BranchActions,
    BisectActions,
    StashActions,
    TagActions,
    RemoteActions,
    WorktreeActions,
    SearchActions,
    MainViewMixin,
    App[None],
):
    """lazygit-style git client."""

    CSS = _read_theme()
    TITLE = "lazysnake"

    ACTIONS: ClassVar[list[tuple[str, str, str]]] = [
        ("commands", "Search actions and shortcuts", "commands"),
        ("cursor_down", "Next row", "cursor_down"),
        ("cursor_up", "Previous row", "cursor_up"),
        ("toggle_log", "Show / hide command log", "toggle_log"),
        ("command_log_options", "Command log options", "command_log_options"),
        ("shell_command", "Run a shell command", "shell_command"),
        ("next_screen", "Next screen mode", "screen_mode(1)"),
        ("previous_screen", "Previous screen mode", "screen_mode(-1)"),
        ("edit_config", "Edit configuration file", "edit_config"),
        ("suspend_process", "Suspend to shell (supported terminals)", "suspend_process"),
        ("sequencer_options", "Merge / rebase / cherry-pick / revert options", "sequencer_options"),
        ("page_main_down", "Page preview down", "page_main_down"),
        ("page_main_up", "Page preview up", "page_main_up"),
        ("quit", "Quit", "quit"),
        ("refresh", "Refresh", "refresh"),
        ("focus_files", "Files", "focus_panel('files')"),
        ("focus_branches", "Branches", "focus_panel('branches')"),
        ("focus_commits", "Commits", "focus_panel('commits')"),
        ("focus_stash", "Stash", "focus_panel('stash')"),
        ("focus_tags", "Tags", "focus_panel('tags')"),
        ("focus_diff", "Diff", "focus_diff"),
        ("focus_status", "Repository status and branch logs", "focus_status"),
        ("next_tab", "Next related list tab", "cycle_tab(1)"),
        ("previous_tab", "Previous related list tab", "cycle_tab(-1)"),
        ("jump_back", "Jump back", "jump_back"),
        ("jump_forward", "Jump forward", "jump_forward"),
        ("fetch", "fetch", "fetch"),
        ("pull", "pull", "pull"),
        ("push", "push", "push"),
        ("host_links", "Open or copy provider links", "host_links"),
        ("rebase_continue", "continue active Git operation", "rebase_continue"),
        ("rebase_abort", "abort active Git operation", "rebase_abort"),
        ("sequencer_skip", "skip current step", "sequencer_skip"),
        ("jump_diff_file", "Jump to file in preview", "jump_diff_file"),
        ("toggle_whitespace", "Toggle whitespace in previews", "toggle_whitespace"),
        ("custom_patch_menu", "Review custom patch", "custom_patch_menu"),
        ("undo", "undo", "undo"),
        ("redo", "redo", "redo"),
        ("context_down", "less context", "context_down"),
        ("context_up", "more context", "context_up"),
        ("compare_revisions", "Compare two revisions", "compare_revisions"),
        ("rename_less", "Lower rename similarity", "rename_similarity(-1)"),
        ("rename_more", "Raise rename similarity", "rename_similarity(1)"),
        ("next_renderer", "Next diff renderer", "cycle_renderer(1)"),
        ("previous_renderer", "Previous diff renderer", "cycle_renderer(-1)"),
        ("recent_repos", "recent repos", "recent_repos"),
        ("worktrees", "worktrees", "worktrees"),
        ("submodules", "submodules", "submodules"),
        ("grep", "search worktree", "grep"),
        ("grep_staged", "search index", "grep_staged"),
        ("browse_files", "tracked files", "browse_files"),
        ("reflog", "reflog / recover branch", "reflog"),
        ("bisect_view", "bisect progress", "bisect_view"),
    ]

    def __init__(
        self,
        git: Git,
        config: Config | None = None,
        keymap: Keymap | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.git = git
        self.config = config or load_config()
        self.keymap = keymap or Keymap.with_overrides(self.config.key_overrides)
        for warning in self.keymap.warnings:
            self.notify(f"keymap: {warning}", severity="warning", timeout=10)
        self.snapshot = RepoSnapshot()
        self.branches: list[Branch] = []
        self.remote_branches: list[Branch] = []
        self._refs_due = 0.0
        self.commits: list[Commit] = []
        self.graph: list[GraphCommit] = []
        self.stash: list[StashEntry] = []
        self.tags: list[Tag] = []
        self.hide_whitespace = self.config.ignore_whitespace
        self.diff_context = 3
        self.rename_similarity = self.config.rename_similarity
        self.renderer = self.config.diff_renderers[0]
        self.files_filter: str | None = None
        self.commits_filter: str | None = None
        self.submodules: list[str] = []
        self.patch_anchor = None
        self.patch_range: list[Commit] = []
        self._undo_stack: list[Snapshot | IndexChange | StashRename | UpstreamUpdate] = []
        # Redo restores the post-action snapshot, but the *next* undo
        # still needs to know which untracked paths the action created.
        self._redo_stack: list[
            tuple[Snapshot | IndexChange | StashRename | UpstreamUpdate, tuple[str, ...]]
        ] = []
        self._status_index: Stamp | None = None
        self._recovery_snapshots: list[Snapshot] = []
        self._last_snapshot_commit: str | None = None
        self._file_write_lock = asyncio.Lock()
        self._last_status_raw: str | None = None
        self._recent_diffs = RecentDiffs()
        self._preview_lock = asyncio.Lock()
        self._refresh_running = False
        self._refresh_token = 0
        # Git's index allows one writer at a time: `git status` (poll
        # refresh) refreshes the stat cache under index.lock, checkpoints
        # write-tree under it, restores rewrite it. Every index-touching
        # operation acquires this lock, so the poll timer can never
        # collide with (and block or corrupt) a user action.
        self._git_lock = asyncio.Lock()
        self.main_source = "files"
        self._editor_task = None

        self.status_bar = StatusBar()
        self.files_panel = FilesPanel()
        self.branches_panel = BranchesPanel()
        self.commits_panel = CommitsPanel()
        self.stash_panel = StashPanel()
        self.tags_panel = TagsPanel()
        self.diff_view = DiffView()
        self.main_view = MainView()
        self._locations: list[tuple[str, object]] = []
        self._location_index = -1
        self.command_log = CommandLog()
        self._log_visible = True
        self._screen_mode = 0
        self.shortcuts = Shortcuts()
        self.panels: dict[
            str, FilesPanel | BranchesPanel | CommitsPanel | StashPanel | TagsPanel | DiffView
        ] = {
            "files": self.files_panel,
            "branches": self.branches_panel,
            "commits": self.commits_panel,
            "stash": self.stash_panel,
            "tags": self.tags_panel,
            "diff": self.diff_view,
        }
        for source, panel in self.panels.items():
            if panel is not self.diff_view:
                panel.on_navigate = partial(self._navigate_list, source)

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield self.status_bar
                yield self.files_panel
                yield self.branches_panel
                yield self.commits_panel
                yield self.stash_panel
                yield self.tags_panel
            with Vertical(id="main"):
                yield self.diff_view
                yield self.main_view
                yield self.command_log
        yield self.shortcuts

    def on_mount(self) -> None:
        # Rebind by id so the old key stops firing. A second subclass with
        # BINDINGS would inherit the old binding as well as the new one.
        self.set_keymap(
            {
                f"{panel}.{action}": key
                for panel, entries in self.keymap.keys.items()
                for action, key in entries.items()
                if key != DEFAULT_KEYMAP.key(panel, action)
            }
        )
        self._fit_layout(self.size.width, self.size.height)
        self.status_bar.border_title = f"Status · {self.git.repo_root.name}"
        self.files_panel.add_class("current")
        self._show_shortcuts("files")
        self.files_panel.focus()
        self.set_interval(self.config.poll_seconds, self._poll_status)
        self.refresh_state()

    def _fit_layout(self, width: int, height: int) -> None:
        sidebar = self.query_one("#sidebar")
        sidebar.display = self._screen_mode != 2
        sidebar.styles.width = (
            width // 2
            if self._screen_mode == 1
            else min(self.config.sidebar_width, max(30, width // 2 - 4))
        )
        self.command_log.display = self._log_visible and self._screen_mode != 2
        self.command_log.styles.height = max(3, min(8, height // 5))
        self.set_class(height < 30, "compact")
        self.set_class(height < 21, "tiny")

    def on_resize(self, event: events.Resize) -> None:
        if self.files_panel.is_mounted and self.screen is self.default_screen:
            self._fit_layout(event.size.width, event.size.height)

    async def on_unmount(self) -> None:
        """Finish worker cleanup before asyncio cancels subprocess pipe setup.

        Textual requests cancellation but doesn't join workers. Loop shutdown
        cancels even shielded tasks, including the pipe connectors that the
        child watcher needs to complete a wait. Join every worker together:
        one fast WorkerCancelled must not interrupt a slower reap or rollback.
        """
        if not self.workers:
            return
        joined = asyncio.gather(*(worker.wait() for worker in self.workers), return_exceptions=True)
        _, pending = await asyncio.wait({joined}, timeout=3)
        if pending:
            self.workers.cancel_all()
            _, pending = await asyncio.wait({joined}, timeout=2)
            if pending:
                asyncio.get_running_loop().call_exception_handler(
                    {"message": "Timed out waiting for worker cleanup at shutdown"}
                )

    # ----------------------------------------------------------------- refresh

    def refresh_state(self, force: bool = False) -> Any:
        """Re-read repository state and repopulate every panel.

        ``force`` bypasses the status-unchanged fast path (needed when
        branches, the log, or the stash changed while status did not).

        The in-flight flag is set synchronously at call time — inside the
        worker coroutine it would only appear once the coroutine starts
        running, leaving a scheduling window where the poll timer could
        still cancel this refresh (and whoever awaited it) via the
        exclusive group. Only the NEWEST refresh may clear the flag: an
        older worker cancelled by a newer start must not expose a
        false-idle window while the newer one is still pending (that is
        exactly how the poll storm cancelled awaited refreshes).
        """
        self._refresh_running = True
        self._refresh_token += 1
        return self._refresh_state_worker(self._refresh_token, force)

    @work(exclusive=True, group="refresh")
    async def _refresh_state_worker(self, token: int, force: bool) -> None:
        try:
            async with self._git_lock:
                await self._refresh_state_body(force)
        finally:
            if self._refresh_token == token:
                self._refresh_running = False

    async def _refresh_state_body(self, force: bool) -> None:
        async def load(feeder: Callable[[], Awaitable[None]]) -> None:
            try:
                await feeder()
            except GitError as err:
                self.notify(f"{err}", severity="error", timeout=5)

        loop = asyncio.get_running_loop()
        try:
            index = await self.git.git_dir() / "index"
            index_stamp = file_id(index)
            data = await status_records(self.git, self.rename_similarity)
            self._status_index = index_stamp if index_stamp == file_id(index) else None
            # Git caches the resolved worktree directory. Marker checks
            # therefore work on unchanged status without another process.
            operation = await active_sequencer(self.git)
            bisecting = await bisect_in_progress(self.git)
        except GitError as err:
            self.notify(f"git status failed: {err}", severity="error", timeout=10)
            return
        if (
            not force
            and data == self._last_status_raw
            and (
                self.snapshot.merging == (operation == "merge")
                and self.snapshot.cherry_picking == (operation == "cherry-pick")
                and self.snapshot.rebasing == (operation == "rebase")
                and self.snapshot.reverting == (operation == "revert")
                and self.snapshot.bisecting == bisecting
            )
        ):
            # Porcelain still says " M" after another edit of a dirty file.
            # Re-read just that preview, without rebuilding the sidebar.
            self._recent_diffs = RecentDiffs()
            stamp = self._preview_stamp()
            if stamp != self._last_preview_stamp and self.main_source == "files":
                self.refresh_main()
            self._last_preview_stamp = stamp
            # External ref changes don't appear in status. Check them on a
            # slower cadence and leave an unchanged preview scrolled in place.
            if loop.time() >= self._refs_due:
                before = self.branches, self.remote_branches, self.stash, self.tags
                await asyncio.gather(
                    load(self._refresh_branches),
                    load(self._refresh_stash),
                    load(self._refresh_tags),
                )
                if before != (self.branches, self.remote_branches, self.stash, self.tags):
                    await load(self._refresh_commits)
                    if self.main_source != "files":
                        self.refresh_main()
                self._refs_due = loop.time() + REFRESH_REFS_SECONDS
            return
        previous = self.snapshot
        self._recent_diffs = RecentDiffs()
        self.snapshot = parse_status(data)
        # Porcelain v2 has no merge/bisect headers; on-disk state is the
        # truth. Resolve the real git dir via the runner: in a linked
        # worktree .git is a FILE, so repo_root/.git/<name> never exists.
        self.snapshot.merging = operation == "merge"
        self.snapshot.bisecting = bisecting
        self.snapshot.cherry_picking = operation == "cherry-pick"
        self.snapshot.rebasing = operation == "rebase"
        self.snapshot.reverting = operation == "revert"
        self.status_bar.update_snapshot(self.snapshot)
        # A delayed Highlighted from rebuilding the list would cancel
        # the preview we request here while history loads.
        with self.files_panel.prevent(ListView.Highlighted):
            self.files_panel.set_files(self.snapshot.files, filter_text=self.files_filter)
        if self.main_source == "files":
            self._remember_location("files")
            self.refresh_main()
        self._sync_commits_title()

        # Editing and staging change the status, often many times a second,
        # without changing history. Keep the original ref deadline so a
        # stream of edits can't postpone an external ref update indefinitely.
        if (
            not force
            and self._last_status_raw is not None
            and loop.time() < self._refs_due
            and self.main_source == "files"
            and previous.oid == self.snapshot.oid
            and previous.branch == self.snapshot.branch
            and previous.upstream == self.snapshot.upstream
            and previous.ahead == self.snapshot.ahead
            and previous.behind == self.snapshot.behind
        ):
            self._last_status_raw = data
            return

        # Until the readers finish a superseding worker has to load them
        # again, even if its status matches the previous completed poll.
        self._last_status_raw = None
        # Only these independent reads overlap. The enclosing refresh still
        # owns the index lock, and cancellation propagates to every reader.
        await asyncio.gather(
            load(self._refresh_branches),
            load(self._refresh_commits),
            load(self._refresh_stash),
            load(self._refresh_tags),
            load(self._refresh_submodules),
        )
        self._last_status_raw = data
        self._refs_due = loop.time() + REFRESH_REFS_SECONDS
        if self.main_source != "files":
            self.refresh_main()

    async def _refresh_submodules(self) -> None:
        self.submodules = (
            await submodule_paths(self.git)
            if (self.git.repo_root / ".gitmodules").is_file()
            else []
        )

    async def _refresh_branches(self) -> None:
        # One ref walk for both namespaces. Keep the namespace separate
        # from the displayed name, which may itself contain slashes.
        refs = await self.git.run(
            "for-each-ref",
            "refs/heads",
            "refs/remotes",
            f"--format=%(refname)%00{BRANCH_FORMAT}",
        )
        heads, remotes = [], []
        for ref in refs.split("\n"):
            name, _, record = ref.partition("\0")
            if name.startswith("refs/heads/"):
                heads.append(record)
            elif name.startswith("refs/remotes/"):
                remotes.append(record)
        local = parse_branches("\n".join(heads))
        remote = parse_branches("\n".join(remotes), remote=True)
        self.branches = local
        self.remote_branches = remote
        self.branches_panel.set_branches(local, remote)

    async def _refresh_commits(self) -> None:
        data = ""
        options = self.log_options
        if self.snapshot.oid or options.branches or options.refs:
            data = await self.git.run(
                "log",
                *([] if options.hide_graph else ["--graph"]),
                "--date-order" if options.date_order else "--topo-order",
                "--no-color",
                "--no-show-signature",
                f"--pretty=format:{GRAPH_FORMAT}",
                "-n",
                str(self.config.log_limit),
                *options.args(self.snapshot.oid),
            )
        self.graph = parse_log_graph(data)
        self.commits = [g.commit for g in self.graph]
        self.commits_panel.log_suffix = options.label()
        self.commits_panel.set_commits(self.graph, filter_text=self.commits_filter)

    async def _refresh_stash(self) -> None:
        data = await self.git.run("stash", "list", f"--format={STASH_FORMAT}")
        self.stash = parse_stash(data)
        self.stash_panel.set_stash(self.stash)

    async def _refresh_tags(self) -> None:
        data = await self.git.run("for-each-ref", "refs/tags", f"--format={TAG_FORMAT}")
        self.tags = parse_tags(data)
        self.tags_panel.set_tags(self.tags)

    def _poll_status(self) -> None:
        # Teardown window: a final timer tick can arrive after the screen
        # stack is gone; self.screen raises then.
        try:
            screen = self.screen
        except ScreenStackError:
            return
        # Any modal owns the screen (whatever its class); never mutate the
        # panels underneath it. isinstance keeps this true for modals
        # added after this check was written.
        if isinstance(screen, ModalScreen):
            return
        # Never trample an in-flight refresh: the exclusive worker group
        # would cancel it — and the action awaiting it — just to re-read
        # the same state. On slow machines (CI runners, big repos) the
        # poll timer fired mid-refresh and killed live actions. Skip this
        # beat instead; the next tick catches up.
        if self._refresh_running:
            return
        self.refresh_state()

    async def _refreshed(self, force: bool = True) -> None:
        """Await a forced refresh, tolerating supersession.

        A newer ``refresh_state`` (poll timer or a newer action) cancels
        the awaited one through the exclusive group — which ``Worker.wait``
        reports as ``WorkerCancelled``. For the caller that is success:
        the newer refresh lands the same (or fresher) state. Actions used
        to crash with WorkerFailed instead, on any machine where a full
        refresh outlasted the poll interval.
        """
        try:
            await self.refresh_state(force=force).wait()
        except WorkerCancelled:
            pass

    # ------------------------------------------------------------ logged git

    async def run_git(
        self,
        *args: str,
        checkpoint: bool = True,
        index_only: bool = False,
        index_paths: tuple[str, ...] = (),
        ref_change: StashRename | UpstreamUpdate | None = None,
        finish_move: MovedBranches | None = None,
        continuation: bool = False,
        prepare: Callable[[], Awaitable[None]] | None = None,
        remove_paths: tuple[str, ...] = (),
        **kwargs: Any,
    ) -> str:
        """Run git, log the command, and surface errors as toasts.

        Checkpoint the index for whole-file staging and full repository
        state for other mutations so ``z`` can undo the action.
        """
        if kwargs.get("max_output_bytes") is not None:
            raise ValueError("bounded output is only supported by Git.run, not logged mutations")
        display = "git " + " ".join(args)
        if isinstance(ref_change, StashRename):
            display = f"rename stash@{{{ref_change.index}}}"
        elif ref_change:
            display = f"update {ref_change.local.ref} to {ref_change.target.sha}"
        reviewed = self.snapshot
        index_scope = None
        try:
            async with self._git_lock:
                if ref_change:
                    if args or not checkpoint or prepare or remove_paths or index_only:
                        raise ValueError("A ref change must be a separate action.")
                    await ref_change.restore(self.git, redo=True)
                    self._undo_stack.append(ref_change)
                    del self._undo_stack[:-50]
                    self._redo_stack.clear()
                    self.command_log.write_command(display, ok=True)
                    return ""
                if (
                    checkpoint
                    and index_only
                    and not remove_paths
                    and kwargs.keys() <= {"input"}
                    and is_index_command(args)
                ):
                    result = await change_index(
                        self.git, reviewed, args, prepare=prepare, data=kwargs.get("input")
                    )
                    if result is not None:
                        output, change = result
                        if change is not None:
                            self._undo_stack.append(change)
                            del self._undo_stack[:-50]
                            self._redo_stack.clear()
                        self.command_log.write_command(display, ok=True)
                        return output
                    # Nonstandard indexes use a full checkpoint and a real
                    # index write. Recheck HEAD just before that write.
                    index_scope = IndexScope(frozenset(index_paths))
                    check_selection = prepare

                    async def check_index() -> None:
                        if check_selection is not None:
                            await check_selection()
                        await verify_index_head(self.git, reviewed.branch, reviewed.oid)

                    prepare = check_index
                # A rejected selection must not clear redo or create a
                # phantom undo. Keep the private snapshot chain intact.
                stacks = (
                    (self._undo_stack.copy(), self._redo_stack.copy())
                    if checkpoint and (prepare is not None or remove_paths)
                    else None
                )
                checkpoint_target = None
                if continuation:
                    if checkpoint:
                        raise GitError(list(args), 1, "", "Conflicting checkpoint options.")
                    checkpoint_target = await self._continued_checkpoint()
                if checkpoint:
                    try:
                        if remove_paths:
                            checkpoint_target = await self._checkpoint(remove_paths=remove_paths)
                        elif index_scope is not None:
                            checkpoint_target = await self._checkpoint(index_scope=index_scope)
                        else:
                            checkpoint_target = await self._checkpoint()
                    except GitError as err:
                        # Fail closed: the mutation must not run on an
                        # incomplete snapshot. Log the checkpoint failure
                        # like any other — a toast alone left Windows
                        # submodule repos with an empty command log and no
                        # named cause.
                        self.command_log.write_command(
                            "checkpoint (snapshot failed; action blocked)",
                            ok=False,
                            detail=str(err)[:300],
                        )
                        raise
                # Revalidate a preview or install a resolved file only once
                # the snapshot is safe and no other app writer can intervene.
                if prepare is not None:
                    try:
                        await prepare()
                    except asyncio.CancelledError:
                        # These checks only read the proposed patch or
                        # staging selection. Other prepare callbacks can
                        # install files and need their recovery checkpoint.
                        if (remove_paths or index_scope is not None) and stacks is not None:
                            self._undo_stack[:], self._redo_stack[:] = stacks
                        raise
                    except GitError:
                        # Prepare only raises GitError before installing
                        # any writes. Cancellation may have written a file
                        # and deliberately keeps the recovery checkpoint.
                        if stacks is not None:
                            self._undo_stack[:], self._redo_stack[:] = stacks
                        raise
                move_snapshot = None
                if finish_move:
                    last = self._undo_stack[-1] if self._undo_stack else None
                    if (
                        not isinstance(last, Snapshot)
                        or last.head_ref != f"refs/heads/{finish_move.plan.source}"
                        or last.head != finish_move.plan.tip
                    ):
                        raise GitError(
                            ["branch"], 1, "", "Move checkpoint changed. Check both branches."
                        )
                    move_snapshot = last
                try:
                    try:
                        out: str = await self.git.run(*args, **kwargs)
                    finally:
                        if checkpoint_target:
                            await self._seal_checkpoint(checkpoint_target, index_scope=index_scope)
                    if move_snapshot:
                        move_snapshot.move = finish_move
                except GitError:
                    # A rejected atomic patch didn't create these files.
                    # A later undo must never delete an unrelated new file.
                    if remove_paths and stacks is not None:
                        self._undo_stack[:], self._redo_stack[:] = stacks
                    raise
        except GitError as err:
            self.command_log.write_command(display, ok=False, detail=err.stderr.strip()[:300])
            raise
        self.command_log.write_command(display, ok=True)
        return out

    async def _continued_checkpoint(self) -> Snapshot:
        """Verify the preceding step under the writer lock before continuing."""
        last = self._undo_stack[-1] if self._undo_stack else None
        if not isinstance(last, Snapshot):
            raise GitError(["checkpoint"], 1, "", "Missing checkpoint for this operation.")
        await last.verify_current(self.git, await capture(self.git, self._last_snapshot_commit))
        return last

    async def _seal_checkpoint(
        self, target: Snapshot, *, index_scope: IndexScope | None = None
    ) -> None:
        """Bind full undo to the observed post-action state while holding the writer lock."""
        target.expected = None
        try:
            after = await capture(self.git, self._last_snapshot_commit, index_scope=index_scope)
        except (GitError, OSError) as err:
            self.notify(
                f"Could not verify the resulting state. Undo blocked: {err}", severity="error"
            )
            return
        self._last_snapshot_commit = after.worktree_commit
        # A full restore also affects unrelated index entries, files and
        # refs. Never attribute concurrent changes to our staging action.
        if index_scope is not None and (
            not index_scope.unchanged or after.non_index_key() != target.non_index_key()
        ):
            self.notify(
                "Other changes appeared while staging. Undo blocked to preserve them.",
                severity="error",
            )
            return
        target.expected = after.restore_key()

    async def _checkpoint(
        self, *, remove_paths: tuple[str, ...] = (), index_scope: IndexScope | None = None
    ) -> Snapshot:
        """Snapshot full repo state before a mutating action; clears redo."""
        snap = await capture(
            self.git, self._last_snapshot_commit, remove_paths=remove_paths, index_scope=index_scope
        )
        self._last_snapshot_commit = snap.worktree_commit
        # Dedupe on content, not the chained snapshot commit SHA (see
        # Snapshot.content_key) — two no-op actions from identical state
        # must not flood the undo stack.
        last = self._undo_stack[-1] if self._undo_stack else None
        if not isinstance(last, Snapshot) or last.content_key != snap.content_key:
            self._undo_stack.append(snap)
            if len(self._undo_stack) > 50:
                self._undo_stack.pop(0)
            self._redo_stack.clear()
            return snap
        return last

    def _notify_error(self, action: str, err: GitError) -> None:
        self.notify(f"{action} failed: {err}", severity="error", timeout=10)

    async def mutate(
        self,
        action: str,
        *args: str,
        input: str | None = None,
        success: str | None = None,
        refresh_on_error: bool = False,
        conflict_hint: str | Callable[[], str | None] | None = None,
        checkpoint: bool = True,
        prepare: Callable[[], Awaitable[None]] | None = None,
        remove_paths: tuple[str, ...] = (),
        index_only: bool = False,
        index_paths: tuple[str, ...] = (),
        ref_change: StashRename | UpstreamUpdate | None = None,
        finish_move: MovedBranches | None = None,
        continuation: bool = False,
    ) -> bool:
        """Run one mutating git command with the uniform worker tail.

        Implements the pattern every action worker used to spell out:
        ``run_git`` → on :class:`GitError` an error toast (labelled
        ``action``) plus an optional conflict hint and optional
        error-refresh; on success an optional toast and a forced refresh.
        Returns True when the command succeeded. Multi-command or
        non-run_git workers keep their explicit tails.
        """
        try:
            await self.run_git(
                *args,
                input=input,
                checkpoint=checkpoint,
                index_only=index_only,
                index_paths=index_paths,
                ref_change=ref_change,
                finish_move=finish_move,
                continuation=continuation,
                prepare=prepare,
                remove_paths=remove_paths,
            )
        except GitError as err:
            self._notify_error(action, err)
            hint = conflict_hint() if callable(conflict_hint) else conflict_hint
            if hint:
                self.notify(hint, timeout=10)
            if refresh_on_error or index_only:
                await self._refreshed()
            return False
        if success is not None:
            self.notify(success)
        if index_only and self.command_log.is_mounted:
            # A frame for just the command log can delay the new Files
            # heading while the matching status read is already in flight.
            await self._paint_together(self.command_log, self._refreshed(force=False))
        else:
            await self._refreshed(force=not index_only)
        return True

    def confirm(self, prompt: str, on_ok: Callable[[], object]) -> None:
        """Danger-confirm ``on_ok`` behind a modal (the push_screen pattern).

        Every legacy call site used ``danger=True`` styling, so the
        wrapper keeps it. ``on_ok`` may be a ``@work`` method (its
        ``Worker`` return value is ignored), hence the loose return type.
        """
        from lazysnake.ui.modals import ConfirmScreen

        self.push_screen(ConfirmScreen(prompt, danger=True), lambda ok: on_ok() if ok else None)

    # ---------------------------------------------------------------- actions

    def action_refresh(self) -> None:
        self._last_status_raw = None
        self.refresh_state()

    def action_focus_panel(self, panel: str) -> None:
        self._leave_fullscreen()
        self._expand_panel(panel)
        # Widget.focus() defers the switch. When the terminal delivers
        # multiple keys in one read the next key would act on the old panel.
        self.screen.set_focus(self.panels[panel])
        self.main_source = panel
        self._remember_location(panel)
        self.refresh_main()

    def action_focus_status(self) -> None:
        from lazysnake.ui.status import StatusScreen

        self.push_screen(StatusScreen())

    def action_cycle_renderer(self, step: int) -> None:
        choices = self.config.diff_renderers
        self.renderer = choices[(choices.index(self.renderer) + step) % len(choices)]
        self.notify(f"Diff renderer: {self.renderer}")
        if self.diff_view.display and self.diff_view.current_fd:
            self.diff_view.redraw_page()
        else:
            self.refresh_main()

    def action_cycle_tab(self, step: int, source: str | None = None) -> None:
        """Navigate related lists, keeping the original panel and its cursor intact."""
        if source is None:
            if (
                self.screen is not self.default_screen
                or self.focused is not self.panels[self.main_source]
            ):
                return
            source = self.main_source
        else:
            # A picker used by another operation must return to its caller.
            if len(self.screen_stack) != 2 or getattr(self.screen, "pick_for", None):
                return
            self.screen.dismiss()
        groups = (
            ("files", "worktrees", "submodules"),
            ("branches", "remotes", "tags"),
            ("commits", "reflog"),
        )
        group = next((tabs for tabs in groups if source in tabs), None)
        if not group:
            self.notify("This list has no related tabs.")
            return
        target = group[(group.index(source) + step) % len(group)]
        if target in self.panels:
            self.action_focus_panel(target)
        else:
            actions: dict[str, Callable[[], object]] = {
                "worktrees": self.action_worktrees,
                "submodules": self.action_submodules,
                "remotes": self.manage_remotes,
                "reflog": self.action_reflog,
            }
            actions[target]()

    def _navigate_list(self, source: str) -> None:
        self.main_source = source
        self._remember_location(source)
        self.refresh_main(navigating=True)

    def _remember_location(self, source: str) -> None:
        """Store model keys, never row numbers or mounted widgets."""
        if source == "diff":
            return
        key = self.panels[source].selected_key()
        if key is None:
            return
        location = source, key
        if self._locations and self._locations[self._location_index] == location:
            return
        del self._locations[self._location_index + 1 :]
        self._locations.append(location)
        del self._locations[:-100]
        self._location_index = len(self._locations) - 1

    def _jump_location(self, step: int) -> None:
        self._remember_location(self.main_source)
        dest = self._location_index + step
        while 0 <= dest < len(self._locations):
            source, key = self._locations[dest]
            if self.panels[source].select_key(key):
                self._location_index = dest
                self.action_focus_panel(source)
                return
            # Ignore removed files, filtered rows and old commits outside the log.
            dest += step
        self.notify("No earlier location" if step < 0 else "No later location")

    def action_jump_back(self) -> None:
        self._jump_location(-1)

    def action_jump_forward(self) -> None:
        if self.diff_view.has_focus and self.diff_view.revisit_origin():
            return
        self._jump_location(1)

    def action_toggle_whitespace(self) -> None:
        self.hide_whitespace = not self.hide_whitespace
        if self.diff_view.has_focus:
            self.screen.set_focus(self.files_panel)
        self.diff_view.invalidate()
        self.notify(
            "Ignoring whitespace · read only" if self.hide_whitespace else "Showing whitespace"
        )
        self.refresh_main()

    def action_jump_diff_file(self) -> None:
        from lazysnake.ui.diff_tools import jump_preview

        if self.main_source == "files":
            self.files_panel.action_jump_file()
        elif self.main_view.display:
            jump_preview(self.main_view, self.main_view.locations)

    def action_focus_diff(self) -> None:
        item = self.files_panel.selected_item
        if item is None or self.main_source != "files":
            if self.main_view.display:
                self.screen.set_focus(self.main_view)
            return
        if self.main_view.display and self.main_view.file_key == (*item.key, self.hide_whitespace):
            self.screen.set_focus(self.main_view)
            return
        if self.hide_whitespace or item.entry.unmerged or item.entry.untracked:
            # A slow preview can still be replacing the last file's diff.
            # Give Enter a visible, non-actionable target immediately.
            if not item.entry.unmerged:
                self._show_message("Loading preview…")
            self.screen.set_focus(self.main_view)
            return
        # Down followed by Enter can outrun ListView.Highlighted. Invalidate
        # the previous patch synchronously before handing focus to Diff.
        diff = self.diff_view
        fd = diff.current_fd
        if fd is None or (fd.path, diff.reverse) != item.key:
            diff.invalidate()
            diff.display = True
            self.main_view.display = False
            self.refresh_main()
        self.screen.set_focus(diff)

    def action_screen_mode(self, direction: int) -> None:
        self._screen_mode = (self._screen_mode + direction) % 3
        self._fit_layout(self.size.width, self.size.height)
        if self._screen_mode == 2:
            self.screen.set_focus(self.diff_view if self.diff_view.display else self.main_view)

    def _leave_fullscreen(self) -> None:
        if self._screen_mode == 2:
            self.action_screen_mode(1)

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        # A poll can replace the last diff with the clean-tree preview.
        # Keep input on the pane the user can see.
        if (
            self._screen_mode == 2
            and event.worker.group == "diff"
            and event.state is WorkerState.SUCCESS
            and self.main_view.is_attached
            and self.screen is self.default_screen
        ):
            self.screen.set_focus(self.diff_view if self.diff_view.display else self.main_view)

    def _expand_panel(self, source: str) -> None:
        for name, widget in self.panels.items():
            widget.set_class(name == source, "current")

    def _show_shortcuts(self, panel: str) -> None:
        hints = dict(self.panels[panel].ACTIONS)
        if panel == "files":
            hints["enter_entry"] = "open"
        elif panel == "diff":
            hints.update(discard="discard", switch_side="switch side")
            verb = "unstage" if self.diff_view.reverse else "stage"
            unit = "line" if self.diff_view.line_mode else "hunk"
            hints.update(stage_hunk=f"{verb} {unit}", stage_line=f"{verb} line")
        self.shortcuts.show_keys(panel, self.keymap, hints)

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        if event.widget is self.command_log:
            self.shortcuts.update("Command log   ↑ ↓ scroll   ? options   Esc back")
            return
        if event.widget is self.main_view:
            self.shortcuts.show_keys("preview", self.keymap, dict(self.main_view.ACTIONS))
            return
        for source, panel in self.panels.items():
            if panel is event.widget:
                if source != "diff" and self.focused is panel:
                    self._leave_fullscreen()
                    self._remember_location(source)
                self._show_shortcuts(source)
                if source != "diff" and self.main_source != source:
                    self._expand_panel(source)
                    self.main_source = source
                    self.refresh_main()
                break

    def action_commands(self) -> None:
        if self.focused is self.command_log:
            self.action_command_log_options()
            return
        source = "diff" if self.focused is self.diff_view else self.main_source
        preview = self.focused is self.main_view
        target = self.main_view if preview else self.panels[source]
        if preview:
            source = "preview"
        commands = [
            Command(source, self.keymap.key(source, action), description, action)
            for action, description in target.ACTIONS
        ]
        commands.extend(
            Command("global", self.keymap.key("global", name), label, action)
            for name, label, action in self.ACTIONS
            if name != "commands"
        )
        commands.extend(
            Command("custom", spec.key, spec.description or spec.command, "", spec)
            for spec in self.config.custom_commands
        )

        async def dispatch(command: Command | None) -> None:
            if command is None:
                return
            if command.custom:
                self.request_custom(command.custom)
            else:
                await self.run_action(command.action, target if command.panel == source else self)

        self.push_screen(CommandScreen(commands), dispatch)

    def action_cursor_up(self) -> None:
        if isinstance(self.focused, (ListView, DiffView)):
            self.focused.action_cursor_up()
        elif self.focused is self.main_view or self.focused is self.command_log:
            self.focused.scroll_up(animate=False)

    def action_cursor_down(self) -> None:
        if isinstance(self.focused, (ListView, DiffView)):
            self.focused.action_cursor_down()
        elif self.focused is self.main_view or self.focused is self.command_log:
            self.focused.scroll_down(animate=False)

    def action_toggle_log(self) -> None:
        self._log_visible = not self.command_log.display
        self._leave_fullscreen()
        self.command_log.display = self._log_visible
        if self.focused is self.command_log and not self._log_visible:
            self.action_focus_panel(self.main_source)

    def _focus_log(self) -> None:
        self._log_visible = True
        self._leave_fullscreen()
        self.command_log.display = True
        self.screen.set_focus(self.command_log)

    def action_page_main_down(self) -> None:
        if self.diff_view.display:
            self.diff_view.action_page(1)
        else:
            self.main_view.scroll_page_down(animate=False)

    def action_page_main_up(self) -> None:
        if self.diff_view.display:
            self.diff_view.action_page(-1)
        else:
            self.main_view.scroll_page_up(animate=False)

    # undo/redo live here (not in a mixin): tests patch
    # ``lazysnake.ui.app.restore`` and ``capture``/``restore`` must be
    # resolved through this module's namespace.

    def action_undo(self) -> None:
        if self._undo_stack and isinstance(self._undo_stack[-1], UpstreamUpdate):
            change = self._undo_stack[-1]
            self.confirm(f"Restore {change.local.name} to {change.local.sha[:12]}?", self.undo)
            return
        if self._undo_stack and isinstance(self._undo_stack[-1], StashRename):
            self.confirm("Undo the last stash rename?", self.undo)
            return
        if self._undo_stack and isinstance(self._undo_stack[-1], IndexChange):
            self.confirm("Undo the last staging change? Working files stay untouched.", self.undo)
            return
        self.confirm(
            "Undo the last lazysnake action?\n"
            "Restores HEAD, index, worktree and stash state exactly —\n"
            "blocked if the repository has changed since the action.",
            self.undo,
        )

    @work(exclusive=True, group="action")
    async def undo(self) -> None:
        if not self._undo_stack:
            self.notify("Nothing left to undo", severity="warning")
            return
        target = self._undo_stack[-1]
        if isinstance(target, (IndexChange, StashRename, UpstreamUpdate)):
            await self._restore_change(target, redo=False)
            return
        # Capture and restore both write the index; hold the git lock so
        # the poll timer's status refresh cannot collide mid-restore.
        async with self._git_lock:
            try:
                if not self._undo_stack or self._undo_stack[-1] is not target:
                    return
                if target.move:
                    await target.move.check(self.git, redo=False)
                current = await capture(self.git, self._last_snapshot_commit)
                await target.verify_current(self.git, current)
                current.move = target.move
            except GitError as err:
                self._notify_error("undo checkpoint", err)
                return
            self._last_snapshot_commit = current.worktree_commit
            try:
                await restore(self.git, target)
                await self._seal_checkpoint(current)
            except asyncio.CancelledError:
                rollback_error = await self._rollback_snapshot(current)
                if rollback_error is None:
                    self.notify("Undo cancelled; repository state recovered", severity="warning")
                else:
                    self._keep_recovery_snapshot(current, "undo", rollback_error)
                raise
            except Exception as err:
                rollback_error = await self._rollback_snapshot(current)
                if rollback_error is not None:
                    self._keep_recovery_snapshot(current, "undo", rollback_error)
                self._report_restore_error("undo", err)
                return
        self._undo_stack.pop()
        self._redo_stack.append((current, target.remove_paths))
        self.notify("Undone — state restored")
        await self._refreshed()

    def action_redo(self) -> None:
        if not self._redo_stack:
            self.notify("Nothing to redo", severity="warning")
            return
        self.confirm("Redo the last undone action?", self.redo)

    async def _restore_change(
        self, target: IndexChange | StashRename | UpstreamUpdate, *, redo: bool
    ) -> None:
        async with self._git_lock:
            if redo:
                if not self._redo_stack or self._redo_stack[-1][0] is not target:
                    return
            elif not self._undo_stack or self._undo_stack[-1] is not target:
                return
            try:
                await target.restore(self.git, redo=redo)
            except GitError as err:
                self._notify_error("redo" if redo else "undo", err)
                return
            if redo:
                self._redo_stack.pop()
                self._undo_stack.append(target)
            else:
                self._undo_stack.pop()
                self._redo_stack.append((target, ()))
        self.notify("Redone" if redo else "Undone")
        await self._refreshed(force=isinstance(target, (StashRename, UpstreamUpdate)))

    @work(exclusive=True, group="action")
    async def redo(self) -> None:
        if not self._redo_stack:
            return
        target, created = self._redo_stack[-1]
        if isinstance(target, (IndexChange, StashRename, UpstreamUpdate)):
            await self._restore_change(target, redo=True)
            return
        # Same lock discipline as undo: capture/restore write the index.
        async with self._git_lock:
            try:
                if not self._redo_stack or self._redo_stack[-1][0] is not target:
                    return
                if any(os.path.lexists(self.git.repo_root / path) for path in created):
                    self.notify("Redo blocked. A file would be overwritten.", severity="error")
                    return
                if target.move:
                    await target.move.check(self.git, redo=True)
                current = await capture(self.git, self._last_snapshot_commit, remove_paths=created)
                await target.verify_current(self.git, current)
                current.move = target.move
            except GitError as err:
                self._notify_error("redo checkpoint", err)
                return
            self._last_snapshot_commit = current.worktree_commit
            try:
                await restore(self.git, target)
                if target.move:
                    await target.move.finish_redo(self.git)
                await self._seal_checkpoint(current)
            except asyncio.CancelledError:
                rollback_error = await self._rollback_snapshot(current)
                if rollback_error is None:
                    self.notify("Redo cancelled; repository state recovered", severity="warning")
                else:
                    self._keep_recovery_snapshot(current, "redo", rollback_error)
                raise
            except Exception as err:
                rollback_error = await self._rollback_snapshot(current)
                if rollback_error is not None:
                    self._keep_recovery_snapshot(current, "redo", rollback_error)
                self._report_restore_error("redo", err)
                return
        self._redo_stack.pop()
        self._undo_stack.append(current)
        self.notify("Redone — state restored")
        await self._refreshed()

    async def _rollback_snapshot(self, snapshot: Snapshot) -> Exception | None:
        """Finish restoring a recovery snapshot even if this worker is cancelled."""
        task = asyncio.create_task(restore(self.git, snapshot))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await task
            except Exception as err:
                return err
        except Exception as err:
            return err
        return None

    def _keep_recovery_snapshot(self, snapshot: Snapshot, action: str, err: Exception) -> None:
        self._recovery_snapshots.append(snapshot)
        self.notify(
            f"{action} rollback failed: {err}. Recovery snapshot retained.",
            severity="error",
            timeout=15,
        )

    def _report_restore_error(self, action: str, err: Exception) -> None:
        if isinstance(err, GitError):
            self._notify_error(action, err)
        else:
            self.notify(f"{action} failed: {err}", severity="error", timeout=10)

    # custom commands ---------------------------------------------------------
    # run_custom stays in this module: tests patch
    # ``lazysnake.ui.app.CUSTOM_COMMAND_TIMEOUT``, which only affects
    # functions that resolve it through this namespace.

    def on_key(self, event: events.Key) -> None:
        """Run a user custom command when its key is otherwise unbound."""
        # Only the base screen dispatches custom commands; keys bubbling
        # out of an open modal must not fire them.
        try:
            base_screen = self.screen is self.default_screen
        except ScreenStackError:
            return
        if not base_screen:
            return
        if self.focused is self.command_log and event.key == "escape":
            event.stop()
            event.prevent_default()
            self.action_focus_panel(self.main_source)
            return
        # Printable keys arrive as names ("exclamation_mark"); match the
        # character too so config can simply say key = "!".
        pressed = getattr(event, "character", None) or event.key
        for custom in self.config.custom_commands:
            if pressed == custom.key or event.key == custom.key:
                event.stop()
                event.prevent_default()
                self.request_custom(custom)
                return

    def request_custom(self, custom: CustomCommand) -> None:
        if custom.confirm:
            self.confirm(f"Run `{custom.command}`?", lambda: self.run_custom(custom))
        else:
            self.run_custom(custom)

    @work(exclusive=True, group="action")
    async def run_custom(self, custom: CustomCommand) -> None:
        # The shell can also run index writers. Release the lock before
        # asking refresh_state to acquire it again.
        async with self._git_lock:
            if not await self._execute_custom(custom):
                return
        self._last_status_raw = None
        await self._refreshed()

    async def _execute_custom(self, custom: CustomCommand) -> bool:
        display = f"$ {custom.command}"
        spawn_options: Any = {"start_new_session": True} if os.name == "posix" else {}
        try:
            proc = await start_process(
                asyncio.create_subprocess_shell(
                    custom.command,
                    cwd=str(self.git.repo_root),
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    **spawn_options,
                )
            )
        except (OSError, ValueError) as err:
            self.command_log.write_command(display, ok=False, detail=str(err)[:300])
            self.notify(f"custom command failed: {err}", severity="error", timeout=10)
            return False
        output = ShellOutput(self.command_log)
        try:
            await asyncio.wait_for(
                asyncio.gather(
                    pump_lines(proc.stdout, False, output.write, 4096),
                    pump_lines(proc.stderr, True, output.write, 4096),
                    proc.wait(),
                ),
                timeout=CUSTOM_COMMAND_TIMEOUT,
            )
        except TimeoutError:
            # wait_for cancels the pipe readers but leaves the child running;
            # kill + reap it the way the git runner does — the whole group,
            # or grandchildren (a && b, make, npm) outlive the timeout.
            await terminate_process(proc)
            self.command_log.write_command(
                display, ok=False, detail=f"timed out after {CUSTOM_COMMAND_TIMEOUT:.0f}s"
            )
            self.notify(
                f"custom command timed out after {CUSTOM_COMMAND_TIMEOUT:.0f}s",
                severity="error",
                timeout=10,
            )
            return False
        except asyncio.CancelledError:
            await terminate_process(proc)
            raise
        ok = proc.returncode == 0
        # Log once, after completion, with the real outcome (run_git's
        # pattern) — never a ✓ for a command that then fails.
        self.command_log.write_command(display, ok=ok)
        if output.last:
            self.notify(
                output.last,
                severity="information" if ok else "error",
                timeout=8,
            )
        return True
