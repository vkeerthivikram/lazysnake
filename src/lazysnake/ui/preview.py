"""Read-only context for search hits outside the interactive diff."""

from __future__ import annotations

import re
from typing import ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, RichLog

from lazysnake.git.grep import MAX_GREP_LINE_BYTES
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.modals import GrepMatch

CONTEXT_LINES = 60
_NUMBERED_LINE = re.compile(r"(\d+)([:-])(.*)")
_TRUNCATED = " ... [line truncated]"


def _display(raw: str) -> str:
    """Keep controls, invalid UTF-8 bytes and embedded newlines out of the terminal."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in raw)


async def _context(git: Git, match: GrepMatch) -> dict[int, str]:
    """Read the same side as grep, retaining only a window around the selected hit."""
    lines: dict[int, str] = {}
    found = False
    diagnostic = ""

    def collect(raw: str, is_stderr: bool) -> None:
        nonlocal found, diagnostic
        if is_stderr:
            diagnostic = raw
            return
        # With -h, git uses "N:text" for hits and "N-text" for context.
        if row := _NUMBERED_LINE.fullmatch(raw):
            number = int(row[1])
            if abs(number - match.line) > CONTEXT_LINES:
                return
            lines[number] = row[3]
            if number == match.line:
                # The original result's byte budget included its filename.
                found = row[2] == ":" and (
                    row[3] == match.text
                    or (
                        match.text.endswith(_TRUNCATED)
                        and row[3].startswith(match.text.removesuffix(_TRUNCATED))
                    )
                )

    args = [
        "grep",
        "-I",
        "-h",
        "-n",
        f"-C{CONTEXT_LINES}",
        "--no-color",
        "--no-column",
        "--no-heading",
        "--no-break",
        "--no-textconv",
        "--fixed-strings",
        *(["--cached"] if match.cached else []),
        "-e",
        match.term,
        "--",
        f":(literal){match.path}",
        # A tracked file may have been replaced by a whole directory since
        # the search. Without filenames in the output its hits look identical.
        f":(exclude,literal){match.path}/",
    ]
    code, _ = await git.run_streaming(
        *args, on_line=collect, capture_output=False, max_line_bytes=MAX_GREP_LINE_BYTES
    )
    if code not in (0, 1):
        raise GitError(args, code, "", diagnostic)
    if not found:
        raise ValueError("Match changed. Search again.")
    return lines


class GrepPreviewScreen(ModalScreen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("j", "move(1)", "Down"),
        ("k", "move(-1)", "Up"),
        ("m", "match", "Center match"),
    ]
    DEFAULT_CSS = """
    GrepPreviewScreen { align: center middle; }
    #preview-box {
        width: 96%; height: 92%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    #preview-box Label { max-height: 2; }
    #preview-lines { height: 1fr; }
    """

    def __init__(self, git: Git, match: GrepMatch) -> None:
        super().__init__()
        self.git = git
        self.match = match
        self.info = Label("Loading…")
        self.view = RichLog(id="preview-lines", auto_scroll=False)
        self.row = self.column = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="preview-box") as box:
            side = "Index" if self.match.cached else "Working tree"
            box.border_title = f"{side} · Read only"
            yield self.info
            yield self.view
            yield Label("Arrows or j/k scroll   PgUp/PgDn page   m match   Esc back")

    @work
    async def on_mount(self) -> None:
        self.view.focus()
        try:
            lines = await _context(self.git, self.match)
        except (GitError, ValueError) as err:
            self.info.update(Text(_display(str(err)), "yellow"))
            return
        first, last = min(lines), max(lines)
        self.info.update(
            Text(f"{_display(self.match.path)}:{self.match.line}  ·  Lines {first}-{last}", "cyan")
        )
        for index, (number, value) in enumerate(sorted(lines.items())):
            hit = number == self.match.line
            prefix = f"{'▶' if hit else ' '} {number:>{len(str(last))}}  "
            text = _display(value.removesuffix("\r").expandtabs(4))
            row = Text.assemble(
                (prefix, "bold yellow" if hit else "dim"), (text, "bold yellow" if hit else "")
            )
            if hit:
                self.row = index
                start = value.find(self.match.term)
                if start >= 0:
                    end = start + len(self.match.term)
                    left = prefix + _display(value[:start].expandtabs(4))
                    right = prefix + _display(value[:end].expandtabs(4))
                    self.column = cell_len(left)
                    row.stylize("reverse", len(left), len(right))
            self.view.write(row, shrink=False)
        self.call_after_refresh(self.action_match)

    def action_move(self, delta: int) -> None:
        self.view.scroll_relative(y=delta, animate=False)

    def action_match(self) -> None:
        region = self.view.scrollable_content_region
        self.view.scroll_to(
            x=max(0, self.column - region.width // 2),
            y=max(0, self.row - region.height // 2),
            animate=False,
        )
