"""Review branch-tip moves without resetting the index or worktree."""

from __future__ import annotations

import re
from dataclasses import dataclass

from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.selection import verify_destination

UNDO = "lazysnake: undo branch tip"
REDO = "lazysnake: redo branch tip"


@dataclass(frozen=True)
class TipMove:
    ref: str
    old: str
    new: str
    redo: bool
    history: str

    @property
    def message(self) -> str:
        return REDO if self.redo else UNDO

    @classmethod
    async def read(cls, git: Git, snapshot: RepoSnapshot, *, redo: bool) -> TipMove:
        """Reconstruct consecutive undo/redo steps from the current branch's log.

        Only honor a marker when the recorded destination agrees with the
        previous stack. A new ordinary operation discards the redo chain.
        """
        if not snapshot.oid or not snapshot.branch or snapshot.branch == "(detached)":
            raise GitError(["reflog"], 1, "", "Check out a local branch with a commit first.")
        ref = "refs/heads/" + snapshot.branch
        if (await git.run("symbolic-ref", "-q", "HEAD")).strip() != ref:
            raise GitError(["reflog"], 1, "", "Branch changed. Refresh first.")
        raw, truncated = await git.run(
            "reflog",
            "show",
            "--no-color",
            "--no-show-signature",
            "--format=%H%x00%gs",
            "-n",
            "500",
            ref,
            "--",
            max_output_bytes=1024 * 1024,
        )
        if truncated:
            raise GitError(["reflog"], 1, "", "Branch reflog exceeds review limit.")
        back: list[str] = []
        forward: list[str] = []
        current = ""
        for line in reversed(raw.rstrip("\n").split("\n")):
            sha, sep, action = line.partition("\0")
            if not sep or not re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", sha):
                raise GitError(["reflog"], 1, "", "No usable branch reflog.")
            if current and current != sha:
                if action == UNDO and back and back[-1] == sha:
                    forward.append(current)
                    back.pop()
                elif action == REDO and forward and forward[-1] == sha:
                    back.append(current)
                    forward.pop()
                elif action in (UNDO, REDO):
                    back.clear()
                    forward.clear()
                else:
                    back.append(current)
                    forward.clear()
            current = sha
        stack = forward if redo else back
        if current != snapshot.oid or not stack:
            raise GitError(["reflog"], 1, "", "No matching branch tip in the last 500 entries.")
        return cls(ref, current, stack[-1], redo, raw)

    async def verify(self, git: Git, snapshot: RepoSnapshot) -> None:
        await verify_destination(git, snapshot, clean=False)
        if await self.read(git, snapshot, redo=self.redo) != self:
            raise GitError(["reflog"], 1, "", "Branch history changed. Review it again.")
