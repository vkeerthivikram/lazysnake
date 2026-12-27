"""Review a branch split without fetching or modifying a published ref."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.branch import Branch, named_branch
from lazysnake.git.commit_tools import branch_commits
from lazysnake.git.history_actions import _protect_untracked
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.status import parse_status
from lazysnake.git.worktree import parse_worktrees
from lazysnake.rebase import rebase_base


def _refuse(reason: str) -> GitError:
    return GitError(["branch"], 1, "", reason)


async def _tracking(git: Git, ref: str, tip: str) -> tuple[str, str]:
    row = await git.run(
        "for-each-ref", "--format=%(refname)%00%(objectname)%00%(upstream)%00%(symref)", ref
    )
    fields = row.removesuffix("\n").split("\0")
    if len(fields) != 4 or fields[:2] != [ref, tip] or fields[3]:
        raise _refuse("Source branch changed. Review the move again.")
    upstream = fields[2]
    if not upstream:
        return "", ""
    sha = (await git.run("rev-parse", "--verify", "--end-of-options", upstream)).strip()
    return upstream, sha


@dataclass(frozen=True)
class MoveCommits:
    source: str
    target: str
    tip: str
    first: str
    base: str
    count: int
    upstream: str
    tracked_tip: str
    onto: Branch | None = None

    @classmethod
    async def review(
        cls,
        git: Git,
        snapshot: RepoSnapshot,
        target: str,
        first: str | None,
        limit: int,
        *,
        onto: str = "",
    ) -> MoveCommits:
        source, tip = snapshot.branch, snapshot.oid
        if not tip or not source or source == "(detached)":
            raise _refuse("Check out a local branch before moving commits.")
        # Reject aliases like @{-1} that expand to a name other than the input.
        name = await git.run("check-ref-format", "--branch", target)
        if name.removesuffix("\n") != target or target == source:
            raise _refuse("Choose a new, literal branch name.")
        upstream, tracked_tip = await _tracking(git, f"refs/heads/{source}", tip)
        if first is None and not upstream:
            commits = await branch_commits(git, snapshot, limit)
            if not commits:
                raise _refuse("No unpublished branch commits found.")
            first = commits[-1].sha
        base = await rebase_base(git, first) if first else tracked_tip
        if base == "--root":
            raise _refuse("Keep the root commit. Select a later commit to move.")
        if upstream:
            await git.run("merge-base", "--is-ancestor", tracked_tip, base)
        raw, truncated = await git.run(
            "rev-list",
            "--reverse",
            "--parents",
            f"{base}..{tip}",
            "--",
            max_output_bytes=8 * 1024 * 1024,
        )
        rows = [line.split() for line in raw.splitlines()]
        if not rows:
            raise _refuse("No unpublished commits to move.")
        if (
            truncated
            or rows[0][1:] != [base]
            or (first and rows[0][0] != first)
            or any(len(row) != 2 for row in rows)
            or rows[-1][0] != tip
        ):
            raise _refuse("Choose a linear range on the current branch, after its last merge.")
        destination = None
        if onto:
            destination = await named_branch(git, f"refs/heads/{onto}")
            if destination.name == source or destination.is_remote:
                raise _refuse("Choose a different local branch or leave the base blank.")
            unique = await git.run(
                "rev-list", "--count", f"{base}..{tip}", "--not", destination.sha, "--"
            )
            if int(unique) != len(rows):
                raise _refuse("The new base already contains commits from this range.")
        plan = cls(
            source, target, tip, rows[0][0], base, len(rows), upstream, tracked_tip, destination
        )
        await plan.check(switched=False, git=git)
        return plan

    async def check(self, git: Git, *, switched: bool, replayed: str | None = None) -> None:
        status = parse_status(
            await git.run(
                "status",
                "--porcelain=v2",
                "--branch",
                "-z",
                "--ignore-submodules=none",
                "--untracked-files=no",
            )
        )
        expected = self.target if switched else self.source
        if (status.branch, status.oid) != (expected, replayed or self.tip):
            raise _refuse("Checkout changed. Review the move again.")
        root = await git.git_dir(strict=True)
        if (
            status.files
            or await active_sequencer(git)
            or any((root / name).exists() for name in ("rebase-apply", "BISECT_START", "sequencer"))
        ):
            raise _refuse("Finish the Git operation and commit or stash tracked changes first.")
        source = f"refs/heads/{self.source}"
        if await _tracking(git, source, self.tip) != (self.upstream, self.tracked_tip):
            raise _refuse("Upstream changed. Review the move again.")
        if not switched:
            if await git.run("for-each-ref", "--format=%(refname)", f"refs/heads/{self.target}"):
                raise _refuse("The destination branch already exists.")
        worktrees = parse_worktrees(await git.run("worktree", "list", "--porcelain", "-z"))
        if sum(w.branch == source for w in worktrees) != (0 if switched else 1):
            raise _refuse("The source branch is in another worktree.")
        published = await git.run(
            "for-each-ref",
            "--count=1",
            f"--contains={self.first}",
            "--format=%(refname)",
            "refs/remotes",
        )
        if published:
            raise _refuse(f"Already present on {published.strip()}. Leave published history alone.")
        if self.onto:
            current = await named_branch(git, self.onto.ref)
            if current.sha != self.onto.sha:
                raise _refuse("The new base moved. Review the move again.")
            if replayed:
                count = await git.run("rev-list", "--count", f"{self.onto.sha}..{replayed}", "--")
                await git.run("merge-base", "--is-ancestor", self.onto.sha, replayed)
                if int(count) != self.count:
                    raise _refuse("Unexpected replay length. The source branch is unchanged.")
            else:
                await _protect_untracked(git, self.onto.sha, rebase=False)
                await _protect_untracked(git, self.base, rebase=True)

    def transaction(self, replayed: str | None = None) -> str:
        # A rejected transaction leaves the original tip on the source.
        checks = [f"verify refs/heads/{self.target} {replayed or self.tip}"]
        if self.onto and self.onto.ref != self.upstream:
            checks.append(f"verify {self.onto.ref} {self.onto.sha}")
        if self.upstream:
            checks.append(f"verify {self.upstream} {self.tracked_tip}")
        checks.append(f"update refs/heads/{self.source} {self.base} {self.tip}")
        return "".join(line + "\n" for line in checks)


@dataclass(frozen=True)
class MovedBranches:
    """A checkout snapshot alone cannot redo the change to an inactive ref."""

    plan: MoveCommits
    destination: str

    async def check(self, git: Git, *, redo: bool) -> None:
        plan = self.plan
        source = await named_branch(git, f"refs/heads/{plan.source}")
        target = await named_branch(git, f"refs/heads/{plan.target}")
        if (
            source.sha != (plan.tip if redo else plan.base)
            or target.sha != self.destination
            or source.is_head != redo
            or target.is_head == redo
            or (target if redo else source).in_worktree
        ):
            raise _refuse("Branch changed since the move. Check both tips before continuing.")
        if await git.run(
            "status", "--porcelain=v2", "--untracked-files=no", "--ignore-submodules=none"
        ):
            raise _refuse("Commit or stash tracked changes first.")
        await _protect_untracked(git, self.destination if redo else plan.tip, rebase=False)
        if await active_sequencer(git):
            raise _refuse("Finish the current operation before restoring the move.")

    async def finish_redo(self, git: Git) -> None:
        await self.plan.check(git, switched=True, replayed=self.destination)
        await git.run(
            "update-ref",
            "--no-deref",
            "-m",
            "lazysnake: redo move",
            "--stdin",
            input=self.plan.transaction(self.destination),
        )
