"""Turn a stash into one ordinary commit without staging the local checkout."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from lazysnake.git.history_actions import _protect_untracked
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.selection import verify_destination
from lazysnake.git.stash import StashEntry, read_stashes


def _error(message: str) -> GitError:
    return GitError(["stash"], 1, "", message)


async def _tree(git: Git, tree: str) -> str:
    rows, truncated = await git.run("ls-tree", "-r", "-z", tree, max_output_bytes=8 * 1024 * 1024)
    if truncated:
        raise _error("Tree too large to verify safely.")
    return rows


@dataclass(frozen=True)
class StashCommit:
    snapshot: RepoSnapshot
    entry: StashEntry
    branch: str
    base: str
    extras: str

    @classmethod
    async def review(
        cls, git: Git, snapshot: RepoSnapshot, entry: StashEntry, branch: str
    ) -> StashCommit:
        name = await git.run("check-ref-format", "--branch", branch)
        if name.removesuffix("\n") != branch:
            raise _error("Use a literal branch name.")
        parents = (
            await git.run("show", "-s", "--no-show-signature", "--format=%P", entry.sha)
        ).split()
        if len(parents) not in (2, 3):
            raise _error("Expected a stash with two or three parents.")
        extras = await _tree(git, parents[2]) if len(parents) == 3 else ""
        plan = cls(snapshot, entry, branch, parents[0], extras)
        await plan.check(git)
        return plan

    async def check(self, git: Git) -> None:
        await verify_destination(git, self.snapshot, clean=True)
        entries = await read_stashes(git)
        if self.entry.index >= len(entries) or entries[self.entry.index] != (
            self.entry.sha,
            self.entry.subject,
        ):
            raise _error("Stash changed. Review the stash again.")
        if await git.run("for-each-ref", "--format=%(refname)", f"refs/heads/{self.branch}"):
            raise _error("Choose an unused branch name.")
        await _protect_untracked(git, self.entry.sha, rebase=False)
        if self.extras:
            await _protect_untracked(git, f"{self.entry.sha}^3", rebase=False)

    async def build(self, git: Git) -> str:
        await self.check(git)
        tree = (await git.run("rev-parse", f"{self.entry.sha}^{{tree}}")).strip()
        if self.extras:
            # The third parent contains untracked (possibly ignored) files.
            # Verify the exact union so even a file/directory collision fails closed.
            original = await _tree(git, tree)
            try:
                with tempfile.TemporaryDirectory(prefix="lazysnake-stash-") as folder:
                    env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
                    await git.run("read-tree", tree, env_extra=env)
                    await git.run(
                        "update-index", "-z", "--index-info", input=self.extras, env_extra=env
                    )
                    tree = (await git.run("write-tree", env_extra=env)).strip()
            except OSError as err:
                raise _error(str(err)) from err
            if sorted((await _tree(git, tree)).split("\0")) != sorted(
                (original + self.extras).split("\0")
            ):
                raise _error("Stash trees overlap. Inspect the stash before restoring.")
        signing = await git.run("config", "--bool", "--default=false", "--get", "commit.gpgsign")
        flags = ("-S",) if signing.strip() == "true" else ()
        message = self.entry.subject or "Restore stashed changes"
        return (
            await git.run("commit-tree", *flags, tree, "-p", self.base, input=message + "\n")
        ).strip()
