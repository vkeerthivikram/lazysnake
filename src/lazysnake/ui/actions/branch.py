"""Branches-panel actions: checkout, create/delete, merge, fast-forward,
rebase-onto, upstream wiring.

``BranchActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm``, ``run_git``, ``notify``,
``refresh_state``, ``snapshot`` and ``git``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.branch import Branch, check_branch, named_branch, ref_commits
from lazysnake.git.remote import Remote, read_remotes
from lazysnake.git.runner import GitError
from lazysnake.git.upstream import UpstreamUpdate
from lazysnake.ui.actions.flow import FlowActions

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable
    from typing import Any

    from lazysnake.config import Config
    from lazysnake.git.history_actions import HistoryAction
    from lazysnake.git.log import Commit
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.ui.branch import TrackingChoice


class BranchActions(FlowActions):
    """Everything the Branches panel triggers."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        git: Git
        config: Config
        _git_lock: asyncio.Lock
        _notify_error: Callable[..., Any]
        snapshot: RepoSnapshot
        branches: list[Branch]
        remote_branches: list[Branch]
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        run_worker: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        request_reset: Callable[..., Any]
        bisect_mark: Callable[..., Any]
        refresh_state: Callable[..., Any]
        _refreshed: Callable[..., Any]

    @work(exclusive=True, group="action")
    async def checkout_branch(self, branch: Branch) -> None:
        await self._checkout(branch)

    def request_checkout_by_name(self) -> None:
        from lazysnake.ui.modals import InputScreen

        self.push_screen(
            InputScreen("Switch to a local or remote branch", placeholder="feature or origin/name"),
            lambda name: self.checkout_by_name(name) if name else None,
        )

    @work(exclusive=True, group="action")
    async def checkout_by_name(self, name: str) -> None:
        try:
            branch = await named_branch(self.git, name)
        except GitError as err:
            reason = "No previous local branch." if name == "-" else str(err)
            self.notify(reason, severity="warning")
            return
        await self._checkout(branch)

    async def _checkout(self, branch: Branch) -> None:
        if branch.is_head:
            self.notify(f"Already on {branch.name}")
            return
        args = ("--track", branch.ref) if branch.is_remote else ("--no-guess", "--", branch.name)
        await self.mutate(
            "checkout",
            "switch",
            "--no-overwrite-ignore",
            *args,
            prepare=lambda: check_branch(self.git, branch),
            success=f"Switched to {branch.short_name}",
            refresh_on_error=True,
        )

    @work(exclusive=True, group="action")
    async def request_force_checkout(self, branch: Branch) -> None:
        from lazysnake.git.history_actions import HistoryAction

        if branch.is_remote or branch.in_worktree or branch.is_head:
            self.notify("Select another available local branch.", severity="warning")
            return
        try:
            async with self._git_lock:
                await check_branch(self.git, branch)
                commits, _ = await ref_commits(self.git, branch.sha, 1)
                if not commits:
                    raise GitError(["switch"], 1, "", "Cannot verify the selected commit.")
                # --discard-changes has the same tracked/untracked hazards as a hard reset.
                plan = await HistoryAction.review(self.git, self.snapshot, commits[0], "hard")
        except GitError as err:
            self._notify_error("force checkout", err)
            return
        self.confirm(
            f"Force switch from {plan.branch} to {branch.name} ({branch.sha[:12]})?\n"
            "Discard ALL staged and unstaged tracked edits.",
            lambda: self._force_checkout(branch, plan),
        )

    @work(exclusive=True, group="action")
    async def _force_checkout(self, branch: Branch, plan: HistoryAction) -> None:
        async def verify() -> None:
            await plan.check(self.git)
            await check_branch(self.git, branch)

        await self.mutate(
            "force checkout",
            "switch",
            "--discard-changes",
            "--no-overwrite-ignore",
            "--no-recurse-submodules",
            "--no-guess",
            "--",
            branch.name,
            prepare=verify,
            refresh_on_error=True,
            success=f"Switched to {branch.name}",
        )

    def request_rename_branch(self, branch: Branch) -> None:
        from lazysnake.ui.modals import InputScreen

        if branch.is_remote or (branch.in_worktree and not branch.is_head):
            self.notify("Rename a local branch in its own worktree.", severity="warning")
            return

        def submit(name: str | None) -> None:
            if not name or name == branch.name:
                return
            self.confirm(
                f"Rename local branch '{branch.name}' to '{name}'?\n"
                "Undo restores the old ref but keeps the new name and its settings.",
                lambda: self.rename_branch(branch, name),
            )

        self.push_screen(InputScreen(f"New name for {branch.name}", prefill=branch.name), submit)

    @work(exclusive=True, group="action")
    async def rename_branch(self, branch: Branch, name: str) -> None:
        async def verify() -> None:
            if branch.is_remote or (branch.in_worktree and not branch.is_head):
                raise GitError(["branch"], 1, "", "Select a local branch in this worktree.")
            await check_branch(self.git, branch)
            # --branch would expand @{-1}. Validate a literal ref first.
            await self.git.run("check-ref-format", f"refs/heads/{name}")
            await self.git.run("check-ref-format", "--branch", name)
            if await self.git.run("for-each-ref", f"refs/heads/{name}", "--format=%(refname)"):
                raise GitError(["branch"], 1, "", "This branch name is already in use.")

        await self.mutate(
            "rename branch",
            "branch",
            "-m",
            "--",
            branch.name,
            name,
            prepare=verify,
            success=f"Renamed {branch.name} to {name}",
            refresh_on_error=True,
        )

    def show_ref_history(self, sha: str, name: str) -> None:
        from lazysnake.ui.branch import RefHistoryScreen

        self.push_screen(RefHistoryScreen(self.git, sha, name, limit=self.config.log_limit))

    def request_ref_reset(self, sha: str) -> None:
        self._resolve_commit(sha, self.request_reset)

    def request_ref_bisect(self, sha: str, verdict: str) -> None:
        self._resolve_commit(sha, lambda commit: self.bisect_mark(commit, verdict))

    @work(exclusive=True, group="ref-resolve")
    async def _resolve_commit(self, sha: str, action: Callable[[Commit], object]) -> None:
        try:
            commits, _ = await ref_commits(self.git, sha, 1)
        except GitError as err:
            self.notify(str(err), severity="error")
            return
        if commits:
            action(commits[0])
        else:
            self.notify("The selected ref has no commits.", severity="warning")

    def request_create_branch(self, start: str | None = None) -> None:
        from lazysnake.ui.modals import InputScreen

        tip = start[:12] if start else "HEAD"
        self.push_screen(
            InputScreen(f"Create and switch to a branch from {tip}", placeholder="feature/…"),
            lambda name: self.create_branch(name, start=start) if name else None,
        )

    @work(exclusive=True, group="action")
    async def create_branch(self, name: str, *, start: str | None = None) -> None:
        await self.mutate(
            "create branch",
            "switch",
            "-c",
            name,
            *([start] if start else []),
            success=f"Created and switched to {name}",
        )

    def request_delete_branch(self, branch: Branch, *, force: bool = False) -> None:
        if branch.is_remote:
            prompt = (
                f"Delete remote branch '{branch.name}'?\n"
                f"Delete on {branch.name.split('/', 1)[0]} only if still at {branch.sha[:12]}."
            )
        elif branch.is_head:
            self.notify("Cannot delete the branch you are on", severity="warning")
            return
        elif force:
            prompt = f"FORCE delete branch '{branch.name}'?\nUnmerged commits become unreachable."
        else:
            prompt = f"Delete branch '{branch.name}'?"
        self.confirm(prompt, lambda: self.delete_branch(branch, force=force))

    @work(exclusive=True, group="action")
    async def delete_branch(self, branch: Branch, *, force: bool = False) -> None:
        if branch.is_remote:
            # The ref prefix IS the remote (origin/feat → origin,
            # mirror/feat → mirror); never assume it is "origin".
            remote = branch.name.split("/", 1)[0]
            ref = f"refs/heads/{branch.short_name}"
            await self.mutate(
                "delete branch",
                "push",
                f"--force-with-lease={ref}:{branch.sha}",
                remote,
                "--delete",
                ref,
                success=f"Deleted {branch.name}",
            )
        else:

            async def verify() -> None:
                tip = await self.git.run("rev-parse", "--verify", branch.ref)
                if tip.strip() != branch.sha:
                    raise GitError(["branch"], 1, "", "Branch tip changed. Review it again.")

            await self.mutate(
                "delete branch",
                "branch",
                "-D" if force else "-d",
                "--",
                branch.name,
                prepare=verify,
                refresh_on_error=True,
                success=f"Deleted {branch.name}",
            )

    # conflicts ---------------------------------------------------------------

    @work(exclusive=True, group="action")
    async def merge_branch(self, branch: Branch) -> None:
        if branch.is_head:
            self.notify("Already on that branch — nothing to merge", severity="warning")
            return
        await self.mutate(
            "merge",
            "merge",
            "--no-edit",
            branch.ref,
            success=f"Merged {branch.name}",
            refresh_on_error=True,
            # Evaluated only after a failure (a mid-merge poll can flip
            # in_conflict), exactly like the old inline check.
            conflict_hint=lambda: (
                "Conflicts! Resolve with o/t in the Files panel"
                if self.snapshot.in_conflict
                else None
            ),
        )

    # branch extras --------------------------------------------------------

    @work(exclusive=True, group="action")
    async def fast_forward_branch(self, branch: Branch) -> None:
        await self.mutate(
            "fast-forward",
            "merge",
            "--ff-only",
            branch.ref,
            success=f"Fast-forwarded to {branch.name}",
        )

    _rebase_base: Commit | None = None

    def mark_rebase_base(self, commit: Commit) -> None:
        if self._rebase_base and self._rebase_base.sha == commit.sha:
            self._rebase_base = None
            self.notify("Rebase base cleared")
        else:
            self._rebase_base = commit
            self.notify(f"Rebase commits after {commit.short_sha}. Choose a branch and press r.")

    def request_rebase_onto(self, branch: Branch) -> None:
        base, snapshot = self._rebase_base, self.snapshot
        scope = f"commits after {base.short_sha}" if base else "current branch"
        self.confirm(
            f"Rebase {scope} onto '{branch.name}' ({branch.sha[:10]})?",
            lambda: self.rebase_onto(branch, base, snapshot),
        )

    @work(exclusive=True, group="action")
    async def rebase_onto(
        self,
        branch: Branch,
        base: Commit | None = None,
        snapshot: RepoSnapshot | None = None,
    ) -> None:
        from lazysnake.git.selection import verify_destination

        expected = snapshot or self.snapshot

        async def validate() -> None:
            await verify_destination(self.git, expected, clean=True)
            await check_branch(self.git, branch)
            if base:
                if not expected.oid or expected.oid == base.sha:
                    raise GitError(["rebase"], 1, "", "Choose a base below HEAD.")
                await self.git.run("merge-base", "--is-ancestor", base.sha, expected.oid)

        args = ("--onto", branch.sha, base.sha) if base else (branch.ref,)
        ok = await self.mutate(
            "rebase",
            "rebase",
            *args,
            prepare=validate,
            success=f"Rebased onto {branch.name}",
            refresh_on_error=True,
            conflict_hint="Fix conflicts or press K to abort the rebase",
        )
        if ok and base == self._rebase_base:
            self._rebase_base = None

    async def _remote_for(self, branch: Branch | None = None) -> str:
        """The remote a remote-facing action should target.

        Prefers the branch's own ref prefix (``origin/feat`` →
        ``origin``), then the branch's configured upstream, then asks
        git: the sole remote when there is exactly one, else ``origin``
        if it exists, else the first remote alphabetically. Falls back
        to ``origin`` only when git cannot be asked at all.
        """
        if branch is not None:
            if branch.is_remote and "/" in branch.name:
                return branch.name.split("/", 1)[0]
            if branch.upstream and "/" in branch.upstream:
                return branch.upstream.split("/", 1)[0]
        try:
            remotes = (await self.git.run("remote")).split()
        except GitError:
            remotes = []
        if len(remotes) == 1:
            return remotes[0]
        if "origin" in remotes:
            return "origin"
        return remotes[0] if remotes else "origin"

    def request_set_upstream(self, branch: Branch) -> None:
        self.set_upstream(branch, confirm=True)

    def request_tracking_options(self, branch: Branch) -> None:
        from lazysnake.ui.branch import TrackingScreen

        if branch.is_remote:
            self.request_set_upstream(branch)
            return

        def select(choice: TrackingChoice | None) -> None:
            if choice is None:
                return
            if choice.operation in ("reset", "advance"):
                self.review_upstream(branch, advance=choice.operation == "advance")
            elif choice.operation == "clear":
                self.confirm(
                    f"Stop tracking '{branch.upstream}' on '{branch.name}'?\n"
                    "Undo cannot restore tracking settings.",
                    lambda: self.unset_upstream(branch),
                )
            elif choice.target:
                self.set_upstream(branch, confirm=True, target=choice.target)

        self.push_screen(TrackingScreen(branch, self.remote_branches), select)

    @work(exclusive=True, group="action")
    async def review_upstream(self, branch: Branch, *, advance: bool) -> None:
        from lazysnake.git.history_actions import HistoryAction

        snapshot = self.snapshot
        history = None
        try:
            async with self._git_lock:
                change = await UpstreamUpdate.review(self.git, branch, advance=advance)
                if branch.is_head:
                    commits, _ = await ref_commits(self.git, change.target.sha, 1)
                    if not commits:
                        raise GitError(["branch"], 1, "", "Could not load the upstream commit.")
                    if not advance:
                        self.request_reset(commits[0], destination=snapshot, tracking=change)
                        return
                    history = await HistoryAction.review(self.git, snapshot, commits[0], "hard")
                    if history.staged or history.unstaged:
                        raise GitError(["branch"], 1, "", "Commit or stash tracked changes first.")
                elif not change.outgoing and not change.incoming:
                    self.notify("Branch already matches its upstream.")
                    return
        except GitError as err:
            self._notify_error("upstream update", err)
            return
        verb = "Fast-forward" if advance and not change.outgoing else "Reset"
        effect = (
            "Update tracked files and index."
            if history
            else "Leave the checkout and index untouched."
        )
        if advance and change.outgoing:
            effect += "\nThe old tip appears in the upstream reflog."
        self.confirm(
            f"{verb} {branch.name} ({branch.sha[:12]}) to "
            f"{change.target.ref} ({change.target.sha[:12]})?\n"
            f"{change.outgoing} commit(s) leave this branch. {change.incoming} enter.\n{effect}",
            lambda: self.apply_upstream_update(change, history),
        )

    @work(exclusive=True, group="action")
    async def apply_upstream_update(
        self, change: UpstreamUpdate, history: HistoryAction | None
    ) -> None:
        success = f"Updated {change.local.name} to {change.target.sha[:12]}"
        if history is None:
            await self.mutate(
                "update branch", ref_change=change, success=success, refresh_on_error=True
            )
            return

        async def verify() -> None:
            await history.check(self.git)
            await change.check(self.git)

        # --keep refuses to overwrite new local changes. The reviewed SHA
        # and reflog check above also cover an upstream rewritten by force.
        await self.mutate(
            "update branch",
            "reset",
            "--keep",
            "--no-recurse-submodules",
            change.target.sha,
            "--",
            prepare=verify,
            success=success,
            refresh_on_error=True,
        )

    @work(exclusive=True, group="action")
    async def unset_upstream(self, branch: Branch) -> None:
        await self.mutate(
            "clear upstream",
            "branch",
            "--unset-upstream",
            "--",
            branch.name,
            checkpoint=False,
            prepare=lambda: check_branch(self.git, branch),
            refresh_on_error=True,
            success=f"Cleared upstream of {branch.name}",
        )

    @work(exclusive=True, group="action")
    async def set_upstream(
        self, branch: Branch, *, confirm: bool = False, target: Branch | None = None
    ) -> None:
        # A remote row chooses the source. A local row chooses the destination.
        name = await self._remote_for(target or branch)
        tracking: Branch | None
        if branch.is_remote:
            local = next((b for b in self.branches if b.is_head), None)
            tracking = branch
        else:
            local = branch
            ref = f"{name}/{branch.name}"
            tracking = target or next((b for b in self.remote_branches if b.name == ref), None)
        if local is None:
            self.notify("Check out a local branch with a commit first.", severity="warning")
            return
        try:
            remote = (await read_remotes(self.git)).get(name)
        except GitError as err:
            self.notify(str(err), severity="error")
            return
        if tracking is None or remote is None:
            self.notify("Fetch the remote branch first.", severity="warning")
            return
        if confirm:
            self.confirm(
                f"Set upstream of '{local.name}' to '{tracking.name}'?\n"
                "Undo cannot restore tracking settings.",
                lambda: self.run_worker(
                    self._apply_upstream(local, tracking, remote), exclusive=True, group="action"
                ),
            )
        else:
            await self._apply_upstream(local, tracking, remote)

    async def _apply_upstream(self, local: Branch, tracking: Branch, remote: Remote) -> None:
        async def verify() -> None:
            for expected in (local, tracking):
                await check_branch(self.git, expected, review="the upstream")
            if (await read_remotes(self.git)).get(remote.name) != remote:
                raise GitError(["branch"], 1, "", "Remote changed. Review the upstream again.")

        await self.mutate(
            "set upstream",
            "branch",
            "--set-upstream-to",
            tracking.ref,
            "--",
            local.name,
            checkpoint=False,
            prepare=verify,
            refresh_on_error=True,
            success=f"Upstream of {local.name} set to {tracking.name}",
        )
