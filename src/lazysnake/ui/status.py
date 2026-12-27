"""Repository summary and explicit actions for the status panel."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, ClassVar

from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.screen import ModalScreen
from textual.widgets import Static

from lazysnake import __version__

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


def latest_release() -> str:
    from urllib.error import HTTPError
    from urllib.request import urlopen

    url = "https://api.github.com/repos/vkeerthivikram/lazysnake/releases/latest"
    try:
        with urlopen(url, timeout=8) as response:
            tag = json.loads(response.read(65536))["tag_name"]
    except HTTPError as err:
        if err.code == 404:
            return "No published release found"
        raise
    if not isinstance(tag, str) or not tag.isprintable() or not tag:
        raise ValueError
    return "Up to date" if tag.removeprefix("v") == __version__ else f"Latest release {tag[:64]}"


class StatusScreen(ModalScreen[None]):
    if TYPE_CHECKING:
        app: LazysnakeApp

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Close"),
        ("0", "preview", "Focus main view"),
        ("enter", "recent", "Recent repositories"),
        ("e", "config", "Edit configuration"),
        ("u", "check_version", "Check GitHub for releases"),
        ("a,vertical_line", "scope(1)", "Next log scope"),
        ("A,backslash", "scope(-1)", "Previous log scope"),
    ]
    DEFAULT_CSS = """
    StatusScreen { align: center middle; }
    StatusScreen > Static {
        width: 76; max-width: 96%; height: auto; max-height: 98%;
        border: round $accent; background: $surface; padding: 1 2;
    }
    """
    version_info = ""

    def compose(self) -> ComposeResult:
        box = Static(markup=False)
        box.border_title = "Repository status"
        yield box

    def on_mount(self) -> None:
        self._summary()

    def _summary(self) -> None:
        snap = self.app.snapshot
        opts = self.app.log_options
        scope = "Local and remote branches" if opts.branches else "Current branch"
        if opts.local_only:
            scope = "Local branches"
        self.query_one(Static).update(
            f"{self.app.git.repo_root}\n{snap.branch}  {(snap.oid or 'unborn')[:12]}"
            f"  →  {snap.upstream or 'no upstream'}  ↑{snap.ahead} ↓{snap.behind}\n"
            f"{len(snap.staged_files)} staged · {len(snap.unstaged_files)} unstaged · "
            f"{len(snap.conflict_files)} conflicts\n\n"
            f"a / A    Log scope · {scope}\n"
            "Enter    Recent repositories\n0        Focus main view\n"
            "e        Edit config\nu        Check GitHub for releases\n"
            f"Esc      Close\n\nLazySnake {__version__}  {self.version_info}"
        )

    def action_scope(self, step: int) -> None:
        self.app._set_log_options(self.app.log_options.cycle_scope(step))
        self._summary()

    def action_preview(self) -> None:
        self.dismiss()
        self.app.call_later(self.app.action_focus_diff)

    def action_recent(self) -> None:
        self.dismiss()
        self.app.call_later(self.app.action_recent_repos)

    def action_config(self) -> None:
        self.dismiss()
        self.app.call_later(self.app.action_edit_config)

    @work(exclusive=True, group="release-check")
    async def action_check_version(self) -> None:
        self.version_info = "Checking…"
        self._summary()
        try:
            self.version_info = await asyncio.to_thread(latest_release)
        except (OSError, ValueError, KeyError, TypeError):
            self.version_info = "GitHub release check failed"
        self._summary()
