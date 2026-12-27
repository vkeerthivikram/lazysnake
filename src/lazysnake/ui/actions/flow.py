"""Run each local Git Flow change through the shared checkpoint and writer lock."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.branch import Branch
    from lazysnake.git.flow import FlowPlan
    from lazysnake.git.runner import Git


class FlowActions:
    if TYPE_CHECKING:
        git: Git
        snapshot: RepoSnapshot
        _git_lock: asyncio.Lock
        _notify_error: Callable[..., Any]
        notify: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        push_screen_wait: Callable[..., Any]

    @work(exclusive=True, group="action")
    async def request_git_flow(self, branch: Branch | None) -> None:
        from lazysnake.git.flow import FlowConfig, FlowPlan
        from lazysnake.ui.flow import FlowChoice, FlowScreen
        from lazysnake.ui.modals import InputScreen

        original = self.snapshot
        try:
            config = await FlowConfig.read(self.git)
            choice: FlowChoice | None = await self.push_screen_wait(FlowScreen(config, branch))
            if not choice:
                return
            if choice.kind == "finish":
                if branch is None:
                    return
                plan = await FlowPlan.finish(self.git, config, branch)
            else:
                suffix = await self.push_screen_wait(
                    InputScreen(f"New {choice.kind} name or version")
                )
                if not suffix:
                    return
                plan = await FlowPlan.start(self.git, config, choice.kind, suffix)
            async with self._git_lock:
                await plan.verify(self.git, original, plan.targets)
        except GitError as err:
            self._notify_error("Git Flow", err)
            return
        self.confirm(plan.prompt, lambda: self._apply_flow(plan, original))

    @work(exclusive=True, group="action")
    async def _apply_flow(self, plan: FlowPlan, current: RepoSnapshot) -> None:
        switch = ("switch", "--no-overwrite-ignore", "--no-recurse-submodules")
        if plan.new_name:
            await self.mutate(
                "start Git Flow branch",
                *switch,
                "--no-track",
                "-c",
                plan.new_name,
                plan.source.sha,
                prepare=partial(plan.verify, self.git, current, ()),
                success=f"Started {plan.new_name}",
                refresh_on_error=True,
            )
            return

        expected = list(plan.targets)
        for i, target in enumerate(plan.targets):
            if current.branch != target.name:
                if not await self.mutate(
                    "Git Flow switch",
                    *switch,
                    "--no-guess",
                    "--",
                    target.name,
                    prepare=partial(plan.verify, self.git, current, tuple(expected)),
                    refresh_on_error=True,
                ):
                    return
                current = RepoSnapshot(branch=target.name, oid=target.sha)
            if not await self.mutate(
                "Git Flow merge",
                "merge",
                "--no-ff",
                "--no-edit",
                "--no-autostash",
                "--no-overwrite-ignore",
                "-m",
                f"Merge {plan.source.name} into {target.name}",
                plan.source.sha,
                prepare=partial(plan.verify, self.git, current, tuple(expected)),
                refresh_on_error=True,
                conflict_hint="Resolve with R or abort with K. Then review Finish again.",
            ):
                return
            try:
                current = await plan.merged_head(self.git, target)
                assert current.oid is not None
                expected[i] = replace(target, sha=current.oid)
            except GitError as err:
                self._notify_error("Git Flow", err)
                return

        if plan.tag and not plan.tagged:
            if not await self.mutate(
                "Git Flow version tag",
                "tag",
                "-a",
                "-m",
                plan.tag,
                "--",
                plan.tag,
                plan.source.sha,
                prepare=partial(plan.verify, self.git, current, tuple(expected)),
                refresh_on_error=True,
            ):
                return
        self.notify(f"Finished {plan.source.name} locally. Source branch kept.")
