"""Load and apply interactive conflict resolutions through the undo-aware Git runner."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from typing import Any

    from lazysnake.git.models import FileEntry
    from lazysnake.git.runner import Git
    from lazysnake.ui.conflicts import ConflictResult


class ConflictActions:
    """Resolve a conflicted path one marker block at a time."""

    if TYPE_CHECKING:
        git: Git
        _file_write_lock: asyncio.Lock
        _git_lock: asyncio.Lock
        push_screen: Callable[..., Any]
        notify: Callable[..., Any]
        mutate: Callable[..., Any]
        _refreshed: Callable[..., Any]

    @work(exclusive=True, group="action")
    async def resolve_conflicts(self, entry: FileEntry, *, keep_both: bool = False) -> None:
        from lazysnake.git.conflicts import load_conflicts
        from lazysnake.ui.conflicts import ConflictResult, ConflictScreen

        if not entry.unmerged:
            return
        try:
            async with self._git_lock:
                file = await load_conflicts(self.git, entry.path)
        except (GitError, ValueError, OSError) as err:
            self.notify(f"Cannot open conflict editor: {err}", severity="warning")
            return
        if keep_both:
            await self._apply_resolution(
                ConflictResult(file, ("both",) * len(file.blocks)), quick=True
            )
            return
        self.push_screen(
            ConflictScreen(file),
            lambda result: self._save_review(result) if result else None,
        )

    @work(exclusive=True, group="action")
    async def _save_review(self, result: ConflictResult) -> None:
        await self._apply_resolution(result)

    async def _apply_resolution(self, result: ConflictResult, *, quick: bool = False) -> None:
        from lazysnake.git.conflicts import check_conflicts, replace_conflicts

        file = result.file
        wrote = False
        async with self._file_write_lock:
            try:
                resolved = file.resolve(result.choices)
                async with self._git_lock:
                    await check_conflicts(self.git, file)
            except (GitError, ValueError, OSError) as err:
                self.notify(f"Cannot resolve {file.path}: {err}", severity="error")
                await self._refreshed()
                return

            async def write() -> None:
                nonlocal wrote
                await replace_conflicts(self.git, file, file.original, resolved)
                wrote = True

            async def prepare() -> None:
                if quick:
                    # A quick union already in progress finishes its write
                    # on cancellation, preserving the one-key workflow.
                    await write()
                else:
                    # The interactive edit and add are one operation. Wait
                    # for the write receipt even if its worker gets cancelled.
                    await _finish_write(write())

            ok = False
            try:
                ok = await self.mutate(
                    "resolve conflicts",
                    "add",
                    "--",
                    f":(literal){file.path}",
                    prepare=prepare,
                    success=f"Resolved and staged {file.path}",
                )
            finally:
                # A failed or cancelled add may leave an unmerged index.
                # Restore only while both the stages and replacement match.
                if wrote and not ok:
                    try:
                        async with self._git_lock:
                            await _finish_write(
                                replace_conflicts(self.git, file, resolved, file.original)
                            )
                    except GitError as err:
                        self.notify(
                            f"Cannot restore conflict markers: {err}. Undo snapshot retained.",
                            severity="error",
                            timeout=10,
                        )
            if not ok:
                await self._refreshed()


async def _finish_write(operation: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(operation)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        finally:
            raise
