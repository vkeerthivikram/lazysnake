"""App-wide controls for the shell, command log and user configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.screen import ModalScreen
from textual.widgets import OptionList

from lazysnake import config
from lazysnake.config import CustomCommand
from lazysnake.git.runner import GitError
from lazysnake.git.sequencer import current_step
from lazysnake.ui.actions.files import build_editor_command

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.runner import Git
    from lazysnake.ui.panels import CommandLog


@dataclass
class ShellOutput:
    """Bound rendered work as well as memory, while still draining both pipes."""

    log: CommandLog
    remaining: int = 16_384
    lines_left: int = 200
    last: str = ""

    def write(self, data: bytes, is_stderr: bool, truncated: bool) -> None:
        if data:
            self.last = data[:200].decode(errors="replace").replace("\x1b", "␛").strip()
        if self.lines_left < 0:
            return
        if not self.lines_left or len(data) > self.remaining:
            self.log.write_output("[output truncated]")
            self.lines_left = -1
            return
        self.lines_left -= 1
        self.remaining -= len(data)
        text = data.decode(errors="replace").replace("\x1b", "␛").rstrip("\r")
        if truncated:
            text += " … [line truncated]"
        self.log.write_output(text, is_stderr=is_stderr)


@dataclass(frozen=True)
class MenuChoice:
    key: str
    label: str


class ApplicationMenu(ModalScreen[MenuChoice]):
    BINDINGS: ClassVar[list[BindingType]] = [("escape", "dismiss", "Cancel")]
    DEFAULT_CSS = """
    ApplicationMenu { align: center middle; }
    ApplicationMenu > OptionList {
        width: 44; max-width: 95%; height: auto; max-height: 90%;
        border: round $accent; padding: 1;
    }
    """

    def __init__(self, title: str, *choices: MenuChoice) -> None:
        super().__init__()
        self.title = title
        self.choices = choices

    def compose(self) -> ComposeResult:
        options = OptionList(*(f"{item.key}   {item.label}" for item in self.choices))
        options.border_title = self.title
        options.border_subtitle = "Enter to choose · Esc to cancel"
        yield options

    def on_key(self, event: events.Key) -> None:
        for choice in self.choices:
            if choice.key == event.character:
                event.stop()
                event.prevent_default()
                self.dismiss(choice)
                return

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.choices[event.option_index])


class ApplicationActions:
    if TYPE_CHECKING:
        git: Git
        command_log: CommandLog
        push_screen: Callable[..., Any]
        push_screen_wait: Callable[..., Any]
        _request_sequencer: Callable[..., Any]
        _notify_error: Callable[..., Any]
        confirm: Callable[..., Any]
        notify: Callable[..., Any]
        run_custom: Callable[..., Any]
        open_in_editor: Callable[..., Any]
        copy_to_clipboard: Callable[..., Any]
        action_toggle_log: Callable[..., Any]
        _focus_log: Callable[..., Any]

    def action_shell_command(self) -> None:
        from lazysnake.ui.modals import InputScreen

        def review(value: str | None) -> None:
            if not value:
                return
            if not value.isprintable():
                self.notify("Use a single printable command.", severity="warning")
                return
            self.confirm(
                f"Run in {self.git.repo_root}?\nThe command and output appear in the log. "
                f"Undo cannot reverse shell commands.\n\n$ {value}",
                lambda: self.run_custom(CustomCommand(key="", command=value)),
            )

        self.push_screen(
            InputScreen("Shell command · Enter to review", placeholder="git status"), review
        )

    def action_edit_config(self) -> None:
        if not build_editor_command():
            self.notify("Set EDITOR or VISUAL to edit configuration.", severity="warning")
            return
        path = config.CONFIG_PATH
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            self.notify(f"Cannot open config directory: {err}", severity="error")
            return
        self.open_in_editor(str(path))
        self.notify("Restart LazySnake to apply saved settings.")

    def action_command_log_options(self) -> None:
        def select(option: MenuChoice | None) -> None:
            if option is None:
                return
            if option.key == "f":
                self._focus_log()
            elif option.key == "@":
                self.action_toggle_log()
            elif option.key == "c":
                self.command_log.clear()
            elif self.command_log.lines:
                self.copy_to_clipboard("\n".join(line.text for line in self.command_log.lines))
                self.notify("Copied command log")
            else:
                self.notify("Command log is empty")

        self.push_screen(
            ApplicationMenu(
                "Command log",
                MenuChoice("f", "Focus and scroll"),
                MenuChoice("@", "Toggle visibility"),
                MenuChoice("y", "Copy displayed log"),
                MenuChoice("c", "Clear log"),
            ),
            select,
        )

    @work(exclusive=True, group="action")
    async def action_sequencer_options(self) -> None:
        try:
            step = await current_step(self.git)
        except GitError as err:
            self._notify_error("inspect operation", err)
            return
        if step is None:
            self.notify("No merge, rebase, cherry-pick or revert in progress", severity="warning")
            return
        choices = [MenuChoice("c", "Continue"), MenuChoice("a", "Abort")]
        if step.kind != "merge":
            choices.append(MenuChoice("s", "Skip current step"))
        selected = await self.push_screen_wait(ApplicationMenu(f"Current {step.kind}", *choices))
        if selected:
            action = {"c": "continue", "a": "abort", "s": "skip"}[selected.key]
            await self._request_sequencer(action, reviewed=step)
