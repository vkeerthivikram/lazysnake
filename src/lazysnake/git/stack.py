"""Discover ancestor branches with fast-forward updates on the current remote."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from lazysnake.config import MAIN_BRANCHES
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


async def _boundaries(git: Git, remote: str, branches: tuple[str, ...]) -> tuple[str, ...]:
    # Exclude tips already merged into either the local mainline or its
    # remote counterpart, even if the local mainline has not caught up.
    refs = {
        prefix + name for prefix in ("refs/heads/", f"refs/remotes/{remote}/") for name in branches
    }
    raw, truncated = await git.run(
        "for-each-ref",
        "--format=%(refname)%00%(objectname)",
        *sorted(refs),
        max_output_bytes=1024 * 1024,
    )
    if truncated:
        raise _error("Cannot verify all main branches.")
    return tuple(
        line.partition("\0")[2] for line in raw.split("\n") if line.partition("\0")[0] in refs
    )


@dataclass(frozen=True)
class StackPlan:
    current: Branch
    remote: Remote
    updates: tuple[UpstreamUpdate, ...]
    destination: str = field(repr=False)
    main_branches: tuple[str, ...]
    boundaries: tuple[str, ...]

    @classmethod
    async def review(
        cls,
        git: Git,
        snapshot: RepoSnapshot,
        *,
        push: bool,
        setup: str | None = None,
        main_branches: tuple[str, ...] = MAIN_BRANCHES,
    ) -> StackPlan | None:
        if setup is not None:
            if not push or not snapshot.oid or snapshot.upstream or not valid_name(setup):
                raise _error("Review the branch and remote before setting an upstream.")
        elif not snapshot.oid or not snapshot.upstream or snapshot.branch in main_branches:
            return None
        current = await named_branch(git, f"refs/heads/{snapshot.branch}")
        if (
            not current.is_head
            or current.sha != snapshot.oid
            or current.upstream != (snapshot.upstream or "")
        ):
            raise _error("The current branch or upstream changed. Refresh first.")
        name = (
            setup
            or (
                await git.run("for-each-ref", "--format=%(upstream:remotename)", current.ref)
            ).strip()
        )
        if not valid_name(name):
            return None
        remote = (await read_remotes(git)).get(name)
        if remote is None:
            raise _error("The remote is missing.")
        boundaries = await _boundaries(git, name, main_branches)
        if current.name in main_branches:
            return cls(current, remote, (), await _push_url(git, remote), main_branches, boundaries)
        raw, truncated = await git.run(
            "for-each-ref",
            f"--merged={current.sha}",
            *(f"--no-merged={tip}" for tip in boundaries),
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
                or branch.name in main_branches
                or branch.upstream.removeprefix(name + "/") in main_branches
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
        if not updates and setup is None:
            return None
        destination = ""
        if push and setup is None:
            top = await UpstreamUpdate.review(git, current)
            if top.incoming:
                raise _error("Pull the current upstream before pushing the stack.")
            updates.insert(0, top)
        if push:
            destination = await _push_url(git, remote)
            targets = [item.target.ref for item in updates]
            if setup is not None:
                targets.append(f"refs/remotes/{name}/{current.name}")
            if len(set(targets)) != len(targets):
                raise _error("Multiple branches track the same destination.")
        return cls(current, remote, tuple(updates), destination, main_branches, boundaries)

    @property
    def setup(self) -> bool:
        return not self.current.upstream

    @property
    def lower_count(self) -> int:
        # Only a push to an existing upstream includes the top in updates.
        return len(self.updates) if self.setup or not self.destination else len(self.updates) - 1

    def current_only(self) -> StackPlan:
        return replace(self, updates=() if self.setup else self.updates[:1])

    async def check(self, git: Git) -> None:
        if (await read_remotes(git)).get(self.remote.name) != self.remote:
            raise _error("Remote changed. Review the destination again.")
        await check_branch(git, self.current, review="the branch stack")
        if await _boundaries(git, self.remote.name, self.main_branches) != self.boundaries:
            raise _error("Main branches changed. Review the stack again.")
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
            *(["--atomic"] if self.lower_count else []),
            "--no-follow-tags",
            "--recurse-submodules=no",
            *(["--set-upstream"] if self.setup else []),
            "--",
            self.remote.name,
        ]
        if self.setup:
            # Git needs the full local ref for -u. Lower branches use
            # pinned object IDs and keep their existing tracking settings.
            args.append(f"{self.current.ref}:{self.current.ref}")
        for change in self.updates:
            prefix = f"refs/remotes/{self.remote.name}/"
            if not self.destination or not change.target.ref.startswith(prefix):
                raise _error("Unsupported tracking destination.")
            args.append(f"{change.local.sha}:refs/heads/{change.target.ref.removeprefix(prefix)}")
        return args
