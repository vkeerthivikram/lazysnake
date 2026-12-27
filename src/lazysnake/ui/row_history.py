"""Bounded navigation history for a fixed set of modal rows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RowHistory:
    """The owner resets this when switching files or changing filters."""

    rows: list[int] = field(default_factory=list)
    index: int = -1

    def clear(self) -> None:
        self.rows.clear()
        self.index = -1

    def visit(self, row: int) -> None:
        if self.rows and self.rows[self.index] == row:
            return
        del self.rows[self.index + 1 :]
        self.rows.append(row)
        del self.rows[:-100]
        self.index = len(self.rows) - 1

    def jump(self, direction: int) -> int | None:
        target = self.index + direction
        if 0 <= target < len(self.rows):
            self.index = target
            return self.rows[target]
        return None
