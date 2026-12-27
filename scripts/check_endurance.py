"""Exercise line staging past the undo history limit in a disposable repository.

Run with uv run scripts/check_endurance.py. Use --tty for a separate 80x24
POSIX terminal check. The default polling interval is accelerated. Pass
--poll-seconds 2 to use the normal application cadence.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from benchmark import isolate_git, populate

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.commands import CommandScreen
from lazysnake.ui.modals import ConfirmScreen, GrepScreen
from lazysnake.ui.paged import PAGE_SIZE
from lazysnake.ui.patch_editor import PatchEditorScreen
from lazysnake.ui.preview import GrepPreviewScreen

LOST_EXIT = "Unknown child process pid"


async def until(label: str, condition: Callable[[], bool]) -> None:
    try:
        async with asyncio.timeout(25):
            while not condition():
                await asyncio.sleep(0.02)
    except TimeoutError as exc:
        raise TimeoutError(f"Timed out at {label}") from exc


async def check_files(git: Git, index: str, worktree: str) -> None:
    if await git.run("show", ":demo.txt") != index:
        raise AssertionError("Unexpected index contents")
    if (git.repo_root / "demo.txt").read_bytes() != worktree.encode():
        raise AssertionError("Unexpected worktree contents")


async def pilot_run(git: Git, base: str, cycles: int, poll: float) -> None:
    app = LazysnakeApp(git, config=Config(poll_seconds=poll, log_limit=500))
    path = git.repo_root / "demo.txt"
    async with app.run_test(size=(104, 32)) as pilot:
        await until("startup", lambda: len(app.commits) == 500)

        async def check_step(label: str, index: str, worktree: str) -> None:
            await until(label, lambda: len(app.snapshot.staged_files) == int(index != base))
            await app.workers.wait_for_complete()
            await check_files(git, index, worktree)

        def shows(change: str) -> bool:
            fd = app.diff_view.current_fd
            return fd is not None and change in fd.to_patch() and not app.diff_view.reverse

        for cycle in range(1, cycles + 1):
            size = [(104, 32), (80, 24), (60, 18), (145, 44)][cycle % 4]
            print(f"Pilot {cycle}/{cycles} at {size}", file=sys.__stdout__, flush=True)
            await pilot.resize_terminal(*size)
            await pilot.press("1")
            edit = f"edit {cycle:04d}"
            for change in (edit, edit + " in progress"):
                worktree = base.replace("line 125\n", change + "\n")
                path.write_text(worktree, newline="\n")
                await until("external edit", lambda change=change: shows(change))
            await check_files(git, base, worktree)
            await pilot.press("enter")
            await until("focus diff", lambda: app.diff_view.has_focus)
            if not app.diff_view.select_line(126):
                raise AssertionError("Missing edited line")
            goal = worktree
            if cycle % 2:
                await pilot.press("l")
            else:
                await pilot.press("e")
                await until("patch editor", lambda: isinstance(app.screen, PatchEditorScreen))
                editor = app.screen.editor
                goal = worktree.replace("in progress", "in progress partial")
                editor.text = editor.text.replace("in progress", "in progress partial")
                await pilot.press("f2")
                await until("patch confirmation", lambda: isinstance(app.screen, ConfirmScreen))
                await pilot.press("y")
            try:
                await check_step("line stage" if cycle % 2 else "edited patch", goal, worktree)
            except TimeoutError:
                print(
                    f"cycle {cycle} focus={app.focused} row={app.diff_view.position} "
                    f"side={app.diff_view.reverse} preview={shows(change)} "
                    f"status={await git.run('status', '--porcelain')!r} "
                    f"log={[line.text for line in app.command_log.lines[-5:]]}",
                    file=sys.__stderr__,
                )
                raise
            await pilot.press("1", "z")
            await until("undo confirmation", lambda: isinstance(app.screen, ConfirmScreen))
            await pilot.press("y")
            await check_step("undo", base, worktree)
            await pilot.press("ctrl+y")
            await until("redo confirmation", lambda: isinstance(app.screen, ConfirmScreen))
            await pilot.press("y")
            await check_step("redo", goal, worktree)
            await pilot.press("1", "home", "space")
            await check_step("unstage", base, worktree)
            path.write_text(base, newline="\n")
            await until("external clean", lambda: not app.snapshot.files)
            await pilot.press("3", "end")
            await until("last commit", lambda: app.commits_panel.position == 499)
            if len(app.commits_panel.children) > PAGE_SIZE:
                raise AssertionError("Commit page exceeded its bound")
            if cycle % 3 == 0:
                await pilot.press("ctrl+g", "2", "4", "9", "9", "enter")
                await until("grep", lambda: isinstance(app.screen, GrepScreen))
                await pilot.press("enter")
                await until("grep preview", lambda: isinstance(app.screen, GrepPreviewScreen))
                await pilot.press("m", "escape")
                await until("leave preview", lambda: app.screen is app.default_screen)
            await pilot.press("home", "?", "t")
            await until("commands", lambda: isinstance(app.screen, CommandScreen))
            await pilot.press("escape", "1")
            await until("return to files", lambda: app.files_panel.has_focus)
            if max(len(app._undo_stack), len(app._redo_stack)) > 50:
                raise AssertionError("Undo history exceeded its bound")
            if await git.run("status", "--porcelain"):
                raise AssertionError("Dirty repository after cycle")


async def tty_run(git: Git, base: str, cycles: int, poll: float, archive: Path | None) -> None:
    """Drive the uninstrumented CLI in a real PTY, synchronizing on terminal output."""
    import termios

    home = git.repo_root.parent
    config = home / ".config/lazysnake/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"poll_seconds = {poll}\n", newline="\n")
    path = git.repo_root / "demo.txt"
    master, slave = os.openpty()
    termios.tcsetwinsize(slave, (24, 80))
    try:
        command = ["-IS", str(archive.resolve())] if archive else ["-P", "-m", "lazysnake"]
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            "-C",
            str(git.repo_root),
            cwd=home,
            env=dict(os.environ, HOME=str(home), TERM="xterm-256color"),
            stdin=slave,
            stdout=slave,
            stderr=slave,
        )
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    loop = asyncio.get_running_loop()
    output = bytearray()

    def drain() -> None:
        try:
            data = os.read(master, 65536)
            if not data:
                loop.remove_reader(master)
                return
            output.extend(data)
            del output[:-65536]
        except OSError:
            loop.remove_reader(master)

    async def expect(text: str, keys: bytes = b"") -> None:
        def present() -> bool:
            if process.returncode is not None:
                raise RuntimeError(f"CLI exited while awaiting {text!r}")
            return text.encode() in output

        if keys:
            os.write(master, keys)
        await until(f"{keys!r} -> {text!r}", present)
        if LOST_EXIT.encode() in output:
            raise AssertionError("Lost a child status in the terminal")
        output.clear()

    loop.add_reader(master, drain)
    try:
        await expect("Working tree clean")
        for cycle in range(1, cycles + 1):
            print(f"TTY {cycle}/{cycles} at 80x24", flush=True)
            edit = f"edit {cycle:04d}"
            for change in (edit, edit + " in progress"):
                worktree = base.replace("line 125\n", change + "\n")
                path.write_text(worktree, newline="\n")
                await expect(change)
            await check_files(git, base, worktree)
            # One write exposes deferred focus changes that lose a burst of keys.
            # Skip the hunk header, three context lines and the deletion.
            await expect("Staged changes", b"\rjjjjjl")
            await check_files(git, worktree, worktree)
            await expect("Undo the last", b"1z")
            await expect("Unstaged changes", b"y")
            await check_files(git, base, worktree)
            await expect("Redo the last", b"\x19")
            await expect("Staged changes", b"y")
            await check_files(git, worktree, worktree)
            await expect("Unstaged changes", b"1 ")
            await check_files(git, base, worktree)
            path.write_text(base, newline="\n")
            await expect("Working tree clean")
        os.write(master, b"q")
        await asyncio.wait_for(process.wait(), timeout=10)
        if LOST_EXIT.encode() in output:
            raise AssertionError("Lost a child status at shutdown")
        if process.returncode or await git.run("status", "--porcelain"):
            raise AssertionError(f"CLI returned {process.returncode} or left changes")
    except Exception:
        text = re.sub(rb"\x1b\[[0-9;?]*[a-zA-Z]", b"", output).decode(errors="replace")
        print(f"Last terminal output {text[-2200:]}", file=sys.stderr)
        raise
    finally:
        loop.remove_reader(master)
        if process.returncode is None:
            process.kill()
            await process.wait()
        os.close(master)


async def main(root: Path, cycles: int, poll: float, tty: bool, archive: Path | None) -> None:
    repo = root / "repo with spaces"
    repo.mkdir()
    git = Git(repo)
    await populate(git)
    await git.run("config", "user.name", "Test Snake")
    await git.run("config", "user.email", "test@example.org")
    head = await git.run("rev-parse", "HEAD")
    base = await git.run("show", ":demo.txt")
    (repo / "demo.txt").write_text(base, newline="\n")
    if tty:
        await tty_run(git, base, cycles, poll, archive)
    else:
        await pilot_run(git, base, cycles, poll)
    if await git.run("rev-parse", "HEAD") != head or (repo / ".git/index.lock").exists():
        raise AssertionError("HEAD changed or index lock leaked")
    await git.run("fsck", "--no-dangling")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=65)
    parser.add_argument("--poll-seconds", type=float, default=0.5)
    parser.add_argument("--tty", action="store_true")
    parser.add_argument("--zipapp", type=Path, help="drive the standalone archive with --tty")
    args = parser.parse_args()
    if args.zipapp and (not args.tty or not args.zipapp.is_file()):
        parser.error("--zipapp requires --tty and a path to an existing archive")
    if args.tty and not hasattr(os, "openpty"):
        parser.error("--tty needs a POSIX terminal")
    if args.cycles < 1 or not 0.5 <= args.poll_seconds <= 5:
        parser.error("Need at least one cycle and a polling interval between 0.5 and 5 seconds")
    isolate_git()
    # asyncio logs a lost status and substitutes 255. A cancelled preview can
    # otherwise hide the warning even while all index checks keep passing.
    lost: list[str] = []

    def check_status(record: logging.LogRecord) -> bool:
        if record.getMessage().startswith(LOST_EXIT):
            lost.append(record.getMessage())
        return True

    logging.getLogger("asyncio").addFilter(check_status)
    with tempfile.TemporaryDirectory(prefix="lazysnake-endurance-") as directory:
        asyncio.run(main(Path(directory), args.cycles, args.poll_seconds, args.tty, args.zipapp))
    if lost:
        raise AssertionError(f"Lost {len(lost)} child statuses. First warning was {lost[0]}")
    print(f"PASS {args.cycles} cycles. HEAD unchanged, no index lock, git fsck clean.")
