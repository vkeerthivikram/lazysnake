"""Edit the body of one working-tree hunk before staging it in the index."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, TextArea

from lazysnake.git.diff import FileDiff, Hunk, LineKind
from lazysnake.staging import check_edit_text, editable_hunk_body, edited_hunk_patch

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


@dataclass(frozen=True)
class PatchEdit:
    patch: str


class _PatchArea(TextArea):
    """Check terminal and local clipboard pastes before TextArea splits lines."""

    def _can_paste(self, text: str) -> bool:
        try:
            check_edit_text(text)
            start, end = sorted(self.selection)
            check_edit_text(
                self.document.get_text_range((0, 0), start)
                + text
                + self.document.get_text_range(end, self.document.end)
            )
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return False
        return True

    def on_paste(self, event: events.Paste) -> None:
        if not self._can_paste(event.text):
            event.stop()
            event.prevent_default()

    def action_paste(self) -> None:
        if self._can_paste(self.app.clipboard):
            super().action_paste()


class PatchEditorScreen(ModalScreen[PatchEdit]):
    if TYPE_CHECKING:
        app: LazysnakeApp

    AUTO_FOCUS = "#patch-body"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("f4", "external", "External editor", priority=True),
        Binding("escape", "cancel", "Cancel", priority=True),
        Binding("ctrl+s,f2", "submit", "Review", priority=True),
    ]
    DEFAULT_CSS = """
    PatchEditorScreen { align: center middle; }
    #patch-box {
        width: 96%; height: 92%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    #patch-box Label { max-height: 2; }
    #patch-body { height: 1fr; }
    #patch-error { color: $error; }
    """

    def __init__(self, fd: FileDiff, hunk: Hunk, line: int | None) -> None:
        super().__init__()
        self.from_index = False
        self.fd = fd
        self.hunk = hunk
        body = editable_hunk_body(fd, hunk)
        self.editor = _PatchArea(
            body, soft_wrap=False, show_line_numbers=True, tab_behavior="indent", id="patch-body"
        )
        self.editor.indent_type = "tabs"
        self.line = line
        self.error = Label("", markup=False, id="patch-error")

    def compose(self) -> ComposeResult:
        with Vertical(id="patch-box") as box:
            box.border_title = (
                "Edit staged hunk · index to HEAD" if self.from_index else "Edit hunk · index only"
            )
            box.border_subtitle = "F4 External    F2 / Ctrl+S  Review    Esc  Cancel"
            h = self.hunk
            yield Label(
                f"@@ -{h.old_start},{h.old_count} +{h.new_start},{h.new_count} @@"
                f"  {self.fd.path!r}",
                markup=False,
            )
            yield Label("Edit or drop + lines. Replace - with a space to keep the original line.")
            yield self.editor
            yield self.error

    def on_mount(self) -> None:
        line = self.line
        if line is None:
            line = next(
                (i for i, row in enumerate(self.hunk.lines) if row.kind is LineKind.ADDITION),
                0,
            )
        self.editor.move_cursor((line, 1))

    def on_text_area_changed(self) -> None:
        if self.error.content:
            self.error.update("")

    @work(exclusive=True, group="hunk-command")
    async def action_external(self) -> None:
        from lazysnake.git.commit_review import editor_command
        from lazysnake.git.runner import GitError

        try:
            command = await editor_command(self.app.git)
        except GitError as err:
            self.error.update(str(err))
            return
        if self.app.screen is self:
            self.app.confirm(
                f"Edit a temporary hunk with {shlex.join(command)}?\n"
                "Run only a trusted editor. Review the result before updating the index.",
                lambda: self._external(command),
            )

    @work(exclusive=True, group="hunk-editor")
    async def _external(self, command: list[str]) -> None:
        from lazysnake.ui.commit_flow import edit_temporary

        initial = self.editor.text
        text = await edit_temporary(self.app, command, initial + "\n", patch=True)
        if text is None or self.app.screen is not self or self.editor.text != initial:
            return
        try:
            check_edit_text(text)
        except ValueError as err:
            self.error.update(str(err))
            return
        self.editor.load_text(text.removesuffix("\n"))
        self.editor.focus()

    def action_submit(self) -> None:
        body = self.editor.text
        try:
            patch = edited_hunk_patch(self.fd, self.hunk, body)
        except ValueError as err:
            self.error.update(str(err))
            return
        rows = body.splitlines()
        added = sum(row.startswith("+") for row in rows)
        removed = sum(row.startswith("-") for row in rows)
        self.app.confirm(
            f"Update index with edited hunk in {self.fd.path!r} (+{added} -{removed})?\n"
            "Your working file will stay unchanged.",
            lambda: self.dismiss(PatchEdit(patch)),
        )

    def action_cancel(self) -> None:
        self.dismiss(None)
