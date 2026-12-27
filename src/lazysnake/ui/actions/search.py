"""Search and filtering: the grep flow (screen, jump, land) and the
files/commits substring filters.

``SearchActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``run_worker``, ``notify``, ``refresh_state``,
``snapshot``, ``files_panel``, ``commits_panel``, ``diff_view``,
``action_focus_panel``, ``files_filter``/``commits_filter`` and ``graph``.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from textual.worker import WorkerCancelled

from lazysnake.git.diff import FileDiff, LineKind
from lazysnake.git.runner import GitError
from lazysnake.staging import line_patch
from lazysnake.ui.actions.views import read_file_diff

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.log import GraphCommit
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.ui.modals import GrepMatch
    from lazysnake.ui.panels import CommitsPanel, DiffView, FilesPanel


def _match_patch(fd: FileDiff, match: GrepMatch) -> str:
    """Only exact new-side matches can be staged or removed from the index."""
    if fd.truncated:
        raise ValueError("Diff truncated. Select a complete hunk in the diff instead.")
    if fd.path == match.path:
        for hunk in fd.hunks:
            for i, line in enumerate(hunk.lines):
                if line.new_no != match.line:
                    continue
                if not _same_text(line.content, match):
                    raise ValueError("Match changed. Search again.")
                if line.kind is LineKind.ADDITION:
                    return line_patch(fd, hunk, {i}, reverse=match.cached)
    raise ValueError("No added or modified line at this match")


def _same_text(content: str, match: GrepMatch) -> bool:
    # Working-tree grep sees CRLF even when Git normalizes it for the index.
    return content == match.text or (not match.cached and content + "\r" == match.text)


class SearchActions:
    """grep mode plus the panel filters."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        git: Git
        snapshot: RepoSnapshot
        graph: list[GraphCommit]
        files_filter: str | None
        commits_filter: str | None
        files_panel: FilesPanel
        commits_panel: CommitsPanel
        diff_view: DiffView
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        run_worker: Callable[..., Any]
        toggle_stage: Callable[..., Any]
        action_focus_panel: Callable[..., Any]
        stage_patch: Callable[..., Any]
        diff_context: int
        _refreshed: Callable[..., Any]

    # filters -----------------------------------------------------------

    def request_filter(self, source: str) -> None:
        from lazysnake.ui.modals import InputScreen

        current = self.files_filter if source == "files" else self.commits_filter
        self.push_screen(
            InputScreen(f"Filter {source} by substring (empty clears):", prefill=current or ""),
            lambda text: self.set_filter(source, text) if text is not None else None,
        )

    def set_filter(self, source: str, text: str | None) -> None:
        needle = (text or "").strip() or None
        if source == "files":
            self.files_filter = needle
            self.files_panel.set_files(self.snapshot.files, filter_text=needle)
        else:
            self.commits_filter = needle
            self.commits_panel.set_commits(self.graph, filter_text=needle)

    # grep ------------------------------------------------------------------

    def action_grep(self) -> None:
        self._request_grep(cached=False)

    def action_grep_staged(self) -> None:
        self._request_grep(cached=True)

    def _request_grep(self, *, cached: bool) -> None:
        from lazysnake.ui.modals import InputScreen

        source = "the index" if cached else "tracked working tree files"
        self.push_screen(
            InputScreen(f"Search {source} for literal text"),
            lambda term: (
                self.run_worker(self._grep_flow(term, cached=cached), group="grep", exclusive=True)
                if term
                else None
            ),
        )

    async def _grep_flow(self, term: str, *, cached: bool = False) -> None:
        from lazysnake.git.grep import grep
        from lazysnake.ui.modals import MAX_GREP_MATCHES, GrepScreen

        try:
            matches, truncated = await grep(self.git, term, cached=cached, limit=MAX_GREP_MATCHES)
        except GitError as err:
            self.notify(f"grep failed: {err}", severity="error", timeout=10)
            return
        if not matches:
            self.notify(f"No matches for '{term}'")
            return
        self.push_screen(
            GrepScreen(matches, term, truncated=truncated, cached=cached),
            lambda sel: self._jump_to_match(sel) if sel else None,
        )

    def _jump_to_match(self, sel: GrepMatch) -> None:
        # Jump awaits workers in the action and refresh groups.
        self.run_worker(self._jump_worker(sel), group="jump")

    async def _jump_worker(self, sel: GrepMatch) -> None:
        from lazysnake.git.grep import grep
        from lazysnake.ui.preview import GrepPreviewScreen

        await self._refreshed(force=False)
        entry = next((f for f in self.snapshot.files if f.path == sel.path), None)
        if entry is None or not (entry.staged if sel.cached else entry.unstaged):
            if not sel.stage:
                self.push_screen(GrepPreviewScreen(self.git, sel))
                return
            side = "staged" if sel.cached else "unstaged"
            self.notify(f"No {side} changes in {sel.path}")
            return
        if entry.untracked or entry.unmerged:
            self.notify(
                "File is untracked or conflicted. Check the Files panel.", severity="warning"
            )
            return

        if sel.stage:
            if sel.line_only and sel.cached and entry.orig_path:
                self.notify("Unstage the whole rename from Files first.", severity="warning")
                return
            if sel.text.endswith(" ... [line truncated]"):
                self.notify("Truncated match. Review the file first.", severity="warning")
                return
            if sel.line_only:
                if not await self._stage_match(sel):
                    return
            else:

                async def verify() -> None:
                    matches, _ = await grep(
                        self.git, sel.term, cached=sel.cached, only=(sel.path, sel.line), limit=1
                    )
                    if matches != [(sel.path, sel.line, sel.text)]:
                        raise GitError(["grep"], 1, "", "Match changed. Search again.")

                worker = self.toggle_stage(entry, staged_view=sel.cached, prepare=verify)
                try:
                    if not await worker.wait():
                        return
                except WorkerCancelled:
                    # Another action superseded the index change.
                    return

        staged = not sel.cached if sel.stage else sel.cached
        self.set_filter("files", sel.path)
        if not self.files_panel.select_file(sel.path, staged=staged):
            return
        self.action_focus_panel("files")
        await self._land_cursor(sel, staged=staged)

    async def _stage_match(self, sel: GrepMatch) -> bool:
        context = self.diff_context
        try:
            files = await read_file_diff(self.git, sel.path, sel.cached, context)
            if not files:
                raise ValueError("No added or modified line at this match")
            patch = _match_patch(files[0], sel)
        except (ValueError, GitError) as err:
            self.notify(str(err), severity="warning")
            return False

        ok: bool = await self.stage_patch(files[0], patch, reverse=sel.cached, context=context)
        return ok

    async def _land_cursor(self, sel: GrepMatch, *, staged: bool) -> None:
        """Wait for the selected side, then find the hit even after a partial stage."""
        from lazysnake.ui.preview import GrepPreviewScreen

        for _ in range(40):
            await asyncio.sleep(0.05)
            dv = self.diff_view
            fd = dv.current_fd
            if dv.display and fd is not None and fd.path == sel.path and dv.reverse == staged:
                # Earlier unselected edits can shift the line number.
                numbers = [
                    line.new_no
                    for hunk in fd.hunks
                    for line in hunk.lines
                    if line.new_no is not None and _same_text(line.content, sel)
                ]
                if sel.line in numbers and dv.select_line(sel.line):
                    return
                if sel.stage and len(numbers) == 1:
                    dv.select_line(numbers[0])
                break
        # An unchanged line may be outside every hunk. Don't steal focus
        # if the user moved to another item while waiting for the diff.
        item = self.files_panel.selected_item
        if (
            not sel.stage
            and self.files_panel.has_focus
            and item is not None
            and item.key == (sel.path, staged)
        ):
            self.push_screen(GrepPreviewScreen(self.git, sel))
