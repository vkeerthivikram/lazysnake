"""Reviewed whole-tree actions from the Files panel."""

from __future__ import annotations

import asyncio
import webbrowser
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


def request_open(app: LazysnakeApp, path: str) -> None:
    root = app.git.repo_root.resolve()
    try:
        target = (root / path).resolve(strict=True)
        if not target.is_relative_to(root) or not target.is_file():
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        app.notify("Choose a regular file inside this repository.", severity="warning")
        return

    async def launch() -> None:
        try:
            if target.resolve(strict=True) != target or not target.is_file():
                raise ValueError
            if await asyncio.to_thread(webbrowser.open, target.as_uri()):
                return
        except (OSError, RuntimeError, ValueError, webbrowser.Error):
            pass
        app.notify("Could not open this file.", severity="error")

    app.confirm(f"Open {target} in the system viewer?", lambda: app.run_worker(launch()))
