"""Review bisect progress and classify the revision Git has selected."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.bisect import BisectState
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.keymap import Keymap
    from lazysnake.ui.bisect import BisectChoice


class BisectActions:
    if TYPE_CHECKING:
        git: Git
        keymap: Keymap
        snapshot: RepoSnapshot
        mutate: Callable[..., Any]
        _refreshed: Callable[..., Any]
        _notify_error: Callable[..., Any]
        push_screen_wait: Callable[..., Any]
        notify: Callable[..., Any]
        confirm: Callable[..., Any]

    @work(exclusive=True, group="action")
    async def action_bisect_view(self) -> None:
        from lazysnake.git.bisect import bisect_state
        from lazysnake.ui.bisect import BisectScreen

        while True:
            try:
                state = await bisect_state(self.git)
            except GitError as err:
                self._notify_error("bisect view", err)
                return
            if state.active != self.snapshot.bisecting:
                await self._refreshed()
            result: BisectChoice | None = await self.push_screen_wait(
                BisectScreen(state, self.keymap)
            )
            if result is None:
                return
            if result.action == "reset":
                self.request_bisect_reset(state)
                return
            await self._mark_test(state, result.action)

    @work(exclusive=True, group="bisect-review")
    async def request_bisect_reset(self, reviewed: BisectState | None = None) -> None:
        from lazysnake.git.bisect import bisect_state

        try:
            state = reviewed or await bisect_state(self.git)
        except GitError as err:
            self._notify_error("bisect reset", err)
            return
        if not state.active:
            self.notify("No bisect in progress", severity="warning")
            return
        self.confirm("Reset the bisect in progress?", lambda: self.bisect_reset(state))

    @work(exclusive=True, group="action")
    async def bisect_reset(self, reviewed: BisectState | None = None) -> None:
        from lazysnake.git.bisect import bisect_state

        async def validate() -> None:
            if reviewed is not None and reviewed != await bisect_state(self.git):
                raise GitError(["bisect", "reset"], 1, "", "Bisect changed. Review it again.")

        await self.mutate(
            "bisect reset",
            "bisect",
            "reset",
            prepare=validate,
            refresh_on_error=True,
            success="Bisect reset",
        )

    async def _mark_test(self, state: BisectState, verdict: str) -> None:
        from lazysnake.git.bisect import verify_bisect_test

        if state.current is None or verdict not in ("good", "bad", "skip"):
            return

        async def validate() -> None:
            await verify_bisect_test(self.git, state)

        await self.mutate(
            f"bisect {verdict}",
            "bisect",
            verdict,
            state.current.sha,
            prepare=validate,
            # Git records the final skipped revision even when it returns 2
            # because it cannot identify one first bad commit.
            refresh_on_error=True,
        )
