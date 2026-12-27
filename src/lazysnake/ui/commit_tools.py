"""Inspect full messages and review log or cherry-pick choices."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList, RichLog
from textual.widgets.option_list import Option

from lazysnake.git.commit_tools import CommitDetails, LogOptions
from lazysnake.git.log import Commit
from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


class CommitDetailsScreen(ModalScreen[None]):
    if TYPE_CHECKING:
        app: LazysnakeApp

    DEFAULT_CSS = """
    CommitDetailsScreen { align: center middle; }
    CommitDetailsScreen > Vertical {
        width: 94%; height: 90%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    CommitDetailsScreen RichLog { width: 1fr; }
    CommitDetailsScreen OptionList { width: 32%; border: none; padding: 0; }
    CommitDetailsScreen Label { color: $text-muted; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("enter", "dismiss", "Back"),
        ("u", "dismiss", "Back"),
        ("j", "scroll(1)", "Down"),
        ("k", "scroll(-1)", "Up"),
        ("H", "horizontal(-1)", "Left"),
        ("L", "horizontal(1)", "Right"),
        ("y", "copy('sha')", "SHA"),
        ("s", "copy('short_sha')", "Short SHA"),
        ("a", "copy('author')", "Author"),
        ("d", "copy('date')", "Date"),
        ("t", "copy('subject')", "Subject"),
        ("m", "copy('message')", "Message"),
        ("P", "copy_patch", "Full patch"),
        ("c", "copy('committer')", "Committer"),
        ("p", "copy('parents')", "Parents"),
        ("alt+o", "host", "Hosting links"),
    ]

    def __init__(self, details: CommitDetails, rows: list[tuple[str, str]]) -> None:
        super().__init__()
        self.details = details
        self.rows = rows.copy()
        if not any(sha == details.sha for sha, _ in rows):
            self.rows.insert(0, (details.sha, details.subject))
        self.wanted = details.sha
        self.listing = OptionList(
            *(Text(f"{sha[:8]} {subject[:120]}") for sha, subject in self.rows)
        )
        self.body = RichLog(wrap=False, auto_scroll=False, min_width=1)

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_title = f"Commit {self.details.short_sha}"
            with Horizontal():
                yield self.listing
                yield self.body
            yield Label(
                "Hover commits · y SHA · s short · a author · d date · t subject · m message\n"
                "P patch · p parents · c committer · Alt+O links · Esc back"
            )

    def on_mount(self) -> None:
        self.body.focus()
        self._render_details(self.details)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        index = event.style.meta.get("option")
        if event.widget is self.listing and isinstance(index, int):
            self._follow(index)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._follow(event.option_index)
        self.body.focus()

    def _follow(self, index: int) -> None:
        if 0 <= index < len(self.rows):
            sha = self.rows[index][0]
            if sha != self.wanted:
                self.wanted = sha
                self._read_hover(sha)

    @work(exclusive=True, group="hover-message")
    async def _read_hover(self, sha: str) -> None:
        if self.details.sha == sha:
            return
        await asyncio.sleep(0.05)
        try:
            data = await CommitDetails.read(self.app.git, sha)
        except GitError as err:
            self.wanted = self.details.sha
            self.notify(str(err), severity="warning")
            return
        if self.app.screen is self and self.wanted == sha:
            self._render_details(data)

    def _render_details(self, data: CommitDetails) -> None:
        self.details = data
        self.query_one(Vertical).border_title = f"Commit {data.short_sha}"
        self.listing.highlighted = next(
            i for i, (sha, _) in enumerate(self.rows) if sha == data.sha
        )
        self.body.clear()
        self.body.scroll_home(animate=False)
        for name, value in [
            ("Commit", data.sha),
            ("Author", data.author),
            ("Date", data.date),
            ("Committer", data.committer),
            ("Parents", data.parents or "(root)"),
        ]:
            self.body.write(Text.assemble((f"{name:<11}", "bold cyan"), value))
        self.body.write(Text("\n" + data.message.rstrip("\n")))

    def action_scroll(self, direction: int) -> None:
        self.body.scroll_relative(y=direction, animate=False)

    def action_horizontal(self, direction: int) -> None:
        self.body.scroll_relative(x=8 * direction, animate=False)

    def action_copy(self, field: str) -> None:
        self.app.copy_to_clipboard(getattr(self.details, field))
        self.notify(f"Copied {field.replace('_', ' ')}")

    def action_host(self) -> None:
        self.app.request_host_links(sha=self.details.sha)

    @work(exclusive=True, group="copy-commit-patch")
    async def action_copy_patch(self) -> None:
        from lazysnake.git.comparison import compare

        try:
            sha = self.details.sha
            comparison = await compare(self.app.git, sha)
            patch = await comparison.complete_patch(self.app.git)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        if self.app.screen is self and self.details.sha == sha:
            self.app.copy_to_clipboard(patch)
            self.notify("Copied full commit patch")


@dataclass(frozen=True)
class LogChoice:
    action: str


class LogScreen(ModalScreen[LogChoice]):
    DEFAULT_CSS = """
    LogScreen { align: center middle; }
    LogScreen OptionList {
        width: 80; max-width: 94%; height: auto; max-height: 90%;
        border: round $accent; background: $surface;
    }
    """
    actions = ("branches", "first_parent", "author", "path", "clear", "graph", "order")
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("b", "choose(0)", "Branches"),
        ("f", "choose(1)", "First parent"),
        ("a", "choose(2)", "Author"),
        ("p", "choose(3)", "Path"),
        ("x", "choose(4)", "Clear"),
        ("g", "choose(5)", "Graph"),
        ("o", "choose(6)", "Order"),
    ]

    def __init__(self, current: LogOptions) -> None:
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        opts = self.current
        choices = OptionList(
            "b  Show only HEAD" if opts.branches else "b  Show all local and remote branches",
            "f  Follow all parents" if opts.first_parent else "f  Follow only first parents",
            Text(f"a  Author  {opts.author or '(any)'}"),
            Text(f"p  File or directory  {opts.path or '(any)'}"),
            "x  Clear log options",
            "g  Show graph" if opts.hide_graph else "g  Hide graph",
            "o  Topological order" if opts.date_order else "o  Date order (children first)",
        )
        choices.border_title = "Commit log"
        yield choices

    def action_choose(self, position: int) -> None:
        self.dismiss(LogChoice(self.actions[position]))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_choose(event.option_index)


@dataclass(frozen=True)
class PickList:
    commits: tuple[Commit, ...]


class PickListScreen(ModalScreen[PickList]):
    """Review the actual application order, including commits outside this log."""

    DEFAULT_CSS = """
    PickListScreen { align: center middle; }
    PickListScreen > Vertical {
        width: 94%; height: 85%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    PickListScreen OptionList { height: 1fr; }
    PickListScreen Label { color: $text-muted; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("less_than_sign", "move(-1)", "Earlier"),
        ("greater_than_sign", "move(1)", "Later"),
        ("x", "remove", "Remove"),
        ("j", "down", "Down"),
        ("k", "up", "Up"),
    ]

    def __init__(self, commits: list[Commit], destination: str) -> None:
        super().__init__()
        self.commits = list(reversed(commits))
        self.destination = destination
        self.view = OptionList()

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_title = Text(f"Cherry-pick onto {self.destination}")
            yield self.view
            yield Label("First to last · < earlier · > later · x remove · Enter review · Esc back")

    def on_mount(self) -> None:
        self._show(0)

    def _show(self, current: int) -> None:
        self.view.clear_options()
        self.view.add_options(
            Option(Text.assemble((c.short_sha, "yellow"), " ", c.subject[:256]))
            for c in self.commits
        )
        self.view.highlighted = current

    def action_down(self) -> None:
        self.view.action_cursor_down()

    def action_up(self) -> None:
        self.view.action_cursor_up()

    def action_move(self, direction: int) -> None:
        i = self.view.highlighted
        if i is not None and 0 <= (target := i + direction) < len(self.commits):
            self.commits.insert(target, self.commits.pop(i))
            self._show(target)

    def action_remove(self) -> None:
        i = self.view.highlighted
        if i is not None and len(self.commits) > 1:
            self.commits.pop(i)
            self._show(min(i, len(self.commits) - 1))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(PickList(tuple(self.commits)))
