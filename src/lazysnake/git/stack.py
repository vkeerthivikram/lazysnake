"""Discover ancestor branches with fast-forward updates on the current remote."""

from __future__ import annotations

from dataclasses import dataclass, field

from lazysnake.git.branch import FORMAT, Branch, check_branch, named_branch, parse_branches
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.remote import Remote, read_remotes, safe_url, valid_name
from lazysnake.git.runner import Git, GitError
from lazysnake.git.upstream import UpstreamUpdate


def _error(message: str) -> GitError:
    return GitError(["branch"], 1, "", message)


async def _push_url(git: Git, remote: Remote) -> str:
    effective = (
        await git.run("remote", "get-url", "--push", "--all", "--", remote.name)
    ).removesuffix("\n")
    if not safe_url(effective) or any(key == "mirror" for key, _ in remote.settings):
        raise _error(
            "Stack pushes require one non-mirror destination without embedded credentials."
        )
    return effective


@dataclass(frozen=True)
class StackPlan:
    current: Branch
    remote: Remote
    updates: tuple[UpstreamUpdate, ...]
    destination: str = field(repr=False)

    @classmethod
    async def review(cls, git: Git, snapshot: RepoSnapshot, *, push: bool) -> StackPlan | None:
        if not snapshot.oid or not snapshot.upstream:
            return None
        current = await named_branch(git, f"refs/heads/{snapshot.branch}")
        if (
            not current.is_head
            or current.sha != snapshot.oid
            or current.upstream != snapshot.upstream
        ):
            raise _error("The current branch or upstream changed. Refresh first.")
        name = (
            await git.run("for-each-ref", "--format=%(upstream:remotename)", current.ref)
        ).strip()
        if not valid_name(name):
            return None
        remote = (await read_remotes(git)).get(name)
        if remote is None:
            raise _error("The remote is missing.")
        raw, truncated = await git.run(
            "for-each-ref",
            f"--merged={current.sha}",
            f"--format={FORMAT}",
            "refs/heads",
            max_output_bytes=1024 * 1024,
        )
        if truncated:
            raise _error("Too many branches to review the stack.")
        updates: list[UpstreamUpdate] = []
        for branch in parse_branches(raw):
            if (
                branch.is_head
                or branch.in_worktree
                or branch.sha == current.sha
                or not branch.track
                or not branch.upstream.startswith(name + "/")
            ):
                continue
            if len(updates) >= 32:
                raise _error("Review more than 32 stacked updates individually.")
            # Deleted tracking branches do not have a tip to verify.
            ref = (await git.run("for-each-ref", "--format=%(upstream)", branch.ref)).strip()
            if not ref.startswith(f"refs/remotes/{name}/"):
                continue
            if not await git.run("for-each-ref", "--format=%(objectname)", ref):
                continue
            change = await UpstreamUpdate.review(git, branch)
            if change.remote != remote:
                continue
            if (
                (change.outgoing and not change.incoming)
                if push
                else (change.incoming and not change.outgoing)
            ):
                updates.append(change)
        if not updates:
            return None
        destination = ""
        if push:
            top = await UpstreamUpdate.review(git, current)
            if top.incoming:
                raise _error("Pull the current upstream before pushing the stack.")
            updates.insert(0, top)
            destination = await _push_url(git, remote)
            targets = [item.target.ref for item in updates]
            if len(set(targets)) != len(targets):
                raise _error("Multiple branches track the same destination.")
        return cls(current, remote, tuple(updates), destination)

    async def check(self, git: Git) -> None:
        await check_branch(git, self.current, review="the branch stack")
        for item in self.updates:
            await item.check(git)
            if self.destination:
                upstream = (
                    await git.run("for-each-ref", "--format=%(upstream:remoteref)", item.local.ref)
                ).strip()
                prefix = f"refs/remotes/{self.remote.name}/"
                if upstream != "refs/heads/" + item.target.ref.removeprefix(prefix):
                    raise _error("Review custom tracking refspecs individually.")
        if self.destination and await _push_url(git, self.remote) != self.destination:
            raise _error("Push destination changed. Review the stack again.")

    def push_args(self) -> list[str]:
        args = [
            "push",
            "--progress",
            "--atomic",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "--",
            self.remote.name,
        ]
        for change in self.updates:
            prefix = f"refs/remotes/{self.remote.name}/"
            if not self.destination or not change.target.ref.startswith(prefix):
                raise _error("Unsupported tracking destination.")
            args.append(f"{change.local.sha}:refs/heads/{change.target.ref.removeprefix(prefix)}")
        return args
