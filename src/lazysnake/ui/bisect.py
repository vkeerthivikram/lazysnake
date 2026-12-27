"""A keyboard-driven overview of a running git bisect."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, RichLog

from lazysnake.git.bisect import BisectCommit, BisectState
from lazysnake.keymap import Keymap

_STYLES = {"good": "green", "bad": "red", "skip": "yellow", "test": "bold cyan"}
_MAX_ROWS = 200


@dataclass(frozen=True)
class BisectChoice:
    action: str


def _row(out: Text, entry: BisectCommit, label: str) -> None:
    style = _STYLES.get(label, "dim")
    out.append(f"{label[:8]:>8}  ", style)
    out.append(f"{entry.sha[:9]}  ", "yellow")
    out.append(entry.subject[:256].encode(errors="replace").decode() + "\n")


class BisectScreen(ModalScreen[BisectChoice]):
    DEFAULT_CSS = """
    BisectScreen { align: center middle; background: $background 80%; }
    #bisect-box {
        width: 92%; height: 90%; background: $surface;
        padding: 0 1; border: round $accent;
    }
    #bisect-summary { height: auto; max-height: 3; width: 100%; }
    #bisect-list { height: 1fr; background: $panel; overflow: auto auto; }
    #bisect-keys { color: $text-muted; width: 100%; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("g", "choose('good')", "Good"),
        ("b", "choose('bad')", "Bad"),
        ("s", "choose('skip')", "Skip"),
        ("r", "choose('reset')", "Reset bisect"),
        ("y", "copy", "Copy SHA"),
    ]

    def __init__(self, state: BisectState, keymap: Keymap) -> None:
        super().__init__()
        self.state = state
        self.keymap = keymap

    def compose(self) -> ComposeResult:
        controls = []
        if self.state.current:
            controls.extend(["g good", "b bad", "s skip"])
        if self.state.current or self.state.result:
            controls.append("y copy SHA")
        if self.state.active:
            controls.append("r reset")
        controls.append("Esc close")
        with Vertical(id="bisect-box") as box:
            box.border_title = "Bisect"
            yield Label(self._summary(), id="bisect-summary")
            yield RichLog(min_width=1, auto_scroll=False, id="bisect-list")
            yield Label(" · ".join(controls), id="bisect-keys")

    def _summary(self) -> Text:
        state = self.state
        if state.ambiguous:
            return Text(
                "Only skipped commits remain. Git cannot identify a single culprit.", "yellow"
            )
        if entry := state.result or state.current:
            title = "First bad commit" if state.result else "Next test"
            if state.current and state.test_ref == "BISECT_HEAD":
                title += " (BISECT_HEAD, no checkout)"
            return Text.assemble(
                (title + "  ", "bold red" if state.result else "bold cyan"),
                (entry.sha[:9] + "  ", "yellow"),
                entry.subject[:160].encode(errors="replace").decode(),
            )
        if not state.active:
            return Text("No bisect in progress", "bold")
        return Text("Waiting for a test revision", "yellow")

    def on_mount(self) -> None:
        view = self.query_one(RichLog)
        view.focus()
        state = self.state
        out = Text()
        verdicts = {m.sha: m.verdict for m in state.marks}
        if state.ambiguous:
            out.append("Possible first bad commits\n", "bold")
            for entry in state.ambiguous[:_MAX_ROWS]:
                _row(out, entry, verdicts.get(entry.sha, "?"))
            if len(state.ambiguous) > _MAX_ROWS:
                out.append("… more possible commits omitted\n", "dim")
            out.append("\n")
        elif not (state.current or state.result):
            if any(v not in _STYLES for v in verdicts.values()):
                out.append("Custom bisect terms. Continue in Git or reset here.\n\n")
            else:
                commits = self.keymap.key("global", "focus_commits")
                out.append(f"Open Commits with {commits} and select a revision.\n")
                if "bad" not in verdicts.values():
                    out.append(f"  {self.keymap.key('commits', 'bisect_bad')}  Mark known bad.\n")
                if "good" not in verdicts.values():
                    out.append(f"  {self.keymap.key('commits', 'bisect_good')}  Mark known good.\n")
                out.append("Return here after Git selects a revision to test.\n\n")
        if state.marks:
            out.append("Recorded decisions", "bold")
            for kind in ("good", "bad", "skip"):
                count = sum(m.verdict == kind for m in state.marks)
                out.append(f"   {count} {kind}", _STYLES[kind])
            out.append("\n")
            if len(state.marks) > _MAX_ROWS:
                out.append(f"… showing last {_MAX_ROWS} decisions\n", "dim")
            for entry in state.marks[-_MAX_ROWS:]:
                _row(out, entry, entry.verdict)
        if state.candidates:
            count_text = f"{len(state.candidates)}{'+' if state.more else ''}"
            out.append(f"\nCandidate range  ·  {count_text}\n", "bold")
            if state.current:
                verdicts[state.current.sha] = "test"
            for entry in state.candidates:
                _row(out, entry, verdicts.get(entry.sha, "·"))
            if state.more:
                out.append("… more candidates omitted\n", "dim")
        view.write(out, shrink=False)

    def action_choose(self, action: str) -> None:
        if self.state.active and (action == "reset" or self.state.current is not None):
            self.dismiss(BisectChoice(action))

    def action_copy(self) -> None:
        if entry := self.state.result or self.state.current:
            self.app.copy_to_clipboard(entry.sha)
            self.notify(f"Copied {entry.sha[:9]}")
