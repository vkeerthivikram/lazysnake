"""Preflight and revalidate a selected-commit rewrite or reset."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.log import Commit
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.status import parse_status
from lazysnake.git.upstream import UpstreamUpdate
from lazysnake.rebase import load_todo, rebase_base


def _refuse(message: str) -> GitError:
    return GitError(["history"], 1, "", message)


async def _read(git: Git, *args: str) -> str:
    data, truncated = await git.run(*args, max_output_bytes=8 * 1024 * 1024)
    if truncated:
        raise _refuse("Too much data to verify this operation safely. Select a shorter range.")
    return data


async def _protect_untracked(
    git: Git, base: str, *, rebase: bool, picks: tuple[str, ...] = ()
) -> None:
    # Reset --hard can remove an obstructing directory wholesale. Include
    # ignored paths too, since neither Git nor the undo snapshot protects them.
    others = await _read(git, "ls-files", "--others", "--directory", "--no-empty-directory", "-z")
    if not others:
        return
    if rebase or picks:
        # Include intermediate checkouts, even files gone at both endpoints.
        args = (
            "log",
            "--root",
            "--no-show-signature",
            "--format=",
            "--name-only",
            "--no-renames",
            "-z",
        )
        if picks:
            paths, truncated = await git.run(
                *args,
                "--no-walk=unsorted",
                "--stdin",
                input="".join(f"{sha}\n" for sha in picks),
                max_output_bytes=8 * 1024 * 1024,
            )
            if truncated:
                raise _refuse("Cannot check all selected paths. Pick fewer commits.")
        else:
            paths = await _read(git, *args, "HEAD" if base == "--root" else f"{base}..HEAD", "--")
    else:
        paths = await _read(git, "ls-tree", "-r", "-z", "--name-only", base)

    def ancestors(path: str) -> set[str]:
        return {path[:i] for i, c in enumerate(path) if c == "/"}

    files = {p.rstrip("/").casefold() for p in others.split("\0") if p}
    dirs = {d for path in files for d in ancestors(path)}
    for path in paths.split("\0"):
        key = path.casefold()
        if key in files or key in dirs or ancestors(key) & files:
            raise _refuse(f"Move untracked or ignored files out of the way of {path!r} first.")


_RAW = ("diff", "--raw", "--no-abbrev", "--no-renames", "-z")
_WORKTREE = ("diff", "--no-ext-diff", "--no-textconv", "--binary", "--no-color", "--")


@dataclass(frozen=True)
class HistoryAction:
    mode: str
    target: Commit
    tip: str
    branch: str
    base: str
    order: tuple[str, ...]
    staged: str
    unstaged: str
    outgoing: int = 0
    incoming: int = 0
    tracking: UpstreamUpdate | None = None

    @classmethod
    async def review(
        cls, git: Git, snapshot: RepoSnapshot, target: Commit, mode: str
    ) -> HistoryAction:
        if not snapshot.oid:
            raise _refuse("Refresh the history first.")
        base = target.sha
        order: tuple[str, ...] = ()
        outgoing = incoming = 0
        if mode in ("amend", "autosquash", "replace"):
            base = await rebase_base(git, target.sha)
            plan = await load_todo(git, base)
            order = tuple(entry.sha for entry in plan.entries)
            if not order or order[0] != target.sha or order[-1] != snapshot.oid:
                raise _refuse("Commit range changed. Select it again.")
            if mode == "autosquash" and not any(
                entry.subject.startswith(("fixup! ", "squash! ", "amend! "))
                for entry in plan.entries[1:]
            ):
                raise _refuse("No fixups after this commit. Select the commit they belong to.")
        elif mode in ("soft", "mixed", "hard"):
            # Alternate tips require a separate review of both sides of the move.
            # Pin the full commit, never a branch name that can change meanwhile.
            tip = await _read(
                git, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
            )
            if tip.strip() != base:
                raise _refuse("Choose a commit by its full ID.")
            counts = await _read(
                git, "rev-list", "--left-right", "--count", f"{snapshot.oid}...{base}", "--"
            )
            outgoing, incoming = map(int, counts.split())
        else:
            raise _refuse("Unknown history operation.")
        staged = await _read(git, *_RAW, "--cached", "--")
        unstaged = await _read(git, *_WORKTREE) if mode == "hard" else ""
        action = cls(
            mode,
            target,
            snapshot.oid,
            snapshot.branch,
            base,
            order,
            staged,
            unstaged,
            outgoing,
            incoming,
        )
        await action._check_state(git, snapshot.oid)
        return action

    async def _check_state(self, git: Git, expected: str) -> RepoSnapshot:
        root = await git.git_dir()
        if await active_sequencer(git) or any(
            (root / name).exists() for name in ("BISECT_START", "rebase-apply", "sequencer")
        ):
            raise _refuse("Finish the current Git operation first.")
        if self.order or self.mode == "hard":
            await _protect_untracked(git, self.base, rebase=bool(self.order))
        status = parse_status(
            await _read(
                git,
                "status",
                "--porcelain=v2",
                "--branch",
                "-z",
                "--untracked-files=no",
                "--ignore-submodules=none",
            )
        )
        if (status.oid, status.branch) != (expected, self.branch):
            raise _refuse("Branch or HEAD changed. Review the history again.")
        if status.in_conflict:
            raise _refuse("Resolve conflicts first.")
        if self.order:
            if self.mode == "replace" and (self.staged or status.staged_files):
                raise _refuse("Commit or stash staged changes before replacing a commit.")
            if status.unstaged_files:
                raise _refuse("Stage or stash unstaged changes before rewriting history.")
            if self.mode == "autosquash" and status.staged_files:
                raise _refuse("Commit or stash staged changes before autosquashing.")
            if self.mode == "amend" and not self.staged:
                raise _refuse("Stage changes to amend this commit.")
        return status

    async def check(self, git: Git, *, fixup: str | None = None) -> None:
        status = await self._check_state(git, fixup or self.tip)
        if fixup:
            # Hooks may change the index or create another commit. Never
            # fold anything except the exact reviewed changes into history.
            parent = (await git.run("rev-parse", f"{fixup}^")).strip()
            committed = await _read(git, *_RAW, self.tip, fixup, "--")
            if parent != self.tip or committed != self.staged or status.staged_files:
                raise _refuse("Fixup changed. Review the new commit before rebasing.")
        elif self.staged != await _read(git, *_RAW, "--cached", "--"):
            raise _refuse("The index changed. Review staged changes again.")
        if self.mode == "hard" and self.unstaged != await _read(git, *_WORKTREE):
            raise _refuse("Working files changed. Review the reset again.")
        if self.tracking:
            await self.tracking.check(git)
