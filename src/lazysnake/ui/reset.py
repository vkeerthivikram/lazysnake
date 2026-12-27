"""Choose the scope of a reset before presenting its confirmation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.screen import ModalScreen
from textual.widgets import OptionList


@dataclass(frozen=True)
class ResetMode:
    name: str
    effect: str


MODES = (
    ResetMode("soft", "Keep the index and working files."),
    ResetMode("mixed", "Unstage changes and keep working files."),
    ResetMode("hard", "Discard all staged and unstaged tracked changes."),
)


class ResetScreen(ModalScreen[ResetMode]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Cancel"),
        *((mode.name[0], f"choose({i})", mode.name) for i, mode in enumerate(MODES)),
    ]
    DEFAULT_CSS = """
    ResetScreen { align: center middle; }
    ResetScreen > OptionList {
        width: 72; max-width: 96%; height: auto; max-height: 90%;
        border: round $accent; padding: 1;
    }
    """

    def __init__(self, target: str) -> None:
        super().__init__()
        self.target = target

    def compose(self) -> ComposeResult:
        options = OptionList(*(f"{mode.name:<7} {mode.effect}" for mode in MODES))
        options.border_title = f"Reset to {self.target} · s / m / h"
        options.border_subtitle = "Enter to review · Esc to cancel"
        yield options

    def action_choose(self, index: int) -> None:
        self.dismiss(MODES[index])

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_choose(event.option_index)
