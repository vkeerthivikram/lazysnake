"""Pin a branch and its configured upstream across review, update and undo."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lazysnake.git.branch import Branch, check_branch, named_branch
from lazysnake.git.remote import Remote, read_remotes
from lazysnake.git.runner import Git, GitError
from lazysnake.git.worktree import parse_worktrees


def _error(reason: str) -> GitError:
    return GitError(["branch"], 1, "", reason)


@dataclass(frozen=True)
class UpstreamUpdate:
    local: Branch
    target: Branch
    outgoing: int
    incoming: int
    remote: Remote | None

    @classmethod
    async def review(cls, git: Git, branch: Branch, *, advance: bool = False) -> UpstreamUpdate:
        if branch.is_remote or not branch.upstream:
            raise _error("Choose a local branch with an upstream.")
        await check_branch(git, branch)
        ref = (await git.run("for-each-ref", "--format=%(upstream)", branch.ref)).strip()
        if not ref.startswith(("refs/remotes/", "refs/heads/")) or branch.ref == ref:
            raise _error("Choose a different upstream first.")
        target = await named_branch(git, ref)
        if target.ref != ref:
            raise _error("The upstream no longer exists.")
        counts = await git.run(
            "rev-list", "--left-right", "--count", f"{branch.sha}...{target.sha}", "--"
        )
        outgoing, incoming = map(int, counts.split())
        if advance and not incoming and not outgoing:
            raise _error("Branch already matches its upstream.")
        if advance and outgoing:
            # Only permit recovery from a rewrite if the exact local tip
            # was previously a tip of this upstream. Never infer this from
            # the merge base alone, which can strand local commits.
            history, truncated = await git.run(
                "reflog", "show", "--format=%H", ref, max_output_bytes=1024 * 1024
            )
            if truncated or branch.sha not in history.splitlines():
                raise _error("Local commits would be lost. Review a reset instead.")
        remote = await cls._remote(git, branch)
        plan = cls(branch, target, outgoing, incoming, remote)
        await plan.check(git)
        return plan

    @staticmethod
    async def _remote(git: Git, branch: Branch) -> Remote | None:
        name = (
            await git.run("for-each-ref", "--format=%(upstream:remotename)", branch.ref)
        ).strip()
        if name == ".":
            return None
        remote = (await read_remotes(git)).get(name)
        if remote is None:
            raise _error("The upstream remote is missing.")
        return remote

    async def check(self, git: Git) -> None:
        await check_branch(git, self.local, review="the upstream update")
        await check_branch(git, self.target, review="the upstream update")
        upstream = await git.run("for-each-ref", "--format=%(upstream)", self.local.ref)
        if (
            upstream.strip() != self.target.ref
            or await self._remote(git, self.local) != self.remote
        ):
            raise _error("Upstream changed. Review the update again.")
        if not self.local.is_head:
            await self._check_unused(git)

    async def _check_unused(self, git: Git) -> None:
        trees = parse_worktrees(await git.run("worktree", "list", "--porcelain", "-z"))
        if any(tree.branch == self.local.ref for tree in trees):
            raise _error("This branch is checked out in a worktree.")
        # A rebase or bisect temporarily detaches HEAD while reserving a branch.
        for tree in trees:
            if tree.detached:
                for state in ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"):
                    path = await git.run("-C", tree.path, "rev-parse", "--git-path", state)
                    marker = Path(tree.path) / path.removesuffix("\n")
                    try:
                        name = (
                            marker.read_bytes().rstrip(b"\r\n").decode("utf-8", "surrogateescape")
                        )
                    except FileNotFoundError:
                        continue
                    except OSError as err:
                        raise _error("Could not verify worktree state.") from err
                    if name in (self.local.ref, self.local.name):
                        raise _error("Finish the operation in the other worktree first.")

    async def restore(self, git: Git, *, redo: bool) -> None:
        """Compare and swap an inactive branch, leaving HEAD, index and files alone."""
        if self.local.is_head:
            raise _error("The current branch requires a working tree reset.")
        old, new = self.local.sha, self.target.sha
        commands = ""
        if redo:
            await self.check(git)
            commands = f"verify {self.target.ref} {new}\n"
        else:
            old, new = new, old
            await self._check_unused(git)
            current = await named_branch(git, self.local.ref)
            if current.sha != old or current.in_worktree:
                raise _error("Branch changed since the update.")
        await git.run(
            "update-ref",
            "--no-deref",
            "-m",
            "lazysnake: update tracking branch",
            "--stdin",
            input=commands + f"update {self.local.ref} {new} {old}\n",
        )
