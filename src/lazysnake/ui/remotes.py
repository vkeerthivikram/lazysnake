"""Remote picker for the Branches panel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ListItem

from lazysnake.git.remote import Remote
from lazysnake.keymap import list_tab_bindings
from lazysnake.ui.modals import InputScreen
from lazysnake.ui.paged import RangeList


@dataclass(frozen=True)
class RemoteChoice:
    action: str
    remote: Remote | None = None


class _Remotes(RangeList[Remote]):
    BINDINGS: ClassVar[list[BindingType]] = RangeList.RANGE_BINDINGS

    def render_item(self, row: Remote) -> ListItem:
        return ListItem(Label(Text.assemble((row.name + "  ", "bold cyan"), row.label)))


class RemotesScreen(ModalScreen[RemoteChoice]):
    DEFAULT_CSS = """
    RemotesScreen { align: center middle; background: $background 80%; }
    #remotes-box {
        width: 92%; height: 75%; background: $surface;
        padding: 0 1; border: round $accent;
    }
    #remotes-keys { color: $text-muted; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        *list_tab_bindings("remotes"),
        ("escape", "dismiss", "Back"),
        Binding("enter", "choose('branches')", "Branches", priority=True),
        ("/", "filter", "Filter"),
        ("y", "copy_name", "Copy name"),
        ("n", "choose('add')", "Add"),
        ("e", "choose('set-url')", "Edit URL"),
        ("r", "choose('rename')", "Rename"),
        ("f", "choose('fetch')", "Fetch"),
        ("F", "choose('fork')", "Add fork remote"),
        ("d", "choose('remove')", "Remove"),
    ]

    def __init__(self, remotes: list[Remote], *, pick_for: str | None = None) -> None:
        super().__init__()
        self.remotes = remotes
        self.pick_for = pick_for
        self.query_text = ""
        self.view = _Remotes(id="remotes-list")

    def compose(self) -> ComposeResult:
        with Vertical(id="remotes-box") as box:
            box.border_title = self.pick_for or "Remotes"
            if not self.pick_for:
                yield Label("Undo cannot restore remote settings.")
            yield self.view
            actions = (
                "Enter select"
                if self.pick_for
                else "Enter branches · n add · e URL · r rename · f fetch · F fork · d remove"
            )
            yield Label(f"{actions} · / filter · y copy · Esc back", id="remotes-keys")

    def on_mount(self) -> None:
        self._filter("")
        self.view.focus()

    def _filter(self, query: str | None) -> None:
        if query is None:
            return
        self.query_text = query
        matches = [r for r in self.remotes if query.casefold() in r.name.casefold()]
        empty = "No matches" if self.remotes else "No remotes. Press n to add one."
        self.view.set_rows([*matches] or [empty], reset=True)

    def action_filter(self) -> None:
        self.app.push_screen(InputScreen("Filter remotes", prefill=self.query_text), self._filter)

    @property
    def selected(self) -> Remote | None:
        index = self.view.position
        row = self.view.rows[index] if index is not None else None
        return row if isinstance(row, Remote) else None

    def action_copy_name(self) -> None:
        if self.view.copy_rows(lambda row: row.name):
            return
        if remote := self.selected:
            self.app.copy_to_clipboard(remote.name)
            self.notify("Copied remote name")

    def action_choose(self, action: str) -> None:
        if self.pick_for and action != "branches":
            return
        if action == "add":
            self.dismiss(RemoteChoice(action))
        elif remote := self.selected:
            self.dismiss(RemoteChoice("select" if self.pick_for else action, remote))
