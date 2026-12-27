"""Reviewed whole-tree actions from the Files panel."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import TYPE_CHECKING

from lazysnake.git.comparison import resolve_commit
from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    from lazysnake.ui.app import LazysnakeApp


def request_file_reset(app: LazysnakeApp, *, upstream: bool) -> None:
    snapshot = app.snapshot
    if upstream and not snapshot.upstream:
        app.notify("Set an upstream before resetting to it.", severity="warning")
        return
    if not snapshot.oid:
        app.notify("This branch has no commit to reset to.", severity="warning")
        return
    if upstream:
        branch = next((b for b in app.branches if b.is_head), None)
        if branch and branch.sha == snapshot.oid and branch.name == snapshot.branch:
            app.review_upstream(branch, advance=False)
        else:
            app.notify("Refresh the current branch first.", severity="warning")
        return

    async def review() -> None:
        from lazysnake.git.branch import ref_commits
        from lazysnake.git.selection import verify_destination

        try:
            async with app._git_lock:
                await verify_destination(app.git, snapshot, clean=False)
                target = await resolve_commit(app.git, "HEAD")
                commits, _ = await ref_commits(app.git, target, 1)
        except GitError as err:
            app._notify_error("reset", err)
            return
        if commits:
            app.request_reset(commits[0], destination=snapshot)

    app.run_worker(review(), group="reset-target", exclusive=True)


async def open_document(target: Path) -> None:
    """Use the desktop file association without invoking a command shell."""
    from lazysnake.git.runner import run_helper

    startfile = getattr(os, "startfile", None)
    if startfile is not None:
        await asyncio.to_thread(startfile, str(target))
        return
    opener = "/usr/bin/xdg-open" if Path("/usr/bin/xdg-open").exists() else "/usr/bin/open"
    await run_helper(opener, str(target))


def request_open(app: LazysnakeApp, path: str) -> None:
    root = app.git.repo_root.resolve()
    try:
        target = (root / path).resolve(strict=True)
        if (
            not target.is_relative_to(root)
            or target != root / path
            or not target.is_file()
            or not path.isprintable()
            or ".git" in path.casefold().split("/")
            or Path(path).is_absolute()
            or ".." in Path(path).parts
            or not str(target).isprintable()
        ):
            raise ValueError
        reviewed = target.stat()
    except (OSError, RuntimeError, ValueError):
        app.notify("Choose a regular document inside this repository.", severity="warning")
        return

    async def launch() -> None:
        try:
            current = target.stat()
            if (
                target.resolve(strict=True) != target
                or not target.is_file()
                or not os.path.samestat(current, reviewed)
                or current.st_mtime_ns != reviewed.st_mtime_ns
                or current.st_ctime_ns != reviewed.st_ctime_ns
                or current.st_mode != reviewed.st_mode
                or current.st_size != reviewed.st_size
            ):
                raise ValueError
            await open_document(target)
            return
        except (OSError, RuntimeError, ValueError):
            pass
        app.notify("Could not open this file.", severity="error")

    if (
        target.suffix.casefold()
        not in {
            ".txt",
            ".md",
            ".rst",
            ".csv",
            ".json",
            ".yaml",
            ".yml",
            ".toml",
            ".ini",
            ".xml",
            ".log",
            ".diff",
            ".patch",
            ".pdf",
            ".png",
            ".jpg",
            ".jpeg",
            ".bmp",
            ".gif",
            ".webp",
            ".mp3",
            ".mp4",
            ".wav",
            ".mov",
            ".webm",
        }
        or reviewed.st_mode & 0o111
    ):
        from lazysnake.ui.modals import InputScreen

        def accept(response: str | None) -> None:
            if response == "OPEN":
                app.run_worker(launch())

        app.push_screen(
            InputScreen(
                f"Your desktop may execute this file as a program.\n{target}\n"
                "Type OPEN only if you trust this file and its default application."
            ),
            accept,
        )
        return

    app.confirm(
        f"Open {target} in its default application? Only open trusted files.",
        lambda: app.run_worker(launch()),
    )
