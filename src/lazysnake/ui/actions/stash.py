"""Stash-panel actions: push, apply, branch, pop, drop.

``StashActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm``, ``notify``,
``refresh_state``, ``snapshot`` and the stash panel.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.merge import bisect_in_progress
from lazysnake.git.models import FileEntry
from lazysnake.git.runner import GitError
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.stash import StashEntry, StashRename, UnstagedStash
from lazysnake.git.status import parse_status, status_records
from lazysnake.ui.actions.files import file_guard, file_paths, pathspec_input

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.git.stash_commit import StashCommit


class StashActions:
    """Everything the Stash panel triggers."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        snapshot: RepoSnapshot
        stash: list[StashEntry]
        rename_similarity: int
        _last_status_raw: str | None
        git: Git
        _git_lock: asyncio.Lock
        _notify_error: Callable[..., Any]
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        mutate: Callable[..., Any]
        run_git: Callable[..., Any]
        confirm: Callable[..., Any]

    def request_rename_stash(self, entry: StashEntry) -> None:
        from lazysnake.ui.modals import InputScreen

        before = tuple((item.sha, item.subject) for item in self.stash)
        if entry.index >= len(self.stash) or self.stash[entry.index] != entry:
            self.notify("Stash changed. Refresh and select it again.", severity="warning")
            return

        def rename(message: str | None) -> None:
            if message and message != entry.subject:
                self.rename_stash(StashRename(before, entry.index, message))

        self.push_screen(InputScreen(f"Rename {entry.name}", prefill=entry.subject), rename)

    @work(exclusive=True, group="action")
    async def rename_stash(self, change: StashRename) -> None:
        await self.mutate(
            "rename stash", ref_change=change, success="Renamed stash", refresh_on_error=True
        )

    @work(exclusive=True, group="action")
    async def stash_push(self, message: str | None = None) -> None:
        args = ["stash", "push"]
        if self.snapshot.untracked_files:
            args.append("-u")
        if message:
            args.extend(["-m", message])
        await self.mutate("stash", *args, success="Stashed")

    @work(exclusive=True, group="stash-files")
    async def show_stash_files(self, entry: StashEntry) -> None:
        from lazysnake.ui.stash_files import StashFilesScreen

        try:
            await self._verify_stash(entry)
            parents = (await self.git.run("rev-list", "-1", "--parents", entry.sha, "--")).split()
        except GitError as err:
            self.notify(str(err), severity="error")
            return
        # Git's optional third parent contains only the untracked files.
        untracked = parents[3] if len(parents) > 3 else None
        self.push_screen(StashFilesScreen(self.git, entry, untracked))

    async def _stash_state(self, expected: str | None) -> RepoSnapshot:
        """Recheck HEAD, staged object IDs and affected paths after confirmation."""
        raw = await status_records(self.git, self.rename_similarity)
        state = parse_status(raw)
        if state.in_conflict or await active_sequencer(self.git):
            raise GitError(["stash"], 1, "", "Finish the current Git operation first.")
        if raw != expected:
            raise GitError(["stash"], 1, "", "Repository changed. Review the files again.")
        return state

    def request_stash_options(self) -> None:
        from lazysnake.ui.actions.application import ApplicationMenu, MenuChoice
        from lazysnake.ui.modals import InputScreen

        if not self.snapshot.oid or self.snapshot.in_conflict:
            self.notify("Stashing requires a commit and a resolved index.", severity="warning")
            return
        expected = self._last_status_raw

        def choose(choice: MenuChoice | None) -> None:
            if not choice:
                return

            def push(message: str | None) -> None:
                if message is not None:
                    self._push_stash_option(
                        expected, staged_only=choice.key == "s", mode=choice.key, message=message
                    )

            self.push_screen(InputScreen(f"{choice.label} · optional message"), push)

        self.push_screen(
            ApplicationMenu(
                "Stash options",
                MenuChoice("a", "Stash tracked changes"),
                MenuChoice("i", "Stash tracked changes and keep index"),
                MenuChoice("U", "Stash including untracked files"),
                MenuChoice("s", "Stash staged changes only"),
                MenuChoice("u", "Stash unstaged tracked changes only"),
            ),
            choose,
        )

    def request_stash_push(self, *, staged_only: bool) -> None:
        if not self.snapshot.oid or self.snapshot.in_conflict:
            self.notify("Stashing requires a commit and a resolved index.", severity="warning")
            return
        if not self.snapshot.files or (staged_only and not self.snapshot.staged_files):
            self.notify("Nothing staged" if staged_only else "Nothing to stash", severity="warning")
            return
        expected = self._last_status_raw
        self.confirm(
            "Stash only the staged changes and leave unstaged edits in place?"
            if staged_only
            else "Stash all changes, including untracked files, and keep staged changes in place?",
            lambda: self._push_stash_option(expected, staged_only=staged_only),
        )

    @work(exclusive=True, group="action")
    async def _push_stash_option(
        self, expected: str | None, *, staged_only: bool, mode: str = "keep-all", message: str = ""
    ) -> None:
        if mode == "u":
            await self._stash_unstaged(expected, message or "Unstaged changes")
            return

        async def verify() -> None:
            state = await self._stash_state(expected)
            if (staged_only and not state.staged_files) or not any(
                not f.untracked or mode in ("U", "keep-all") for f in state.files
            ):
                raise GitError(["stash"], 1, "", "No matching changes to stash.")
            if staged_only and any(
                f.unstaged or f.index_status in ("D", "R") for f in state.staged_files
            ):
                # Git may create the stash *before* it discovers that it
                # cannot reverse a hunk or restore a replaced/renamed path.
                patch, truncated = await self.git.run(
                    "diff",
                    "--cached",
                    "--binary",
                    "--no-color",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-renames",
                    "--src-prefix=a/",
                    "--dst-prefix=b/",
                    max_output_bytes=8 * 1024 * 1024,
                )
                if truncated:
                    raise GitError(["stash"], 1, "", "Staged diff too large to check for overlap.")
                await self.git.run("apply", "--reverse", "--check", input=patch)

        flags = {
            "a": [],
            "i": ["--keep-index"],
            "U": ["--include-untracked"],
            "keep-all": ["--keep-index", "--include-untracked"],
        }
        await self.mutate(
            "stash",
            "stash",
            "push",
            *(["--staged"] if staged_only else flags[mode]),
            *(["-m", message] if message else []),
            success="Stashed staged changes"
            if staged_only
            else ("Stashed and kept the index" if mode in ("i", "keep-all") else "Stashed"),
            prepare=verify,
            refresh_on_error=True,
        )

    async def _stash_unstaged(self, expected: str | None, message: str) -> None:
        async def verify() -> None:
            await self._stash_state(expected)
            await change.verify(self.git)

        async def verify_saved() -> None:
            if (await self.git.run("rev-parse", "--verify", "refs/stash")).strip() != change.oid:
                raise GitError(["stash"], 1, "", "Stash changed. Keeping local edits.")
            await verify()

        try:
            async with self._git_lock:
                await self._stash_state(expected)
                change = await UnstagedStash.create(self.git, message)
            await self.run_git("stash", "store", "-m", message, change.oid, prepare=verify)
        except GitError as err:
            self._notify_error("stash", err)
            return
        await self.mutate(
            "stash saved, removing unstaged edits",
            "apply",
            "--reverse",
            "--whitespace=nowarn",
            input=change.patch,
            prepare=verify_saved,
            checkpoint=False,
            continuation=True,
            refresh_on_error=True,
            success="Stashed unstaged edits",
        )

    def request_stash_files(self, entries: list[FileEntry]) -> None:
        if self.snapshot.in_conflict or any(entry.orig_path for entry in entries):
            self.notify("Resolve conflicts and unstage renames before stashing selected paths.")
            return
        self.confirm(
            f"Stash staged and unstaged changes for {len(entries)} selected path(s)?",
            lambda: self.stash_files(entries),
        )

    @work(exclusive=True, group="action")
    async def stash_files(self, entries: list[FileEntry]) -> None:
        if not entries:
            return
        paths = file_paths(entries, include_renames=False)
        await self.mutate(
            "stash paths",
            "--literal-pathspecs",
            "stash",
            "push",
            *(["-u"] if any(e.untracked for e in entries) else []),
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            input=pathspec_input(paths),
            prepare=file_guard(self.git, paths),
            success=f"Stashed {len(entries)} path(s)",
            refresh_on_error=True,
        )

    def request_committed_stash(self, entry: StashEntry) -> None:
        from lazysnake.ui.modals import InputScreen

        snapshot = self.snapshot
        self.push_screen(
            InputScreen("New branch with a commit from the stash", placeholder="feature/…"),
            lambda name: self.review_committed_stash(snapshot, entry, name) if name else None,
        )

    @work(exclusive=True, group="action")
    async def review_committed_stash(
        self, snapshot: RepoSnapshot, entry: StashEntry, name: str
    ) -> None:
        from lazysnake.git.stash_commit import StashCommit

        try:
            async with self._git_lock:
                plan = await StashCommit.review(self.git, snapshot, entry, name)
        except GitError as err:
            self._notify_error("branch from stash", err)
            return
        count = plan.extras.count("\0")
        self.confirm(
            f"Create and switch to {name} with one commit on {plan.base[:12]}?\n"
            f"Commit {entry.name} ({entry.sha[:12]}) "
            f"including {count} untracked or ignored files.\n"
            "Keep the stash. Git commit-tree skips commit hooks.",
            lambda: self.commit_stash_branch(plan),
        )

    @work(exclusive=True, group="action")
    async def commit_stash_branch(self, plan: StashCommit) -> None:
        try:
            async with self._git_lock:
                commit = await plan.build(self.git)
        except GitError as err:
            self._notify_error("commit stash", err)
            return
        await self.mutate(
            "branch from stash",
            "switch",
            "--no-overwrite-ignore",
            "--no-track",
            "-c",
            plan.branch,
            commit,
            prepare=lambda: plan.check(self.git),
            refresh_on_error=True,
            success=f"Created {plan.branch} with {commit[:12]}. Stash kept.",
        )

    def request_stash_restore(self, entry: StashEntry, *, branch: bool = False) -> None:
        from lazysnake.ui.modals import InputScreen

        expected = self._last_status_raw

        def confirm(name: str | None = None) -> None:
            if branch and not name:
                return
            target = (
                f"Create and switch to '{name}' at the original base, then apply"
                if name
                else "Apply"
            )
            self.confirm(
                f"{target} {entry.name} ({entry.sha[:12]}) with its staged changes? "
                "The stash will be kept.",
                lambda: self._restore_stash(entry, expected, name),
            )

        if branch:
            self.push_screen(InputScreen("New branch from stash", placeholder="feature/…"), confirm)
        else:
            confirm()

    @work(exclusive=True, group="action")
    async def _restore_stash(
        self, entry: StashEntry, expected: str | None, name: str | None
    ) -> None:
        async def verify() -> None:
            state = await self._stash_state(expected)
            if name:
                if await bisect_in_progress(self.git) or any(not f.untracked for f in state.files):
                    raise GitError(
                        ["stash"], 1, "", "Finish bisect and clean tracked changes first."
                    )
                if (await self.git.run("check-ref-format", "--branch", name)).strip() != name:
                    raise GitError(["stash"], 1, "", "Use a literal branch name.")
            await self._verify_stash(entry)

        # Using the object ID makes both commands immune to selector shifts.
        # Unlike stash@{n}, a raw ID also keeps 'stash branch' from dropping it.
        await self.mutate(
            "branch from stash" if name else "apply with index",
            "stash",
            *(["branch", "--", name] if name else ["apply", "--index"]),
            entry.sha,
            success=f"Applied {entry.name} with its staged changes",
            prepare=verify,
            refresh_on_error=True,
        )

    async def _verify_stash(self, entry: StashEntry) -> None:
        # A concurrent stash push shifts every positional selector.
        tip = await self.git.run("rev-parse", "--verify", entry.name)
        if tip.strip() != entry.sha:
            raise GitError(["stash"], 1, "", "Stash changed. Select it again.")

    async def _stash_action(self, verb: str, entry: StashEntry, success: str) -> None:
        await self.mutate(
            f"stash {verb}",
            "stash",
            verb,
            entry.name,
            success=f"{success} {entry.name}",
            prepare=partial(self._verify_stash, entry),
            refresh_on_error=True,
        )

    @work(exclusive=True, group="action")
    async def apply_stash(self, entry: StashEntry) -> None:
        await self._stash_action("apply", entry, "Applied")

    @work(exclusive=True, group="action")
    async def pop_stash(self, entry: StashEntry) -> None:
        await self._stash_action("pop", entry, "Popped")

    def request_drop_stash(self, entry: StashEntry) -> None:
        self.confirm(f"Drop {entry.name}?", lambda: self.drop_stash(entry))

    @work(exclusive=True, group="action")
    async def drop_stash(self, entry: StashEntry) -> None:
        await self._stash_action("drop", entry, "Dropped")

    def request_stash_with_message(self) -> None:
        from lazysnake.ui.modals import InputScreen

        self.push_screen(
            InputScreen("Stash message:"),
            lambda msg: self.stash_push(message=msg) if msg else None,
        )
