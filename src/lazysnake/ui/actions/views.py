"""Main-view rendering: the right-hand pane follows the focused panel.

``MainViewMixin`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It reads ``main_source``, the five panels, ``diff_view``/``main_view``,
``diff_context`` and ``git`` from the app.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

from textual import work
from textual.app import ScreenStackError
from textual.geometry import Region
from textual.widgets import ListView

from lazysnake.git.diff import FileDiff, parse_diff
from lazysnake.git.history import recent_origin
from lazysnake.git.index_undo import Stamp, file_id
from lazysnake.git.log import FORMAT as LOG_FORMAT
from lazysnake.git.log import parse_log
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.diff_render import (
    MAX_RENDER_LINES,
    UntrackedPreview,
    render_branch_view,
    render_commit,
    render_file_diffs,
    render_message,
    render_stash_view,
    render_tag_view,
    render_untracked,
)
from lazysnake.ui.file_tree import FILTERS
from lazysnake.ui.panels import MAX_DIFF_ROWS

MAX_DIFF_OUTPUT_BYTES = 8 * 1024 * 1024

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from typing import Any

    from rich.text import Text
    from textual.widget import Widget
    from textual.worker import Worker

    from lazysnake.git.models import RepoSnapshot
    from lazysnake.ui.panels import (
        BranchesPanel,
        CommitsPanel,
        DiffView,
        FilesPanel,
        MainView,
        StashPanel,
        TagsPanel,
    )


def file_stamp(git: Git, path: str) -> tuple[str, int, int, int, int] | None:
    try:
        stat = (git.repo_root / path).lstat()
    except OSError:
        return None
    return path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino


async def read_file_diff(git: Git, path: str, staged: bool, context: int) -> list[FileDiff]:
    """Never display a patch cut short by an in-place save during git diff."""
    if staged:
        return await _read_patch(git, path, staged, context)
    for _ in range(2):
        before = file_stamp(git, path)
        result = await _read_patch(git, path, staged, context)
        if before == file_stamp(git, path):
            return result
    raise GitError(["diff"], 1, "", "File is changing. Refresh after saving.")


async def _read_patch(
    git: Git, path: str, staged: bool, context: int, *, ignore_space: bool = False
) -> list[FileDiff]:
    """Read a patch we can apply, independent of user display preferences."""
    raw, truncated = await git.run(
        "diff",
        # The patch is compared again after making the undo checkpoint.
        # Abbreviations can change as objects are added, even if both
        # blobs are identical. Compare the full object names instead.
        "--full-index",
        "--no-color",
        "--no-textconv",
        "--no-ext-diff",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        *(["--ignore-all-space"] if ignore_space else []),
        f"-U{context}",
        *(["--cached"] if staged else []),
        "--",
        f":(literal){path}",
        max_output_bytes=MAX_DIFF_OUTPUT_BYTES,
    )
    return parse_diff(raw, max_rows=MAX_DIFF_ROWS, max_files=1, truncated=truncated)


PreviewStamp = tuple[Stamp, Stamp, Stamp | None]


class RecentDiffs:
    """A few small working diffs, scoped to the last status refresh.

    Navigation can revisit a preview while the same index and working
    file are still present. Mutations always re-read Git independently.
    """

    def __init__(self) -> None:
        self.rows: dict[tuple[str, int], tuple[PreviewStamp, FileDiff]] = {}

    async def stamp(self, git: Git, path: str) -> PreviewStamp | None:
        if "GIT_INDEX_FILE" in os.environ:
            return None
        work = git.repo_root / path
        state = file_id(work)
        if not state or state[2] > 256 * 1024:
            return None
        try:
            directory = await git.git_dir(strict=True)
            if directory != git.repo_root / ".git":
                return None
            index = file_id(directory / "index")
            if not index or (directory / "info" / "attributes").exists():
                return None
            for parent in work.parents:
                if (parent / ".gitattributes").exists():
                    return None
                if parent == git.repo_root:
                    break
        except (OSError, GitError):
            return None
        return state, index, file_id(directory / "config")

    async def get(self, git: Git, path: str, context: int) -> FileDiff | None:
        key = (path, context)
        row = self.rows.pop(key, None)
        if row and row[0] == await self.stamp(git, path):
            self.rows[key] = row
            return row[1]
        return None

    async def read(self, git: Git, path: str, staged: bool, context: int) -> list[FileDiff]:
        if staged:
            return await read_file_diff(git, path, staged, context)
        self.rows.pop((path, context), None)
        before = await self.stamp(git, path)
        files = await read_file_diff(git, path, staged, context)
        if (
            before
            and len(files) == 1
            and files[0].path == path
            and files[0].hunks
            and not files[0].truncated
            and (
                sum(len(h.lines) for h in files[0].hunks) <= 512
                and len(files[0].to_patch().encode("utf-8", "surrogateescape")) <= 128 * 1024
                and before == await self.stamp(git, path)
            )
        ):
            if len(self.rows) >= 8:
                self.rows.pop(next(iter(self.rows)))
            self.rows[path, context] = before, files[0]
        return files


class MainViewMixin:
    """Renders the main pane for the current panel selection."""

    _normal_context = 3
    _queued_navigation: Worker[None] | None = None
    _awaiting_selection = False
    _last_preview_stamp: tuple[str, int, int, int, int] | None = None

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        git: Git
        _recent_diffs: RecentDiffs
        _preview_lock: asyncio.Lock
        main_source: str
        diff_context: int
        hide_whitespace: bool
        renderer: str
        focused: Widget | None
        diff_view: DiffView
        main_view: MainView
        files_panel: FilesPanel
        branches_panel: BranchesPanel
        commits_panel: CommitsPanel
        stash_panel: StashPanel
        tags_panel: TagsPanel
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        snapshot: RepoSnapshot
        _remember_location: Callable[[str], None]

    def _preview_stamp(self) -> tuple[str, int, int, int, int] | None:
        item = self.files_panel.selected_item
        if item is None or item.staged_view:
            return None
        return file_stamp(self.git, item.entry.path)

    def refresh_main(self, *, navigating: bool = False) -> Worker[None]:
        """Share a waiting navigation worker until it samples the current row.

        Keys still update the selection, marks and history synchronously. Starting
        an exclusive worker per key would repeatedly cancel the whole queue.
        Explicit refreshes always supersede queued and active reads.
        """
        waiting = self._queued_navigation
        if navigating and waiting is not None and not waiting.is_cancelled:
            return waiting
        # App.run can start the worker eagerly. It may have sampled the
        # selection or even finished a cached preview before returning.
        self._awaiting_selection = navigating
        worker = self._refresh_main(navigating)
        self._queued_navigation = worker if self._awaiting_selection else None
        return worker

    @work(exclusive=True, group="diff")
    async def _refresh_main(self, navigating: bool) -> None:
        """Let a superseded reader reap its child before starting another.

        Exclusive workers request cancellation but don't wait for cleanup.
        Queued cursor moves can be cancelled while waiting for this lock,
        so a burst of keys cannot leave a subprocess per key in flight.
        """
        async with self._preview_lock:
            self._awaiting_selection = False
            self._queued_navigation = None
            if not self.main_view.is_attached:
                return
            if self.main_source == "files":
                # Compare the next poll with the selection actually read, not
                # the file highlighted at the previous poll. Sample before
                # awaiting Git so an edit during a slow read stays visible.
                self._last_preview_stamp = self._preview_stamp()
            await self._render_selection(navigating)

    async def _render_selection(self, navigating: bool) -> None:
        if navigating and self.main_source == "files" and self.diff_view.current_fd:
            await self._navigate_files()
            return
        if navigating and self.main_source == "files" and self.main_view.display:
            await self._paint_together(self.main_view, self._main_files())
            return
        if self.main_source != "files":
            self.diff_view.display = False
            self.main_view.display = True
        handler = {
            "files": self._main_files,
            "branches": self._main_branches,
            "commits": self._main_commits,
            "stash": self._main_stash,
            "tags": self._main_tags,
        }[self.main_source]
        await handler()

    async def _navigate_files(self) -> None:
        """Paint the cursor with a fast diff, but never hold it for a slow read."""
        item = self.files_panel.selected_item
        if (
            item
            and not self.hide_whitespace
            and not item.staged_view
            and not item.entry.unmerged
            and not item.entry.untracked
            and self.diff_view.display
        ):
            cached = await self._recent_diffs.get(self.git, item.entry.path, self.diff_context)
            if cached:
                self.diff_view.set_diff(cached, reverse=False)
                return
        await self._paint_together(self.diff_view, self._main_files())

    async def _paint_together(self, widget: Widget, update: Coroutine[Any, Any, None]) -> None:
        """Share one frame with fast reads, without blocking input on slow Git."""
        fetch = asyncio.create_task(update)
        try:
            try:
                with widget.app.batch_update():
                    await asyncio.wait([fetch], timeout=0.006)
            finally:
                # A screen timer that fired during the batch may have paused.
                # Wake it without expanding pending damage to the whole pane.
                widget.refresh(Region(0, 0, 1, 1))
            await fetch
        finally:
            # asyncio.wait doesn't cancel its children on supersession.
            if not fetch.done():
                fetch.cancel()
                await asyncio.gather(fetch, return_exceptions=True)

    def _show_readonly(
        self, content: Text | UntrackedPreview, key: tuple[str, bool, bool] | None = None
    ) -> None:
        # A status poll or a slow file read can finish as Textual removes
        # the screen, before it cancels and joins the remaining workers.
        if not self.main_view.is_attached:
            return
        # Enter may have focused Diff before Git reported a binary file or
        # a mode change. Escape must still return to the file list.
        transfer_focus = self.focused is self.diff_view
        self.diff_view.invalidate()
        self.diff_view.display = False
        self.main_view.display = True
        self.main_view.show(content, file_key=key)
        if transfer_focus:
            self.main_view.screen.set_focus(self.main_view)

    def _show_message(self, message: str) -> None:
        self._show_readonly(render_message(message))

    async def _main_files(self) -> None:
        item = self.files_panel.selected_item
        if item is None:
            if folder := self.files_panel.selected_directory:
                action = "expand" if folder.collapsed else "collapse"
                self._show_message(f"{folder.path}/\n\nEnter to {action} this folder.")
            elif self.files_panel.rows == ["(no matches)"]:
                hint = (
                    "Clear the status filter or change the search."
                    if self.files_panel.status_filter != FILTERS[0]
                    else "Press / and clear the search."
                )
                self._show_message("No files match this filter. " + hint)
            else:
                self._show_message("Working tree clean. Press ? for actions or 3 for history.")
            return
        entry, staged = item.entry, item.staged_view
        key = (entry.path, staged, self.hide_whitespace)
        current = self.diff_view.current_fd
        if current is not None and (current.path != entry.path or self.diff_view.reverse != staged):
            self.diff_view.invalidate(keep_rows=True)
        try:
            if entry.unmerged:
                self._show_message(
                    f"Conflict in {entry.path}\n\n"
                    "Enter  Review each block and preview the resolution\n"
                    "o      Keep our file\n"
                    "t      Keep their file\n"
                    "b      Keep both sides of every conflict"
                )
            elif entry.untracked:
                stop = Event()
                try:
                    preview = await asyncio.to_thread(
                        _untracked_preview, self.git.repo_root, entry.path, stop
                    )
                finally:
                    # Cancelling to_thread doesn't stop an in-progress file scan.
                    stop.set()
                self._show_readonly(preview, key)
            else:
                if self.hide_whitespace:
                    files = await _read_patch(
                        self.git, entry.path, staged, self.diff_context, ignore_space=True
                    )
                    self._show_readonly(
                        render_file_diffs(
                            files,
                            note="Ignoring whitespace · Alt+I full diff",
                            renderer=self.renderer,
                        )
                        if files
                        else render_message("No visible changes · Alt+I shows whitespace"),
                        key,
                    )
                    return
                files = await self._recent_diffs.read(
                    self.git, entry.path, staged, self.diff_context
                )
                if self.diff_context == MAX_DIFF_ROWS and (
                    not files
                    or files[0].truncated
                    or sum(len(h.lines) + 1 for h in files[0].hunks) > MAX_DIFF_ROWS
                ):
                    # Never substitute an incomplete whole-file diff for an
                    # actionable patch. Restore the last normal context.
                    self.diff_context = self._normal_context
                    self.notify("Whole file exceeds preview limits. Showing normal context.")
                    files = await self._recent_diffs.read(
                        self.git, entry.path, staged, self.diff_context
                    )
                if files and files[0].hunks:
                    self.main_view.display = False
                    self.diff_view.display = True
                    self.diff_view.set_diff(files[0], reverse=staged)
                else:
                    self._show_readonly(
                        render_file_diffs(files, note="no hunks (rename/mode/binary change)"),
                        key,
                    )
        except GitError as err:
            self._show_readonly(render_message(f"diff failed: {err}"), key)

    async def _main_branches(self) -> None:
        item = self.branches_panel.selected_item
        if item is None:
            self.main_view.show(render_message("No branch selected."))
            return
        branch = item.branch
        try:
            data = await self.git.run(
                "log", f"--pretty=format:{LOG_FORMAT}", "-n", "30", branch.sha
            )
            self.main_view.show(render_branch_view(branch, parse_log(data)))
        except GitError as err:
            self.main_view.show(render_message(f"log failed: {err}"))

    async def _main_commits(self) -> None:
        item = self.commits_panel.selected_item
        if item is None:
            self.main_view.show(render_message("No commit selected."))
            return
        commit = item.commit
        try:
            raw, was_truncated = await self.git.run(
                "show",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                *(["-w"] if self.hide_whitespace else []),
                "--pretty=format:%B%x00",
                commit.sha,
                max_output_bytes=MAX_DIFF_OUTPUT_BYTES,
            )
            message, separator, raw = raw.partition("\0")
            if not separator or len(message) > 8192:
                message = message[:8192] + "\n… message truncated"
            self.main_view.show(
                render_commit(
                    commit,
                    parse_diff(
                        raw,
                        max_rows=MAX_RENDER_LINES,
                        max_files=MAX_RENDER_LINES,
                        truncated=was_truncated,
                    ),
                    message=message,
                    renderer=self.renderer,
                )
            )
        except GitError as err:
            self.main_view.show(render_message(f"show failed: {err}"))

    async def _main_stash(self) -> None:
        item = self.stash_panel.selected_item
        if item is None:
            self.main_view.show(render_message("Stash is empty."))
            return
        entry = item.entry
        try:
            raw, was_truncated = await self.git.run(
                "stash",
                "show",
                "--include-untracked",
                "--no-color",
                "-p",
                *(["-w"] if self.hide_whitespace else []),
                entry.sha,
                max_output_bytes=MAX_DIFF_OUTPUT_BYTES,
            )
            self.main_view.show(
                render_stash_view(
                    entry,
                    parse_diff(
                        raw,
                        max_rows=MAX_RENDER_LINES,
                        max_files=MAX_RENDER_LINES,
                        truncated=was_truncated,
                    ),
                    renderer=self.renderer,
                )
            )
        except GitError as err:
            self.main_view.show(render_message(f"stash show failed: {err}"))

    async def _main_tags(self) -> None:
        item = self.tags_panel.selected_item
        if item is None:
            self.main_view.show(render_message("No tags."))
            return
        tag = item.tag
        try:
            data = await self.git.run("log", f"--pretty=format:{LOG_FORMAT}", "-n", "30", tag.sha)
            self.main_view.show(render_tag_view(tag, parse_log(data)))
        except GitError as err:
            self.main_view.show(render_message(f"log failed: {err}"))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        # The main view follows the *focused* panel; background repopulation
        # (e.g. refreshing the commit log) must not steal it.
        try:
            focused = self.focused
        except ScreenStackError:
            # Teardown window: the screen stack is gone but queued
            # highlight events still arrive. Nothing to follow then.
            return
        if event.list_view is not focused:
            return
        sources = {
            id(self.files_panel): "files",
            id(self.branches_panel): "branches",
            id(self.commits_panel): "commits",
            id(self.stash_panel): "stash",
            id(self.tags_panel): "tags",
        }
        source = sources.get(id(event.list_view))
        # Clearing a list emits a transient empty highlight. It may clear
        # its own preview (e.g. no filter matches), never take over another.
        if source is not None and (event.item is not None or source == self.main_source):
            self.main_source = source
            self._remember_location(source)
            self.refresh_main()

    def toggle_full_context(self) -> None:
        if self.diff_context == MAX_DIFF_ROWS:
            self.diff_context = self._normal_context
        else:
            self._normal_context = self.diff_context
            self.diff_context = MAX_DIFF_ROWS
        self.refresh_main()

    @work(exclusive=True, group="diff-review")
    async def preview_without_whitespace(self, path: str, staged: bool) -> None:
        from lazysnake.ui.diff_tools import WhitespacePreview

        try:
            files = await _read_patch(self.git, path, staged, self.diff_context, ignore_space=True)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        item = self.files_panel.selected_item
        if item and item.key == (path, staged) and self.diff_view.has_focus:
            self.push_screen(WhitespacePreview(files, staged))

    @work(exclusive=True, group="diff-review")
    async def diff_line_origin(
        self, fd: FileDiff, staged: bool, selected: dict[int, str], cursor: int, anchor: int | None
    ) -> None:
        """Map the original side of the selected patch back to the reviewed HEAD."""
        from lazysnake.ui.diff_tools import head_line

        tip = self.snapshot.oid
        if not tip:
            self.notify("There are no commits to inspect.")
            return
        try:
            path = fd.old_path
            if not staged:
                # An unstaged diff uses index coordinates. Earlier staged
                # insertions and deletions shift the corresponding HEAD line.
                index = await read_file_diff(self.git, fd.path, True, 3)
                if index:
                    path = index[0].old_path
                    selected = {
                        origin: content
                        for number, content in selected.items()
                        if (origin := head_line(number, index[0])) is not None
                    }
                    if not selected:
                        self.notify("No committed line in the available index diff.")
                        return
            entry = await recent_origin(self.git, path, tip, selected)
            if entry is None:
                self.notify("Line history changed or was incomplete. Refresh and try again.")
                return
            if self.snapshot.oid != tip or await read_file_diff(
                self.git, fd.path, staged, self.diff_context
            ) != [fd]:
                self.notify("Line changed. Refresh before checking its origin.", severity="warning")
                return
        except (GitError, ValueError) as err:
            self.notify(str(err), severity="warning")
            return
        view = self.diff_view
        if (
            view.has_focus
            and view.current_fd is fd
            and view.reverse == staged
            and view.position == cursor
            and view.selection_anchor == anchor
            and self.snapshot.oid == tip
        ):
            view.open_origin(tip, entry)

    def action_context_down(self) -> None:
        if self.diff_context == MAX_DIFF_ROWS:
            self.diff_context = self._normal_context
        self.diff_context = max(1, self.diff_context - 1)
        self.notify(f"Diff context: {self.diff_context}")
        self.refresh_main()

    def action_context_up(self) -> None:
        if self.diff_context == MAX_DIFF_ROWS:
            self.diff_context = self._normal_context
        self.diff_context = min(9, self.diff_context + 1)
        self.notify(f"Diff context: {self.diff_context}")
        self.refresh_main()


MAX_UNTRACKED_LINE_CHARS = 4096


def _untracked_preview(root: Path, name: str, stop: Event) -> UntrackedPreview:
    # Escaping controls, expanding tabs and measuring wide text can take
    # longer than the scan itself. Keep both in the same cancellable job.
    try:
        lines, total = _read_untracked_preview(root, name, stop)
    except OSError:
        lines, total = ["(unreadable or binary)"], 1
    return render_untracked(name, lines, total_lines=total, stop=stop)


def _read_untracked_preview(root: Path, name: str, stop: Event) -> tuple[list[str], int]:
    """Retain bounded preview data while scanning for the exact file line count."""
    # A status row can outlive its directory. Resolve the worktree root
    # separately so a checkout opened through a link still works.
    relative = Path(name)
    if relative.anchor or not relative.parts or ".." in relative.parts:
        return ["(unsafe path)"], 1
    try:
        path = root.resolve(strict=True) / relative
        if path.parent.resolve(strict=True) != path.parent:
            return ["(parent directory changed)"], 1
    except RuntimeError:
        return ["(unresolvable path)"], 1
    if path.is_symlink():
        return [f"→ {path.readlink()}"], 1
    if not path.is_file():
        return ["(not a regular file)"], 1
    lines: list[str] = []
    total = 0
    partial = False
    prefix = ""

    def retain(line: str) -> str:
        if len(line) > MAX_UNTRACKED_LINE_CHARS:
            return line[:MAX_UNTRACKED_LINE_CHARS] + " ... [line truncated]"
        return line

    # TextIO handles UTF-8 and universal newlines across reads. Count every
    # row but only split the visible prefix. Keep one extra character of an
    # unfinished line to distinguish an exact fit from a truncated line.
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        while not stop.is_set():
            block = stream.read(64 * 1024)
            if not block:
                break
            partial = not block.endswith("\n")
            if "\n" not in block:
                # A long line can span many blocks. Stop copying once the
                # retained prefix already proves it needs the truncation note.
                if len(lines) < MAX_RENDER_LINES:
                    prefix += block[: MAX_UNTRACKED_LINE_CHARS + 1 - len(prefix)]
                continue
            total += block.count("\n")
            if len(lines) < MAX_RENDER_LINES:
                rows = block.split("\n", MAX_RENDER_LINES - len(lines))
                rows[0] = prefix + rows[0]
                prefix = rows.pop()[: MAX_UNTRACKED_LINE_CHARS + 1]
                lines.extend(map(retain, rows))
    if partial and len(lines) < MAX_RENDER_LINES:
        lines.append(retain(prefix))
    return lines, total + int(partial)
