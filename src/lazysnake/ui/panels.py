"""Left-column context panels, the main diff view, and the command log."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Self, TypeVar

from rich.cells import cell_len
from rich.markup import escape
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.binding import BindingType
from textual.geometry import Region, Size
from textual.reactive import Reactive, reactive
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import ListItem, ListView, RichLog, Static

from lazysnake.git.branch import Branch
from lazysnake.git.diff import FileDiff, LineKind, PatchLine
from lazysnake.git.log import GraphCommit
from lazysnake.git.models import FileEntry, RepoSnapshot
from lazysnake.git.stash import StashEntry
from lazysnake.git.tags import Tag
from lazysnake.keymap import Keymap, bind
from lazysnake.ui.diff_render import UntrackedPreview, append_patch_line
from lazysnake.ui.file_tree import (
    FILTERS,
    STAGED,
    Directory,
    FileFilter,
    FileRow,
    FolderKey,
    file_group,
    groups,
    parents,
    tree_rows,
)
from lazysnake.ui.paged import PagedList, PageHeading, PageNavigation, RangeList

if TYPE_CHECKING:
    from lazysnake.git.history import FileRevision
    from lazysnake.ui.app import LazysnakeApp
    from lazysnake.ui.diff_tools import ChangedPath

DEFAULT_KEYMAP = Keymap.defaults()

STAGED_STYLE = "rgb(63,185,80)"  # green
UNSTAGED_STYLE = "rgb(227,179,65)"  # yellow
UNTRACKED_STYLE = "rgb(248,113,113)"  # red

CONFLICT_STYLE = "bold red"

PANEL_BORDER = "round $panel"
PANEL_BORDER_FOCUS = "round $accent"
MAX_DIFF_ROWS = 2000


class _TextItem(ListItem):
    """Render a row directly to avoid mounting a second widget for every line."""

    DEFAULT_CSS = "_TextItem { text-wrap: nowrap; text-overflow: clip; }"

    def __init__(self, text: Text) -> None:
        super().__init__()
        self._set_text(text)

    def _set_text(self, text: Text) -> None:
        # Auto width is capped at the viewport by ListView. Measure the
        # longest physical line so the whole label is reachable with H/L.
        text.expand_tabs()
        self.styles.width = max(map(cell_len, text.plain.split("\n")))
        self._text = text

    def render(self) -> Text:
        return self._text


class FileItem(_TextItem):
    """A file row; ``staged_view`` says which side of the index it represents."""

    def __init__(self, entry: FileEntry, *, staged_view: bool, tree: bool = False) -> None:
        self.entry = entry
        self.staged_view = staged_view
        super().__init__(self._label(tree))

    changed_at = 0.0

    def on_click(self, event: events.Click) -> None:
        # A click can be waiting in this row's queue when End reuses it.
        if event.time < self.changed_at:
            event.stop()
            event.prevent_default()

    def _label(self, tree: bool) -> Text:
        entry, staged_view = self.entry, self.staged_view
        code = entry.display
        if staged_view:
            code = f"{code[0]} "
        elif entry.staged:
            code = f" {code[1]}"
        style = (
            STAGED_STYLE
            if staged_view
            else (UNTRACKED_STYLE if entry.untracked else UNSTAGED_STYLE)
        )
        if entry.unmerged:
            style = CONFLICT_STYLE
        path = entry.path.rstrip("/")
        name = path.rpartition("/")[2] if tree else entry.path
        if entry.orig_path is not None:
            name = f"{entry.orig_path} → {name}"
        indent = "  " * path.count("/") if tree else ""
        return Text.assemble((f"{indent}{code:<2} ", style), (name, style))

    def update_status(self, entry: FileEntry, staged: bool) -> None:
        if self.entry == entry and self.staged_view == staged:
            return
        # Use the same clock as Textual's queued events on every platform.
        self.changed_at = events.Event().time
        self.entry, self.staged_view = entry, staged
        self._set_text(self._label(False))
        self.refresh()

    @property
    def key(self) -> tuple[str, bool]:
        return (self.entry.path, self.staged_view)


@bind("files", DEFAULT_KEYMAP)
class FilesPanel(PagedList[FileRow]):
    """Panel 1: staged and unstaged files, lazygit style."""

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        *PagedList.PAN_ACTIONS,
        ("toggle_stage", "stage/unstage"),
        ("toggle_stage_all", "stage all"),
        ("mark_file", "mark file"),
        ("mark_range", "start / finish file range"),
        ("range_down", "extend file range down"),
        ("range_up", "extend file range up"),
        ("filter_status", "filter by status"),
        ("jump_file", "jump to a changed path"),
        ("difftool", "open external diff tool"),
        ("clear_marks", "clear marked files"),
        ("stash_files", "stash selected paths"),
        ("commit", "commit"),
        ("editor_commit", "commit in configured Git editor"),
        ("skip_hooks", "commit without pre-commit and commit-msg hooks"),
        ("fixup_base", "find base commit for staged fixup"),
        ("amend", "amend"),
        ("discard", "discard"),
        ("upstream_reset", "reset to tracked upstream"),
        ("worktree_reset", "reset working tree or index"),
        ("open_default", "open working file in default application"),
        ("stash", "stash"),
        ("stash_message", "stash w/ message"),
        ("stash_options", "stash options"),
        ("ignore", "ignore"),
        ("ignore_options", "ignore or exclude locally"),
        ("copy_path", "copy path"),
        ("copy_options", "copy name, path or diff"),
        ("open_editor", "open in editor"),
        ("resolve_ours", "keep ours"),
        ("resolve_theirs", "keep theirs"),
        ("resolve_union", "keep both"),
        ("enter_entry", "open diff / conflict / submodule or toggle folder"),
        ("toggle_tree", "toggle file tree"),
        ("collapse_all", "collapse all folders"),
        ("expand_all", "expand all folders"),
        ("tree_left", "collapse folder or go to parent"),
        ("tree_right", "expand folder or go to first child"),
        ("file_history", "file history"),
        ("blame", "blame"),
        ("filter", "filter"),
    ]

    def __init__(self) -> None:
        super().__init__(id="files-panel")
        self.marked: set[tuple[str, bool]] = set()
        self._range_start: int | None = None
        self._prior_marks: set[tuple[str, bool]] = set()
        self.status_filter = FILTERS[0]
        self.tree_mode = False
        self._collapsed: set[FolderKey] = set()
        self._filter_text: str | None = None
        self._filtered_collapsed: set[FolderKey] = set()
        self._flat_rows: list[FileRow | str] | None = None
        self._title = "1 Files"
        self.border_title = "1 Files"

    @property
    def selected_item(self) -> FileItem | None:
        return _selected(self, FileItem)

    @property
    def selected_directory(self) -> Directory | None:
        row = self.rows[self.position] if self.position is not None else None
        return row if isinstance(row, Directory) else None

    @property
    def _location(self) -> tuple[str, str] | None:
        if folder := self.selected_directory:
            return folder.key
        if item := self.selected_item:
            return file_group(item.entry, item.staged_view), item.entry.path
        return None

    @property
    def _folded(self) -> set[FolderKey]:
        return self._filtered_collapsed if self._filter_text else self._collapsed

    def render_item(self, row: FileRow) -> ListItem:
        if isinstance(row, Directory):
            indent = "  " * row.path.count("/")
            marker = "▸" if row.collapsed else "▾"
            label = f"{indent}{marker} {row.path.rpartition('/')[2]}/"
            return _TextItem(Text(label, style="bold cyan"))
        item = FileItem(row[0], staged_view=row[1], tree=self.tree_mode)
        item.set_class(item.key in self.marked, "marked")
        return item

    def row_key(self, row: FileRow) -> tuple[str, bool] | FolderKey:
        if isinstance(row, Directory):
            return row.key
        return row[0].path, row[1]

    def _load_page(self, target: int | None) -> None:
        """Reuse flat file rows across page turns and small status changes.

        Group headings stay disabled ListItems. Keep spare slots hidden on a
        short final page so going back doesn't mount the whole list again.
        A status refresh may keep unchanged file widgets in their original order.
        """
        if (
            target is None
            or self._flat_rows is not self.rows
            or self.tree_mode
            or len(self.children) != self.page_size
        ):
            # A short last page otherwise changes the width of every row.
            # Release that space when filtering down to a single page.
            self.styles.overflow_y = "scroll" if len(self.rows) > self.page_size else "auto"
            if target is None or not self._keep_unchanged_items(target):
                super()._load_page(target)
            # On a freshly shortened last page some old widgets may
            # still be awaiting removal. Never recycle those on a quick Home.
            partial = self.page_start > 0 and len(self.rows) - self.page_start < self.page_size
            self._flat_rows = None if self.tree_mode or partial else self.rows
        else:
            self.index = None
            self.page_start = target // self.page_size * self.page_size
            self._reuse_page(self.rows[self.page_start : self.page_start + self.page_size])
            self._page_subtitle()
            self.index = target - self.page_start
        self.call_after_refresh(self._reveal_cursor)

    def on_list_item__child_clicked(self, event: ListItem._ChildClicked) -> None:
        # The row may disappear or be reused while its click bubbles up.
        # ListView assumes a clicked item is still in the current page.
        item = event.item
        end = min(self.page_size, len(self.rows) - self.page_start)
        if (
            item not in self.children[:end]
            or not item.display
            or (isinstance(item, FileItem) and event.time < item.changed_at)
        ):
            event.stop()
            event.prevent_default()

    def _keep_unchanged_items(self, target: int) -> bool:
        """Keep file widgets for the same entry and side when the groups change."""
        if self.tree_mode or self._flat_rows is None or self._flat_rows is self.rows:
            return False
        start = target // self.page_size * self.page_size
        page = self.rows[start : start + self.page_size]
        old = self._flat_rows[self.page_start : self.page_start + self.page_size]
        if len(self.children) != len(old) or any(not c.display for c in self.children):
            return False

        available = {c.key: c for c in self.children if isinstance(c, FileItem)}
        keep: dict[int, FileItem] = {}
        for i, row in enumerate(page):
            if isinstance(row, tuple):
                match = available.pop((row[0].path, row[1]), None)
                if match and match.entry == row[0]:
                    keep[i] = match
        retained = set(keep.values())
        # A large replacement is cheaper to mount in one batch.
        if len(retained) < 2 or len(retained) * 2 < max(len(old), len(page)):
            return False
        if [c for c in self.children if c in retained] != list(keep.values()):
            return False

        # Remove asynchronously but make every cursor position point at
        # its new row immediately, even for the very next key in a burst.
        self.index = None
        self.page_start = start
        discarded = [c for c in self.children if c not in retained]
        for child in discarded:
            self.move_child(child, after=-1)
        for i, row in enumerate(page):
            if i not in keep:
                item = PageHeading(row) if isinstance(row, str) else self.render_item(row)
                self.mount(item, before=i if i < len(self.children) else None)
        if discarded:
            self.remove_children(discarded)
        self._page_subtitle()
        self.index = target - self.page_start
        return True

    def _reuse_page(self, page: list[FileRow | str]) -> None:
        headings = [child for child in self.children if isinstance(child, PageHeading)]
        for heading in headings:
            self.move_child(heading, after=-1)
        for i, row in enumerate(page):
            child = self.children[i]
            if isinstance(row, str):
                if headings:
                    title = headings.pop()
                    self.move_child(title, before=i)
                    title.set_title(row)
                    title.display = True
                else:
                    self.mount(PageHeading(row), before=i)
            elif isinstance(child, FileItem):
                assert isinstance(row, tuple)
                child.update_status(*row)
                child.set_class(child.key in self.marked, "marked")
                child.display = True
            else:
                self.mount(self.render_item(row), before=i)
        for child in self.children[len(page) :]:
            child.display = False
        if extra := self.children[self.page_size :]:
            self.remove_children(extra)

    def validate_index(self, index: int | None) -> int | None:
        index = super().validate_index(index)
        if index is not None and not self.children[index].display:
            return self.index
        return index

    def select_file(self, path: str, *, staged: bool, reveal: bool = True) -> bool:
        # An explicit jump (for example from grep) may cross a folded folder.
        if reveal and self.status_filter != FILTERS[0]:
            for entry in self.app.snapshot.files:
                if entry.path == path and (entry.staged if staged else entry.unstaged):
                    if not self.status_filter.includes(entry, staged):
                        self.status_filter = FILTERS[0]
                        self._rebuild()
                    break
        if self.tree_mode and self._folded:
            for entry in self.app.snapshot.files:
                if entry.path == path and (entry.staged if staged else entry.unstaged):
                    keys = set(parents(file_group(entry, staged), path))
                    if self._folded.intersection(keys):
                        self._folded.difference_update(keys)
                        self._rebuild()
                    break
        for position, row in enumerate(self.rows):
            if isinstance(row, tuple) and self.row_key(row) == (path, staged):
                self.select_position(position)
                return True
        return False

    def _update_file_rows(self, rows: list[FileRow | str]) -> bool:
        # When only status letters and group labels change, preserve the
        # mounted widgets, cursor and scroll position. A renamed, reordered,
        # paged or folded list still needs the normal keyed rebuild.
        if (
            self.tree_mode
            or not rows
            or len(rows) > self.page_size
            or not (len(rows) == len(self.rows) == len(self.children))
        ):
            return False
        updates: list[tuple[FileItem, FileEntry, bool]] = []
        headings: list[tuple[PageHeading, str]] = []
        for child, old, row in zip(self.children, self.rows, rows, strict=True):
            if isinstance(row, str) and isinstance(old, str) and isinstance(child, PageHeading):
                if old != row:
                    headings.append((child, row))
            elif (
                isinstance(row, tuple)
                and isinstance(old, tuple)
                and isinstance(child, FileItem)
                and child.entry.path == row[0].path
                and child.entry.orig_path == row[0].orig_path
            ):
                updates.append((child, *row))
            else:
                return False
        self.rows = self._flat_rows = rows
        for item, entry, staged in updates:
            item.update_status(entry, staged)
        for label, title in headings:
            label.set_title(title)
        return True

    def set_files(self, files: list[FileEntry], *, filter_text: str | None = None) -> None:
        previous = self.selected_item
        previous_key = previous.key if previous else None
        previous_entry = previous.entry if previous else None
        location = self._location if self.tree_mode else None
        changed_filter = filter_text != self._filter_text
        if changed_filter:
            self._filter_text = filter_text
            self._filtered_collapsed.clear()
        self._title = "1 Files · tree" if self.tree_mode else "1 Files"
        if self.status_filter != FILTERS[0]:
            self._title += f" · {self.status_filter.title}"
        if filter_text:
            self._title += f"  /{escape(filter_text)}/"

        rows: list[FileRow | str] = []
        for title, entries in groups(files, filter_text):
            if self.status_filter != FILTERS[0]:
                entries = [
                    entry
                    for entry in entries
                    if self.status_filter.includes(entry, title == STAGED)
                ]
            if entries:
                rows.append(title)
                if self.tree_mode:
                    rows.extend(tree_rows(title, entries, self._folded))
                else:
                    rows.extend((entry, title == STAGED) for entry in entries)
        # A filtered or folded mark must never stage a hidden file.
        if self.marked:
            self.marked.intersection_update(
                (row[0].path, row[1])
                for row in rows
                if isinstance(row, tuple) and not row[0].unmerged
            )
        if rows != self.rows:
            self._range_start = None
        filtered = filter_text or self.status_filter != FILTERS[0]
        if not self._update_file_rows(rows):
            self.set_rows(rows or ["(no matches)" if filtered else "(no changes)"])
        self._update_marks()
        if self.tree_mode and filter_text and changed_filter and self.selected_item is None:
            first = next((i for i, row in enumerate(rows) if isinstance(row, tuple)), None)
            if first is not None:
                self.select_position(first)
            return
        if location and self._folded:
            for key in parents(*location):
                if key in self._folded and self._select_folder(key):
                    return
        # Keep Space moving through the same group instead of immediately
        # offering to undo the file that just crossed the index.
        if (
            previous_key
            and previous_entry
            and (not self.selected_item or self.selected_item.key != previous_key)
        ):
            side = previous_key[1]
            candidates = [
                (i, row[0].path)
                for i, row in enumerate(rows)
                if isinstance(row, tuple) and row[1] == side and not row[0].unmerged
            ]
            if candidates and not previous_entry.unmerged:
                following = next(
                    (i for i, path in candidates if path >= previous_entry.path), candidates[-1][0]
                )
                self.select_position(following)
            elif not previous_entry.unmerged:
                self.select_file(previous_entry.path, staged=not side, reveal=False)

    def _rebuild(self) -> None:
        self.set_files(self.app.snapshot.files, filter_text=self._filter_text)

    def _select_folder(self, key: FolderKey) -> bool:
        for position, row in enumerate(self.rows):
            if isinstance(row, Directory) and row.key == key:
                self.select_position(position)
                return True
        return False

    def action_toggle_tree(self) -> None:
        directory = self.selected_directory
        self.tree_mode = not self.tree_mode
        if self.tree_mode and self._folded:
            for row in self.rows:
                if isinstance(row, tuple) and self.row_key(row) in self.marked:
                    self._folded.difference_update(parents(file_group(*row), row[0].path))
            if item := self.selected_item:
                group = file_group(item.entry, item.staged_view)
                self._folded.difference_update(parents(group, item.entry.path))
        self._rebuild()
        if directory:
            for pos, row in enumerate(self.rows):
                if (
                    isinstance(row, tuple)
                    and file_group(*row) == directory.group
                    and row[0].path.startswith(directory.path + "/")
                ):
                    self.select_position(pos)
                    break

    def action_collapse_all(self) -> None:
        self.tree_mode = True
        # Include descendants of already folded folders as well.
        for group, entries in groups(self.app.snapshot.files, self._filter_text):
            for entry in entries:
                self._folded.update(parents(group, entry.path))
        self._rebuild()

    def action_expand_all(self) -> None:
        self.tree_mode = True
        self._folded.clear()
        self._rebuild()

    def action_tree_left(self) -> None:
        if not self.tree_mode or not (location := self._location):
            return
        if (folder := self.selected_directory) and not folder.collapsed:
            self.action_enter_entry()
            return
        group, path = location
        self._select_folder((group, path.rstrip("/").rpartition("/")[0]))

    def action_tree_right(self) -> None:
        if folder := self.selected_directory:
            if folder.collapsed:
                self.action_enter_entry()
            else:
                self.action_cursor_down()

    def _update_marks(self) -> None:
        title = self._title
        if self._range_start is not None:
            title += " · range"
        if self.marked:
            verb = "unstage" if next(iter(self.marked))[1] else "stage"
            title += f" · {verb} {len(self.marked)} marked"
        # Even an identical border title repaints the entire ListView.
        # A stage often changes only the group heading and one file row.
        if self.border_title != title:
            self.border_title = title
        for item in self.children:
            if isinstance(item, FileItem):
                item.set_class(item.key in self.marked, "marked")

    def action_mark_file(self) -> None:
        item = self.selected_item
        if item is None or item.entry.unmerged:
            return
        if self.marked and item.staged_view != next(iter(self.marked))[1]:
            self.app.notify("Mark files on one side at a time. Esc clears marks.")
            return
        self._range_start = None
        self.marked.symmetric_difference_update({item.key})
        self._update_marks()

    def action_mark_range(self) -> None:
        if self._range_start is not None:
            self._range_start = None
            self._update_marks()
            return
        item = self.selected_item
        if not item or item.entry.unmerged or self.position is None:
            return
        if self.marked and item.staged_view != next(iter(self.marked))[1]:
            self.app.notify("Mark files on one side at a time. Esc clears marks.")
            return
        self._range_start = self.position
        self._prior_marks = self.marked.copy()
        self._extend_range()

    _moving = False
    _paint_pending = False
    _painted_item: ListItem | None = None

    def _select_from_key(self, position: int) -> None:
        # Only keyboard moves dispatch navigation separately. Mouse and
        # programmatic changes still need ListView's Highlighted message.
        self._moving = True
        try:
            self.select_position(position)
        finally:
            self._moving = False

    def _paint_cursor(self) -> None:
        self._paint_pending = False
        selected = self.highlighted_child
        if self._painted_item is not None and self._painted_item is not selected:
            self._painted_item.highlighted = False
        self._painted_item = selected
        if selected is not None and not selected.disabled:
            selected.highlighted = True
            self._reveal_cursor()

    def _reveal_cursor(self) -> None:
        # A deferred scroll to the first row visited on a new page can
        # otherwise push the final selection offscreen after a burst.
        if self.is_attached and (item := self.highlighted_child) is not None:
            self.scroll_to_widget(item, animate=False, immediate=True)

    def on_resize(self) -> None:
        # Compact mode can shrink the list around a stationary selection.
        # Keep horizontal panning on long file names intact.
        if self.has_focus and (item := self.highlighted_child) is not None:
            self.scroll_to_region(item.virtual_region, x_axis=False, animate=False, immediate=True)

    def watch_index(self, old_index: int | None, new_index: int | None) -> None:
        # ListView measures and scrolls to each highlighted widget. Keep
        # index, marks and commands synchronous but paint a burst once.
        if self._moving:
            if not self._paint_pending:
                self._paint_pending = True
                self.call_later(self._paint_cursor)
        else:
            self._paint_cursor()
            item = self.highlighted_child
            self.post_message(ListView.Highlighted(self, None if item and item.disabled else item))
        if self._range_start is not None and new_index is not None:
            self._extend_range()

    def _extend_range(self) -> None:
        anchor, cursor = self._range_start, self.position
        if anchor is None or cursor is None:
            return
        first = self.rows[anchor]
        if not isinstance(first, tuple):
            return
        # Page headings and folders have no pathspec. Never turn an
        # unstaged range into a mixed operation as the cursor crosses groups.
        self.marked = self._prior_marks.union(
            (row[0].path, row[1])
            for row in self.rows[min(anchor, cursor) : max(anchor, cursor) + 1]
            if isinstance(row, tuple) and row[1] == first[1] and not row[0].unmerged
        )
        self._update_marks()

    def _range_move(self, direction: int) -> None:
        if self._range_start is None:
            self.action_mark_range()
        if self._range_start is None or self.position is None:
            return
        cursor = self.position + direction
        while 0 <= cursor < len(self.rows):
            row = self.rows[cursor]
            if isinstance(row, tuple):
                if not row[0].unmerged and row[1] == next(iter(self.marked))[1]:
                    self.select_position(cursor)
                return
            cursor += direction

    def action_range_down(self) -> None:
        self._range_move(1)

    def action_range_up(self) -> None:
        self._range_move(-1)

    def action_clear_marks(self) -> None:
        self._range_start = None
        self._prior_marks.clear()
        self.marked.clear()
        self._update_marks()

    def _marked_entries(self) -> list[FileEntry]:
        return [
            row[0]
            for row in self.rows
            if isinstance(row, tuple) and self.row_key(row) in self.marked
        ]

    def action_toggle_stage(self) -> None:
        item = self.selected_item
        if item is None:
            return
        if self.marked:
            self.app.change_index(self._marked_entries(), staged=next(iter(self.marked))[1])
        else:
            self.app.toggle_stage(item.entry, staged_view=item.staged_view)

    def action_toggle_stage_all(self) -> None:
        if not self._filter_text and self.status_filter == FILTERS[0]:
            self.app.toggle_stage_all()
            return
        visible = [row for row in self.rows if isinstance(row, tuple)]
        if any(entry.unmerged for entry, _ in visible):
            self.app.notify("Resolve conflicts before staging all files.", severity="warning")
            return
        staged = all(side for _, side in visible)
        entries = [entry for entry, side in visible if side == staged]
        if entries:
            self.app.change_index(entries, staged=staged)

    def action_commit(self) -> None:
        self.app.request_commit()

    def _commit_flow(self, mode: str) -> None:
        from lazysnake.ui.commit_flow import request_commit_flow

        self.app.run_worker(
            request_commit_flow(self.app, mode), group="commit-review", exclusive=True
        )

    def action_editor_commit(self) -> None:
        self._commit_flow("editor")

    def action_skip_hooks(self) -> None:
        self._commit_flow("skip")

    def action_fixup_base(self) -> None:
        self._commit_flow("fixup")

    def action_amend(self) -> None:
        self.app.request_amend()

    def action_upstream_reset(self) -> None:
        from lazysnake.ui.file_options import request_file_reset

        request_file_reset(self.app, upstream=True)

    def action_worktree_reset(self) -> None:
        from lazysnake.ui.file_options import request_file_reset

        request_file_reset(self.app, upstream=False)

    def action_open_default(self) -> None:
        from lazysnake.ui.file_options import request_open

        if item := self.selected_item:
            request_open(self.app, item.entry.path)

    def action_discard(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_discard(item.entry, staged_view=item.staged_view)

    def action_stash_files(self) -> None:
        item = self.selected_item
        if item is not None and not item.entry.unmerged:
            entries = self._marked_entries() or [item.entry]
            self.app.request_stash_files(entries)

    def action_stash(self) -> None:
        self.app.stash_push()

    def action_stash_options(self) -> None:
        self.app.request_stash_options()

    def action_ignore_options(self) -> None:
        from lazysnake.ui.actions.application import ApplicationMenu, MenuChoice

        if not (item := self.selected_item):
            return
        # The row may be reused on another page before either modal returns.
        entry = item.entry
        if not entry.untracked:
            self.app.notify("Choose an untracked file.", severity="warning")
            return

        def choose(choice: MenuChoice | None) -> None:
            if choice and choice.key == "i":
                self.app.ignore_file(entry)
            elif choice:
                self.app.confirm(
                    f"Exclude {entry.path!r} in Git's info/exclude?\n"
                    "This affects all linked worktrees and is outside session undo.",
                    lambda: self.app.exclude_file(entry),
                )

        self.app.push_screen(
            ApplicationMenu(
                "Ignore or exclude",
                MenuChoice("i", "Add to .gitignore"),
                MenuChoice("e", "Add to local info/exclude"),
            ),
            choose,
        )

    def action_copy_options(self) -> None:
        from lazysnake.ui.actions.application import ApplicationMenu, MenuChoice

        if not (item := self.selected_item):
            return
        entry = item.entry
        options = [
            MenuChoice("n", "File name"),
            MenuChoice("p", "Relative path"),
            MenuChoice("P", "Absolute path"),
        ]
        targets: dict[str, tuple[FileEntry | None, bool]] = {}
        for key, extra, target in (("s", "w", entry), ("a", "W", None)):
            files = [target] if target else self.app.snapshot.files
            scope = "selected file" if target else "all files"
            if any(f.staged for f in files):
                targets[key] = (target, True)
                options.append(MenuChoice(key, f"Staged diff of {scope}"))
            if any(f.unstaged and not f.untracked and not f.unmerged for f in files):
                letter = extra if key in targets else key
                targets[letter] = (target, False)
                options.append(MenuChoice(letter, f"Unstaged diff of {scope}"))

        def choose(choice: MenuChoice | None) -> None:
            if not choice:
                return
            if choice.key in targets:
                self.app.copy_file_diff(*targets[choice.key])
                return
            path = self.app.git.repo_root / entry.path
            value = {"n": path.name, "p": entry.path, "P": str(path.absolute())}[choice.key]
            self.app.copy_to_clipboard(value)
            self.app.notify(f"Copied {choice.label.lower()}")

        self.app.push_screen(ApplicationMenu("Copy to clipboard", *options), choose)

    def action_resolve_ours(self) -> None:
        item = self.selected_item
        if item is not None and item.entry.unmerged:
            self.app.resolve_conflict(item.entry, "ours")

    def action_resolve_theirs(self) -> None:
        item = self.selected_item
        if item is not None and item.entry.unmerged:
            self.app.resolve_conflict(item.entry, "theirs")

    def action_ignore(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.ignore_file(item.entry)

    def action_copy_path(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.copy_to_clipboard(item.entry.path)
            self.app.notify(f"Copied path: {item.entry.path}")

    def action_open_editor(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.open_in_editor(item.entry.path)

    def action_stash_message(self) -> None:
        self.app.request_stash_with_message()

    def action_resolve_union(self) -> None:
        item = self.selected_item
        if item is not None and item.entry.unmerged:
            self.app.resolve_conflict_union(item.entry)

    def action_enter_entry(self) -> None:
        if folder := self.selected_directory:
            self._folded.symmetric_difference_update({folder.key})
            self._rebuild()
            return
        item = self.selected_item
        if item is not None:
            if item.entry.unmerged:
                self.app.resolve_conflicts(item.entry)
            elif item.entry.path in self.app.submodules:
                self.app.enter_if_submodule(item.entry)
            else:
                self.app.action_focus_diff()

    def action_file_history(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.show_file_history(item.entry.path)

    def action_blame(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.show_blame(item.entry.path)

    def action_filter(self) -> None:
        self.app.request_filter("files")

    def action_filter_status(self) -> None:
        from lazysnake.ui.diff_tools import StatusFilterScreen

        def select(choice: FileFilter | None) -> None:
            if choice is not None:
                self.status_filter = choice
                self._rebuild()
                self.app.refresh_main()

        self.app.push_screen(StatusFilterScreen(self.status_filter), select)

    def action_jump_file(self) -> None:
        from lazysnake.ui.diff_tools import ChangedPathScreen

        def jump(choice: ChangedPath | None) -> None:
            if not choice:
                return
            if self._filter_text and self._filter_text.casefold() not in choice.path.casefold():
                self.app.set_filter("files", None)
            if self.select_file(choice.path, staged=choice.staged):
                item = self.selected_item
                if item and not (item.entry.unmerged or item.entry.untracked):
                    self.app.action_focus_diff()
                else:
                    self.app.action_focus_panel("files")
            else:
                self.app.notify("Change no longer available. Refresh the files list.")

        self.app.push_screen(ChangedPathScreen(self.app.snapshot.files), jump)

    def action_difftool(self) -> None:
        item = self.selected_item
        if item and not (item.entry.unmerged or item.entry.untracked):
            self.app.request_difftool(item.entry.path, staged=item.staged_view)
        else:
            self.app.notify("Select a tracked change to compare.")


_SelectedT = TypeVar("_SelectedT", bound=ListItem)


def _selected(view: ListView, item_type: type[_SelectedT]) -> _SelectedT | None:
    item = view.highlighted_child
    return item if isinstance(item, item_type) else None


class BranchItem(_TextItem):
    def __init__(self, branch: Branch) -> None:
        self.branch = branch
        self.key = branch.name
        if branch.is_remote:
            text = Text.assemble(("  ", ""), (branch.name, "magenta"))
        elif branch.is_head:
            text = Text.assemble(("* ", "bold green"), (branch.name, "bold cyan"))
        else:
            text = Text.assemble(("  ", ""), (branch.name, "cyan"))
        if branch.upstream:
            text.append(Text(f"  →{branch.upstream}", style="dim"))
        if branch.track:
            style = "red" if branch.track == "gone" else "yellow"
            text.append(Text(f" ({branch.track})", style=style))
        super().__init__(text)


_Ref = TypeVar("_Ref", Branch, StashEntry, Tag)


class RefPanel(RangeList[_Ref]):
    """Keep filter state independent of the data replaced by each refresh."""

    def __init__(self, *, id: str, title: str) -> None:
        super().__init__(id=id)
        self.title_text = title
        self.border_title = title
        self.filter_text = ""
        self._all_rows: list[_Ref | str] = []

    def action_filter(self) -> None:
        from lazysnake.ui.modals import InputScreen

        self.app.push_screen(
            InputScreen("Filter by name or description (empty clears)", prefill=self.filter_text),
            self._filter,
        )

    def set_entries(self, rows: list[_Ref | str]) -> None:
        self._all_rows = rows
        self._filter(self.filter_text)

    def _filter(self, text: str | None) -> None:
        if text is None:
            return
        self.filter_text = text
        self.border_title = self.title_text + (f"  /{escape(text)}/" if text else "")
        if not text:
            self.set_rows(self._all_rows)
            return
        needle = text.casefold()
        rows: list[_Ref | str] = []
        header = ""
        for row in self._all_rows:
            if isinstance(row, str):
                header = row
                continue
            detail = row.upstream if isinstance(row, Branch) else row.subject
            if needle in row.name.casefold() or needle in detail.casefold():
                if header:
                    rows.append(header)
                    header = ""
                rows.append(row)
        self.set_rows(rows or ["(no matches)"])


@bind("branches", DEFAULT_KEYMAP)
class BranchesPanel(RefPanel[Branch]):
    """Panel 2: local and remote branches."""

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        *PagedList.PAN_ACTIONS,
        *RangeList.RANGE_ACTIONS,
        ("checkout", "checkout"),
        ("checkout_by_name", "checkout branch by name"),
        ("checkout_previous", "switch to previous branch"),
        ("force_checkout", "switch local branch and discard tracked edits"),
        ("git_flow", "Git Flow: start or finish a branch"),
        ("toggle_log_ref", "show or hide selected ref in commit graph"),
        ("move_to_branch", "move unpublished commits to a new branch"),
        ("rename", "rename local branch"),
        ("sort", "sort by name, newest or oldest"),
        ("clear_filter", "clear branch and remote filters"),
        ("ref_history", "browse branch commits"),
        ("new_tag", "tag selected tip"),
        ("new_worktree", "new worktree from selected tip"),
        ("reset", "reset current branch to selected tip"),
        ("bisect_bad", "bisect: mark branch tip bad"),
        ("bisect_good", "bisect: mark branch tip good"),
        ("difftool", "compare with HEAD in external diff tool"),
        ("tracking_options", "choose, clear, advance or reset to upstream"),
        ("new_branch", "new branch"),
        ("branch_from", "new branch from selected tip"),
        ("copy_branch", "copy branch name"),
        ("delete_branch", "delete"),
        ("force_delete_branch", "force delete"),
        ("merge_branch", "merge into current"),
        ("fast_forward", "fast-forward"),
        ("rebase_onto", "rebase onto"),
        ("set_upstream", "set upstream"),
        ("remotes", "manage remotes"),
        ("copy_review_url", "copy pull request or comparison link"),
        ("compare", "compare with HEAD"),
        ("filter", "filter"),
    ]

    def __init__(self) -> None:
        super().__init__(id="branches-panel", title="2 Branches")
        self.sort_order = 0
        self.remote_filter = ""
        self._sources: tuple[list[Branch], list[Branch]] = ([], [])

    @property
    def selected_item(self) -> BranchItem | None:
        return _selected(self, BranchItem)

    def render_item(self, row: Branch) -> BranchItem:
        return BranchItem(row)

    def row_key(self, row: Branch) -> tuple[str, bool]:
        return row.name, row.is_remote

    def set_branches(self, local: list[Branch], remote: list[Branch]) -> None:
        self._sources = (local, remote)
        self.title_text = "2 Branches"
        if self.remote_filter:
            local = []
            remote = [b for b in remote if b.name.startswith(self.remote_filter + "/")]
            self.title_text += f" · {escape(self.remote_filter)} (Esc clears)"
        if self.sort_order:
            direction = -1 if self.sort_order == 1 else 1
            self.title_text += " · newest" if direction < 0 else " · oldest"

            def order(branch: Branch) -> tuple[bool, int, str]:
                return not branch.is_head, direction * branch.timestamp, branch.name

            local = sorted(local, key=order)
            remote = sorted(remote, key=order)
        rows: list[Branch | str] = []
        if local:
            rows.append("Local")
            rows.extend(local)
        if remote:
            rows.append("Remotes")
            rows.extend(remote)
        self.set_entries(rows or ["(none)"])

    def filter_remote(self, name: str) -> None:
        self.remote_filter = name
        self.filter_text = ""
        self.set_branches(*self._sources)

    def action_clear_filter(self) -> None:
        self.filter_remote("")

    def action_sort(self) -> None:
        self.sort_order = (self.sort_order + 1) % 3
        self.set_branches(*self._sources)

    def action_checkout_by_name(self) -> None:
        self.app.request_checkout_by_name()

    def action_checkout_previous(self) -> None:
        self.app.checkout_by_name("-")

    def action_force_checkout(self) -> None:
        if item := self.selected_item:
            self.app.request_force_checkout(item.branch)

    def action_git_flow(self) -> None:
        item = self.selected_item
        self.app.request_git_flow(item.branch if item else None)

    def action_toggle_log_ref(self) -> None:
        if item := self.selected_item:
            self.app.toggle_log_ref(item.branch.ref)

    def action_move_to_branch(self) -> None:
        self.app.request_move_to_branch()

    def action_rename(self) -> None:
        if item := self.selected_item:
            self.app.request_rename_branch(item.branch)

    def action_ref_history(self) -> None:
        if item := self.selected_item:
            self.app.show_ref_history(item.branch.sha, item.branch.name)

    def action_new_tag(self) -> None:
        if item := self.selected_item:
            self.app.request_create_tag(item.branch.sha)

    def action_new_worktree(self) -> None:
        if item := self.selected_item:
            self.app.request_worktree(item.branch.sha)

    def action_reset(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_reset(item.branch.sha)

    def action_bisect_bad(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_bisect(item.branch.sha, "bad")

    def action_bisect_good(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_bisect(item.branch.sha, "good")

    def action_difftool(self) -> None:
        from lazysnake.git.comparison import Comparison

        if (head := self.app.snapshot.oid) and (item := self.selected_item):
            self.app.request_difftool(comparison=Comparison(head, item.branch.sha))
        else:
            self.notify("Choose a branch and make a commit first.", severity="warning")

    def action_tracking_options(self) -> None:
        if item := self.selected_item:
            self.app.request_tracking_options(item.branch)

    def action_checkout(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.checkout_branch(item.branch)

    def action_new_branch(self) -> None:
        self.app.request_create_branch()

    def action_branch_from(self) -> None:
        if item := self.selected_item:
            self.app.request_create_branch(item.branch.sha)

    def action_copy_branch(self) -> None:
        if self.copy_rows(lambda row: row.name):
            return
        if item := self.selected_item:
            self.app.copy_to_clipboard(item.branch.name)
            self.app.notify(f"Copied {item.branch.name}")

    def action_delete_branch(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_delete_branch(item.branch)

    def action_merge_branch(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.merge_branch(item.branch)

    def action_force_delete_branch(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_delete_branch(item.branch, force=True)

    def action_fast_forward(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.fast_forward_branch(item.branch)

    def action_rebase_onto(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_rebase_onto(item.branch)

    def action_set_upstream(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_set_upstream(item.branch)

    def action_remotes(self) -> None:
        self.app.manage_remotes()

    def action_copy_review_url(self) -> None:
        if item := self.selected_item:
            self.app.copy_review_url(item.branch)

    def action_compare(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.compare_branch(item.branch)


class CommitItem(_TextItem):
    def __init__(self, graph: GraphCommit, *, filtered: bool = False) -> None:
        self.commit = graph.commit
        self.key = graph.commit.sha
        lanes = graph.lanes.rstrip("\n") if graph.lanes else ""
        text = Text()
        if lanes:
            text.append(Text(lanes + " ", style="dim cyan"))
        text.append(Text(f"{graph.commit.short_sha} ", "yellow"))
        if filtered:
            text.append(Text("·", "magenta"))
            text.append(Text(f" {graph.commit.subject}", ""))
        else:
            text.append(Text(graph.commit.subject, ""))
        if graph.commit.refs:
            text.append(Text(f"  {graph.commit.refs}", style="bold cyan"))
        text.append(Text(f"\n      {graph.commit.author}, {graph.commit.when}", style="dim"))
        super().__init__(text)


@bind("commits", DEFAULT_KEYMAP)
class CommitsPanel(RangeList[GraphCommit]):
    """Panel 3: commit log with git-rendered graph lanes."""

    DEFAULT_CSS = "CommitsPanel CommitItem.marked { border-left: thick $accent; }"

    # Each entry takes at least two lines in a fraction of the sidebar.
    # Keep the full log searchable without mounting 128 lines on startup.
    page_size = 16

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        *PagedList.PAN_ACTIONS,
        *RangeList.RANGE_ACTIONS,
        ("checkout_commit", "checkout (detached)"),
        ("cherry_pick", "cherry-pick"),
        ("toggle_pick", "toggle commit in patch / cherry-pick list"),
        ("pick_branch", "mark commits unique to the current branch"),
        ("move_branch", "move unpublished commits from here to a new branch"),
        ("log_options", "log options (all branches, first parent, author, path)"),
        ("commit_details", "full commit message and copy attributes"),
        ("commit_difftool", "review external diff for commit"),
        ("copy_short_sha", "copy abbreviated SHA"),
        ("tag_commit", "tag commit"),
        ("worktree_from", "new worktree at commit"),
        ("fixup_parent", "fix up into parent (discard this message)"),
        ("fixup_message", "fix up into parent (keep this message)"),
        ("mark_rebase_base", "mark base for rebase --onto"),
        ("revert", "revert"),
        ("reword", "reword"),
        ("reword_editor", "reword in Git editor"),
        ("author", "set or reset author / add co-author"),
        ("fixup", "fixup commit"),
        ("amend_commit", "amend selected commit with staged changes"),
        ("autosquash", "autosquash fixups from here"),
        ("reset_to_commit", "reset to commit (soft, mixed or hard)"),
        ("drop_commit", "drop (rebase)"),
        ("squash_commit", "squash (rebase)"),
        ("move_up", "move up"),
        ("move_down", "move down"),
        ("copy_sha", "copy sha"),
        ("commit_files", "browse files"),
        ("branch_from", "new branch from commit"),
        ("apply_patch", "apply patch"),
        ("bisect_bad", "bisect: bad"),
        ("bisect_good", "bisect: good"),
        ("bisect_reset", "bisect reset"),
        ("todo_editor", "edit todo from here"),
        ("filter", "filter"),
        ("patch_mark", "mark patch range"),
        ("patch_apply", "apply patch range"),
        ("patch_cherry", "review, reorder and cherry-pick marked commits"),
        ("patch_clear", "clear patch"),
    ]

    def __init__(self) -> None:
        super().__init__(id="commits-panel")
        self.border_title = "3 Commits"
        self._base_title = "3 Commits"
        self._patch_suffix = ""
        self._filtered = False
        self.log_suffix = ""
        self.marked: set[str] = set()

    @property
    def patch_suffix(self) -> str:
        return self._patch_suffix

    @patch_suffix.setter
    def patch_suffix(self, value: str) -> None:
        if self._patch_suffix == value:
            return
        self._patch_suffix = value
        self.border_title = self._base_title + value

    @property
    def selected_item(self) -> CommitItem | None:
        return _selected(self, CommitItem)

    def render_item(self, row: GraphCommit) -> CommitItem:
        item = CommitItem(row, filtered=self._filtered)
        if row.commit.sha in self.marked:
            item.add_class("marked")
        return item

    def set_marked(self, shas: set[str]) -> None:
        if shas == self.marked:
            return
        self.marked = shas
        for child in self.children:
            if isinstance(child, CommitItem):
                child.set_class(child.commit.sha in shas, "marked")

    def row_key(self, row: GraphCommit) -> str:
        return row.commit.sha

    def set_commits(self, graph: list[GraphCommit], *, filter_text: str | None = None) -> None:
        needle = (filter_text or "").casefold()
        self._base_title = "3 Commits" + escape(self.log_suffix)
        if needle:
            self._base_title += f"  /{escape(filter_text or '')}/"
        self.border_title = self._base_title + self._patch_suffix
        rows: list[GraphCommit | str] = [
            g
            for g in graph
            if not needle
            or any(
                needle in value.casefold()
                for value in (g.commit.subject, g.commit.author, g.commit.sha, g.commit.refs)
            )
        ]
        # Follow the tip from row zero. Keep an older selected SHA when
        # new commits arrive while the user is reading further down.
        changed = bool(needle) != self._filtered or (
            not needle and self.position == 0 and self.rows[:1] != rows[:1]
        )
        self._filtered = bool(needle)
        empty = "(no matches)" if needle or self.log_suffix else "(no commits)"
        self.set_rows(rows or [empty], reset=changed)

    def action_toggle_pick(self) -> None:
        if item := self.selected_item:
            self.app.toggle_cherry_pick(item.commit)

    def action_pick_branch(self) -> None:
        self.app.select_branch_commits()

    def action_move_branch(self) -> None:
        if item := self.selected_item:
            self.app.request_move_to_branch(item.commit)

    def action_log_options(self) -> None:
        self.app.request_log_options()

    def action_commit_details(self) -> None:
        if item := self.selected_item:
            self.app.request_commit_details(item.commit)

    def action_copy_short_sha(self) -> None:
        if item := self.selected_item:
            self.app.copy_to_clipboard(item.commit.short_sha)
            self.app.notify(f"Copied {item.commit.short_sha}")

    def action_tag_commit(self) -> None:
        if item := self.selected_item:
            self.app.request_create_tag(item.commit.sha)

    def action_worktree_from(self) -> None:
        if item := self.selected_item:
            self.app.request_worktree(item.commit.sha)

    def action_fixup_parent(self) -> None:
        if item := self.selected_item:
            self.app.request_fixup_parent(item.commit)

    def action_fixup_message(self) -> None:
        if item := self.selected_item:
            self.app.request_fixup_parent(item.commit, keep_message=True)

    def action_mark_rebase_base(self) -> None:
        if item := self.selected_item:
            self.app.mark_rebase_base(item.commit)

    def action_cherry_pick(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.cherry_pick(item.commit)

    def action_revert(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_revert(item.commit)

    def action_drop_commit(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_drop_commit(item.commit)

    def action_squash_commit(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_squash_commit(item.commit)

    def action_checkout_commit(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_checkout_commit(item.commit)

    def action_commit_difftool(self) -> None:
        if item := self.selected_item:
            self.app.request_commit_difftool(item.commit)

    def action_author(self) -> None:
        if item := self.selected_item:
            self.app.request_author(item.commit)

    def action_reword_editor(self) -> None:
        if item := self.selected_item:
            self.app.request_reword_commit(item.commit, external=True)

    def action_reword(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_reword_commit(item.commit)

    def action_fixup(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.fixup_commit(item.commit)

    def action_amend_commit(self) -> None:
        if item := self.selected_item:
            self.app.request_history_action(item.commit, "amend")

    def action_autosquash(self) -> None:
        if item := self.selected_item:
            self.app.request_history_action(item.commit, "autosquash")

    def action_reset_to_commit(self) -> None:
        if item := self.selected_item:
            self.app.request_reset(item.commit)

    def action_move_up(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.move_commit(item.commit, "move-up")

    def action_move_down(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.move_commit(item.commit, "move-down")

    def action_copy_sha(self) -> None:
        if self.copy_rows(lambda row: row.commit.sha):
            return
        item = self.selected_item
        if item is not None:
            self.app.copy_to_clipboard(item.commit.sha)
            self.app.notify(f"Copied {item.commit.short_sha}")

    def action_commit_files(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.show_commit_files(item.commit)

    def action_branch_from(self) -> None:
        if item := self.selected_item:
            self.app.request_create_branch(item.commit.sha)

    def action_patch_mark(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.patch_mark(item.commit)

    def action_patch_apply(self) -> None:
        self.app.patch_apply()

    def action_patch_cherry(self) -> None:
        self.app.request_patch_cherry()

    def action_patch_clear(self) -> None:
        self.app.patch_clear()

    def action_apply_patch(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.apply_commit_patch(item.commit)

    def action_bisect_bad(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.bisect_mark(item.commit, "bad")

    def action_bisect_good(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.bisect_mark(item.commit, "good")

    def action_bisect_reset(self) -> None:
        self.app.request_bisect_reset()

    def action_todo_editor(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_todo_editor(item.commit)

    def action_filter(self) -> None:
        self.app.request_filter("commits")


class StashItem(_TextItem):
    def __init__(self, entry: StashEntry) -> None:
        self.entry = entry
        self.key = entry.index
        text = Text.assemble((f"{entry.name}: ", "magenta"), (entry.subject, "yellow"))
        super().__init__(text)


@bind("stash", DEFAULT_KEYMAP)
class StashPanel(RefPanel[StashEntry]):
    """Panel 4: stash entries."""

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        *PagedList.PAN_ACTIONS,
        *RangeList.RANGE_ACTIONS,
        ("apply_stash", "apply"),
        ("stash_files", "view files in stash"),
        ("copy_stash", "copy stash ref"),
        ("stash_worktree", "apply stash in new worktree"),
        ("apply_with_index", "apply and restore staged changes"),
        ("stash_staged", "stash staged changes only"),
        ("stash_keep_index", "stash all and keep staged changes"),
        ("branch_from_stash", "new branch from stash"),
        ("commit_stash_branch", "new branch with stash committed"),
        ("pop_stash", "pop"),
        ("drop_stash", "drop"),
        ("rename_stash", "rename stash"),
        ("filter", "filter"),
    ]

    def __init__(self) -> None:
        super().__init__(id="stash-panel", title="4 Stash")

    @property
    def selected_item(self) -> StashItem | None:
        return _selected(self, StashItem)

    def render_item(self, row: StashEntry) -> StashItem:
        return StashItem(row)

    def row_key(self, row: StashEntry) -> str:
        return row.sha

    def set_stash(self, entries: list[StashEntry]) -> None:
        self.set_entries([*entries] if entries else ["(empty)"])

    def action_apply_stash(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.apply_stash(item.entry)

    def action_rename_stash(self) -> None:
        if item := self.selected_item:
            self.app.request_rename_stash(item.entry)

    def action_stash_files(self) -> None:
        if item := self.selected_item:
            self.app.show_stash_files(item.entry)

    def action_copy_stash(self) -> None:
        if self.copy_rows(lambda row: row.name):
            return
        if item := self.selected_item:
            self.app.copy_to_clipboard(item.entry.name)
            self.app.notify(f"Copied {item.entry.name}")

    def action_stash_worktree(self) -> None:
        if item := self.selected_item:
            self.app.request_worktree(stash=item.entry)

    def action_apply_with_index(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_stash_restore(item.entry)

    def action_stash_staged(self) -> None:
        self.app.request_stash_push(staged_only=True)

    def action_stash_keep_index(self) -> None:
        self.app.request_stash_push(staged_only=False)

    def action_branch_from_stash(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_stash_restore(item.entry, branch=True)

    def action_commit_stash_branch(self) -> None:
        if item := self.selected_item:
            self.app.request_committed_stash(item.entry)

    def action_pop_stash(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.pop_stash(item.entry)

    def action_drop_stash(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_drop_stash(item.entry)


class TagItem(_TextItem):
    def __init__(self, tag: Tag) -> None:
        self.tag = tag
        self.key = tag.name
        text = Text.assemble((tag.name, "yellow"))
        if tag.when:
            text.append(Text(f"  {tag.when}", style="dim"))
        if tag.subject:
            text.append(Text(f"  {tag.subject}", style="dim"))
        super().__init__(text)


@bind("tags", DEFAULT_KEYMAP)
class TagsPanel(RefPanel[Tag]):
    """Panel 5: tags."""

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        *PagedList.PAN_ACTIONS,
        *RangeList.RANGE_ACTIONS,
        ("checkout_tag", "checkout (detached)"),
        ("push_tag", "push selected tag"),
        ("tag_history", "show commits at tag"),
        ("toggle_tag_log", "show or hide tag in log"),
        ("tag_worktree", "new worktree from tag"),
        ("tag_reset", "reset to tag"),
        ("tag_difftool", "external diff against tag"),
        ("tag_bad", "bisect: bad"),
        ("tag_good", "bisect: good"),
        ("new_tag", "new tag"),
        ("branch_from", "new branch from tag"),
        ("copy_tag", "copy tag name"),
        ("delete_tag", "delete"),
        ("compare", "compare with HEAD"),
        ("filter", "filter"),
    ]

    def __init__(self) -> None:
        super().__init__(id="tags-panel", title="5 Tags")

    @property
    def selected_item(self) -> TagItem | None:
        return _selected(self, TagItem)

    def render_item(self, row: Tag) -> TagItem:
        return TagItem(row)

    def row_key(self, row: Tag) -> str:
        return row.name

    def set_tags(self, tags: list[Tag]) -> None:
        self.set_entries([*tags] if tags else ["(none)"])

    def action_checkout_tag(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_checkout_tag(item.tag)

    def action_new_tag(self) -> None:
        self.app.request_create_tag()

    def action_push_tag(self) -> None:
        if item := self.selected_item:
            self.app.request_push_tag(item.tag)

    def action_tag_history(self) -> None:
        if item := self.selected_item:
            self.app.show_ref_history(item.tag.sha, item.tag.name)

    def action_toggle_tag_log(self) -> None:
        if item := self.selected_item:
            self.app.toggle_log_ref(f"refs/tags/{item.tag.name}")

    def action_tag_worktree(self) -> None:
        if item := self.selected_item:
            self.app.request_worktree(item.tag.sha)

    def action_tag_reset(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_reset(item.tag.sha)

    def action_tag_difftool(self) -> None:
        from lazysnake.git.comparison import Comparison

        item = self.selected_item
        if item and (head := self.app.snapshot.oid):
            self.app.request_difftool(comparison=Comparison(head, item.tag.sha))
        elif item:
            self.app.notify("Create a commit before comparing with HEAD.", severity="warning")

    def action_tag_bad(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_bisect(item.tag.sha, "bad")

    def action_tag_good(self) -> None:
        if item := self.selected_item:
            self.app.request_ref_bisect(item.tag.sha, "good")

    def action_branch_from(self) -> None:
        if item := self.selected_item:
            self.app.request_create_branch(item.tag.sha)

    def action_copy_tag(self) -> None:
        if self.copy_rows(lambda row: row.name):
            return
        if item := self.selected_item:
            self.app.copy_to_clipboard(item.tag.name)
            self.app.notify(f"Copied {item.tag.name}")

    def action_delete_tag(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.request_delete_tag(item.tag)

    def action_compare(self) -> None:
        item = self.selected_item
        if item is not None:
            self.app.compare_ref(item.tag.sha, item.tag.name)


class StatusBar(Static):
    """Branch/upstream summary at the top of the sidebar."""

    def __init__(self) -> None:
        super().__init__("", id="status-bar")
        self.border_title = "Status"

    def update_snapshot(self, snap: RepoSnapshot) -> None:
        branch = Text(snap.branch or "(unknown)", style="bold cyan")
        parts = [branch]
        if snap.upstream:
            parts.append(Text(f"  {snap.upstream}", style="dim"))
        if snap.ahead or snap.behind:
            parts.append(Text(f"  ↑{snap.ahead}", style="green"))
            parts.append(Text(f" ↓{snap.behind}", style="red"))
        if snap.in_conflict:
            parts.append(Text("  ⚠ merge conflict", style="bold red"))
        if snap.rebasing:
            parts.append(Text("  ⚑ REBASING", style="bold magenta"))
        if snap.merging:
            parts.append(Text("  ⚑ MERGING", style="bold magenta"))
        if snap.cherry_picking:
            parts.append(Text("  ⚑ CHERRY-PICK", style="bold magenta"))
        if snap.reverting:
            parts.append(Text("  ⚑ REVERTING", style="bold magenta"))
        if snap.bisecting:
            parts.append(Text("  ⚑ BISECTING", style="bold blue"))
        staged = len(snap.staged_files)
        unstaged = len(snap.unstaged_files)
        parts.append(Text(f"\n{staged} staged · {unstaged} unstaged", style="dim"))
        label = Text.assemble(*parts)
        previous = self.content
        if previous == label:
            return
        # Auto height changes only when the branch/operation line changes
        # or a count no longer fits on one line at the current width.
        layout = True
        if isinstance(previous, Text):
            old_header, _, old_counts = previous.plain.rpartition("\n")
            header, _, counts = label.plain.rpartition("\n")
            layout = (
                old_header != header or max(len(counts), len(old_counts)) > self.content_size.width
            )
        self.update(label, layout=layout)


def _size_preview(pane: ScrollView, size: Size) -> None:
    # With a fixed vertical scrollbar, changing a short line for many
    # short lines changes the range but no widget geometry.
    if (
        pane.is_mounted
        and pane.show_vertical_scrollbar
        and pane.styles.overflow_y == "scroll"
        and not pane.show_horizontal_scrollbar
        and pane.scroll_offset == (0, 0)
        and max(size.width, pane.virtual_size.width) <= pane.scrollable_content_region.width
    ):
        pane.set_reactive(ScrollView.virtual_size, size)
        bar = pane.vertical_scrollbar
        if max(size.height, bar.window_virtual_size) <= bar.window_size:
            # The fixed track has no thumb until the content overflows.
            # Keep its range accurate for a resize without repainting it.
            bar.set_reactive(type(bar).window_virtual_size, size.height)
        else:
            bar.window_virtual_size = size.height
    else:
        pane.virtual_size = size


@bind("preview", DEFAULT_KEYMAP)
class MainView(ScrollView, can_focus=True):
    """Right-hand pane: rendered text for non-diff views."""

    if TYPE_CHECKING:
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [("leave_preview", "back to list")]

    def action_leave_preview(self) -> None:
        self.app.panels[self.app.main_source].focus()

    def __init__(self) -> None:
        super().__init__(id="main-view")
        self.locations: dict[str, int] = {}
        self.border_title = "Main"
        self.file_key: tuple[str, bool, bool] | None = None
        self._rows: list[list[Segment]] | UntrackedPreview = []
        self._strips: dict[int, Strip] = {}
        self._paint: tuple[int, int, int, Style] | None = None

    def _strip(self, index: int) -> Strip:
        if index not in self._strips:
            self._strips[index] = Strip(self._rows[index])
        return self._strips[index]

    @property
    def lines(self) -> list[Strip]:
        return [self._strip(i) for i in range(len(self._rows))]

    def show(
        self, renderable: Text | UntrackedPreview, *, file_key: tuple[str, bool, bool] | None = None
    ) -> None:
        from lazysnake.ui.diff_render import preview_locations

        self.file_key = file_key

        # Preformatted previews never wrap. Keep physical lines and their
        # horizontal extent, allocating Textual strip caches only as needed.
        if isinstance(renderable, UntrackedPreview):
            self.locations = {}
            self._rows = renderable
            width = renderable.width
        else:
            self.locations = preview_locations(renderable)
            renderable.expand_tabs()
            if renderable.style:
                # Text.render omits the base style when there are no spans.
                renderable = Text.assemble(renderable, end=renderable.end)
            segments = renderable.render(self.app.console, end=renderable.end)
            self._rows = list(Segment.split_lines(segments))
            width = max((sum(seg.cell_length for seg in row) for row in self._rows), default=0)
        self._strips.clear()
        size = Size(width, len(self._rows))
        _size_preview(self, size)
        self.scroll_home(animate=False, immediate=True)
        self.refresh()

    def _paint_state(self) -> tuple[int, int, int, Style]:
        x, top = self.scroll_offset
        return x, top, self.scrollable_content_region.width, self.rich_style

    def render_lines(self, crop: Region) -> list[Strip]:
        # As in DiffView, share ancestor style resolution within one frame.
        self._paint = self._paint_state()
        try:
            return super().render_lines(crop)
        finally:
            self._paint = None

    def render_line(self, y: int) -> Strip:
        x, top, width, style = self._paint or self._paint_state()
        if top + y >= len(self._rows):
            return Strip.blank(width, style)
        return self._strip(top + y).crop_extend(x, x + width, style).apply_style(style)


@dataclass
class DiffRow:
    """One terminal line and its Git coordinates, independent of the widget tree."""

    text: Text
    row_kind: LineKind | str
    hunk_index: int
    line_index: int | None
    strip: Strip | None = None

    def render(self) -> Text:
        return self.text


@dataclass(frozen=True)
class DiffPosition:
    hunk: int
    line: int | None = None


@bind("diff", DEFAULT_KEYMAP)
class DiffView(PageNavigation[DiffPosition], ScrollView, can_focus=True):
    """Paint visible lines and keep Git coordinates separate from scrolling."""

    index = reactive[int | None](None, init=False)
    COMPONENT_CLASSES: ClassVar[set[str]] = {"diff--cursor", "diff--marked", "diff--selected"}
    BINDINGS: ClassVar[list[BindingType]] = [
        *PageNavigation.PAGE_BINDINGS,
        ("up", "cursor_up", "Up"),
        ("down", "cursor_down", "Down"),
    ]

    if TYPE_CHECKING:
        # Panels dispatch to the composed app's action methods; narrow the
        # widget-level `.app` property to that class for the checker.
        app: LazysnakeApp

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        ("stage_hunk", "stage selection"),
        ("toggle_unit", "toggle hunk / line mode"),
        ("stage_line", "stage line"),
        ("discard", "discard hunk or selection"),
        ("edit_hunk", "edit unstaged hunk"),
        ("external_hunk", "edit index hunk externally"),
        ("mark_lines", "select lines"),
        ("next_hunk", "next hunk"),
        ("previous_hunk", "previous hunk"),
        ("switch_side", "switch staged / unstaged"),
        ("next_file", "next file diff"),
        ("previous_file", "previous file diff"),
        ("find_text", "find text in this diff"),
        ("next_match", "next match"),
        ("previous_match", "previous match"),
        ("copy_lines", "copy line or selected text"),
        ("copy_path", "copy path"),
        ("jump_line", "go to file line"),
        ("jump_file", "jump to a changed path"),
        ("match_line", "find matching line on opposite side"),
        ("line_origin", "show origin of line"),
        ("open_default", "open working file in default application"),
        ("head_message", "show full HEAD commit message"),
        ("open_editor", "open file in editor"),
        ("difftool", "open external diff tool"),
        ("commit", "commit staged changes"),
        ("editor_commit", "commit in configured Git editor"),
        ("skip_hooks", "commit without pre-commit and commit-msg hooks"),
        ("fixup_base", "find base commit for staged fixup"),
        ("whole_file", "toggle whole-file context"),
        ("ignore_whitespace", "ignore whitespace (read-only preview)"),
        ("leave_diff", "clear / back"),
        ("scroll_left", "scroll left"),
        ("scroll_right", "scroll right"),
    ]

    def __init__(self) -> None:
        super().__init__(id="diff-view")
        self.page_rows: list[DiffRow] = []
        self._paint: tuple[int, int, int, Style, int, int] | None = None
        self.border_title = "Diff"
        self.current_fd: FileDiff | None = None
        self._rendered: FileDiff | None = None
        self.line_mode = False
        self.selection_anchor: int | None = None
        self._query = ""
        self._match_order: list[int] = []
        self._match_index = 0
        self._context_target: tuple[int, bool] | None = None
        self._origin: tuple[str, int, FileRevision] | None = None
        self._expanded = False
        self.reverse = False  # True when viewing the staged side (space unstages)

    @property
    def selected_row(self) -> DiffRow | None:
        if self.current_fd is None or self.index is None or self.index >= len(self.page_rows):
            return None
        row = self.page_rows[self.index]
        return row if row.hunk_index >= 0 else None

    _changing_title = False

    def _show_title(self, text: str) -> None:
        # Textual's title setter requests an immediate full-widget refresh.
        # Limit just that synchronous request, leaving pending damage intact.
        self._changing_title = True
        try:
            self.border_title = text
        finally:
            self._changing_title = False

    def refresh(
        self, *regions: Region, repaint: bool = True, layout: bool = False, recompose: bool = False
    ) -> Self:
        """A loading or staging title can change while the same rows stay visible."""
        if (
            self._changing_title
            and not regions
            and self.is_mounted
            and not layout
            and not recompose
        ):
            x, y = self.content_offset
            if y and self.outer_size.width:
                regions = (Region(-x, -y, self.outer_size.width, y),)
        return super().refresh(*regions, repaint=repaint, layout=layout, recompose=recompose)

    def invalidate(self, *, keep_rows: bool = False) -> None:
        """A page of coordinates is only meaningful with its original patch."""
        if self.selection_anchor is not None:
            self.action_mark_lines()
        self.selection_anchor = None
        self.current_fd = None
        self._origin = None
        self._context_target = None
        self._match_order.clear()
        # A whole-file stage often leaves identical hunks on the other
        # side. Keep the rendered page inert until Git verifies the new side.
        if keep_rows and self._rendered:
            self._show_title("Loading diff…")
            return
        self._rendered = None
        self.border_title = "Diff"
        self.set_rows(["Loading diff…"])

    def _row(self, row: DiffPosition | str) -> DiffRow:
        if isinstance(row, str):
            return DiffRow(Text(row, "dim bold"), "notice", -1, None)
        assert self._rendered is not None
        hunk = self._rendered.hunks[row.hunk]
        if row.line is None:
            return DiffRow(Text(hunk.raw_header, "bold cyan"), "hunk", row.hunk, None)
        line = hunk.lines[row.line]
        text = Text()
        append_patch_line(text, line, self.app.renderer, end="")
        if "\t" in text.plain:
            text.expand_tabs()
        return DiffRow(text, line.kind, row.hunk, row.line)

    def validate_index(self, index: int | None) -> int | None:
        if index is None or not self.page_rows:
            return None
        last = len(self.page_rows) - 1
        if self.page_rows[last].hunk_index < 0:
            last -= 1
        return max(0, min(index, last)) if last >= 0 else None

    def _load_page(self, target: int | None) -> None:
        start = self.page_start = (target or 0) // self.page_size * self.page_size
        previous_height = len(self.page_rows)
        self.page_rows = [self._row(row) for row in self.rows[start : start + self.page_size]]
        width = max((row.text.cell_len for row in self.page_rows), default=0)
        size = Size(width, len(self.page_rows))
        _size_preview(self, size)
        self._page_subtitle()
        self.index = target - start if target is not None else None
        self._reveal_cursor()
        # A shorter patch must erase the old tail. Scrolling and style
        # changes still invalidate the full viewport through ScrollView.
        self.refresh_lines(0, max(previous_height, len(self.page_rows)))

    def select_position(self, position: int) -> None:
        if position == self.position:
            # Home/End after wheel scrolling doesn't trigger watch_index.
            self._reveal_cursor()
        else:
            super().select_position(position)

    def _reveal_cursor(self) -> None:
        if self.index is None:
            return
        height = max(1, self.scrollable_content_region.height)
        top = max(self.index - height + 1, min(self.scroll_offset.y, self.index))
        self.scroll_to(y=top, animate=False, immediate=True, force=True)

    def on_resize(self) -> None:
        self._reveal_cursor()

    def on_click(self, event: events.Click) -> None:
        offset = event.get_content_offset(self)
        if offset is not None and self.current_fd:
            local = self.scroll_offset.y + offset.y
            if 0 <= local < len(self.page_rows):
                self.select_position(self.page_start + local)

    def _paint_state(self) -> tuple[int, int, int, Style, int, int]:
        x, top = self.scroll_offset
        first, last = self._bounds()
        return x, top, self.scrollable_content_region.width, self.rich_style, first, last

    def render_lines(self, crop: Region) -> list[Strip]:
        # Rich style resolution walks the ancestors. Share it across rows
        # only within this synchronous paint, never across theme or focus changes.
        self._paint = self._paint_state()
        try:
            return super().render_lines(crop)
        finally:
            self._paint = None

    def render_line(self, y: int) -> Strip:
        x, top, width, style, first, last = self._paint or self._paint_state()
        local = top + y
        if local >= len(self.page_rows):
            return Strip.blank(width, style)
        row = self.page_rows[local]
        if row.strip is None:
            row.strip = Strip(row.text.render(self.app.console, end=""), row.text.cell_len)
        marked = first <= self.page_start + local <= last
        if local == self.index:
            style += self.get_component_rich_style("diff--selected" if marked else "diff--cursor")
        elif marked:
            style += self.get_component_rich_style("diff--marked")
        return row.strip.crop_extend(x, x + width, style).apply_style(style)

    def redraw_page(self) -> None:
        self._load_page(self.position)
        self._paint_selection()

    def select_line(self, line_no: int, *, old: bool = False) -> bool:
        if self.current_fd is None:
            return False
        for pos, row in enumerate(self.rows):
            if isinstance(row, str) or row.line is None:
                continue
            line = self.current_fd.hunks[row.hunk].lines[row.line]
            if (line.old_no if old else line.new_no) == line_no:
                self.select_position(pos)
                return True
        return False

    def set_diff(self, fd: FileDiff, *, reverse: bool) -> None:
        expanded = self.app.diff_context == MAX_DIFF_ROWS
        if self.current_fd == fd and self.reverse == reverse and self._expanded == expanded:
            self._land_context()
            return
        self._expanded = expanded
        self._origin = None
        self._match_order.clear()
        marked = self.selection_anchor is not None
        self.selection_anchor = None
        previous = self._rendered
        self._rendered = self.current_fd = fd
        self.reverse = reverse
        if self.has_focus:
            self.app._show_shortcuts("diff")
        title = f"{escape(fd.path)}  (+{fd.additions} -{fd.deletions})"
        if reverse:
            title += "  · staged · Space unstages"
        if expanded:
            title += "  · whole file"
        self._show_title(title)
        if (
            previous is not None
            and previous.path == fd.path
            and previous.truncated == fd.truncated
            and previous.hunks == fd.hunks
        ):
            self.action_first_row()
            if marked:
                self._paint_selection()
            self._land_context()
            return
        expected = sum(1 + len(hunk.lines) for hunk in fd.hunks)
        truncated = fd.truncated or expected > MAX_DIFF_ROWS
        row_limit = MAX_DIFF_ROWS - int(truncated)
        rows: list[DiffPosition | str] = []
        for hi, hunk in enumerate(fd.hunks):
            if len(rows) + 1 + len(hunk.lines) > row_limit:
                truncated = True
                break
            rows.append(DiffPosition(hi))
            rows.extend(DiffPosition(hi, li) for li in range(len(hunk.lines)))
        if truncated:
            rows.append("Diff truncated; remaining hunks hidden")
        self.set_rows(rows, reset=True)
        self._land_context()

    def _land_context(self) -> None:
        if self._context_target:
            number, old = self._context_target
            self._context_target = None
            if not self.select_line(number, old=old):
                self.app.notify("Line outside the displayed diff.")

    def watch_index(self, old_index: int | None, new_index: int | None) -> None:
        self._reveal_cursor()
        if self.selection_anchor is not None and new_index is not None:
            self._paint_selection()

    def _paint_selection(self) -> None:
        self.refresh()
        if self.selection_anchor is not None:
            count = sum(map(len, self.selected_lines().values()))
            self.border_subtitle = f"{count} changes selected"
        else:
            self._page_subtitle()

    def _bounds(self) -> tuple[int, int]:
        if self.selection_anchor is None or self.position is None:
            return 0, -1
        return min(self.selection_anchor, self.position), max(self.selection_anchor, self.position)

    def selected_lines(self) -> dict[int, set[int]]:
        selected: dict[int, set[int]] = {}
        if self.current_fd is None:
            return selected
        start, end = self._bounds()
        for row in self.rows[start : end + 1]:
            if isinstance(row, str) or row.line is None:
                continue
            line = self.current_fd.hunks[row.hunk].lines[row.line]
            if line.kind in (LineKind.ADDITION, LineKind.DELETION):
                selected.setdefault(row.hunk, set()).add(row.line)
        return selected

    def action_mark_lines(self) -> None:
        if self.current_fd is None:
            return
        self._origin = None
        self.selection_anchor = self.position if self.selection_anchor is None else None
        self._paint_selection()

    def action_leave_diff(self) -> None:
        if self.selection_anchor is not None:
            self.action_mark_lines()
        else:
            self.app.action_focus_panel("files")

    def _jump_hunk(self, direction: int) -> None:
        if self.position is None:
            return
        pos = self.position + direction
        while 0 <= pos < len(self.rows):
            row = self.rows[pos]
            if isinstance(row, DiffPosition) and row.line is None:
                self.select_position(pos)
                return
            pos += direction

    def action_previous_hunk(self) -> None:
        self._jump_hunk(-1)

    def action_next_hunk(self) -> None:
        self._jump_hunk(1)

    def action_switch_side(self) -> None:
        files = self.app.files_panel
        item = files.selected_item
        if item and files.select_file(item.entry.path, staged=not item.staged_view):
            self.app.action_focus_diff()
        else:
            self.app.notify("No changes on the other side of this file.")

    def _move_file(self, direction: int) -> None:
        files = self.app.files_panel
        if files.position is None:
            return
        pos = files.position + direction
        while 0 <= pos < len(files.rows):
            row = files.rows[pos]
            if isinstance(row, tuple) and not (row[0].unmerged or row[0].untracked):
                files.select_position(pos)
                self.app.action_focus_diff()
                return
            pos += direction
        self.app.notify("No more tracked changes in this direction.")

    def action_next_file(self) -> None:
        self._move_file(1)

    def action_previous_file(self) -> None:
        self._move_file(-1)

    def action_find_text(self) -> None:
        from lazysnake.ui.modals import InputScreen

        def submit(value: str | None) -> None:
            if value is not None:
                self._query = value
                if value:
                    self._find(1)

        self.app.push_screen(InputScreen("Find in this diff", prefill=self._query), submit)

    def _find(self, direction: int) -> None:
        if not self._query:
            self.action_find_text()
            return
        if self.current_fd is None or self.position is None:
            return
        # Search the model, including rows outside the mounted page. Never
        # hide context or change the coordinates used to construct a patch.
        needle = self._query.casefold()
        for step in range(1, len(self.rows) + 1):
            pos = (self.position + direction * step) % len(self.rows)
            row = self.rows[pos]
            if isinstance(row, DiffPosition) and row.line is not None:
                line = self.current_fd.hunks[row.hunk].lines[row.line]
                if needle in line.content.casefold():
                    self.select_position(pos)
                    return
        self.app.notify("No match in the displayed diff.")

    def action_next_match(self) -> None:
        self._find(1)

    def action_previous_match(self) -> None:
        self._find(-1)

    @property
    def selected_line(self) -> PatchLine | None:
        row = self.selected_row
        if self.current_fd is None or row is None or row.line_index is None:
            return None
        return self.current_fd.hunks[row.hunk_index].lines[row.line_index]

    def action_copy_lines(self) -> None:
        if self.current_fd is None or self.position is None:
            return
        first, last = (
            self._bounds() if self.selection_anchor is not None else (self.position, self.position)
        )
        lines = []
        for row in self.rows[first : last + 1]:
            if isinstance(row, DiffPosition) and row.line is not None:
                line = self.current_fd.hunks[row.hunk].lines[row.line]
                if line.kind is not LineKind.META:
                    lines.append(line.content.removesuffix("\r"))
        if lines:
            self.app.copy_to_clipboard("\n".join(lines))
            self.app.notify(f"Copied {len(lines)} line(s)")
        else:
            self.app.notify("Select file text to copy.")

    def action_match_line(self) -> None:
        from lazysnake.ui.diff_tools import similar_rows

        line = self.selected_line
        if (
            self.current_fd is None
            or self.position is None
            or not line
            or line.kind not in (LineKind.ADDITION, LineKind.DELETION)
        ):
            self.app.notify("Select a + or - line.")
            return
        if not self._match_order or self._match_order[self._match_index] != self.position:
            rows = [
                (i, self.current_fd.hunks[row.hunk].lines[row.line])
                for i, row in enumerate(self.rows)
                if isinstance(row, DiffPosition) and row.line is not None
            ]
            target = next(i for i, (pos, _) in enumerate(rows) if pos == self.position)
            hits = similar_rows([value for _, value in rows], target)
            if not hits:
                self.app.notify("No opposite-side changes in this diff.")
                return
            self._match_order = [self.position] + [rows[i][0] for i in hits]
            self._match_index = 0
        self._match_index = (self._match_index + 1) % len(self._match_order)
        self.select_position(self._match_order[self._match_index])

    def action_jump_file(self) -> None:
        self.app.files_panel.action_jump_file()

    def action_jump_line(self) -> None:
        from lazysnake.ui.modals import InputScreen

        def jump(value: str | None) -> None:
            if not value:
                return
            old = value.startswith("-")
            digits = value.removeprefix("-")
            if not digits.isdecimal() or len(digits) > 10 or int(digits) < 1:
                self.app.notify("Enter a positive line number, or -N for the old side.")
                return
            if not self.select_line(int(digits), old=old):
                if self._expanded:
                    self.app.notify("Line outside the displayed diff.")
                    return
                self._context_target = (int(digits), old)
                self.app.toggle_full_context()

        self.app.push_screen(InputScreen("Go to line (N new / -N old)"), jump)

    def action_whole_file(self) -> None:
        if line := self.selected_line:
            if number := line.new_no or line.old_no:
                self._context_target = (number, line.new_no is None)
        self.app.toggle_full_context()

    def action_ignore_whitespace(self) -> None:
        if self.current_fd:
            self.app.preview_without_whitespace(self.current_fd.path, self.reverse)

    def open_origin(self, tip: str, entry: FileRevision) -> None:
        from lazysnake.ui.diff_tools import LineOriginScreen

        if self.position is not None:
            self._origin = (tip, self.position, entry)
            self.app.push_screen(LineOriginScreen(self.app.git, entry))

    def revisit_origin(self) -> bool:
        # Retain the committed coordinate separately from the cursor in
        # the index or working tree. Staged insertions can shift the latter.
        if self._origin is None:
            return False
        tip, position, entry = self._origin
        if tip != self.app.snapshot.oid or position != self.position:
            return False
        self.open_origin(tip, entry)
        return True

    def action_line_origin(self) -> None:
        from lazysnake.ui.diff_tools import origin_lines

        if not self.current_fd or self.position is None:
            return
        start, end = (
            self._bounds() if self.selection_anchor is not None else (self.position, self.position)
        )
        selected: dict[int, set[int]] = {}
        for row in self.rows[start : end + 1]:
            if isinstance(row, DiffPosition) and row.line is not None:
                selected.setdefault(row.hunk, set()).add(row.line)
        lines: dict[int, str] = {}
        for hunk, indices in selected.items():
            lines.update(origin_lines(self.current_fd.hunks[hunk].lines, indices))
        if lines:
            self.app.diff_line_origin(
                self.current_fd, self.reverse, lines, self.position, self.selection_anchor
            )
        else:
            self.app.notify("Choose an original or replaced line. New text has no commit.")

    def action_copy_path(self) -> None:
        self.app.files_panel.action_copy_path()

    def action_open_editor(self) -> None:
        self.app.files_panel.action_open_editor()

    def action_open_default(self) -> None:
        self.app.files_panel.action_open_default()

    def action_head_message(self) -> None:
        if tip := self.app.snapshot.oid:
            self.app.request_commit_details(tip)
        else:
            self.app.notify("This branch has no commits yet.")

    def action_difftool(self) -> None:
        self.app.files_panel.action_difftool()

    def action_commit(self) -> None:
        self.app.request_commit()

    def action_editor_commit(self) -> None:
        self.app.files_panel.action_editor_commit()

    def action_skip_hooks(self) -> None:
        self.app.files_panel.action_skip_hooks()

    def action_fixup_base(self) -> None:
        self.app.files_panel.action_fixup_base()

    def action_stage_hunk(self) -> None:
        self.app.stage_from_diff("line" if self.line_mode else "hunk")

    def action_toggle_unit(self) -> None:
        self.line_mode = not self.line_mode
        self.app._show_shortcuts("diff")
        self.app.notify("Line mode" if self.line_mode else "Hunk mode")

    def action_stage_line(self) -> None:
        self.app.stage_from_diff("line")

    def action_discard(self) -> None:
        self.app.request_discard_from_diff()

    def action_edit_hunk(self) -> None:
        self.app.edit_hunk()

    def action_external_hunk(self) -> None:
        self.app.edit_hunk(external=True)

    def action_scroll_left(self) -> None:
        self.scroll_relative(x=-24, animate=False)

    def action_scroll_right(self) -> None:
        self.scroll_relative(x=24, animate=False)


class CommandLog(RichLog):
    """Bottom pane: every git command lazysnake runs on your behalf."""

    _paint_style: Style | None = None

    def __init__(self) -> None:
        super().__init__(id="command-log", markup=False, highlight=False, wrap=True, max_lines=500)
        self.border_title = "Command log"

    @property
    def rich_style(self) -> Style:
        return self._paint_style if self._paint_style is not None else super().rich_style

    def render_lines(self, crop: Region) -> list[Strip]:
        # RichLog resolves the same ancestor styles for every line, even
        # blank ones. Share them for this synchronous paint only.
        self._paint_style = super().rich_style
        try:
            return super().render_lines(crop)
        finally:
            self._paint_style = None

    virtual_size = Reactive(Size(0, 0))

    def watch_virtual_size(self, old: Size, new: Size) -> None:
        # RichLog reserves a fixed vertical scrollbar. When appending
        # lines that fit the current width only its range can change.
        if (
            self.is_mounted
            and self.show_vertical_scrollbar
            and self.styles.overflow_y == "scroll"
            and not self.show_horizontal_scrollbar
            and new.height >= old.height
            and max(old.width, new.width) <= self.scrollable_content_region.width
        ):
            self.vertical_scrollbar.window_virtual_size = new.height
        else:
            self.refresh(layout=True)

    def write_command(self, command: str, *, ok: bool, detail: str = "") -> None:
        marker = Text("✓ " if ok else "✗ ", style="green" if ok else "red")
        line = Text.assemble(marker, (command, "" if ok else "bold red"))
        self.write(line)
        if detail:
            self.write(Text(detail, style="dim red"))

    def write_output(self, text: str, *, is_stderr: bool = False) -> None:
        """Live output line from a streaming command (remote push/pull etc.)."""
        self.write(Text(text, style="dim red" if is_stderr else "dim"))
