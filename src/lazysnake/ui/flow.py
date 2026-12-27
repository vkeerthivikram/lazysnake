"""Pick a local Git Flow operation and review its configured base."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.screen import ModalScreen
from textual.widgets import OptionList

from lazysnake.git.branch import Branch
from lazysnake.git.flow import KINDS, FlowConfig


@dataclass(frozen=True)
class FlowChoice:
    kind: str


class FlowScreen(ModalScreen[FlowChoice]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("f", "choose(0)", "Start feature"),
        ("r", "choose(1)", "Start release"),
        ("h", "choose(2)", "Start hotfix"),
        ("x", "choose(3)", "Finish selected branch"),
    ]
    DEFAULT_CSS = """
    FlowScreen { align: center middle; }
    FlowScreen > OptionList {
        width: 76; max-width: 95%; height: auto; max-height: 94%;
        border: round $accent; padding: 0 1;
    }
    """

    def __init__(self, config: FlowConfig, selected: Branch | None) -> None:
        super().__init__()
        self.config = config
        self.selected = selected

    def compose(self) -> ComposeResult:
        options = OptionList(
            *(
                Text(f"{kind[0]}  Start {kind}   {prefix}… from {self.config.base(kind)}")
                for kind, prefix in zip(KINDS, self.config.prefixes, strict=True)
            )
        )
        if self.selected and not self.selected.is_remote:
            options.add_option(Text(f"x  Finish {self.selected.name}"))
        options.border_title = "Git Flow · local branches"
        options.border_subtitle = "Enter to choose · Esc back"
        yield options

    def action_choose(self, index: int) -> None:
        if index == len(KINDS) and (not self.selected or self.selected.is_remote):
            self.notify("Select a local branch to finish.", severity="warning")
            return
        self.dismiss(FlowChoice((*KINDS, "finish")[index]))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_choose(event.option_index)
