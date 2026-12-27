"""Modal dialogs: danger confirmations, commit editor, todo editor, pickers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, ListItem, ListView, TextArea

from lazysnake.git.submodule import Submodule
from lazysnake.git.worktree import Worktree
from lazysnake.keymap import list_tab_bindings
from lazysnake.rebase import TodoPlan
from lazysnake.ui.paged import PagedList, RangeList

MAX_GREP_MATCHES = 200


class ConfirmScreen(ModalScreen[bool]):
    """Ask before destructive git operations. Dismisses with True/False."""

    AUTO_FOCUS = "#cancel-btn"
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "Cancel"),
        ("y", "confirm", "Confirm"),
        ("n", "cancel", "Cancel"),
        ("ctrl+o", "copy_prompt", "Copy prompt"),
        ("up,k", "scroll_prompt(-1)", "Scroll up"),
        ("down,j", "scroll_prompt(1)", "Scroll down"),
    ]

    def __init__(self, prompt: str, *, danger: bool = True) -> None:
        super().__init__()
        self.prompt = prompt
        self.danger = danger

    def compose(self) -> ComposeResult:
        with Vertical():
            with VerticalScroll(id="confirmation-scroll"):
                yield Label(self.prompt, id="confirm-prompt", markup=False)
            with Horizontal(id="confirm-buttons"):
                yield Button(
                    "Confirm", id="confirm-btn", variant="error" if self.danger else "default"
                )
                yield Button("Cancel", id="cancel-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-btn")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_copy_prompt(self) -> None:
        self.app.copy_to_clipboard(self.prompt)
        self.notify("Copied prompt")

    def action_scroll_prompt(self, direction: int) -> None:
        self.query_one("#confirmation-scroll", VerticalScroll).scroll_relative(
            y=direction, animate=False
        )

    def action_cancel(self) -> None:
        self.dismiss(False)


class CommitScreen(ModalScreen[str]):
    """Editor for the commit message. Dismisses with the text or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "Cancel"),
        ("ctrl+enter", "submit", "Commit"),
        ("ctrl+s", "submit", "Save"),
        ("f2", "submit", "Save"),
    ]
    AUTO_FOCUS = "#commit-msg"

    def __init__(self, *, prefill: str = "", verb: str = "Commit") -> None:
        super().__init__()
        self.prefill = prefill
        self.verb = verb

    def compose(self) -> ComposeResult:
        with Vertical(id="commit-box") as box:
            box.border_title = self.verb
            yield Label("Ctrl+S / F2  Save    Esc  Cancel", id="commit-label")
            yield TextArea(self.prefill, id="commit-msg")
            yield Label(self._length_hint(self.prefill), id="commit-length")
            with Horizontal(id="commit-buttons"):
                yield Button(self.verb, id="commit-btn", variant="success")
                yield Button("Cancel", id="cancel-btn")

    @staticmethod
    def _length_hint(message: str) -> Text:
        subject, _, body = message.partition("\n")
        hint = Text(f"Subject {len(subject)}/50", style="yellow" if len(subject) > 50 else "dim")
        if any(len(line) > 72 for line in body.splitlines()):
            hint.append("    Body exceeds 72 columns", style="yellow")
        return hint

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self.query_one("#commit-length", Label).update(self._length_hint(event.text_area.text))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "commit-btn":
            self.action_submit()
        else:
            self.dismiss(None)

    def action_submit(self) -> None:
        text = self.query_one("#commit-msg", TextArea).text.strip()
        if text:
            self.dismiss(text)
        else:
            self.notify("Write a commit message first.", severity="warning")

    def action_cancel(self) -> None:
        self.dismiss(None)


class InputScreen(ModalScreen[str]):
    """Single-line text input (e.g. new branch name). Dismisses with text or None."""

    BINDINGS: ClassVar[list[BindingType]] = [("escape", "cancel", "Cancel")]
    AUTO_FOCUS = "#input-field"

    def __init__(self, prompt: str, *, placeholder: str = "", prefill: str = "") -> None:
        super().__init__()
        self.prompt = prompt
        self.placeholder = placeholder
        self.prefill = prefill

    def compose(self) -> ComposeResult:
        with Vertical(id="input-box"):
            yield Label(self.prompt, id="input-label", markup=False)
            yield Input(value=self.prefill, placeholder=self.placeholder, id="input-field")
            with Horizontal(id="input-buttons"):
                yield Button("OK", id="input-ok", variant="success")
                yield Button("Cancel", id="cancel-btn")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._submit(event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "input-ok":
            self._submit(self.query_one("#input-field", Input).value)
        else:
            self.dismiss(None)

    def _submit(self, value: str) -> None:
        self.dismiss(value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class MoveBranchScreen(InputScreen):
    """Keep the simple name-and-Enter route while allowing a different base."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+b", "base", "Choose base", priority=True),
        Binding("ctrl+g", "range", "Toggle range", priority=True),
    ]

    def __init__(self, first: str | None) -> None:
        self.onto = ""
        self.selected = self.first = first
        super().__init__(self._prompt(), placeholder="feature/…")

    def _prompt(self) -> str:
        scope = f"from {self.first[:10]}" if self.first else "all unpublished"
        return (
            f"New branch · {scope} · base: {self.onto or 'stacked'}\n"
            "Ctrl+B choose base · Ctrl+G toggle range · Enter review"
        )

    def action_base(self) -> None:
        def choose(value: str | None) -> None:
            if value is not None:
                self.onto = value
                self.query_one("#input-label", Label).update(self._prompt())

        self.app.push_screen(
            InputScreen(
                "Local base branch (blank to stack)", placeholder="main", prefill=self.onto
            ),
            choose,
        )

    def action_range(self) -> None:
        self.first = None if self.first else self.selected
        self.query_one("#input-label", Label).update(self._prompt())


@dataclass(frozen=True)
class RevisionPair:
    base: str
    target: str


class RevisionsScreen(ModalScreen[RevisionPair]):
    """Keep both references editable until the user accepts the comparison."""

    DEFAULT_CSS = """
    RevisionsScreen { align: center middle; }
    #revisions { width: 72; max-width: 98%; height: auto; background: $surface;
        border: round $accent; padding: 0 1; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [("escape", "dismiss", "Cancel")]
    AUTO_FOCUS = "#revision-base"

    def __init__(self, target: str) -> None:
        super().__init__()
        self.base = Input("HEAD", id="revision-base")
        self.target = Input(target, id="revision-target")

    def compose(self) -> ComposeResult:
        with Vertical(id="revisions") as box:
            box.border_title = "Compare revisions"
            yield Label("From")
            yield self.base
            yield Label("To")
            yield self.target
            yield Label("Enter  Next / compare    Tab  Change field    Esc  Cancel")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input is self.base:
            self.target.focus()
        elif self.base.value.strip() and self.target.value.strip():
            self.dismiss(RevisionPair(self.base.value.strip(), self.target.value.strip()))
        else:
            self.notify("Enter both revisions", severity="warning")


class _TodoRow(ListItem):
    def __init__(self, plan: TodoPlan, index: int) -> None:
        self.plan_index = index
        self.text = Label()
        super().__init__(self.text)
        self.update_entry(plan)

    def update_entry(self, plan: TodoPlan) -> None:
        entry = plan.entries[self.plan_index]
        verb_style = {
            "pick": "cyan",
            "reword": "yellow",
            "edit": "magenta",
            "squash": "green",
            "fixup": "green",
            "fixup -C": "green",
            "drop": "red",
        }[entry.verb]
        subject = entry.subject
        if entry.verb == "reword" and plan.reword_message:
            subject = plan.reword_message.partition("\n")[0]
        self.text.update(
            Text.assemble(
                (f"{entry.verb:<8} ", verb_style),
                (entry.sha[:8] + " ", "dim yellow"),
                (subject, ""),
            )
        )


class _TodoList(PagedList[int]):
    """Keep the selected row and scroll offset stable when updating verbs."""

    def __init__(self, plan: TodoPlan) -> None:
        super().__init__(id="todo-list")
        self.plan = plan

    def render_item(self, row: int) -> ListItem:
        return _TodoRow(self.plan, row)

    def update_rows(self, *positions: int) -> None:
        for row in self.children:
            if isinstance(row, _TodoRow) and row.plan_index in positions:
                row.update_entry(self.plan)


@dataclass
class RebaseTodoResult:
    """What the todo editor decided: verbs, order, and a reword message."""

    ops: dict[str, str]
    order: list[str]
    message: str | None = None


class RebaseTodoScreen(ModalScreen[RebaseTodoResult]):
    """Full interactive-rebase todo editor.

    Dismisses with a :class:`RebaseTodoResult` on run, or ``None``.
    Keys: p/r/e/s/f/F/d set verbs, </> move, c or enter runs, escape cancels.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "cancel"),
        ("p", "verb('pick')", "pick"),
        ("r", "verb('reword')", "reword"),
        ("e", "verb('edit')", "edit"),
        ("s", "verb('squash')", "squash"),
        ("f", "verb('fixup')", "fixup"),
        ("F", "verb('fixup -C')", "fixup using this message"),
        ("d", "verb('drop')", "drop"),
        ("<", "move_up", "move up"),
        (">", "move_down", "move down"),
        ("c", "run", "run rebase"),
        Binding("enter", "run", "run rebase", priority=True),
    ]

    def __init__(self, plan: TodoPlan) -> None:
        super().__init__()
        self.plan = plan
        self.view = _TodoList(plan)

    def compose(self) -> ComposeResult:
        with Vertical(id="todo-box") as box:
            box.border_title = "Rebase · oldest first"
            yield Label(
                "p pick · r reword · e edit · s squash · f fixup · F fixup -C · d drop · "
                "</> move · Enter/c run · Esc cancel",
                id="todo-label",
            )
            yield self.view

    def on_mount(self) -> None:
        self.view.set_rows(list(range(len(self.plan.entries))))
        self.view.focus()

    def action_verb(self, verb: str) -> None:
        index = self.view.position
        if index is None:
            return
        if verb == "reword":
            entry = self.plan.entries[index]
            if self.plan.reword_sha not in (None, entry.sha):
                self.notify(
                    "One reword per run. Set the other one to pick first.", severity="warning"
                )
                return
            prefill = self.plan.reword_message or entry.message or entry.subject
            self.app.push_screen(
                CommitScreen(prefill=prefill, verb="Reword"),
                lambda message: self._set_verb(index, verb, message) if message else None,
            )
            return
        self._set_verb(index, verb)

    def _set_verb(self, index: int, verb: str, message: str | None = None) -> None:
        self.plan.set_verb(index, verb, message=message)
        self.view.update_rows(index)

    def _move(self, direction: int) -> None:
        index = self.view.position
        if index is not None:
            target = self.plan.move(index, direction)
            self.view.update_rows(index, target)
            self.view.select_position(target)

    def action_move_up(self) -> None:
        self._move(-1)

    def action_move_down(self) -> None:
        self._move(1)

    def action_run(self) -> None:
        try:
            ops, order = self.plan.build()
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return
        self.dismiss(RebaseTodoResult(ops=ops, order=order, message=self.plan.reword_message))

    def action_cancel(self) -> None:
        self.dismiss(None)


class RecentReposScreen(ModalScreen[str]):
    """Pick a recently opened repository. Dismisses with its path or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "cancel"),
        ("enter", "choose", "open"),
    ]

    def __init__(self, paths: list[str], current: str) -> None:
        super().__init__()
        self.paths = [p for p in paths if p != current][:9] or [p for p in paths][:9]
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(id="recent-box"):
            yield Label("Recent repositories (enter to open, esc to cancel):")
            yield ListView(id="recent-list")

    def on_mount(self) -> None:
        view = self.query_one("#recent-list", ListView)
        for path in self.paths:
            view.append(_PathRow(path))
        if self.paths:
            view.index = 0
        view.focus()

    def action_choose(self) -> None:
        view = self.query_one("#recent-list", ListView)
        idx = view.index
        if idx is not None and 0 <= idx < len(self.paths):
            self.dismiss(self.paths[idx])

    def action_cancel(self) -> None:
        self.dismiss(None)


class _PathRow(ListItem):
    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(Label(Text.assemble(("  ", "dim"), (path, "cyan"))))


class _GrepList(PagedList[tuple[str, int, str]]):
    def __init__(self, term: str) -> None:
        super().__init__(id="grep-list")
        self.term = term

    def render_item(self, row: tuple[str, int, str]) -> ListItem:
        path, line, text = row
        display = path.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
        display = display.encode(errors="backslashreplace").decode()
        start = max(0, text.find(self.term) - 24)
        snippet = text[start : start + 160].rstrip("\r").encode(errors="backslashreplace").decode()
        preview = Text(("…" if start else "") + snippet)
        preview.highlight_words([self.term], style="bold reverse")
        return ListItem(Label(Text.assemble((f"{display}:{line} ", "yellow"), preview)))


@dataclass
class GrepMatch:
    """The exact result and Git side against which an action was requested."""

    path: str
    line: int
    text: str
    stage: bool = False
    cached: bool = False
    line_only: bool = False
    term: str = ""


class GrepScreen(ModalScreen[GrepMatch]):
    """Search results with distinct jump, single-line and whole-file actions."""

    DEFAULT_CSS = """
    GrepScreen #grep-box {
        width: 96; max-width: 95%; height: 85%;
        border: round $accent; padding: 0 1; background: $surface;
    }
    GrepScreen #grep-list { height: 1fr; }
    GrepScreen Label { width: 100%; max-height: 2; }
    GrepScreen #grep-list ListItem { max-height: 2; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "cancel"),
        ("enter", "jump", "go to match"),
        ("space", "jump_stage", "toggle file"),
        ("l", "jump_line", "toggle line"),
    ]

    def __init__(
        self,
        matches: list[tuple[str, int, str]],
        term: str,
        *,
        truncated: bool = False,
        cached: bool = False,
    ) -> None:
        super().__init__()
        self.matches = matches[:MAX_GREP_MATCHES]
        self.truncated = truncated or len(matches) > MAX_GREP_MATCHES
        self.term = term
        self.cached = cached

    def compose(self) -> ComposeResult:
        with Vertical(id="grep-box") as box:
            box.border_title = "Search"
            box.styles.max_height = min(26, 6 + len(self.matches) * 2)
            side = "Index" if self.cached else "Working tree"
            verb = "unstage" if self.cached else "stage"
            count = str(len(self.matches)) + (" match" if len(self.matches) == 1 else " matches")
            if self.truncated:
                count += " (truncated)"
            yield Label(Text.assemble((side, "bold cyan"), f" · {count} for “{self.term}”"))
            yield _GrepList(self.term)
            yield Label(f"Enter jump · l {verb} line · Space {verb} file · Esc back")

    def on_mount(self) -> None:
        view = self.query_one(_GrepList)
        view.set_rows(list(self.matches))
        view.focus()

    def _selection(self, *, stage: bool, line_only: bool = False) -> GrepMatch | None:
        index = self.query_one(_GrepList).position
        if index is None or not 0 <= index < len(self.matches):
            return None
        path, line_no, text = self.matches[index]
        return GrepMatch(
            path,
            line_no,
            text,
            stage=stage,
            cached=self.cached,
            line_only=line_only,
            term=self.term,
        )

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        event.stop()
        self.action_jump()

    def action_jump(self) -> None:
        self.dismiss(self._selection(stage=False))

    def action_jump_stage(self) -> None:
        self.dismiss(self._selection(stage=True))

    def action_jump_line(self) -> None:
        self.dismiss(self._selection(stage=True, line_only=True))

    def action_cancel(self) -> None:
        self.dismiss(None)


class _PathChoices(RangeList[Worktree | Submodule]):
    """Filter rows by path, and keep actions tied to the visible row."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *RangeList.RANGE_BINDINGS,
        ("/", "filter", "Filter"),
        ("y", "copy_path", "Copy path"),
        ("ctrl+o", "copy_name", "Copy name"),
    ]

    def __init__(self, entries: list[Worktree | Submodule], *, id: str) -> None:
        super().__init__(id=id)
        self.entries = entries
        self.query_text = ""

    def render_item(self, row: Worktree | Submodule) -> ListItem:
        return _WorktreeRow(row) if isinstance(row, Worktree) else _SubmoduleRow(row)

    @property
    def selected(self) -> Worktree | Submodule | None:
        index = self.position
        row = self.rows[index] if index is not None and index < len(self.rows) else None
        return row if isinstance(row, (Submodule, Worktree)) else None

    def action_filter(self) -> None:
        self.app.push_screen(InputScreen("Filter list", prefill=self.query_text), self._filter)

    def on_mount(self) -> None:
        self._filter("")

    def _filter(self, query: str | None) -> None:
        if query is None:
            return
        self.query_text = query
        needle = query.casefold()
        matches = [
            row
            for row in self.entries
            if needle in row.path.casefold()
            or (isinstance(row, Submodule) and needle in row.name.casefold())
            or (isinstance(row, Worktree) and needle in row.branch_short.casefold())
        ]
        self.set_rows([*matches] or ["No matches" if self.entries else "(empty)"], reset=True)

    def action_copy_path(self) -> None:
        if self.copy_rows(lambda row: row.path):
            return
        if row := self.selected:
            self.app.copy_to_clipboard(row.path)
            self.notify("Copied path")

    def action_copy_name(self) -> None:
        if row := self.selected:
            name = row.name if isinstance(row, Submodule) else Path(row.path).name
            self.app.copy_to_clipboard(name or row.path)
            self.notify("Copied name")


class _WorktreeRow(ListItem):
    def __init__(self, wt: Worktree) -> None:
        self.worktree = wt
        main_marker = "*" if wt.is_main else " "
        style = "dim" if wt.bare else "cyan"
        super().__init__(
            Label(
                Text.assemble(
                    (main_marker + " ", "green"),
                    (wt.path + " ", style),
                    (f"[{wt.branch_short}]", "yellow"),
                )
            )
        )


class _SubmoduleRow(ListItem):
    def __init__(self, sub: Submodule) -> None:
        self.submodule = sub
        flag_style = {"+": "yellow", "-": "red", "U": "red"}.get(sub.flag, "green")
        super().__init__(
            Label(
                Text.assemble(
                    (f"{sub.name} · " if sub.name and sub.name != sub.path else "", "bold"),
                    (sub.path + "  ", "cyan"),
                    (f"[{sub.state}]", flag_style),
                )
            )
        )


@dataclass
class SubmoduleResult:
    """Chosen submodule action: ``enter``/``update``/``deinit`` carry a
    ``path``; ``add`` does not."""

    action: str
    path: str | None = None


class SubmodulesScreen(ModalScreen[SubmoduleResult]):
    """Submodule manager. Dismisses with a :class:`SubmoduleResult` or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *list_tab_bindings("submodules"),
        ("escape", "cancel", "cancel"),
        Binding("enter", "enter_sub", "open", priority=True),
        ("u", "update", "update --init"),
        ("i", "selected_sub('init')", "initialize selected"),
        ("I", "selected_sub('register')", "initialize without checkout"),
        ("b", "bulk", "bulk actions"),
        ("e", "selected_sub('url')", "change URL"),
        ("D", "selected_sub('remove')", "remove"),
        ("a", "add", "add submodule"),
        ("d", "deinit", "deinit"),
    ]

    def __init__(self, subs: list[Submodule]) -> None:
        super().__init__()
        self.subs = subs
        self.view = _PathChoices([*subs], id="submodule-list")

    def compose(self) -> ComposeResult:
        with Vertical(id="submodule-box"):
            yield Label("Submodules · Enter open · / filter · y path · Ctrl+O name · Esc back")
            yield self.view
            yield Label("a add · i update one · I init only · u update all · b bulk")
            yield Label("e URL · d deinit · D remove")

    def on_mount(self) -> None:
        self.view.focus()

    def action_selected_sub(self, action: str) -> None:
        if sub := self.view.selected:
            self.dismiss(SubmoduleResult(action=action, path=sub.path))

    def action_enter_sub(self) -> None:
        if isinstance(sub := self.view.selected, Submodule) and sub.flag == "-":
            self.notify("Press i to initialize this submodule first.", severity="warning")
            return
        self.action_selected_sub("enter")

    def action_update(self) -> None:
        self.dismiss(SubmoduleResult(action="update"))

    def action_bulk(self) -> None:
        if self.subs:
            self.app.push_screen(BulkSubmodulesScreen(), self._bulk_choice)

    def _bulk_choice(self, result: SubmoduleResult | None) -> None:
        if result:
            self.dismiss(result)

    def action_add(self) -> None:
        self.dismiss(SubmoduleResult(action="add"))

    def action_deinit(self) -> None:
        self.action_selected_sub("deinit")

    def action_cancel(self) -> None:
        self.dismiss(None)


class BulkSubmodulesScreen(ModalScreen[SubmoduleResult]):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Cancel"),
        ("i", "choose('init')", "Initialize"),
        ("u", "choose('update')", "Update"),
        ("r", "choose('recursive')", "Initialize and update recursively"),
        ("d", "choose('deinit')", "Deinitialize"),
    ]
    DEFAULT_CSS = """
    BulkSubmodulesScreen { align: center middle; }
    BulkSubmodulesScreen Vertical { width: 60; height: auto; border: round $accent;
        padding: 1 2; background: $surface; }
    """

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("All submodules, including filtered-out paths")
            yield Label("i  Initialize without fetching")
            yield Label("u  Update registered checkouts")
            yield Label("r  Initialize and update recursively")
            yield Label("d  Deinitialize without force")
            yield Label("Esc  Back")

    def action_choose(self, operation: str) -> None:
        self.dismiss(SubmoduleResult("bulk-" + operation))


@dataclass
class WorktreeResult:
    """Chosen worktree action: ``switch``/``delete`` carry a ``path``;
    ``add`` does not."""

    action: str
    path: str | None = None
    selected: Worktree | None = None


class WorktreeScreen(ModalScreen[WorktreeResult]):
    """Worktree browser. Dismisses with a :class:`WorktreeResult` or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *list_tab_bindings("worktrees"),
        ("escape", "cancel", "cancel"),
        Binding("enter", "switch", "open", priority=True),
        ("e", "selected_tree('edit')", "open in editor"),
        ("n", "add", "new worktree"),
        ("d", "delete", "remove"),
    ]

    def __init__(self, worktrees: list[Worktree]) -> None:
        super().__init__()
        self.worktrees = worktrees
        self.view = _PathChoices([*worktrees], id="worktree-list")

    def compose(self) -> ComposeResult:
        with Vertical(id="worktree-box"):
            yield Label("Worktrees · Enter open · / filter · y path · Ctrl+O name · Esc back")
            yield self.view
            yield Label("n new · e edit directory · d remove")

    def on_mount(self) -> None:
        self.view.focus()

    def action_selected_tree(self, action: str) -> None:
        if isinstance(row := self.view.selected, Worktree):
            self.dismiss(WorktreeResult(action=action, path=row.path, selected=row))

    def action_switch(self) -> None:
        self.action_selected_tree("switch")

    def action_add(self) -> None:
        self.dismiss(WorktreeResult(action="add"))

    def action_delete(self) -> None:
        self.action_selected_tree("delete")

    def action_cancel(self) -> None:
        self.dismiss(None)
