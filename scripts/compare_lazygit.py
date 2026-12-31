"""Compare LazyGit and LazySnake in 125x42 POSIX pseudo-terminals on 500 commits.

Run with uv run scripts/compare_lazygit.py [--lazygit /path/to/lazygit].
Startup spans process launch through the first emitted changed line. Stage and
unstage span sending Space through the new blob appearing in the index. The separate
status timings stop when the new Staged changes or Unstaged changes label
reaches the terminal. These measure the first matching output, not a complete
screen paint. Verification and settling remain outside the action timings.
With --navigation the fixture has two edited files, and j/k
times include the next diff's unique changed text reaching the terminal.
With --walk, j visits previously unseen tracked files before k retraces the path.
With --untracked-lines N, j previews a new file with N lines and k returns
to a one-line new file. Add --untracked-tabs to render tab-separated columns.
With --burst each direction is sent in a single write.
With --dirty-files N, a single Space stages the first of N tracked changes.
Time the index update and the next file's changed line separately.
With --immediate, send the first action as soon as the initial change appears.
The ready timings include launch and this first action through the same endpoints.
Use --reps 1 to keep the first action separate from steady-state measurements.
Timings include all navigation keys through the destination diff. No existing repository,
personal Git config or remote is used.
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import os
import select
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from benchmark_actions import elapsed, prepare

from lazysnake.git.runner import Git

if os.name == "posix":
    import fcntl
    import termios


def environment(home: Path, *, navigation: bool = False) -> dict[str, str]:
    config = home / ".config/lazygit/config.yml"
    config.parent.mkdir(parents=True)
    config.write_text(
        "disableStartupPopups: true\nupdate:\n  method: never\ngit:\n  autoFetch: false\n"
        # Otherwise LazyGit initially selects the root and renders *both*
        # files, so the first j would select the first file, not the second.
        + ("gui:\n  showFileTree: false\n" if navigation else ""),
        newline="\n",
    )
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", os.defpath),
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm-256color",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "XDG_CACHE_HOME": str(home / ".cache"),
    }


def attach_terminal() -> None:
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


class Terminal:
    """Drain output while waiting and answer the startup detection probes."""

    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.tail = b""

    def poll(self, timeout: float, marker: bytes = b"Edited") -> bool:
        if not select.select([self.fd], [], [], timeout)[0]:
            return False
        try:
            data = os.read(self.fd, 65536)
        except OSError as exc:
            if exc.errno == errno.EIO:  # Linux PTY after the slave closes
                return False
            raise
        # LazyGit otherwise waits one second for a device identity response.
        # Keep a short suffix to detect escape sequences split across reads.
        chunk = self.tail + data
        for query, reply in (
            (b"\x1b[c", b"\x1b[?1;2c"),
            (b"\x1b[0c", b"\x1b[?1;2c"),
            (b"\x1b[18t", b"\x1b[8;42;125t"),
        ):
            if query in chunk[max(0, len(self.tail) - len(query) + 1) :]:
                os.write(self.fd, reply)
        self.tail = chunk[-16:]
        return marker in chunk[max(0, len(chunk) - len(data) - len(marker) + 1) :]

    def settle(self) -> None:
        deadline = perf_counter() + 0.28
        while (remaining := deadline - perf_counter()) > 0:
            self.poll(remaining)


async def dirty_neighbors(git: Git, count: int) -> dict[Path, bytes]:
    """Give Space a next file to select. Keep the requested history length."""
    changes = {git.repo_root / f"z{i:05}.txt": f"NEXT{i:05}\n".encode() for i in range(count - 1)}
    for path in changes:
        path.write_bytes(b"original\n")
    await git.run("add", "--", "z*.txt")
    await git.run("commit", "--amend", "--no-edit", "--quiet")
    for path, data in changes.items():
        path.write_bytes(data)
    return changes


async def measure(
    repo: Path,
    command: list[str],
    reps: int,
    navigation: bool = False,
    long_diff: bool = False,
    *,
    walk: bool = False,
    burst: bool = False,
    untracked_lines: int = 0,
    untracked_tabs: bool = False,
    commits: int = 500,
    extra_files: int = 0,
    immediate: bool = False,
    dirty_files: int = 0,
) -> dict[str, list[float]]:
    git = Git(repo, timeout=10)
    original = await prepare(git, commits, extra_files=extra_files)
    changed: dict[Path, bytes] = {}
    if dirty_files:
        changed = await dirty_neighbors(git, dirty_files)
    if long_diff:
        (repo / "sample.txt").write_text("Edited\n" + "added row\n" * 80 + original, newline="\n")
    modified = (repo / "sample.txt").read_text()
    before = bytes.fromhex(await git.run("hash-object", "--stdin", input=original))
    after = bytes.fromhex(await git.run("hash-object", "--stdin", input=modified))
    index = repo / ".git/index"
    if before not in index.read_bytes() or after in index.read_bytes():
        raise RuntimeError("Unexpected fixture index")
    if (await git.run("rev-list", "--count", "HEAD")).strip() != str(commits):
        raise RuntimeError("Unexpected fixture history")
    if (await git.run("ls-files", "-z")).count("\0") != extra_files + 2 + len(changed):
        raise RuntimeError("Unexpected fixture file count")
    samples: dict[str, list[float]] = {"startup": [], "stage": [], "unstage": []}
    samples.update({"stage-status": [], "unstage-status": []})
    if dirty_files:
        samples = {"startup": [], "stage": [], "stage-preview": []}
    elif untracked_lines:
        await git.run("restore", "--", "sample.txt")
        changed[repo / "a-new.txt"] = b"ZZZZZZ\n"
        row = b"row\tdemo\talpha\tbeta\tend\n" if untracked_tabs else b"new line\n"
        changed[repo / "b-new.txt"] = b"Edited\n" + row * (untracked_lines - 1)
        for path, data in changed.items():
            path.write_bytes(data)
        samples = {"startup": [], "next": [], "previous": []}
    elif walk:
        await git.run("restore", "--", "sample.txt")
        for i in range(reps + 1):
            path = repo / f"fixture/{i // 100:03}/{i:05}.txt"
            # Adjacent markers must differ in every column for incremental
            # terminal updates, even when the walk crosses a page boundary.
            marker = bytes([65 + i % 26, 65 + (i + i // 26) % 26]) * 4
            changed[path] = marker + b"\n"
            path.write_bytes(changed[path])
        samples = {"startup": [], "forward" if burst else "first": [], "return": []}
    elif navigation:
        (repo / "revision.txt").write_text("ZZZZZZ\n", newline="\n")
        samples = {"startup": [], "next": [], "previous": []}
    status_args = ("status", "--porcelain=v2", "--branch", "--untracked-files=all", "-z")
    initial_status = await git.run(*status_args)
    master, slave = os.openpty()
    tty = Terminal(master)
    proc = None
    try:
        try:
            termios.tcsetwinsize(slave, (42, 125))
            launch = perf_counter()
            proc = subprocess.Popen(
                command,
                cwd=repo,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                preexec_fn=attach_terminal,
            )
        finally:
            os.close(slave)
        initial = b"ZZZZZZ" if navigation else b"Edited"
        markers = [data.rstrip() for data in changed.values()] if walk else []
        while not tty.poll(0.05, markers[0] if walk else initial):
            if perf_counter() - launch > 8 or proc.poll() is not None:
                raise RuntimeError(f"{command[0]} did not render the changed line")
        samples["startup"].append(elapsed(launch))
        if navigation:
            if burst:
                steps = [("forward", b"j" * reps, markers[-1]), ("return", b"k" * reps, markers[0])]
            elif walk:
                steps = [("first", b"j", marker) for marker in markers[1:]]
                steps.extend(("return", b"k", marker) for marker in reversed(markers[:-1]))
            else:
                steps = [("next", b"j", b"Edited"), ("previous", b"k", b"ZZZZZZ")] * reps
            for name, key, marker in steps:
                if not immediate:
                    tty.settle()
                start = perf_counter()
                os.write(master, key)
                while not tty.poll(0.05, marker):
                    if perf_counter() - start > 8 or proc.poll() is not None:
                        raise RuntimeError(f"{command[0]} did not show {name} file")
                samples[name].append(elapsed(start))
                if immediate:
                    samples["ready-" + name] = [elapsed(launch)]
                    immediate = False
        for _ in range(0 if navigation else reps):
            for action, expected, previous, content in (
                ("stage", after, before, modified),
                ("unstage", before, after, original),
            ):
                if dirty_files and action == "unstage":
                    break
                if not immediate:
                    tty.settle()
                marker = b"Staged changes" if action == "stage" else b"Unstaged changes"
                output = action + "-status"
                if dirty_files:
                    marker = next(iter(changed.values())).rstrip()
                    output = "stage-preview"
                published = rendered = False
                start = perf_counter()
                os.write(master, b" ")
                while not (published and rendered):
                    if not published:
                        current = index.read_bytes()
                        if expected in current and previous not in current:
                            samples[action].append(elapsed(start))
                            if immediate:
                                samples["ready-index"] = [elapsed(launch)]
                            published = True
                    if perf_counter() - start > 8 or proc.poll() is not None:
                        raise RuntimeError(
                            f"{command[0]} failed to {action} sample.txt "
                            f"(index={published}, {output}={rendered})"
                        )
                    if not (published and rendered) and tty.poll(
                        0.05 if published else 0.0004, marker
                    ):
                        if not rendered:
                            samples[output].append(elapsed(start))
                            if immediate:
                                samples["ready-preview" if dirty_files else "ready-status"] = [
                                    elapsed(launch)
                                ]
                            rendered = True
                immediate = False
                if await git.run("show", ":sample.txt") != content:
                    raise RuntimeError(f"Incorrect index after {action}")
                if (repo / "sample.txt").read_bytes() != modified.encode():
                    raise RuntimeError(f"Working file changed after {action}")
        tty.settle()
        os.write(master, b"q")
        deadline = perf_counter() + 4
        while proc.poll() is None and perf_counter() < deadline:
            tty.poll(0.025)
        if proc.poll() != 0:
            raise RuntimeError(f"{command[0]} did not exit cleanly, status {proc.returncode}")
        if navigation:
            if await git.run("diff", "--cached", "--name-only"):
                raise RuntimeError("Navigation modified the index")
            if walk or untracked_lines:
                if any(path.read_bytes() != data for path, data in changed.items()):
                    raise RuntimeError("Navigation modified a previewed file")
                if (repo / "sample.txt").read_bytes() != original.encode():
                    raise RuntimeError("Navigation modified sample.txt")
            elif (repo / "revision.txt").read_bytes() != b"ZZZZZZ\n" or (
                repo / "sample.txt"
            ).read_bytes() != modified.encode():
                raise RuntimeError("Navigation modified the worktree")
        if index.with_name("index.lock").exists():
            raise RuntimeError("Session left an index lock")
        if dirty_files:
            expected_status = "M  sample.txt\0" + "".join(f" M {p.name}\0" for p in changed)
            if (
                await git.run("status", "--porcelain", "--untracked-files=all", "-z")
                != expected_status
                or (repo / "sample.txt").read_bytes() != modified.encode()
                or await git.run("show", ":sample.txt") != modified
                or any(p.read_bytes() != data for p, data in changed.items())
            ):
                raise RuntimeError("Expected only sample.txt staged and all working edits intact")
        elif await git.run(*status_args) != initial_status:
            raise RuntimeError("Session changed the repository status")
        return samples
    finally:
        os.close(master)
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lazygit", default="lazygit", help="LazyGit binary (default PATH)")
    parser.add_argument("--zipapp", type=Path, help="also measure the standalone LazySnake archive")
    parser.add_argument("--commits", type=int, default=500, help="linear history size")
    parser.add_argument("--extra-files", type=int, default=0, help="additional clean tracked files")
    parser.add_argument("--runs", type=int, default=6, help="sessions per app")
    parser.add_argument("--reps", type=int, help="action pairs per session (default 3)")
    parser.add_argument(
        "--dirty-files", type=int, help="stage once and wait for the next file among N edits"
    )
    parser.add_argument(
        "--immediate", action="store_true", help="send the first input at the first changed line"
    )
    parser.add_argument("--navigation", action="store_true", help="measure j/k through diff output")
    parser.add_argument("--long-diff", action="store_true", help="use an 81-line insertion")
    parser.add_argument("--walk", action="store_true", help="visit new files then retrace with k")
    parser.add_argument("--burst", action="store_true", help="walk each direction in one write")
    parser.add_argument(
        "--untracked-lines", type=int, default=0, help="preview two new files, second with N lines"
    )
    parser.add_argument("--untracked-tabs", action="store_true", help="use tab-separated rows")
    args = parser.parse_args()
    if args.dirty_files is not None:
        if not 2 <= args.dirty_files <= 20000 or args.reps not in (None, 1):
            parser.error("--dirty-files needs 2-20000 changes and a single Space")
        if args.navigation or args.walk or args.burst or args.long_diff or args.untracked_lines:
            parser.error("--dirty-files needs its own staging fixture")
        args.reps = 1
    else:
        args.dirty_files = 0
    if args.reps is None:
        args.reps = 3
    if args.untracked_tabs and args.untracked_lines < 2:
        parser.error("--untracked-tabs needs --untracked-lines of at least 2")
    if args.untracked_lines:
        if args.long_diff or args.walk or args.burst or not 1 <= args.untracked_lines <= 1000000:
            parser.error("--untracked-lines needs 1-1000000 lines and its own navigation fixture")
        args.navigation = True
    if args.burst:
        args.walk = True
    if args.walk:
        if args.long_diff:
            parser.error("--walk uses short changes only")
        args.navigation = True
        args.extra_files = max(args.extra_files, args.reps + 1)
    if os.name != "posix":
        parser.error("this benchmark needs a POSIX pseudo-terminal")
    if not (1 <= args.runs <= 100 and 1 <= args.reps <= 100):
        parser.error("--runs and --reps must each be between 1 and 100")
    if not (1 <= args.commits <= 100000 and 0 <= args.extra_files <= 20000):
        parser.error("choose 1-100000 commits and 0-20000 additional files")
    tracked = args.extra_files + 2 + max(args.dirty_files - 1, 0)
    print(f"125x42, {args.commits} commits, {tracked} tracked files")
    if args.dirty_files:
        print(f"One Space with {args.dirty_files} modified files")
    if args.immediate:
        print("First input at the initial changed line. Ready times include startup.")
    if args.untracked_lines:
        print(f"Two untracked files with 1 and {args.untracked_lines} lines")
        if args.untracked_tabs:
            print("Five tab-separated columns after the marker")
    lazygit = shutil.which(args.lazygit)
    if not lazygit:
        parser.error("LazyGit executable not found. Supply --lazygit PATH")
    commands = {
        "LazyGit": [str(Path(lazygit).resolve())],
        "LazySnake": [sys.executable, "-m", "lazysnake"],
    }
    if args.zipapp is not None:
        if not args.zipapp.is_file():
            parser.error("LazySnake archive not found. Supply --zipapp PATH")
        commands["LazySnake.pyz"] = [sys.executable, "-IS", str(args.zipapp.resolve())]
    readings: dict[str, dict[str, list[float]]] = {name: {} for name in commands}
    for run in range(args.runs):
        order = reversed(commands) if run % 2 else iter(commands)
        for name in order:
            with tempfile.TemporaryDirectory() as temp:
                home = Path(temp)
                repo = home / "repo"
                repo.mkdir()
                with patch.dict(
                    os.environ,
                    environment(home, navigation=args.navigation or bool(args.dirty_files)),
                    clear=True,
                ):
                    samples = asyncio.run(
                        measure(
                            repo,
                            commands[name],
                            args.reps,
                            args.navigation,
                            args.long_diff,
                            walk=args.walk,
                            burst=args.burst,
                            untracked_lines=args.untracked_lines,
                            untracked_tabs=args.untracked_tabs,
                            commits=args.commits,
                            extra_files=args.extra_files,
                            immediate=args.immediate,
                            dirty_files=args.dirty_files,
                        )
                    )
            print(f"Run {run + 1} {name} (ms)", flush=True)
            for action, times in samples.items():
                readings[name].setdefault(action, []).extend(times)
                print(f"  {action:<8}", ", ".join(f"{t:.1f}" for t in times), flush=True)
    scope = "j/k to changed line" if args.navigation else "Space to index change and status label"
    if args.dirty_files:
        scope = "Space to index change and next changed line"
    print(f"Medians in ms (startup to changed line, {scope})")
    for name, results in readings.items():
        print(name, *(f"{key} {statistics.median(vals):.1f}" for key, vals in results.items()))


if __name__ == "__main__":
    main()
