"""Build a session patch from complete hunks or individual historical changes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import DataTable, Label, RichLog

from lazysnake.git.comparison import Comparison, SelectedPatch
from lazysnake.git.diff import FileDiff, LineKind
from lazysnake.git.runner import GitError
from lazysnake.staging import selection_patch

if TYPE_CHECKING:
    from lazysnake.git.patch_move import PatchMove
    from lazysnake.ui.app import LazysnakeApp


@dataclass(frozen=True)
class PatchPart:
    comparison: Comparison
    path: str
    text: str
    selected: frozenset[tuple[int, int]]
    reverse_text: str
    is_new: bool
    is_deleted: bool
    whole: bool


@dataclass(frozen=True)
class CustomPatch:
    parts: tuple[PatchPart, ...] = ()

    def add(self, part: PatchPart) -> CustomPatch:
        if self.parts and self.parts[0].comparison != part.comparison:
            raise ValueError("Reset the custom patch before switching comparisons.")
        parts = (*(p for p in self.parts if p.path != part.path), part)
        if (
            sum(max(len(p.text.encode()), len(p.reverse_text.encode())) for p in parts) > 512 * 1024
            or sum(max(p.text.count("\n"), p.reverse_text.count("\n")) for p in parts) > 5000
        ):
            raise ValueError("Select a smaller patch (512 KiB and 5,000 lines).")
        return CustomPatch(parts)

    def build(self, *, reverse: bool = False) -> SelectedPatch:
        from unicodedata import normalize

        paths = tuple(p.path for p in self.parts)
        if not paths or len({normalize("NFC", name).casefold() for name in paths}) != len(paths):
            raise ValueError("Choose distinct files.")
        # Forward selection from an addition creates the picked lines.
        # Reversing a deletion does the same, even for a partial selection.
        additions = tuple(p.path for p in self.parts if (p.is_deleted if reverse else p.is_new))
        return SelectedPatch(
            "".join(p.reverse_text if reverse else p.text for p in self.parts), paths, additions
        )


class PatchLines(ModalScreen[None]):
    if TYPE_CHECKING:
        app: LazysnakeApp

    DEFAULT_CSS = """
    PatchLines { align: center middle; }
    PatchLines Vertical { width:96%; height:94%; background:$surface; border:round $accent; }
    PatchLines DataTable { height:1fr; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("alt+o", "host_links", "Open line on host"),
        ("space", "pick_line", "Line"),
        ("h", "hunk", "Hunk"),
        ("a", "all", "All"),
        ("y", "copy", "Copy patch"),
        ("s", "save", "Save to patch"),
        ("j", "step(1)", "Next"),
        ("k", "step(-1)", "Previous"),
    ]

    def __init__(self, comparison: Comparison, fd: FileDiff) -> None:
        super().__init__()
        self.comparison = comparison
        self.fd = fd
        self.table = DataTable[Text](cursor_type="row")
        self.changes: dict[int, tuple[int, int]] = {}
        self.selected: set[tuple[int, int]] = set()

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_title = Text(self.fd.path)
            yield self.table
            yield Label(
                "Space line · h hunk · a all · y copy patch · s save · Alt+O links · Esc cancel"
            )

    def on_mount(self) -> None:
        self.table.add_columns("Pick", "Old", "New", "Change")
        for part in self.app.custom_patch.parts:
            if part.comparison == self.comparison and part.path == self.fd.path:
                self.selected.update(part.selected)
        for hi, hunk in enumerate(self.fd.hunks):
            self.table.add_row(Text(), Text(), Text(), Text(hunk.raw_header, "cyan"))
            for li, row in enumerate(hunk.lines):
                marker, style = {
                    LineKind.ADDITION: ("+", "green"),
                    LineKind.DELETION: ("-", "red"),
                }.get(row.kind, (" ", "dim"))
                if marker != " ":
                    self.changes[self.table.row_count] = (hi, li)
                self.table.add_row(
                    Text("*" if (hi, li) in self.selected else ""),
                    Text(str(row.old_no or "")),
                    Text(str(row.new_no or "")),
                    Text(marker + row.content, style),
                )
        self.table.move_cursor(row=next(iter(self.changes), 0))
        self.table.focus()

    def action_step(self, step: int) -> None:
        self.table.move_cursor(
            row=max(0, min(self.table.row_count - 1, self.table.cursor_row + step))
        )

    def action_host_links(self) -> None:
        index = self.table.cursor_row
        for hunk in self.fd.hunks:
            if index == 0:
                self.notify("Choose a line in the hunk.", severity="warning")
                return
            if index <= len(hunk.lines):
                line = hunk.lines[index - 1]
                if line.kind is LineKind.META:
                    self.notify("Choose a file line.", severity="warning")
                    return
                self.app.request_host_links(
                    sha=self.comparison.target,
                    path=self.fd.path,
                    base=self.comparison.base,
                    commit_line=line,
                )
                return
            index -= 1 + len(hunk.lines)

    def _toggle(self, keys: set[tuple[int, int]]) -> None:
        if keys <= self.selected:
            self.selected -= keys
        else:
            self.selected |= keys
        for index, key in self.changes.items():
            if key in keys:
                self.table.update_cell_at(
                    Coordinate(index, 0), Text("*" if key in self.selected else "")
                )

    def action_pick_line(self) -> None:
        if key := self.changes.get(self.table.cursor_row):
            self._toggle({key})

    def action_hunk(self) -> None:
        start = 0
        for hi, hunk in enumerate(self.fd.hunks):
            start += len(hunk.lines) + 1
            if self.table.cursor_row < start:
                self._toggle({key for key in self.changes.values() if key[0] == hi})
                return

    def action_all(self) -> None:
        self._toggle(set(self.changes.values()))

    def _part(self) -> PatchPart:
        selected: dict[int, set[int]] = {}
        for hi, li in self.selected:
            selected.setdefault(hi, set()).add(li)
        text = selection_patch(self.fd, selected)
        text.encode()
        return PatchPart(
            self.comparison,
            self.fd.path,
            text,
            frozenset(self.selected),
            selection_patch(self.fd, selected, reverse=True),
            self.fd.is_new,
            self.fd.is_deleted,
            len(self.selected) == len(self.changes),
        )

    def action_copy(self) -> None:
        try:
            self.app.copy_to_clipboard(self._part().text)
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return
        self.notify("Copied selected patch")

    def action_save(self) -> None:
        try:
            self.app.custom_patch = self.app.custom_patch.add(self._part())
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return
        self.notify("Saved selection. Ctrl+X reviews the custom patch.")
        self.dismiss()


class PatchReview(ModalScreen[None]):
    if TYPE_CHECKING:
        app: LazysnakeApp

    DEFAULT_CSS = """
    PatchReview { align:center middle; }
    PatchReview Vertical { width:96%; height:94%; background:$surface; border:round $accent; }
    PatchReview RichLog { height:1fr; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Close"),
        ("y", "copy", "Copy"),
        ("x", "reset", "Reset"),
        ("a", "apply(False)", "Apply"),
        ("r", "apply(True)", "Reverse"),
        ("i", "rewrite('index')", "Move to index"),
        ("d", "rewrite('delete')", "Remove from history"),
        ("m", "rewrite('move')", "Move to selected commit"),
        ("b", "rewrite('before')", "New commit before"),
        ("n", "rewrite('after')", "New commit after"),
    ]

    def __init__(self, selection: CustomPatch) -> None:
        super().__init__()
        self.selection = selection
        self.patch = selection.build()

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_title = f"Custom patch · {len(self.patch.paths)} files"
            yield RichLog(auto_scroll=False, wrap=False)
            yield Label(
                "a apply · r reverse · y copy · x reset · Esc back\n"
                "i to index · d delete · m to commit · b/n new before/after"
            )

    def on_mount(self) -> None:
        view = self.query_one(RichLog)
        view.write(Text(self.patch.text), shrink=False)
        view.focus()

    def action_copy(self) -> None:
        self.app.copy_to_clipboard(self.patch.text)
        self.notify("Copied custom patch")

    def action_reset(self) -> None:
        self.app.custom_patch = CustomPatch()
        self.dismiss()

    def action_apply(self, reverse: bool) -> None:
        snapshot = self.app.snapshot
        patch = self.selection.build(reverse=reverse)
        removals = sum(
            p.whole and (p.is_new if reverse else p.is_deleted) for p in self.selection.parts
        )

        def submit() -> None:
            self.app.apply_custom_patch(patch, snapshot, reverse)
            self.dismiss()

        verb = "Reverse" if reverse else "Apply"
        self.app.confirm(
            f"{verb} the reviewed patch to {len(self.patch.paths)} clean working files? "
            "The index stays unchanged."
            + (f" Create {len(patch.additions)} missing file(s)." if patch.additions else "")
            + (f" Delete {removals} entire file(s)." if removals else ""),
            submit,
        )

    def action_rewrite(self, mode: str) -> None:
        from lazysnake.ui.modals import InputScreen

        if mode in ("before", "after"):
            self.app.push_screen(
                InputScreen(f"New commit {mode} the source"),
                lambda message: self.review_move(mode, message) if message else None,
            )
        else:
            self.review_move(mode, "")

    @work(exclusive=True, group="review-patch-move")
    async def review_move(self, mode: str, message: str) -> None:
        from lazysnake.git.patch_move import PatchMove

        app = self.app
        patch = self.selection
        item = app.commits_panel.selected_item
        destination = item.commit.sha if mode == "move" and item else ""
        snapshot = app.snapshot
        try:
            async with app._git_lock:
                edit = await PatchMove.review(
                    app.git,
                    snapshot,
                    patch.parts[0].comparison,
                    self.patch,
                    patch.build(reverse=True),
                    mode,
                    destination,
                    message,
                )
                removal = await edit.removal(app.git) if mode == "delete" else None
        except (GitError, ValueError) as err:
            self.notify(str(err), severity="warning")
            return
        if app.screen is not self or app.custom_patch != patch:
            return

        def apply() -> None:
            self.dismiss()
            if removal:
                app.apply_replacement(removal)
            else:
                app.run_worker(_publish(app, edit, patch), exclusive=True, group="action")

        app.confirm(
            f"{edit.description}?\nSource {edit.source[:12]} · {len(edit.patch.paths)} file(s)\n"
            f"Rewrite {len(edit.plan.order)} commit(s) on {edit.plan.branch} "
            f"from tip {edit.plan.tip[:12]}. Existing signatures will change."
            + (" Later commits may conflict." if removal else ""),
            apply,
        )


async def _publish(app: LazysnakeApp, edit: PatchMove, patch: CustomPatch) -> None:
    try:
        async with app._git_lock:
            tip = await edit.build(app.git)
    except GitError as err:
        app.notify(str(err), severity="error")
        return
    ok = await app.mutate(
        "move patch",
        "update-ref",
        "--no-deref",
        "-m",
        "lazysnake: move custom patch",
        f"refs/heads/{edit.plan.branch}",
        tip,
        edit.plan.tip,
        prepare=lambda: edit.plan.check(app.git),
        success=f"Moved patch from {edit.source[:12]}",
        refresh_on_error=True,
    )
    if ok and app.custom_patch == patch:
        app.custom_patch = CustomPatch()
