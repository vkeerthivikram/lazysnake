"""Keep just one page of Textual widgets alive, even for long histories."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, ClassVar, Generic, TypeVar

from rich.text import Text
from textual.binding import Binding, BindingType
from textual.widgets import ListItem, ListView

if TYPE_CHECKING:
    from textual.reactive import reactive
    from textual.widget import Widget as _Widget
else:
    # Textual inherits CSS from the first DOM base. The mixin must
    # leave that slot to the actual ListView or ScrollView.
    _Widget = object

T = TypeVar("T")
PAGE_SIZE = 64


class PageNavigation(Generic[T], _Widget):
    """Share page-local indices and absolute positions across lists and painted diffs."""

    if TYPE_CHECKING:
        index: reactive[int | None]

    page_size: ClassVar[int] = PAGE_SIZE
    PAGE_BINDINGS: ClassVar[list[BindingType]] = [
        Binding("home", "first_row", "First", show=False),
        Binding("end", "last_row", "Last", show=False),
        Binding("pageup", "page(-1)", "Page up", show=False),
        Binding("pagedown", "page(1)", "Page down", show=False),
    ]

    def __init__(self, *, id: str) -> None:
        super().__init__(id=id)
        self.rows: list[T | str] = []
        self.page_start = 0
        self.on_navigate: Callable[[], None] | None = None

    def _load_page(self, target: int | None) -> None:
        raise NotImplementedError

    def row_key(self, row: T) -> object:
        return row

    def selected_key(self) -> object | None:
        if self.position is None or self.position >= len(self.rows):
            return None
        row = self.rows[self.position]
        return self.row_key(row) if not isinstance(row, str) else None

    def select_key(self, key: object) -> bool:
        for position, row in enumerate(self.rows):
            if not isinstance(row, str) and self.row_key(row) == key:
                self.select_position(position)
                return True
        return False

    @property
    def position(self) -> int | None:
        return self.page_start + self.index if self.index is not None else None

    def set_rows(self, rows: list[T | str], *, reset: bool = False) -> None:
        if not reset and rows == self.rows:
            return
        key = None
        if not reset and self.position is not None:
            current = self.rows[self.position]
            if not isinstance(current, str):
                key = self.row_key(current)
        self.rows = rows
        target = None
        for i, row in enumerate(rows):
            if isinstance(row, str):
                continue
            if target is None:
                target = i
            if key is None or self.row_key(row) == key:
                target = i
                break
        self._load_page(target)

    def _page_subtitle(self) -> None:
        end = min(len(self.rows), self.page_start + self.page_size)
        subtitle = (
            f"{self.page_start + 1}-{end} of {len(self.rows)}"
            if len(self.rows) > self.page_size
            else ""
        )
        if self.border_subtitle != subtitle:
            self.border_subtitle = subtitle

    def select_position(self, position: int) -> None:
        if not 0 <= position < len(self.rows) or isinstance(self.rows[position], str):
            return
        if self.page_start <= position < self.page_start + self.page_size:
            self.index = position - self.page_start
        else:
            self._load_page(position)

    def _select_from_key(self, position: int) -> None:
        self.select_position(position)

    def _seek(self, start: int, step: int) -> None:
        while 0 <= start < len(self.rows):
            if not isinstance(self.rows[start], str):
                # Highlighted can arrive after several keys and a panel
                # switch. Dispatch keyboard moves once, on the current key.
                if self.on_navigate and self.has_focus:
                    with self.prevent(ListView.Highlighted):
                        self._select_from_key(start)
                    self.on_navigate()
                else:
                    self.select_position(start)
                return
            start += step

    def action_first_row(self) -> None:
        self._seek(0, 1)

    def action_last_row(self) -> None:
        self._seek(len(self.rows) - 1, -1)

    def action_page(self, direction: int) -> None:
        if self.position is None:
            return
        target = self.position + direction * max(1, self.content_size.height - 1)
        if target <= 0:
            self.action_first_row()
        elif target >= len(self.rows) - 1:
            self.action_last_row()
        else:
            self._seek(target, direction)

    def action_cursor_up(self) -> None:
        if self.position is not None:
            self._seek(self.position - 1, -1)

    def action_cursor_down(self) -> None:
        if self.position is not None:
            self._seek(self.position + 1, 1)


class PageHeading(ListItem):
    """A disabled, single-line group title that can repaint without a layout."""

    DEFAULT_CSS = "PageHeading { width: 100%; height: 1; text-wrap: nowrap; text-overflow: clip; }"

    def __init__(self, title: str) -> None:
        super().__init__(disabled=True)
        self._title = Text(title, style="dim bold")

    def set_title(self, title: str) -> None:
        self._title = Text(title, style="dim bold")
        self.refresh()

    def render(self) -> Text:
        return self._title


class PagedList(PageNavigation[T], ListView, can_focus=True, can_focus_children=False):
    """Keep the full model but mount widgets for only one page of list items."""

    BINDINGS: ClassVar[list[BindingType]] = PageNavigation.PAGE_BINDINGS

    PAN_ACTIONS: ClassVar[list[tuple[str, str]]] = [
        ("pan_left", "scroll list left"),
        ("pan_right", "scroll list right"),
    ]

    def action_pan_left(self) -> None:
        self.scroll_relative(x=-10, animate=False, immediate=True, force=True)

    def action_pan_right(self) -> None:
        self.scroll_relative(x=10, animate=False, immediate=True, force=True)

    def render_item(self, row: T) -> ListItem:
        raise NotImplementedError

    def _load_page(self, target: int | None) -> None:
        self.clear()
        self.page_start = (target or 0) // self.page_size * self.page_size
        end = min(len(self.rows), self.page_start + self.page_size)
        items = []
        for row in self.rows[self.page_start : end]:
            if isinstance(row, str):
                item: ListItem = PageHeading(row)
            else:
                item = self.render_item(row)
            items.append(item)
        if items:
            # ListView.clear() schedules removal. Until the next event loop
            # turn, appending would leave index 0 pointing at the old page
            # and send Highlighted for a different file. Mount the new page
            # in front so keyboard actions see the correct rows immediately.
            self.mount(*items, before=0 if self.children else None)
        self._page_subtitle()
        self.index = target - self.page_start if target is not None else None


class RangeList(PagedList[T]):
    """Keep the anchor in model coordinates. Never expand a mutation to a range."""

    RANGE_ACTIONS: ClassVar[list[tuple[str, str]]] = [
        ("toggle_range", "toggle range for copying"),
        ("range_down", "extend range down"),
        ("range_up", "extend range up"),
    ]
    RANGE_BINDINGS: ClassVar[list[BindingType]] = [
        ("alt+z", "toggle_range", "Range"),
        ("shift+down", "range_down", "Extend down"),
        ("shift+up", "range_up", "Extend up"),
    ]
    range_anchor: int | None = None

    def set_rows(self, rows: list[T | str], *, reset: bool = False) -> None:
        if reset or rows != self.rows:
            self.range_anchor = None
        super().set_rows(rows, reset=reset)

    def _load_page(self, target: int | None) -> None:
        super()._load_page(target)
        if self.range_anchor is not None:
            self._paint_range()

    def watch_index(self, old_index: int | None, new_index: int | None) -> None:
        super().watch_index(old_index, new_index)
        if self.range_anchor is not None:
            self._paint_range()

    def _paint_range(self) -> None:
        first, last = -1, -1
        if self.range_anchor is not None and self.position is not None:
            first, last = sorted((self.range_anchor, self.position))
        for i, child in enumerate(self.children, self.page_start):
            child.set_class(first <= i <= last and not child.disabled, "range-row")

    def action_toggle_range(self) -> None:
        self.range_anchor = self.position if self.range_anchor is None else None
        self._paint_range()

    def action_range_down(self) -> None:
        if self.range_anchor is None:
            self.action_toggle_range()
        self.action_cursor_down()

    def action_range_up(self) -> None:
        if self.range_anchor is None:
            self.action_toggle_range()
        self.action_cursor_up()

    def copy_rows(self, value: Callable[[T], str]) -> bool:
        if self.position is None or self.range_anchor is None:
            return False
        first, last = sorted((self.range_anchor, self.position))
        values = [value(row) for row in self.rows[first : last + 1] if not isinstance(row, str)]
        self.app.copy_to_clipboard("\n".join(values))
        self.notify(f"Copied {len(values)} rows")
        return True
