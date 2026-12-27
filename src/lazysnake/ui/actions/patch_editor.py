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

    def edit_hunk(self, *, external: bool = False) -> None:
        from lazysnake.ui.patch_editor import PatchEditorScreen

        dv = self.diff_view
        fd, row = dv.current_fd, dv.selected_row
        item = self.files_panel.selected_item
        if (
            not dv.display
            or (dv.reverse and not external)
            or fd is None
            or row is None
            or item is None
            or item.key != (fd.path, dv.reverse)
            or item.entry.unmerged
            or (item.entry.index_status if dv.reverse else item.entry.worktree_status) != "M"
        ):
            self.notify("Select an unstaged text hunk to edit.", severity="warning")
            return
        if dv.selection_anchor is not None:
            self.notify("Clear the line selection with Esc to edit a hunk.", severity="warning")
            return
        context = self.diff_context
        try:
            from lazysnake.staging import index_preimage

            hunk = fd.hunks[row.hunk_index]
            source, selected = index_preimage(fd, hunk) if dv.reverse else (fd, hunk)
            screen = PatchEditorScreen(source, selected, row.line_index)
            screen.from_index = dv.reverse
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return

        reverse = dv.reverse
        self.push_screen(
            screen,
            lambda result: self._stage_edit(fd, result.patch, context, reverse) if result else None,
        )
        if external:
            screen.call_after_refresh(screen.action_external)

    @work(exclusive=True, group="action")
    async def _stage_edit(self, fd: FileDiff, patch: str, context: int, reverse: bool) -> None:
        await self.stage_patch(fd, patch, reverse=reverse, context=context, index_preimage=reverse)
