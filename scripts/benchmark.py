"""Time headless renders on the same synthetic 500-commit history each run."""

import asyncio
import os
import statistics
import tempfile
import time
from pathlib import Path

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp


def isolate_git() -> None:
    """Keep Git settings and hook-provided repository paths out of test repos."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            del os.environ[key]
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"


async def populate(git: Git) -> None:
    await git.run("init", "-b", "main")
    content = "".join(f"line {i}\n" for i in range(2500))
    # One blob makes history size independent of the file contents.
    stream = [f"blob\nmark :1\ndata {len(content)}\n{content}\n"]
    for i in range(500):
        subject = f"subject {i}"
        stream.append(
            f"commit refs/heads/main\ncommitter Bench <bench@example.org> {1700000000 + i} +0000\n"
            f"data {len(subject)}\n{subject}\nM 100644 :1 demo.txt\n\n"
        )
    await git.run("fast-import", "--quiet", input="".join(stream))
    await git.run("read-tree", "--reset", "-u", "HEAD")
    (git.repo_root / "demo.txt").write_text(
        content.replace("line 10\n", "changed 10\n"), newline="\n"
    )


async def benchmark(directory: Path) -> None:
    git = Git(directory)
    await populate(git)
    app = LazysnakeApp(git, config=Config(poll_seconds=60))
    started = time.perf_counter()
    samples = []
    async with app.run_test(size=(125, 42)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        first = time.perf_counter() - started
        assert len(app.commits) == 500 and app.diff_view.current_fd
        for _ in range(4):
            started = time.perf_counter()
            await app.refresh_state(force=True).wait()
            await app.workers.wait_for_complete()
            await pilot.pause()
            samples.append(time.perf_counter() - started)
    print(f"First render {first:.4f} s")
    print(f"Median forced refresh {statistics.median(samples):.4f} s ({len(samples)} samples)")


if __name__ == "__main__":
    isolate_git()
    with tempfile.TemporaryDirectory(prefix="lazysnake-benchmark-") as directory:
        asyncio.run(benchmark(Path(directory)))
