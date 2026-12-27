"""Read-only views and navigation for the changed files and their diffs."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import islice
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, RichLog

from lazysnake.git.diff import FileDiff, LineKind, PatchLine
from lazysnake.git.history import FileRevision
from lazysnake.git.models import FileEntry
from lazysnake.git.runner import Git
from lazysnake.ui.diff_render import render_file_diffs
from lazysnake.ui.file_tree import FILTERS, STAGED, FileFilter, groups
from lazysnake.ui.history import MAX_RESULTS, HistoryScreen, display_text

if TYPE_CHECKING:
    from lazysnake.ui.panels import MainView


@dataclass(frozen=True)
class ChangedPath:
    path: str
    staged: bool
    group: str


class ChangedPathScreen(ModalScreen[ChangedPath]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("up", "move(-1)", "Previous"),
        ("down", "move(1)", "Next"),
    ]
    DEFAULT_CSS = """
    ChangedPathScreen { align: center middle; }
    #changed-path-box {
        width: 85%; height: 80%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    """

    def __init__(self, files: list[FileEntry]) -> None:
        super().__init__()
        self.paths = [
            ChangedPath(entry.path, group == STAGED, group)
            for group, entries in groups(files, None)
            for entry in entries
        ]
        self.matches: list[ChangedPath] = []
        self.search = Input(placeholder="Type part of a changed path")
        self.options = OptionList()

    def compose(self) -> ComposeResult:
        with Vertical(id="changed-path-box") as box:
            box.border_title = "Jump to change"
            box.border_subtitle = "↑↓ choose · Enter open · Esc back"
            yield self.search
            yield self.options

    def on_mount(self) -> None:
        self.on_input_changed()

    def on_input_changed(self) -> None:
        needle = self.search.value.casefold()
        rows = (row for row in self.paths if needle in row.path.casefold())
        self.matches = list(islice(rows, MAX_RESULTS))
        self.options.clear_options().add_options(
            Text.assemble((row.group + "  ", "dim cyan"), display_text(row.path))
            for row in self.matches
        )
        if self.matches:
            self.options.highlighted = 0

    def action_move(self, delta: int) -> None:
        if self.matches:
            index = (self.options.highlighted or 0) + delta
            self.options.highlighted = max(0, min(len(self.matches) - 1, index))

    def on_input_submitted(self) -> None:
        index = self.options.highlighted
        if index is not None and 0 <= index < len(self.matches):
            self.dismiss(self.matches[index])

    def on_option_list_option_selected(self) -> None:
        self.on_input_submitted()


class StatusFilterScreen(ModalScreen[FileFilter]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Cancel"),
        *((f.key, f"choose({i})", f.title) for i, f in enumerate(FILTERS)),
    ]
    DEFAULT_CSS = """
    StatusFilterScreen { align: center middle; }
    StatusFilterScreen > OptionList {
        width: 38; max-width: 95%; height: auto; max-height: 90%;
        border: round $accent; padding: 0 1;
    }
    """

    def __init__(self, current: FileFilter) -> None:
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        options = OptionList(*(f"{f.key}   {f.title}" for f in FILTERS))
        options.border_title = "Filter by status"
        options.highlighted = FILTERS.index(self.current)
        yield options

    def action_choose(self, index: int) -> None:
        self.dismiss(FILTERS[index])

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_choose(event.option_index)


class WhitespacePreview(ModalScreen[None]):
    """Git -w hunks omit edits and must never be handed to a patch action."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape,w", "dismiss", "Back"),
        ("j", "move(1)", "Down"),
        ("k", "move(-1)", "Up"),
    ]
    DEFAULT_CSS = """
    WhitespacePreview { align: center middle; }
    #space-preview-box {
        width: 96%; height: 92%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    """

    def __init__(self, files: list[FileDiff], staged: bool) -> None:
        super().__init__()
        self.files = files
        self.staged = staged
        self.view = RichLog(auto_scroll=False)

    def compose(self) -> ComposeResult:
        with Vertical(id="space-preview-box") as box:
            side = "Staged" if self.staged else "Unstaged"
            box.border_title = f"{side} · Ignore whitespace · Read only"
            yield self.view
            yield Label("j/k scroll · Esc full diff and staging")

    def on_mount(self) -> None:
        self.view.focus()
        if self.files:
            self.view.write(render_file_diffs(self.files), shrink=False)
        else:
            self.view.write("No changes after ignoring whitespace.")

    def action_move(self, distance: int) -> None:
        self.view.scroll_relative(y=distance, animate=False)


class LineOriginScreen(HistoryScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("alt+left,alt+b", "dismiss", "Back to source line"),
    ]

    def __init__(self, git: Git, entry: FileRevision) -> None:
        super().__init__(git, "Line origin", "Alt+Left source line")
        self.entry = entry

    def on_mount(self) -> None:
        self._set_rows([self.entry], self.entry.subject, "Line", "Original text")


def head_line(number: int, staged: FileDiff) -> int | None:
    """Map an index line to HEAD, accounting for earlier staged edits."""
    if staged.is_new or staged.truncated or staged.is_binary:
        return None
    offset = 0
    for hunk in staged.hunks:
        start = hunk.new_start + int(hunk.new_count == 0)
        if number < start:
            break
        if number < start + hunk.new_count:
            return next((line.old_no for line in hunk.lines if line.new_no == number), None)
        offset += hunk.old_count - hunk.new_count
    return number + offset


def origin_lines(lines: list[PatchLine], selected: set[int]) -> dict[int, str]:
    """Match additions only within their contiguous replacement block."""
    originals: dict[int, str] = {}
    start = 0
    for end in range(len(lines) + 1):
        if end < len(lines) and lines[end].kind != LineKind.CONTEXT:
            continue
        if end in selected and (number := lines[end].old_no):
            originals[number] = lines[end].content.removesuffix("\r")
        block = lines[start:end]
        removed = [i for i, row in enumerate(block) if row.kind == LineKind.DELETION]
        chosen = {i for i in removed if start + i in selected}
        added = [
            i
            for i, row in enumerate(block)
            if start + i in selected and row.kind == LineKind.ADDITION
        ]
        # Avoid quadratic scans of whole-file rewrites.
        if len(added) * len(removed) > 4096:
            chosen.update(removed)
        elif removed:
            for i in added:
                ranked = _rank_matches(block, i)
                if not ranked or ranked[0][0] > -0.25:
                    chosen.update(removed)
                    break
                chosen.add(ranked[0][2])
        for i in chosen:
            if number := block[i].old_no:
                originals[number] = block[i].content.removesuffix("\r")
        start = end + 1
    return originals


def similar_rows(lines: list[PatchLine], selected: int) -> list[int]:
    return [i for _, _, i in _rank_matches(lines, selected)]


def _rank_matches(lines: list[PatchLine], selected: int) -> list[tuple[float, int, int]]:
    """Rank opposite-side changes by shared character pairs, then distance.

    Use bounded, linear work per candidate even for long repeated lines.
    Matching never changes the rules for building patches.
    """

    def pairs(content: str) -> Counter[str]:
        value = " " + content[:512].strip().casefold() + " "
        return Counter(value[i : i + 2] for i in range(len(value) - 1))

    line = lines[selected]
    opposite = LineKind.DELETION if line.kind is LineKind.ADDITION else LineKind.ADDITION
    reference = pairs(line.content)
    candidates: list[tuple[float, int, int]] = []
    for i, row in enumerate(lines):
        if row.kind is opposite:
            other = pairs(row.content)
            score = (reference & other).total() / (reference.total() + other.total())
            candidates.append((-score, abs(i - selected), i))
    return sorted(candidates)


def jump_preview(view: RichLog | MainView, locations: dict[str, int]) -> None:
    def identity() -> object | None:
        if isinstance(view, RichLog):
            return view.lines[0] if view.lines else None
        return view.locations

    first = identity()
    if not locations or first is None:
        view.notify("No rendered file headers.")
        return

    def jump(choice: ChangedPath | None) -> None:
        if not choice:
            return
        if identity() is not first:
            view.notify("Preview changed. Choose the file again.")
            return
        view.scroll_to(x=0, y=locations[choice.path], animate=False, force=True)

    screen = ChangedPathScreen([])
    screen.paths = [ChangedPath(path, False, "") for path in locations]
    view.app.push_screen(screen, jump)
