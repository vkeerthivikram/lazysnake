"""Run with uv run scripts/benchmark_actions.py for local Git + Textual timings.

Startup excludes imports and fixture creation. Forced refresh and Space measure
through the updated diff and a Textual paint. An unchanged poll measures just
the worker, since no paint is necessary. All times are wall-clock milliseconds.
"""

from __future__ import annotations

import argparse
import asyncio
import platform
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import textual
from benchmark import isolate_git
from textual import events

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp


async def prepare(git: Git, commits: int, *, extra_files: int = 0) -> str:
    """Create linear history without spawning a separate process per commit."""
    await git.run("init", "-b", "main")
    await git.run("config", "user.name", "Benchmark")
    await git.run("config", "user.email", "bench@example.org")
    original = "".join(f"Line {i}\n" for i in range(2500))
    history = "".join(
        f"commit refs/heads/main\n"
        f"committer Benchmark <bench@example.org> {1700000000 + i} +0000\n"
        f"data <<END\nRevision {i}\nEND\n"
        f"M 100644 inline revision.txt\ndata <<END\nRevision {i}\nEND\n\n"
        for i in range(commits)
    )
    history = history.rstrip("\n") + f"\nM 100644 inline sample.txt\ndata <<END\n{original}END\n\n"
    if extra_files:
        extras = "".join(
            f"M 100644 inline fixture/{i // 100:03}/{i:05}.txt\ndata <<END\nFile {i}\nEND\n"
            for i in range(extra_files)
        )
        history = history.removesuffix("\n") + extras + "\n"
    await git.run("fast-import", "--quiet", input=history)
    await git.run("read-tree", "--reset", "-u", "HEAD")
    (git.repo_root / "sample.txt").write_text(original.replace("Line 1250", "Edited"), newline="\n")
    return original


async def ready(app: LazysnakeApp, *, staged: bool) -> None:
    # The refresh worker schedules a separate preview worker. Measuring only
    # the first one would count an obsolete or still-empty diff as usable.
    async with asyncio.timeout(60):
        while True:
            await app.wait_for_refresh()
            item = app.files_panel.selected_item
            if (
                not app.workers
                and app.commits
                and item is not None
                and item.staged_view == staged
                and app.diff_view.current_fd is not None
                and app.diff_view.reverse == staged
            ):
                return
            await asyncio.sleep(0.001)


def elapsed(start: float) -> float:
    return (perf_counter() - start) * 1000


async def benchmark(
    root: Path, commits: int, samples: int, *, extra_files: int = 0, checkpoints: bool = False
) -> None:
    git = Git(root)
    original = await prepare(git, commits, extra_files=extra_files)
    print(
        f"Python {platform.python_version()}, Textual {textual.__version__}, "
        f"{(await git.run('--version')).strip()}, 125x42, {commits} commits, "
        f"{extra_files + 2} tracked files"
    )
    readings: dict[str, list[float]] = {"poll": [], "refresh": [], "stage": [], "unstage": []}
    start = perf_counter()
    app = LazysnakeApp(git, Config(poll_seconds=3600, log_limit=commits))
    async with app.run_test(size=(125, 42)):
        await ready(app, staged=False)
        startup = elapsed(start)
        for _ in range(samples):
            start = perf_counter()
            await app._refreshed(force=False)
            readings["poll"].append(elapsed(start))

            start = perf_counter()
            await app._refreshed(force=True)
            await ready(app, staged=False)
            readings["refresh"].append(elapsed(start))

            for operation, staged in (("stage", True), ("unstage", False)):
                start = perf_counter()
                app.post_message(events.Key("space", " "))
                await ready(app, staged=staged)
                readings[operation].append(elapsed(start))
                # Verify the actual index outside the timing window.
                expected = original.replace("Line 1250", "Edited") if staged else original
                if await git.run("show", ":sample.txt") != expected:
                    raise RuntimeError(f"Incorrect index after {operation}")
    if checkpoints:
        # Run after the TUI has shut down so no poll can touch the index.
        # Full capture and post-action verification are separate from Space.
        from lazysnake.git.snapshot import capture

        readings["capture"] = []
        readings["verify"] = []
        parent = None
        head = await git.run("rev-parse", "HEAD")
        for _ in range(samples):
            start = perf_counter()
            snap = await capture(git, parent)
            readings["capture"].append(elapsed(start))
            snap.expected = snap.restore_key()
            start = perf_counter()
            current = await capture(git, snap.worktree_commit)
            await snap.verify_current(git, current)
            readings["verify"].append(elapsed(start))
            parent = current.worktree_commit
        if (
            await git.run("diff", "--cached", "--name-only")
            or await git.run("rev-parse", "HEAD") != head
        ):
            raise RuntimeError("Checkpoint measurement changed HEAD or the index")
        if (root / "sample.txt").read_bytes() != original.replace("Line 1250", "Edited").encode():
            raise RuntimeError("Checkpoint measurement changed the working file")
    print(f"startup {startup:.1f} ms")
    for name, times in readings.items():
        raw = ", ".join(f"{t:.1f}" for t in times)
        print(f"{name:8} median {statistics.median(times):7.1f} ms  [{raw}]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commits", type=int, default=500)
    parser.add_argument("--samples", type=int, default=4)
    parser.add_argument("--extra-files", type=int, default=0, help="additional clean tracked files")
    parser.add_argument(
        "--checkpoints", action="store_true", help="also measure full undo snapshots"
    )
    args = parser.parse_args()
    if not 0 <= args.extra_files <= 20000:
        parser.error("choose 0-20000 additional files")
    if args.commits < 1 or args.samples < 1:
        parser.error("commits and samples must be positive")
    isolate_git()
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(
            benchmark(
                Path(directory),
                args.commits,
                args.samples,
                extra_files=args.extra_files,
                checkpoints=args.checkpoints,
            )
        )
