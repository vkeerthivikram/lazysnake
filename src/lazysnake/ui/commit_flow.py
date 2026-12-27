"""Commit options that operate on a reviewed index in Files and Diff."""

from __future__ import annotations

import asyncio
import shlex
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual.app import ComposeResult, SuspendNotSupported
from textual.binding import BindingType
from textual.screen import ModalScreen
from textual.widgets import OptionList

from lazysnake.git.commit_review import CommitReview, FixupTarget, editor_command, fixup_targets
from lazysnake.git.runner import GitError, start_process, terminate_process
from lazysnake.ui.modals import CommitScreen

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


class FixupScreen(ModalScreen[FixupTarget]):
    BINDINGS: ClassVar[list[BindingType]] = [("escape", "dismiss", "Cancel")]
    DEFAULT_CSS = """
    FixupScreen { align: center middle; }
    FixupScreen > OptionList {
        width: 90%; height: auto; max-height: 90%;
        border: round $accent; padding: 0 1;
    }
    """

    def __init__(self, targets: list[FixupTarget]) -> None:
        super().__init__()
        self.targets = targets

    def compose(self) -> ComposeResult:
        options = OptionList(
            *(
                Text.assemble(
                    (target.commit.short_sha, "yellow"),
                    (f"  {target.lines} lines  " if target.lines else "  ", "dim"),
                    target.commit.subject,
                )
                for target in self.targets
            )
        )
        source = "Original lines" if self.targets[0].lines else "Recent file history"
        options.border_title = f"Fixup · {source}"
        options.border_subtitle = "Enter review · Esc cancel"
        yield options

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.targets[event.option_index])


async def request_commit_flow(app: LazysnakeApp, mode: str) -> None:
    if not app.snapshot.staged_files:
        app.notify("Stage changes first.", severity="warning")
        return
    screen = app.screen
    try:
        async with app._git_lock:
            review = await CommitReview.read(app.git, app.snapshot)
        if mode == "fixup":
            targets = await fixup_targets(app.git, review)
            if app.screen is screen:
                app.push_screen(
                    FixupScreen(targets),
                    lambda target: _review(app, review, target=target) if target else None,
                )
        elif mode == "editor":
            command = await editor_command(app.git)
            if app.screen is screen:
                app.confirm(
                    f"Open a temporary message file with {shlex.join(command)}?\n"
                    "Run only a trusted editor. You can review the message before committing.",
                    lambda: app.run_worker(
                        _edit(app, review, command), group="commit-editor", exclusive=True
                    ),
                )
        elif mode == "skip" and app.screen is screen:
            app.push_screen(
                CommitScreen(verb="Commit --no-verify"),
                lambda text: _review(app, review, message=text, skip=True) if text else None,
            )
    except GitError as err:
        app._notify_error("review staged changes", err)


def _review(
    app: LazysnakeApp,
    review: CommitReview,
    *,
    message: str = "",
    skip: bool = False,
    target: FixupTarget | None = None,
) -> None:
    args = ["commit"]
    if target:
        args.extend(["--fixup", target.commit.sha])
        description = f"Create fixup for {target.commit.short_sha} {target.commit.subject!r}?"
    else:
        if not message.strip() or "\0" in message:
            app.notify("No valid message. Commit cancelled.", severity="warning")
            return
        description = f"Commit {message.splitlines()[0][:120]!r}?"
        if skip:
            args.append("--no-verify")
            description += "\nSkip the pre-commit and commit-msg hooks for this commit only."
        args.extend(["-F", "-"])
    app.confirm(
        f"{description}\nAll {len(review.paths)} staged paths on {review.branch}.",
        lambda: app.run_worker(
            app.mutate(
                "commit",
                *args,
                input=message or None,
                success="Committed",
                prepare=lambda: review.check(app.git, app.snapshot),
                refresh_on_error=True,
            ),
            group="action",
            exclusive=True,
        ),
    )


async def _edit(app: LazysnakeApp, review: CommitReview, command: list[str]) -> None:
    message = await edit_message(app, command)
    if message is not None:
        _review(app, review, message=message)


async def edit_message(app: LazysnakeApp, command: list[str], initial: str = "") -> str | None:
    text = await edit_temporary(app, command, initial)
    return text.strip() if text is not None else None


async def edit_temporary(
    app: LazysnakeApp, command: list[str], initial: str, *, patch: bool = False
) -> str | None:
    try:
        with tempfile.TemporaryDirectory(prefix="lazysnake-editor-") as folder:
            filename = Path(folder) / ("hunk.patch" if patch else "COMMIT_EDITMSG")
            filename.write_text(initial, encoding="utf-8", newline="\n")
            # Return the terminal to Textual before reporting any launch or
            # cancellation errors. The editor never holds the index lock.
            problem: OSError | asyncio.CancelledError | None = None
            code = -1
            with nullcontext() if app.is_headless else app.suspend():
                try:
                    proc = await start_process(
                        asyncio.create_subprocess_exec(
                            *command, str(filename), cwd=app.git.repo_root
                        )
                    )
                    try:
                        code = await proc.wait()
                    except asyncio.CancelledError:
                        await terminate_process(proc)
                        raise
                except (OSError, asyncio.CancelledError) as err:
                    problem = err
            if problem is not None:
                raise problem
            if code:
                app.notify(f"Editor exited {code}. Edit cancelled.", severity="warning")
                return None
            if filename.is_symlink() or not filename.is_file() or filename.stat().st_size > 1048576:
                raise OSError("Expected a regular editor file up to 1 MiB.")
            with filename.open("rb") as stream:
                data = stream.read(1048577)
            if len(data) > 1048576:
                raise OSError("Editor file exceeds 1 MiB.")
            message = data.decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeError, SuspendNotSupported) as err:
        app.notify(f"Could not edit the temporary file: {err}", severity="error")
        return None
    return message
