"""Search and run the actions available at the current cursor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static

from lazysnake.config import CustomCommand
from lazysnake.keymap import Keymap


@dataclass(frozen=True)
class Command:
    panel: str
    key: str
    description: str
    action: str
    custom: CustomCommand | None = None

    def matches(self, words: list[str]) -> bool:
        fields = (self.panel, self.key, self.description, self.action.replace("_", " "))
        content = " ".join(fields).casefold()
        return all(word in content for word in words)

    def label(self) -> Text:
        return Text.assemble(
            (f" {self.key:<12}", "bold cyan"),
            (f"{self.panel.title():<10}", "dim"),
            self.description,
        )


class CommandScreen(ModalScreen[Command]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("up", "move(-1)", "Previous"),
        ("down", "move(1)", "Next"),
    ]
    AUTO_FOCUS = "#action-query"
    DEFAULT_CSS = """
    CommandScreen { align: center middle; }
    #action-box {
        width: 78; max-width: 96%; height: 85%;
        padding: 0 1; border: round $accent; background: $surface;
    }
    #action-list { height: 1fr; border: none; }
    #action-hint { color: $text-muted; height: 1; }
    """

    def __init__(self, commands: list[Command]) -> None:
        super().__init__()
        self.commands = commands
        self.matches = commands

    def compose(self) -> ComposeResult:
        with Vertical(id="action-box") as box:
            box.border_title = "Actions"
            yield Input(placeholder="Filter by name, panel or key", id="action-query")
            yield OptionList(*(cmd.label() for cmd in self.commands), id="action-list")
            yield Label("↑ ↓  Choose    Enter  Run    Esc  Cancel", id="action-hint")

    def on_input_changed(self, event: Input.Changed) -> None:
        words = event.value.casefold().split()
        self.matches = [cmd for cmd in self.commands if cmd.matches(words)]
        options = self.query_one(OptionList)
        options.set_options(cmd.label() for cmd in self.matches)
        options.highlighted = 0 if self.matches else None
        self.query_one("#action-box").border_title = (
            f"Actions · {len(self.matches)}" if self.matches else "No matching actions"
        )

    def action_move(self, direction: int) -> None:
        options = self.query_one(OptionList)
        if direction < 0:
            options.action_cursor_up()
        else:
            options.action_cursor_down()

    def on_input_submitted(self) -> None:
        self.query_one(OptionList).action_select()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if 0 <= event.option_index < len(self.matches):
            self.dismiss(self.matches[event.option_index])


_HINTS = {
    "files": ("toggle_stage", "enter_entry", "commit", "filter"),
    "branches": ("checkout", "new_branch", "compare", "filter"),
    "commits": ("commit_files", "cherry_pick", "copy_sha", "filter"),
    "tags": ("checkout_tag", "new_tag", "compare", "filter"),
    "stash": ("apply_stash", "pop_stash", "drop_stash", "filter"),
    "diff": ("stage_hunk", "stage_line", "mark_lines", "discard", "switch_side", "leave_diff"),
    "preview": ("leave_preview",),
}


class Shortcuts(Static):
    """The active panel's frequent keys. The full list is one keystroke away."""

    DEFAULT_CSS = "Shortcuts { height: 1; background: $surface; padding: 0 1; }"

    def __init__(self) -> None:
        super().__init__()
        self._hints: list[tuple[str, str, str]] = []

    def show_keys(self, panel: str, keymap: Keymap, descriptions: dict[str, str]) -> None:
        pairs = [("global", "commands", "actions")]
        if panel == "preview":
            pairs.extend([("global", "cursor_down", "down"), ("global", "cursor_up", "up")])
        pairs.extend(
            (panel, action, descriptions[action])
            for action in _HINTS[panel]
            if action in descriptions
        )
        pairs.append(("global", "quit", "quit"))
        self._hints = [
            (keymap.key(source, action), action, description)
            for source, action, description in pairs
        ]
        self._fit_keys()

    def on_resize(self) -> None:
        self._fit_keys()

    def _fit_keys(self) -> None:
        # Never leave a bare key (especially discard) at the right edge.
        width = self.content_size.width or max(0, self.app.size.width - 2)
        compact = {
            "stage_line": "line",
            "mark_lines": "select",
            "switch_side": "side",
            "leave_diff": "back",
        }
        text = Text(no_wrap=True, overflow="crop")
        for key, action, description in self._hints:
            if width < 110:
                description = compact.get(action, description)
            label = "esc" if key == "escape" else key
            hint = Text.assemble("  " if text else "", (label, "bold cyan"), " ", description)
            if text.cell_len + hint.cell_len <= width:
                text.append_text(hint)
        self.update(text)
