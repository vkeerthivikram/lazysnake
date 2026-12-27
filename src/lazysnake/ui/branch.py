"""Choose an upstream or inspect a fixed tip without leaving the current checkout."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList

from lazysnake.git.branch import Branch, ref_commits
from lazysnake.git.history import DIFF_FLAGS, MAX_HISTORY_BYTES
from lazysnake.git.log import Commit
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.diff_render import MAX_RENDER_LINES
from lazysnake.ui.history import PatchScreen, display_text
from lazysnake.ui.modals import InputScreen
from lazysnake.ui.row_history import RowHistory


@dataclass(frozen=True)
class TrackingChoice:
    target: Branch | None
    operation: str = "set"


class TrackingScreen(ModalScreen[TrackingChoice]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Cancel"),
        ("/", "filter", "Find branch"),
        ("j", "cursor_down", "Next"),
        ("k", "cursor_up", "Previous"),
        ("d", "clear_upstream", "Clear"),
        ("r", "update('reset')", "Reset to upstream"),
        ("f", "update('advance')", "Fast-forward from upstream"),
    ]
    DEFAULT_CSS = """
    TrackingScreen { align: center middle; }
    #tracking-box {
        width: 90%; height: 80%; background: $surface; padding: 0 1;
        border: round $accent;
    }
    #tracking-choices { height: 1fr; }
    """

    def __init__(self, branch: Branch, branches: list[Branch]) -> None:
        super().__init__()
        self.branch = branch
        self.branches = branches
        self.matches: list[Branch] = []
        self.choices = OptionList(id="tracking-choices", markup=False)
        self.filter_text = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="tracking-box") as box:
            box.border_title = Text(f"Upstream for {self.branch.name}")
            yield Label(Text(f"Current upstream: {self.branch.upstream or '(none)'}"))
            yield self.choices
            yield Label(
                "Enter set · / filter · d clear · f fast-forward · r reset to upstream · Esc cancel"
            )

    def on_mount(self) -> None:
        self._filter("")
        self.choices.focus()

    def action_filter(self) -> None:
        self.app.push_screen(
            InputScreen("Find a remote branch", prefill=self.filter_text), self._filter
        )

    def _filter(self, text: str | None) -> None:
        if text is None:
            return
        self.filter_text = text
        self.matches = [b for b in self.branches if text.casefold() in b.name.casefold()]
        self.choices.clear_options().add_options(Text(b.name) for b in self.matches)
        self.choices.border_title = f"{len(self.matches)} matches"
        if self.matches:
            self.choices.highlighted = next(
                (i for i, b in enumerate(self.matches) if b.name == self.branch.upstream), 0
            )

    def action_cursor_down(self) -> None:
        self.choices.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.choices.action_cursor_up()

    def action_update(self, operation: str) -> None:
        if self.branch.upstream:
            self.dismiss(TrackingChoice(None, operation))
        else:
            self.notify("No upstream configured.")

    def action_clear_upstream(self) -> None:
        if self.branch.upstream:
            self.dismiss(TrackingChoice(None, "clear"))
        else:
            self.notify("No upstream configured.")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if 0 <= event.option_index < len(self.matches):
            self.dismiss(TrackingChoice(self.matches[event.option_index]))


class RefHistoryScreen(PatchScreen):
    """All actions use the displayed object IDs, even if the ref has moved."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("/", "filter", "Filter commits"),
        ("j", "move(1)", "Next"),
        ("k", "move(-1)", "Previous"),
        ("i", "use('details')", "Commit message"),
        ("Y", "use('copy')", "Copy SHA"),
        ("alt+s", "use('short')", "Copy short SHA"),
        ("y,C", "use('pick')", "Mark for cherry-pick"),
        ("c", "paste", "Review cherry-pick"),
        ("ctrl+a", "mark_branch", "Mark current branch commits"),
        ("x,ctrl+r", "clear_picks", "Clear marked commits"),
        ("D,ctrl+t", "difftool", "External diff"),
        ("alt+b", "use('base')", "Mark base for rebase"),
        ("n", "use('branch')", "Create branch"),
        ("t", "use('tag')", "Create tag"),
        ("alt+w", "use('worktree')", "Create worktree"),
        ("alt+m", "use('move')", "Move unpublished commits"),
        ("alt+o", "use('links')", "Provider links"),
        ("alt+left", "jump(-1)", "Jump back"),
        ("alt+right", "jump(1)", "Jump forward"),
        ("B", "use('bad')", "Bisect bad"),
        ("G", "use('good')", "Bisect good"),
        ("g", "use('reset')", "Reset"),
        ("space", "use('checkout')", "Checkout detached"),
    ]

    def __init__(self, git: Git, sha: str, name: str, *, limit: int) -> None:
        super().__init__(
            git,
            f"Commits · {name} · {sha[:8]}",
            "Enter files   / filter   i message   D difftool\n"
            "y mark   c pick   Ctrl+A branch   x clear   Alt+B rebase base",
        )
        self.sha = sha
        self.limit = limit
        self.commits: list[Commit] = []
        self.matches: list[Commit] = []
        self.truncated = False
        self.filter_text = ""
        self._showing: str | None = None
        self._visits = RowHistory()

    @work
    async def on_mount(self) -> None:
        try:
            self.commits, self.truncated = await ref_commits(self.git, self.sha, self.limit)
        except GitError as err:
            self.info.update(Text(str(err), "red"))
            return
        self.table.add_column("Commit", width=9)
        self.table.add_column("Author", width=15)
        self.table.add_column("Subject")
        self._filter(self.filter_text)

    def action_filter(self) -> None:
        self.app.push_screen(
            InputScreen("Commit, author, SHA or ref", prefill=self.filter_text), self._filter
        )

    def _filter(self, text: str | None) -> None:
        if text is None:
            return
        self.filter_text = text
        needle = text.casefold()
        self._visits.clear()
        self.matches = [
            c
            for c in self.commits
            if any(needle in s.casefold() for s in (c.sha, c.author, c.subject, c.refs))
        ]
        self.clear_range()
        self.table.clear()
        for commit in self.matches:
            self.table.add_row(
                Text(commit.short_sha, "yellow"),
                Text(display_text(commit.author[:100]), "cyan"),
                Text(display_text(commit.subject[:4096])),
            )
        status = f"{len(self.matches)} of {len(self.commits)} commits"
        if self.truncated:
            status += " · older history omitted"
        self.info.update(Text(status, "dim"))
        self.table.focus()
        self._select()

    @property
    def selected(self) -> Commit | None:
        index = self.table.cursor_row
        return self.matches[index] if 0 <= index < len(self.matches) else None

    def action_move(self, direction: int) -> None:
        if self.matches:
            row = max(0, min(len(self.matches) - 1, self.table.cursor_row + direction))
            self.table.move_cursor(row=row)

    def on_data_table_row_selected(self) -> None:
        if commit := self.selected:
            self.app.show_commit_files(commit)

    def on_data_table_row_highlighted(self) -> None:
        self._select()

    def action_jump(self, direction: int) -> None:
        if self.selected:
            self._visits.visit(self.table.cursor_row)
        if (target := self._visits.jump(direction)) is not None:
            self.table.move_cursor(row=target)

    def reload_preview(self) -> None:
        self._showing = None
        self._select()

    def _select(self) -> None:
        commit = self.selected
        if commit:
            self._visits.visit(self.table.cursor_row)
        if commit and self._showing == commit.sha:
            return
        self._showing = commit.sha if commit else None
        self.patch.clear()
        self.patch.border_title = Text(display_text(commit.subject[:200])) if commit else ""
        self._preview(commit)

    @work(exclusive=True, group="ref-preview")
    async def _preview(self, commit: Commit | None) -> None:
        if not commit:
            return
        await asyncio.sleep(0.05)
        try:
            raw, truncated = await self.git.run(
                "show",
                "--format=",
                "--no-show-signature",
                *DIFF_FLAGS,
                *(["-w"] if self.hide_whitespace else []),
                commit.sha,
                "--",
                max_output_bytes=MAX_HISTORY_BYTES,
            )
        except GitError as err:
            self.patch.write(Text(str(err), "red"))
            return
        await self.show_patch(raw, truncated, max_files=MAX_RENDER_LINES)

    @work(exclusive=True, group="ref-difftool")
    async def action_difftool(self) -> None:
        from lazysnake.git.comparison import compare

        if commit := self.selected:
            try:
                comparison = await compare(self.git, commit.sha)
            except GitError as err:
                self.notify(str(err), severity="warning")
                return
            if self.app.screen is self and self.selected == commit:
                self.app.request_difftool(comparison=comparison)

    def action_mark_branch(self) -> None:
        self.app.select_branch_commits()

    def action_paste(self) -> None:
        self.app.request_patch_cherry()

    def action_clear_picks(self) -> None:
        self.app.patch_clear()

    def action_use(self, operation: str) -> None:
        if not (commit := self.selected):
            return
        if operation == "details":
            self.app.request_commit_details(commit, [(c.sha, c.subject) for c in self.matches])
        elif operation in ("copy", "short"):
            values = [self.matches[i] for i in self.selected_rows()]
            self.app.copy_to_clipboard(
                "\n".join(c.sha if operation == "copy" else c.short_sha for c in values)
            )
            self.notify(f"Copied {len(values)} commit IDs")
        elif operation == "pick":
            self.app.toggle_cherry_pick(commit)
        elif operation == "base":
            self.app.mark_rebase_base(commit)
        elif operation == "branch":
            self.app.request_create_branch(commit.sha)
        elif operation == "tag":
            self.app.request_create_tag(commit.sha)
        elif operation == "worktree":
            self.app.request_worktree(commit.sha)
        elif operation == "move":
            self.app.request_move_to_branch(commit)
        elif operation == "links":
            self.app.request_host_links(sha=commit.sha)
        elif operation in ("bad", "good"):
            self.app.bisect_mark(commit, operation)
        elif operation == "reset":
            self.app.request_reset(commit)
        elif operation == "checkout":
            self.app.request_checkout_commit(commit)
