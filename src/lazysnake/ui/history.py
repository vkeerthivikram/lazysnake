"""Tracked-file finder and read-only file history and blame views."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from itertools import islice
from typing import TYPE_CHECKING, ClassVar

from rich.style import Style
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widgets import DataTable, Input, Label, OptionList, RichLog

from lazysnake.git.diff import FileDiff, parse_diff
from lazysnake.git.history import (
    BLAME_PAGE,
    FileRevision,
    ReflogEntry,
    blame_lines,
    file_history,
    reflog,
    revision_patch,
    tracked_files,
)
from lazysnake.git.runner import Git, GitError
from lazysnake.keymap import list_tab_bindings
from lazysnake.ui.diff_render import MAX_RENDER_LINES, render_file_diffs

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp

MAX_RESULTS = 200


def display_text(value: str) -> str:
    """Escape unusual filenames only for display. Git still gets the raw path."""
    return (
        value.replace("\n", r"\n").replace("\r", r"\r").encode(errors="backslashreplace").decode()
    )


class TrackedFilesScreen(ModalScreen[None]):
    """Find any tracked file, including ones absent from the changes panel."""

    if TYPE_CHECKING:
        app: LazysnakeApp

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("ctrl+b", "open_blame", "Blame"),
        ("up", "move(-1)", "Previous"),
        ("down", "move(1)", "Next"),
    ]
    DEFAULT_CSS = """
    TrackedFilesScreen { align: center middle; }
    #tracked-box {
        width: 90%; height: 85%; background: $surface;
        padding: 0 1; border: round $accent;
    }
    #tracked-paths { height: 1fr; }
    """
    AUTO_FOCUS = "#tracked-query"

    def __init__(self, git: Git) -> None:
        super().__init__()
        self.git = git
        self.paths: list[str] = []
        self.matches: list[str] = []
        self.truncated = False
        self.search = Input(placeholder="Filter tracked paths…", id="tracked-query")
        self.options = OptionList(id="tracked-paths", markup=False)
        self.count = Label("Loading tracked files…")

    def compose(self) -> ComposeResult:
        with Vertical(id="tracked-box") as box:
            box.border_title = "Tracked files"
            yield self.search
            yield self.count
            yield self.options
            yield Label("↑↓ select   Enter history   Ctrl+B blame   Esc back")

    @work
    async def on_mount(self) -> None:
        try:
            self.paths, self.truncated = await tracked_files(self.git)
        except GitError as err:
            self.count.update(Text(str(err), "red"))
            return
        self._filter()

    def on_input_changed(self) -> None:
        if self.paths:
            self._filter()

    def _filter(self) -> None:
        needle = self.search.value.casefold()
        paths = (path for path in self.paths if needle in path.casefold())
        self.matches = list(islice(paths, MAX_RESULTS + 1))
        if len(self.matches) > MAX_RESULTS:
            self.matches.pop()
            label = f"First {MAX_RESULTS} matches · type more to narrow"
        else:
            label = f"{len(self.matches)} of {len(self.paths)} files"
        self.count.update(label + (" · index listing truncated" if self.truncated else ""))
        self.options.clear_options().add_options(Text(display_text(path)) for path in self.matches)
        if self.matches:
            self.options.highlighted = 0

    def action_move(self, delta: int) -> None:
        if self.matches:
            index = (self.options.highlighted or 0) + delta
            self.options.highlighted = max(0, min(len(self.matches) - 1, index))

    def on_option_list_option_selected(self) -> None:
        self.on_input_submitted()

    def on_input_submitted(self) -> None:
        if (index := self.options.highlighted) is not None:
            self.app.show_file_history(self.matches[index])

    def action_open_blame(self) -> None:
        if (index := self.options.highlighted) is not None:
            self.app.show_blame(self.matches[index])


class HistoryPatch(RichLog):
    """Highlight the selected blame line without rewriting the commit preview."""

    selected_row: int | None = None
    related: tuple[int, ...] = ()

    def render_line(self, y: int) -> Strip:
        strip = super().render_line(y)
        if (
            self.selected_row == y + self.scroll_offset.y
            or y + self.scroll_offset.y in self.related
        ):
            return strip.apply_style(Style(reverse=True))
        return strip

    def select_row(self, row: int | None, related: tuple[int, ...] = ()) -> None:
        self.related = related
        self.selected_row = row
        self.refresh()


class PatchScreen(ModalScreen[None]):
    """A virtualized table with an independent, read-only patch preview."""

    if TYPE_CHECKING:
        app: LazysnakeApp

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("alt+j", "jump_file", "Jump to file"),
        ("alt+i", "spaces", "Toggle whitespace"),
        ("alt+z", "range_toggle", "Toggle range"),
        ("shift+down", "range_step(1)", "Extend down"),
        ("shift+up", "range_step(-1)", "Extend up"),
    ]
    DEFAULT_CSS = """
    PatchScreen { align: center middle; }
    #history-box {
        width: 96%; height: 94%; background: $surface;
        border: round $accent; padding: 0 1;
    }
    #history-rows, #history-patch { height: 1fr; }
    #history-patch { border: round $panel; }
    #history-patch:focus { border: round $accent; }
    """

    def __init__(self, git: Git, title: str, hint: str) -> None:
        super().__init__()
        self.git = git
        self.heading = title
        self.hint = hint
        self.table = DataTable[Text](id="history-rows", cursor_type="row")
        self.locations: dict[str, int] = {}
        self.ignore_space: bool | None = None
        self.patch = HistoryPatch(id="history-patch", auto_scroll=False)
        self.info = Label("Loading…")
        self.range_start: int | None = None
        self.range_label = Label()
        self.range_label.display = False

    def compose(self) -> ComposeResult:
        with Vertical(id="history-box") as box:
            box.border_title = Text(self.heading)
            yield self.info
            yield self.range_label
            yield self.table
            yield self.patch
            yield Label(f"Tab diff   {self.hint}   Esc back", markup=False)

    def on_data_table_row_selected(self) -> None:
        self.patch.focus()

    @property
    def hide_whitespace(self) -> bool:
        return self.app.hide_whitespace if self.ignore_space is None else self.ignore_space

    def action_jump_file(self) -> None:
        from lazysnake.ui.diff_tools import jump_preview

        jump_preview(self.patch, self.locations)

    def action_spaces(self) -> None:
        self.ignore_space = not self.hide_whitespace
        self.notify("Ignoring whitespace" if self.hide_whitespace else "Showing whitespace")
        self.reload_preview()

    def reload_preview(self) -> None:
        raise NotImplementedError

    def selected_rows(self) -> range:
        cursor = self.table.cursor_row
        start = self.range_start if self.range_start is not None else cursor
        return range(min(cursor, start), max(cursor, start) + 1)

    def clear_range(self) -> None:
        self.range_start = None
        self.range_label.display = False

    def action_range_toggle(self) -> None:
        if self.range_start is not None:
            self.clear_range()
        elif self.table.has_focus and self.table.row_count:
            self.range_start = self.table.cursor_row
            self._range_caption()

    def action_range_step(self, step: int) -> None:
        if not self.table.has_focus or not self.table.row_count:
            return
        if self.range_start is None:
            self.range_start = self.table.cursor_row
        self.table.move_cursor(
            row=max(0, min(self.table.row_count - 1, self.table.cursor_row + step))
        )
        self._range_caption()

    @on(DataTable.RowHighlighted)
    def _range_caption(self) -> None:
        if self.range_start is not None:
            rows = self.selected_rows()
            self.range_label.update(f"Copy rows {rows.start + 1}-{rows.stop} · Alt+Z clear")
            self.range_label.display = True

    async def show_patch(self, raw: str, truncated: bool, *, max_files: int = 1) -> list[FileDiff]:
        files = await asyncio.to_thread(
            parse_diff,
            raw,
            max_files=max_files,
            max_rows=MAX_RENDER_LINES,
            truncated=truncated,
        )
        if not files:
            self.patch.write("No patch to show.")
            return []
        from lazysnake.ui.diff_render import preview_locations

        rendered = render_file_diffs(files, renderer=self.app.renderer)
        self.locations = preview_locations(rendered)
        self.patch.write(rendered, shrink=False)
        self.patch.scroll_home(animate=False)
        return files


class HistoryScreen(PatchScreen):
    BINDINGS: ClassVar[list[BindingType]] = [("y,Y", "copy_sha", "Copy SHA")]

    def __init__(self, git: Git, title: str, hint: str) -> None:
        super().__init__(git, title, f"y SHA   {hint}")
        self.entries: Sequence[FileRevision | ReflogEntry] = []
        self._preview_key: tuple[str | None, str | None] | None = None
        self._line_rows: dict[int, int] = {}

    def _set_rows(
        self, entries: Sequence[FileRevision | ReflogEntry], caption: str, left: str, right: str
    ) -> None:
        self.entries = entries
        self.info.update(Text(caption, style="dim"))
        self.clear_range()
        self.table.clear(columns=True)
        self.table.add_column(left, width=6 if left == "Line" else 10)
        self.table.add_column("Commit", width=8)
        self.table.add_column("Author", width=15)
        self.table.add_column(right)
        for row in entries:
            if isinstance(row, ReflogEntry):
                label, value = row.selector, row.action
            elif row.number is not None:
                label, value = str(row.number), row.content
            else:
                label, value = row.date, row.subject
            self.table.add_row(
                Text(label, "dim"),
                Text(row.sha[:8] if row.sha else "local", "yellow"),
                Text(display_text(row.author[:100]), "cyan"),
                Text(display_text(value[:4096])),
            )
        self.table.focus()
        self._select()

    @property
    def selected(self) -> FileRevision | ReflogEntry | None:
        index = self.table.cursor_row
        return self.entries[index] if 0 <= index < len(self.entries) else None

    def on_data_table_row_highlighted(self) -> None:
        self._select()

    def reload_preview(self) -> None:
        self._preview_key = None
        self._select()

    def _select(self) -> None:
        entry = self.selected
        if entry is None:
            return
        path = entry.path if isinstance(entry, FileRevision) else None
        # Adjacent blame lines usually share a commit. Reuse its preview.
        if (entry.sha, path) == self._preview_key:
            self._scroll_to_line()
            return
        self._preview_key = (entry.sha, path)
        self._line_rows.clear()
        self.patch.select_row(None)
        self.patch.clear()
        self.patch.border_title = Text(
            f"{entry.sha[:8] if entry.sha else 'local'} · {display_text(entry.subject[:200])}"
        )
        self._preview(entry)

    @work(exclusive=True, group="file-preview")
    async def _preview(self, entry: FileRevision | ReflogEntry) -> None:
        # Let repeated arrow presses settle before spawning a Git process.
        await asyncio.sleep(0.05)
        try:
            raw, truncated = await revision_patch(
                self.git, entry, ignore_space=self.hide_whitespace
            )
        except GitError as err:
            self.patch.write(Text(str(err), style="red"))
            return
        max_files = 1 if isinstance(entry, FileRevision) else MAX_RENDER_LINES
        files = await self.show_patch(raw, truncated, max_files=max_files)
        if not files:
            return
        if isinstance(entry, FileRevision) and entry.number is not None:
            # The blame line may have moved since the commit that introduced
            # it. Map that commit's line numbers back to the preview rows.
            offset = 1
            for hunk in files[0].hunks:
                offset += 1
                for line in hunk.lines:
                    number = line.old_no if entry.deleted else line.new_no
                    if number is not None:
                        self._line_rows[number] = offset
                    offset += 1
            self._scroll_to_line()

    def _scroll_to_line(self) -> None:
        entry = self.selected
        if isinstance(entry, FileRevision) and entry.original_number is not None:
            self.patch.border_subtitle = Text(f"{display_text(entry.path)}:{entry.original_number}")
            row = self._line_rows.get(entry.original_number)
            self.patch.select_row(
                row, tuple(self._line_rows[n] for n in entry.related if n in self._line_rows)
            )
            self.patch.scroll_to(y=max(0, (row or 0) - 2), animate=False)

    def action_copy_sha(self) -> None:
        entry = self.selected
        if entry is None:
            return
        if entry.sha is None:
            self.notify("This line has not been committed.")
            return
        shas = [self.entries[i].sha for i in self.selected_rows()]
        if None in shas:
            self.notify("Range includes an uncommitted line.", severity="warning")
            return
        self.app.copy_to_clipboard("\n".join(sha for sha in shas if sha))
        self.notify(f"Copied {len(shas)} commit IDs")


class FileHistoryScreen(HistoryScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("/", "find", "Find in current history page"),
        ("b", "blame_revision", "Blame revision"),
        ("[", "page(-1)", "Previous lines"),
        ("]", "page(1)", "Next lines"),
    ]

    def __init__(
        self,
        git: Git,
        path: str,
        *,
        blame: bool = False,
        revision: str | None = None,
        limit: int = 500,
    ) -> None:
        kind = "Blame" if blame else "File history"
        at = f" @ {revision[:8]}" if revision else ""
        hint = "[ ] page" if blame else "b blame at commit"
        super().__init__(git, f"{kind} · {display_text(path)}{at}", hint)
        self.path = path
        self.blame = blame
        self.revision = revision
        self.limit = limit
        self.more = False
        self.start = 1

    def on_mount(self) -> None:
        self._load(1)

    @work(exclusive=True, group="file-revisions")
    async def _load(self, start: int) -> None:
        self.info.update("Loading…")
        try:
            if self.blame:
                rows, self.more = await blame_lines(
                    self.git, self.path, revision=self.revision, start=start
                )
            else:
                rows, self.more = await file_history(
                    self.git, self.path, self.limit, revision=self.revision
                )
        except GitError as err:
            self.info.update(Text((err.stderr or str(err)).strip()[:300], "red"))
            return

        if not rows:
            message = "No lines to blame" if self.blame else "No commits found for this path"
            self.info.update(message + (" · output truncated" if self.more else ""))
            return

        self.start = start
        if self.blame:
            label = f"Lines {start}-{start + len(rows) - 1}" + (" · more → ]" if self.more else "")
            self._set_rows(rows, label, "Line", "Content")
        else:
            count = "1 commit" if len(rows) == 1 else f"{len(rows)} commits"
            label = count + (" · history truncated" if self.more else "")
            self._set_rows(rows, label, "Date", "Subject")

    def action_page(self, delta: int) -> None:
        if not self.blame or not self.entries:
            return
        if delta > 0 and self.more:
            self._load(self.start + len(self.entries))
        elif delta < 0 and self.start > 1:
            self._load(max(1, self.start - BLAME_PAGE))

    def action_find(self) -> None:
        from lazysnake.ui.modals import InputScreen

        def find(query: str | None) -> None:
            if not query:
                return
            needle = query.casefold()
            for offset in range(1, len(self.entries) + 1):
                i = (self.table.cursor_row + offset) % len(self.entries)
                entry = self.entries[i]
                if isinstance(entry, FileRevision) and any(
                    needle in value.casefold()
                    for value in (
                        entry.content,
                        entry.subject,
                        entry.author,
                        entry.sha or "",
                        entry.path,
                        entry.date,
                    )
                ):
                    self.table.move_cursor(row=i)
                    return
            self.notify("No match on this page.")

        self.app.push_screen(InputScreen("Find on current page"), find)

    def action_blame_revision(self) -> None:
        entry = self.selected
        if not self.blame and isinstance(entry, FileRevision):
            self.app.push_screen(
                FileHistoryScreen(self.git, entry.path, blame=True, revision=entry.sha)
            )


class ReflogScreen(HistoryScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        *list_tab_bindings("reflog"),
        ("n", "recover", "Create recovery branch"),
        ("alt+u", "tip_move(False)", "Undo branch tip"),
        ("alt+y", "tip_move(True)", "Redo branch tip"),
        ("/", "filter", "Filter reflog"),
        ("j", "move(1)", "Next entry"),
        ("k", "move(-1)", "Previous entry"),
        ("s,alt+s", "copy_short", "Copy short SHA"),
        ("a", "copy_action", "Copy reflog action"),
        ("m,i", "details", "Commit details"),
        ("h", "commits", "History from this commit"),
        ("alt+left", "jump(-1)", "Jump back"),
        ("alt+right", "jump(1)", "Jump forward"),
        ("D", "difftool", "External diff"),
        ("alt+o", "host_links", "Open commit on host"),
        ("M", "move_commits", "Move commits to branch"),
        ("space", "checkout", "Check out detached"),
        ("g", "reset", "Reset to this commit"),
        ("W,alt+w", "worktree", "New worktree"),
        ("C", "mark", "Mark for cherry-pick"),
        ("c", "paste", "Review cherry-pick"),
        ("ctrl+a", "mark_branch", "Mark current branch commits"),
        ("x", "clear_picks", "Clear marked commits"),
        ("B", "bisect('bad')", "Mark bad"),
        ("G", "bisect('good')", "Mark good"),
        ("V", "bisect_view", "Inspect bisect"),
    ]

    def __init__(self, git: Git, *, limit: int) -> None:
        from lazysnake.ui.row_history import RowHistory

        super().__init__(
            git,
            "HEAD reflog",
            "n recover   / filter   s short SHA   a action   m details   h history\n"
            "Space detach   g reset   W worktree   C mark   c pick   x clear   B/G bisect\n"
            "D difftool  Alt+O host  M move  Alt+←/→ jump  Alt+U/Y undo/redo branch tip",
        )
        self.limit = limit
        self._all: list[ReflogEntry] = []
        self._more = False
        self._query = ""
        self._visits = RowHistory()

    @work
    async def on_mount(self) -> None:
        try:
            self._all, self._more = await reflog(self.git, self.limit)
        except GitError as err:
            self.info.update(Text((err.stderr or str(err)).strip()[:300], "red"))
            return
        self._filter(self._query)

    def action_filter(self) -> None:
        from lazysnake.ui.modals import InputScreen

        self.app.push_screen(
            InputScreen(
                "Filter reflog by position, SHA, author, action or subject", prefill=self._query
            ),
            self._filter,
        )

    def _filter(self, value: str | None) -> None:
        if value is None:
            return
        self._visits.clear()
        self._query = value
        needle = value.casefold()
        rows = [
            row
            for row in self._all
            if not needle
            or any(
                needle in field.casefold()
                for field in (row.selector, row.sha, row.author, row.action, row.subject)
            )
        ]
        count = "1 entry" if len(rows) == 1 else f"{len(rows)} entries"
        label = count + (" · reflog truncated" if self._more else "")
        if value:
            label += f" · /{value}"
        if not rows:
            self.workers.cancel_group(self, "file-preview")
            self._preview_key = None
            self.patch.clear()
            self.patch.border_title = ""
        self._set_rows(rows, label, "Position", "Action")

    @property
    def selected(self) -> ReflogEntry | None:
        entry = super().selected
        return entry if isinstance(entry, ReflogEntry) else None

    def action_move(self, delta: int) -> None:
        if self.entries:
            target = min(len(self.entries) - 1, max(0, self.table.cursor_row + delta))
            self.table.move_cursor(row=target)

    def _select(self) -> None:
        if self.selected:
            self._visits.visit(self.table.cursor_row)
        super()._select()

    def action_jump(self, delta: int) -> None:
        if self.selected:
            self._visits.visit(self.table.cursor_row)
        if (target := self._visits.jump(delta)) is not None:
            self.table.move_cursor(row=target)

    def action_copy_short(self) -> None:
        if entry := self.selected:
            self.app.copy_to_clipboard(entry.sha[:8])
            self.notify(f"Copied {entry.sha[:8]}")

    def action_copy_action(self) -> None:
        if entry := self.selected:
            self.app.copy_to_clipboard(entry.action)
            self.notify("Copied reflog action")

    def action_details(self) -> None:
        if entry := self.selected:
            self.app.request_commit_details(
                entry.sha, [(c.sha, c.subject) for c in self.entries if c.sha]
            )

    def action_commits(self) -> None:
        if entry := self.selected:
            self.app.show_ref_history(entry.sha, entry.selector)

    def on_data_table_row_selected(self) -> None:
        self.action_commits()

    def action_host_links(self) -> None:
        if entry := self.selected:
            self.app.request_host_links(sha=entry.sha)

    @work(exclusive=True, group="reflog-difftool")
    async def action_difftool(self) -> None:
        from lazysnake.git.comparison import compare

        if entry := self.selected:
            try:
                comparison = await compare(self.git, entry.sha)
            except GitError as err:
                self.notify(str(err), severity="warning")
                return
            if self.app.screen is self and entry == self.selected:
                self.app.request_difftool(comparison=comparison)

    def action_move_commits(self) -> None:
        if entry := self.selected:
            self.dismiss()
            self.app._resolve_commit(entry.sha, self.app.request_move_to_branch)

    def action_checkout(self) -> None:
        if entry := self.selected:
            self.dismiss()
            self.app._resolve_commit(entry.sha, self.app.request_checkout_commit)

    def action_reset(self) -> None:
        if entry := self.selected:
            self.dismiss()
            self.app.request_ref_reset(entry.sha)

    def action_worktree(self) -> None:
        if entry := self.selected:
            self.app.request_worktree(entry.sha)

    async def action_mark(self) -> None:
        if entry := self.selected:
            # Queue a following C or c behind this read. A second worker in
            # the same exclusive group could otherwise silently drop a pick.
            await self.app._resolve_commit(entry.sha, self.app.toggle_cherry_pick).wait()

    def action_mark_branch(self) -> None:
        self.app.select_branch_commits()

    def action_paste(self) -> None:
        self.app.request_patch_cherry()

    def action_clear_picks(self) -> None:
        self.app.patch_clear()

    def action_bisect(self, verdict: str) -> None:
        if entry := self.selected:
            self.dismiss()
            self.app.request_ref_bisect(entry.sha, verdict)

    def action_bisect_view(self) -> None:
        self.app.action_bisect_view()

    @work(exclusive=True, group="tip-review")
    async def action_tip_move(self, redo: bool) -> None:
        from lazysnake.git.reflog_move import TipMove

        snapshot = self.app.snapshot
        try:
            move = await TipMove.read(self.git, snapshot, redo=redo)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        if self.app.screen is not self:
            return

        def submit() -> None:
            self.app.run_worker(
                self.app.mutate(
                    move.message,
                    "update-ref",
                    "--no-deref",
                    "-m",
                    move.message,
                    move.ref,
                    move.new,
                    move.old,
                    checkpoint=False,
                    prepare=lambda: move.verify(self.git, snapshot),
                    success=f"Moved {snapshot.branch} to {move.new[:12]}",
                    refresh_on_error=True,
                ),
                exclusive=True,
                group="action",
            )
            self.dismiss()

        verb = "Redo" if redo else "Undo"
        self.app.confirm(
            f"{verb} latest branch tip change on {snapshot.branch!r}?\n"
            f"{move.old[:12]} → {move.new[:12]}\n"
            "Index and working files stay unchanged. Staged changes may look different. "
            "Use the branch reflog for the reverse operation.",
            submit,
        )

    def action_recover(self) -> None:
        if entry := self.selected:
            self.app.request_recovery_branch(entry.sha)
