"""Bounded reads for the log options, commit inspector and cherry-pick list."""

from __future__ import annotations

from dataclasses import dataclass, replace

from lazysnake.git.log import FORMAT, Commit, parse_log
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError


@dataclass(frozen=True)
class LogOptions:
    branches: bool = False
    first_parent: bool = False
    author: str = ""
    path: str = ""
    refs: tuple[str, ...] = ()
    local_only: bool = False
    hide_graph: bool = False
    date_order: bool = False

    def is_exclusion(self, ref: str) -> bool:
        """An explicit ref hides a branch only if the current scope already includes it."""
        return self.branches and (
            ref.startswith("refs/heads/")
            or (not self.local_only and ref.startswith("refs/remotes/"))
        )

    def cycle_scope(self, step: int) -> LogOptions:
        scope = (1 if self.local_only else 2) if self.branches else 0
        target = (scope + step) % 3
        return self.with_branches(target != 0, local_only=target == 1)

    def with_branches(self, enabled: bool, *, local_only: bool = False) -> LogOptions:
        # A branch inclusion becomes an exclusion under a broader scope.
        # Carry only tag selections across scopes, as in the commit log menu.
        tags = tuple(ref for ref in self.refs if ref.startswith("refs/tags/"))
        return replace(self, branches=enabled, local_only=enabled and local_only, refs=tags)

    def args(self, head: str | None) -> list[str]:
        args: list[str] = []
        if self.first_parent:
            args.append("--first-parent")
        if self.author:
            args.extend(["--fixed-strings", "--regexp-ignore-case", f"--author={self.author}"])
        if self.branches or self.refs:
            # --all would also show private undo snapshots and stash internals.
            if self.branches:
                for prefix, flag in (("refs/heads/", "--branches"), ("refs/remotes/", "--remotes")):
                    if self.local_only and flag == "--remotes":
                        continue
                    args.extend(
                        f"--exclude={ref.removeprefix(prefix)}"
                        for ref in self.refs
                        if ref.startswith(prefix)
                    )
                    if flag == "--remotes":
                        args.append("--exclude=*/HEAD")
                    args.append(flag)
            for ref in self.refs:
                if not self.is_exclusion(ref):
                    # An exact glob survives deletion without breaking the log.
                    # Git implicitly appends /* to patterns without a wildcard.
                    args.append(f"--glob=refs/[{ref[5]}]{ref[6:]}")
            if head:
                args.append(head)
        if self.path:
            args.extend(["--", f":(top,literal){self.path}"])
        return args

    def label(self) -> str:
        parts: list[str] = []
        if self.hide_graph:
            parts.append("no graph")
        if self.date_order:
            parts.append("date order")
        if self.branches:
            parts.append("local branches" if self.local_only else "all branches")
        for ref in self.refs:
            hidden = self.is_exclusion(ref)
            parts.append(("-" if hidden else "+") + ref.split("/", 2)[2])
        if self.first_parent:
            parts.append("first parent")
        if self.author:
            parts.append(f"by {self.author}")
        if self.path:
            parts.append(self.path)
        return "".join(f" · {part}" for part in parts)


@dataclass(frozen=True)
class CommitDetails:
    sha: str
    short_sha: str
    author: str
    date: str
    committer: str
    parents: str
    subject: str
    message: str

    @classmethod
    async def read(cls, git: Git, sha: str) -> CommitDetails:
        raw, truncated = await git.run(
            "show",
            "-s",
            "--no-color",
            "--no-notes",
            "--no-show-signature",
            "--format=format:%H%x00%h%x00%an <%ae>%x00%aI%x00%cn <%ce>%x00%P%x00%s%x00%B",
            sha,
            "--",
            max_output_bytes=1024 * 1024,
        )
        fields = raw.split("\0")
        if truncated or len(fields) != 8 or fields[0] != sha:
            raise GitError(["show"], 1, "", "Expected a complete commit message within 1 MiB.")
        return cls(*fields)


async def branch_commits(git: Git, snapshot: RepoSnapshot, limit: int) -> list[Commit]:
    """Return commits exclusive to this local branch, even under a log filter."""
    if not snapshot.oid or snapshot.branch in {"", "(detached)"}:
        raise GitError(["log"], 1, "", "Check out a local branch first.")
    data, truncated = await git.run(
        "log",
        "--topo-order",
        "--no-color",
        "--no-show-signature",
        f"--format={FORMAT}",
        f"--max-count={limit + 1}",
        snapshot.oid,
        "--not",
        f"--exclude={snapshot.branch}",
        "--branches",
        "--remotes",
        "--",
        max_output_bytes=8 * 1024 * 1024,
    )
    result = parse_log(data)
    if truncated or len(result) > limit:
        raise GitError(["log"], 1, "", "Branch exceeds the log limit. Mark individual commits.")
    return result


async def check_picks(git: Git, snapshot: RepoSnapshot, ids: tuple[str, ...]) -> None:
    from lazysnake.git.history_actions import _protect_untracked
    from lazysnake.git.selection import verify_destination

    # Do not pick half the list before finding a missing commit or a merge
    # that needs a mainline parent. --stdin also avoids platform argv limits.
    records, truncated = await git.run(
        "log",
        "--no-walk=unsorted",
        "--no-color",
        "--no-show-signature",
        "--format=%H %P",
        "--stdin",
        input="".join(f"{sha}\n" for sha in ids),
        max_output_bytes=8 * 1024 * 1024,
    )
    parents = [line.split() for line in records.splitlines()]
    if truncated or tuple(row[0] for row in parents if row) != ids:
        raise GitError(["log"], 1, "", "Cannot verify the selected commits.")
    if any(len(row) > 2 for row in parents):
        raise GitError(["cherry-pick"], 1, "", "Remove merge commits or choose a parent in Git.")
    await _protect_untracked(git, "", rebase=False, picks=ids)
    await verify_destination(git, snapshot, clean=False)
