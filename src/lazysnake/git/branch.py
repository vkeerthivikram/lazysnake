"""Local-branch listing via ``git for-each-ref refs/heads``."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.history import MAX_HISTORY_BYTES
from lazysnake.git.log import Commit
from lazysnake.git.runner import Git, GitError

SEP = "\x1f"
FORMAT = (
    f"%(refname:strip=2){SEP}%(objectname){SEP}%(HEAD){SEP}%(upstream:short)"
    f"{SEP}%(upstream:track){SEP}%(symref){SEP}%(committerdate:unix)"
    f"{SEP}%(if)%(worktreepath)%(then)1%(end)"
)


@dataclass
class Branch:
    name: str
    sha: str
    is_head: bool = False
    upstream: str = ""
    track: str = ""  # "ahead 2", "behind 1", "gone", or ""
    is_remote: bool = False  # refs/remotes entry, e.g. origin/main
    timestamp: int = 0
    in_worktree: bool = False

    @property
    def ref(self) -> str:
        """Disambiguate names also used by tags and local tracking branches."""
        return f"refs/{'remotes' if self.is_remote else 'heads'}/{self.name}"

    @property
    def short_name(self) -> str:
        """Local part for remote branches (``origin/feat`` → ``feat``)."""
        return self.name.split("/", 1)[1] if self.is_remote and "/" in self.name else self.name


def parse_branches(data: str, *, remote: bool = False) -> list[Branch]:
    branches: list[Branch] = []
    for line in data.split("\n"):
        if not line.strip():
            continue
        fields = (line.split(SEP) + [""] * 8)[:8]
        name, sha, head, upstream, track, symbolic, date, worktree = fields
        # The short form of origin/HEAD may be just "origin". A symbolic
        # alias must never offer checkout, tracking or deletion as a branch.
        if symbolic or (remote and "/" not in name):
            continue
        branches.append(
            Branch(
                name=name,
                sha=sha,
                is_head=head == "*",
                upstream=upstream,
                track=track.strip("[ ]"),
                is_remote=remote,
                timestamp=int(date or "0"),
                in_worktree=worktree == "1",
            )
        )
    # HEAD first, then alphabetical.
    branches.sort(key=lambda b: (not b.is_head, b.name))
    return branches


async def check_branch(git: Git, expected: Branch, *, review: str = "the branch") -> None:
    """Recheck name, tip, worktree and upstream, including same-SHA switches."""
    raw = await git.run("for-each-ref", expected.ref, f"--format={FORMAT}")
    if parse_branches(raw, remote=expected.is_remote) != [expected]:
        raise GitError(["branch"], 1, "", f"Branch changed. Review {review} again.")


async def named_branch(git: Git, name: str) -> Branch:
    """Look up exact names only. Never let a missing local branch turn into a guess."""
    if name == "-":
        name = (
            await git.run("rev-parse", "--symbolic-full-name", "--verify", "@{-1}")
        ).removesuffix("\n")
        if not name.startswith("refs/heads/"):
            raise GitError(["switch"], 1, "", "The previous checkout was not a local branch.")
    for remote, prefix in ((False, "refs/heads/"), (True, "refs/remotes/")):
        if name.startswith("refs/") and not name.startswith(prefix):
            continue
        ref = name if name.startswith(prefix) else prefix + name
        await git.run("check-ref-format", ref)
        raw = await git.run("for-each-ref", ref, f"--format={FORMAT}")
        for candidate in parse_branches(raw, remote=remote):
            if candidate.ref == ref:
                return candidate
    raise GitError(["switch"], 1, "", "No such local or remote-tracking branch.")


async def ref_commits(git: Git, sha: str, limit: int) -> tuple[list[Commit], bool]:
    """Resolve only the displayed tip. Drop incomplete records at the byte cap."""
    raw, truncated = await git.run(
        "log",
        "--no-color",
        "--no-show-signature",
        "--format=%H%x00%h%x00%an%x00%at%x00%s%x00%D",
        "-z",
        "-n",
        str(limit + 1),
        sha,
        "--",
        max_output_bytes=MAX_HISTORY_BYTES,
    )
    fields = raw.split("\0")[:-1]
    commits = []
    for index in range(0, len(fields) - 5, 6):
        oid, short, author, date, subject, refs = fields[index : index + 6]
        commits.append(Commit(oid, short, author, int(date), subject, refs))
    return commits[:limit], truncated or len(commits) > limit
