"""View the tracked and untracked trees of a stash by immutable object ID."""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual.binding import BindingType

from lazysnake.git.runner import Git
from lazysnake.git.stash import StashEntry
from lazysnake.ui.comparison import ComparisonScreen


class StashFilesScreen(ComparisonScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("u", "toggle_untracked", "Tracked / untracked"),
    ]

    def __init__(self, git: Git, entry: StashEntry, untracked: str | None) -> None:
        super().__init__(git, entry.sha, f"{entry.name} · tracked")
        self.stash_entry = entry
        self.untracked = untracked
        if untracked:
            self.hint = "u tracked / untracked   " + self.hint

    def action_toggle_untracked(self) -> None:
        if not self.untracked:
            self.notify("No untracked tree was saved in this stash.")
            return
        if self.marked:
            self.notify("Clear file marks before switching trees.", severity="warning")
            return
        tracked = self.target == self.untracked
        self.target = self.stash_entry.sha if tracked else self.untracked
        scope = "tracked" if tracked else "untracked"
        self.query_one("#history-box").border_title = Text(f"{self.stash_entry.name} · {scope}")
        self._load()
