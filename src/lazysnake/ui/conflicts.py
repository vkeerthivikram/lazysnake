"""Choose a resolution for each conflict without touching the worktree."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, RichLog

from lazysnake.git.conflicts import (
    MAX_LINE_CHARS,
    ConflictFile,
    block_origin,
    check_conflicts,
    load_conflicts,
)
from lazysnake.git.runner import GitError
from lazysnake.ui.row_history import RowHistory

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


@dataclass(frozen=True)
class ConflictResult:
    file: ConflictFile
    choices: tuple[str | None, ...]


class ConflictScreen(ModalScreen[ConflictResult]):
    """Compare one conflict at a time, with nearby unchanged lines for context."""

    if TYPE_CHECKING:
        app: LazysnakeApp

    DEFAULT_CSS = """
    ConflictScreen { align: center middle; background: $background 80%; }
    ConflictScreen > Vertical {
        width: 96%;
        height: 94%;
        background: $surface;
        border: round $accent;
        padding: 0 1;
    }
    ConflictScreen #conflict-file { color: $accent; text-style: bold; height: 1; }
    ConflictScreen #conflict-progress { width: 100%; }
    ConflictScreen #conflict-body {
        height: 1fr;
        background: $panel;
        overflow: auto auto;
    }
    ConflictScreen #conflict-keys { color: $text-muted; width: 100%; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "Cancel"),
        ("j", "move(1)", "Next conflict"),
        ("k", "move(-1)", "Previous conflict"),
        ("n", "unresolved(1)", "Next unresolved"),
        ("N", "unresolved(-1)", "Previous unresolved"),
        ("alt+down", "file(1)", "Next conflicted file"),
        ("alt+up", "file(-1)", "Previous conflicted file"),
        ("alt+left", "jump(-1)", "Jump back"),
        ("alt+right", "jump(1)", "Jump forward"),
        ("h", "side('ours')", "Focus ours"),
        ("l", "side('theirs')", "Focus theirs"),
        ("space", "pick", "Pick focused side"),
        ("o", "choose('ours')", "Ours"),
        ("t", "choose('theirs')", "Theirs"),
        ("b", "choose('both')", "Both"),
        ("x", "clear_choice", "Clear choice"),
        ("z,u", "undo_choice", "Undo choice"),
        ("ctrl+y", "redo_choice", "Redo choice"),
        ("I", "origin_diff", "Focused side origin diff"),
        ("i", "origin", "Show origins"),
        ("y", "copy", "Copy side or preview"),
        ("e", "editor", "Open external editor"),
        ("O", "open_default", "Open working file in system viewer"),
        ("v", "preview", "Preview"),
        ("enter", "save", "Write and stage"),
    ]

    def __init__(self, file: ConflictFile) -> None:
        super().__init__()
        self.file = file
        self.current = 0
        self.choices: list[str | None] = [None] * len(file.blocks)
        self.preview = False
        self.side = "ours"
        self._visits = RowHistory()
        self._undo: list[tuple[int, str | None]] = []
        self._redo: list[tuple[int, str | None]] = []
        self.origins: tuple[str, str] | None = None

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(Text(f"Resolve  {self.file.path!r}"), id="conflict-file")
            yield Label(id="conflict-progress")
            yield RichLog(min_width=1, auto_scroll=False, id="conflict-body")
            yield Label(
                "o ours · t theirs · b both · x clear · z undo · Ctrl+Y redo\n"
                "j/k block · n/N unresolved · Alt+↓/↑ file · h/l side · Space pick\n"
                "i origins · I diff · y copy · e edit · v preview · Enter stage · Esc cancel",
                id="conflict-keys",
            )

    def on_mount(self) -> None:
        self.query_one(RichLog).focus()
        self._display_block()

    def _display_block(self) -> None:
        self._visits.visit(self.current)
        block = self.file.blocks[self.current]
        chosen = self.choices[self.current]
        total = len(self.choices)
        done = total - self.choices.count(None)
        status = Text.assemble(
            (f"Block {self.current + 1}/{total}", "bold"),
            (f"  Line {block.start + 1}  ·  ", "dim"),
            (chosen or "undecided", "green" if chosen else "yellow"),
            (f"  ·  {done}/{total} resolved", "green" if done == total else ""),
        )
        self.query_one("#conflict-progress", Label).update(status)
        body = self.query_one(RichLog)
        body.clear()
        lines = self.file.lines
        start = max(0, block.start - 3)
        end = block.end + 4
        if self.current:
            start = max(start, self.file.blocks[self.current - 1].end + 1)
        if self.current + 1 < total:
            end = min(end, self.file.blocks[self.current + 1].start)
        out = Text()

        def context(rows: tuple[str, ...]) -> None:
            for row in rows:
                out.append("  " + row[:MAX_LINE_CHARS].rstrip("\r\n") + "\n", style="dim")

        def section(label: str, content: str, style: str, *, keep: bool = False) -> None:
            out.append(f"── {label}", style=f"bold {style}")
            if keep:
                out.append("  ✓ kept", style="green")
            out.append("\n")
            if content:
                for row in content.replace("\r\n", "\n").removesuffix("\n").split("\n"):
                    out.append("│ ", style=style)
                    out.append(row + "\n")
            else:
                out.append("│ (empty)\n", style="italic dim")

        context(lines[start : block.start])
        offset = 0
        if self.preview:
            section("Result", block.resolve(chosen), "green")
        else:
            ours = lines[block.start][7:].strip()
            theirs = lines[block.end][7:].strip()
            if self.origins:
                out.append(self.origins[0] + "\n", style="dim cyan")
            left = "> Ours" if self.side == "ours" else "  Ours"
            section(f"{left}  {ours}", block.ours, "cyan", keep=chosen in ("ours", "both"))
            if block.base is not None:
                section("Common ancestor", block.base, "yellow")
            if self.side == "theirs":
                offset = out.plain.count("\n")
            if self.origins:
                out.append(self.origins[1] + "\n", style="dim magenta")
            right = "> Theirs" if self.side == "theirs" else "  Theirs"
            section(
                f"{right}  {theirs}", block.theirs, "magenta", keep=chosen in ("theirs", "both")
            )
        context(lines[block.end + 1 : end])
        body.write(out, shrink=False)
        body.scroll_to(x=0, y=offset, animate=False)

    def action_move(self, delta: int) -> None:
        self.current = (self.current + delta) % len(self.choices)
        self.origins = None
        self.preview = self.preview and self.choices[self.current] is not None
        self._display_block()

    def action_unresolved(self, delta: int) -> None:
        for offset in range(1, len(self.choices) + 1):
            if self.choices[(self.current + delta * offset) % len(self.choices)] is None:
                self.action_move(delta * offset)
                return
        self.notify("All blocks have a choice. Enter to review and save.")

    def action_jump(self, delta: int) -> None:
        target = self._visits.jump(delta)
        if target is not None:
            self.action_move(target - self.current)

    def action_side(self, side: str) -> None:
        self.side = side
        self.preview = False
        self._display_block()

    def action_pick(self) -> None:
        self.action_choose(self.side)

    def _record(self, choice: str | None) -> None:
        previous = self.choices[self.current]
        if previous != choice:
            self._undo.append((self.current, previous))
            self._redo.clear()
            self.choices[self.current] = choice

    def action_choose(self, choice: str) -> None:
        if choice in ("ours", "theirs"):
            self.side = choice
        self._record(choice)
        if None in self.choices:
            self.action_unresolved(1)
            return
        self._display_block()

    def action_clear_choice(self) -> None:
        self._record(None)
        self.preview = False
        self._display_block()

    def _replay(self, *, redo: bool) -> None:
        source, target = (self._redo, self._undo) if redo else (self._undo, self._redo)
        if not source:
            self.notify("No more choices to replay.")
            return
        index, choice = source.pop()
        target.append((index, self.choices[index]))
        self.choices[index] = choice
        self.preview = False
        self.action_move(index - self.current)

    def action_undo_choice(self) -> None:
        self._replay(redo=False)

    def action_redo_choice(self) -> None:
        self._replay(redo=True)

    def action_copy(self) -> None:
        block = self.file.blocks[self.current]
        choice = self.choices[self.current] if self.preview else self.side
        self.app.copy_to_clipboard(block.resolve(choice))
        self.notify(f"Copied {choice}")

    @work(exclusive=True, group="conflict-origin")
    async def action_origin(self) -> None:
        if self.origins:
            self.origins = None
            self.preview = False
            self._display_block()
            return
        file, index = self.file, self.current
        try:
            async with self.app._git_lock:
                await check_conflicts(self.app.git, file)
            ours = await block_origin(self.app.git, file, index, ours=True)
            theirs = await block_origin(self.app.git, file, index, ours=False)
            async with self.app._git_lock:
                await check_conflicts(self.app.git, file)
        except (GitError, ValueError, OSError) as err:
            self.notify(f"Cannot show origins: {err}", severity="warning")
            return
        if self.file is file and self.current == index:
            self.preview = False
            self.origins = (ours, theirs)
            self._display_block()

    @work(exclusive=True, group="conflict-origin")
    async def action_origin_diff(self) -> None:
        from dataclasses import replace

        from lazysnake.git.conflicts import block_lines
        from lazysnake.ui.diff_tools import LineOriginScreen

        file, index, side = self.file, self.current, self.side
        try:
            async with self.app._git_lock:
                await check_conflicts(self.app.git, file)
            tip, rows = await block_lines(self.app.git, file, index, ours=side == "ours")
            # Git stores seconds. Prefer the verified tip over its ancestors
            # when both sides of an edit share the same commit time.
            newest = max(rows, key=lambda row: (row.committed_at, row.sha == tip))
            related = tuple(
                row.original_number
                for row in rows
                if row.sha == newest.sha
                and row.path == newest.path
                and row.original_number is not None
            )
            async with self.app._git_lock:
                await check_conflicts(self.app.git, file)
        except (GitError, ValueError, OSError) as err:
            self.notify(f"Cannot verify origin: {err}", severity="warning")
            return
        if (
            self.app.screen is self
            and self.file is file
            and self.current == index
            and self.side == side
        ):
            screen = LineOriginScreen(self.app.git, replace(newest, related=related))
            screen.ignore_space = False
            self.app.push_screen(screen)

    def action_file(self, delta: int) -> None:
        paths = [entry.path for entry in self.app.snapshot.conflict_files]
        if len(paths) < 2 or self.file.path not in paths:
            self.notify("No other conflicted file. Return to Files to refresh.")
            return
        target = paths[(paths.index(self.file.path) + delta) % len(paths)]
        self._request_leave(target)

    def action_editor(self) -> None:
        self._request_leave(None)

    def action_open_default(self) -> None:
        from lazysnake.ui.file_options import request_open

        request_open(self.app, self.file.path)

    def _request_leave(self, target: str | None) -> None:
        # A review is per file. Don't drop it if the destination won't open.
        if any(self.choices):
            reason = f"open {target!r}" if target else "open the file externally"
            self.app.confirm(
                f"Discard unsaved block choices and {reason}?",
                lambda: self._leave(target),
            )
        else:
            self._leave(target)

    @work(exclusive=True, group="conflict-navigation")
    async def _leave(self, target: str | None) -> None:
        file, choices = self.file, tuple(self.choices)
        try:
            async with self.app._git_lock:
                if target is None:
                    await check_conflicts(self.app.git, file)
                    other = None
                else:
                    other = await load_conflicts(self.app.git, target)
        except (GitError, ValueError, OSError) as err:
            self.notify(f"Cannot open file: {err}", severity="warning")
            return
        if self.app.screen is not self or self.file is not file or tuple(self.choices) != choices:
            return
        if other is None:
            self.dismiss(None)
            self.app.open_in_editor(file.path)
            return
        self.file = other
        self.choices = [None] * len(other.blocks)
        self._undo.clear()
        self._redo.clear()
        self._visits.clear()
        self.current = 0
        self.side = "ours"
        self.app.files_panel.select_file(other.path, staged=False)
        self.query_one("#conflict-file", Label).update(Text(f"Resolve  {other.path!r}"))
        self.action_move(0)

    def action_preview(self) -> None:
        if self.choices[self.current] is None:
            self.notify("Choose a side to preview this block", severity="warning")
            return
        self.preview = not self.preview
        self._display_block()

    def action_save(self) -> None:
        if None in self.choices:
            self.action_move(self.choices.index(None) - self.current)
            self.notify("Choose a side for each conflict before saving", severity="warning")
            return
        result = ConflictResult(self.file, tuple(self.choices))
        self.app.confirm(
            f"Write the resolution and stage {self.file.path!r}?\n"
            "This also stages any other edits in the file.",
            lambda: self.dismiss(result),
        )

    def action_cancel(self) -> None:
        self.dismiss(None)
