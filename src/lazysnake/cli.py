"""Command-line entry point for lazysnake."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from lazysnake import __version__


def _repository_path(argv: list[str]) -> Path:
    if not argv:
        return Path.cwd()

    import argparse

    parser = argparse.ArgumentParser(
        prog="lazysnake",
        description="A lazygit-style TUI for git, in Python.",
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("path", nargs="?", type=Path, help="repository or subdirectory")
    target.add_argument("-C", "--path", dest="directory", type=Path, help="run in this repository")
    parser.add_argument("--version", action="version", version=f"lazysnake {__version__}")
    args = parser.parse_args(argv)
    return (args.directory or args.path or Path.cwd()).expanduser()


def main(argv: list[str] | None = None) -> int:
    path = _repository_path(sys.argv[1:] if argv is None else argv)
    if not path.is_dir():
        print(f"lazysnake: not a directory: {path}", file=sys.stderr)
        return 1
    if not shutil.which("git"):
        print("lazysnake: install Git and make sure git is on PATH.", file=sys.stderr)
        return 1

    # Help, version and invalid paths should not import the terminal UI.
    import asyncio

    from lazysnake.git.runner import Git, GitError

    try:
        git = asyncio.run(Git.discover(path))
    except (GitError, OSError) as exc:
        print(f"lazysnake: cannot open {path.resolve()}: {exc}", file=sys.stderr)
        return 1

    from lazysnake.config import load_config
    from lazysnake.recent import record_recent

    # Textual reads this once on import. Its screen timer sleeps when idle,
    # but a selection and the resulting Git diff may span multiple frames.
    # Keep explicit user limits and don't pass our default to child tools.
    default_fps = "TEXTUAL_FPS" not in os.environ
    if default_fps:
        os.environ["TEXTUAL_FPS"] = "180"
    try:
        from lazysnake.ui.app import LazysnakeApp
    finally:
        if default_fps:
            os.environ.pop("TEXTUAL_FPS", None)

    config = load_config()
    record_recent(git.repo_root)
    LazysnakeApp(git, config=config).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
