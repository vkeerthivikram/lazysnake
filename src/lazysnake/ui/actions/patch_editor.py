"""Defer the text editor and its document model until a hunk is edited."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.diff import FileDiff

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.ui.panels import DiffView, FilesPanel


class PatchEditorActions:
    """Capture the selected diff and context while the modal is open."""

    if TYPE_CHECKING:
        diff_view: DiffView
        files_panel: FilesPanel
        diff_context: int
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        stage_patch: Callable[..., Any]

    def edit_hunk(self) -> None:
        from lazysnake.ui.patch_editor import PatchEditorScreen

        dv = self.diff_view
        fd, row = dv.current_fd, dv.selected_row
        item = self.files_panel.selected_item
        if (
            not dv.display
            or dv.reverse
            or fd is None
            or row is None
            or item is None
            or item.key != (fd.path, False)
            or item.entry.unmerged
            or item.entry.worktree_status != "M"
        ):
            self.notify("Select an unstaged text hunk to edit.", severity="warning")
            return
        if dv.selection_anchor is not None:
            self.notify("Clear the line selection with Esc to edit a hunk.", severity="warning")
            return
        context = self.diff_context
        try:
            screen = PatchEditorScreen(fd, fd.hunks[row.hunk_index], row.line_index)
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return

        self.push_screen(
            screen, lambda result: self._stage_edit(fd, result.patch, context) if result else None
        )

    @work(exclusive=True, group="action")
    async def _stage_edit(self, fd: FileDiff, patch: str, context: int) -> None:
        await self.stage_patch(fd, patch, reverse=False, context=context)
