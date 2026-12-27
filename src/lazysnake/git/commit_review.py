"""Prepare an immutable review for commits launched from the Files or Diff panel."""

from __future__ import annotations

import os
import re
import shlex
from collections import Counter
from dataclasses import dataclass

from lazysnake.git.diff import parse_diff
from lazysnake.git.log import FORMAT, Commit, parse_log
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.status import parse_status

_LIMIT = 2 * 1024 * 1024
_BLAME_ROW = re.compile(r"^([a-f0-9]{40}(?:[a-f0-9]{24})?) \d+ \d+(?: \d+)?$", re.MULTILINE)


def _reject(reason: str) -> GitError:
    return GitError(["commit"], 1, "", reason)


@dataclass(frozen=True)
class CommitReview:
    tip: str | None
    branch: str
    index: str
    paths: tuple[str, ...]

    @classmethod
    async def read(cls, git: Git, expected: RepoSnapshot) -> CommitReview:
        raw, capped = await git.run(
            "status", "--porcelain=v2", "--branch", "-z", "-uno", max_output_bytes=_LIMIT
        )
        if capped:
            raise _reject("Too many paths to review all staged changes.")
        state = parse_status(raw)
        paths = tuple(f.path for f in state.staged_files)
        if state.in_conflict or await active_sequencer(git):
            raise _reject("Finish the current Git operation first.")
        if not paths:
            raise _reject("Stage changes first.")
        if (state.branch, state.oid) != (expected.branch, expected.oid) or paths != tuple(
            f.path for f in expected.staged_files
        ):
            raise _reject("Checkout or staged paths changed. Refresh and review them.")
        # Capture blob identities as well as paths. A second git add on
        # an already-staged path need not change its status code.
        index, capped = await git.run(
            "diff",
            "--cached",
            "--raw",
            "--no-abbrev",
            "--no-renames",
            "-z",
            "--no-ext-diff",
            "--no-textconv",
            max_output_bytes=_LIMIT,
        )
        if capped or not index:
            raise _reject("Cannot verify all staged changes.")
        return cls(state.oid, state.branch, index, paths)

    async def check(self, git: Git, expected: RepoSnapshot) -> None:
        if await self.read(git, expected) != self:
            raise _reject("Checkout or staged contents changed. Review them before committing.")


async def editor_command(git: Git) -> list[str]:
    # The runner deliberately sets GIT_EDITOR=true for normal operations.
    # Resolve the user's preference here without evaluating shell expressions.
    setting = os.getenv("GIT_EDITOR")
    if not setting:
        try:
            setting = (await git.run("config", "--get", "core.editor")).removesuffix("\n")
        except GitError as err:
            if err.returncode != 1:
                raise
    setting = setting or os.getenv("VISUAL") or os.getenv("EDITOR") or "vi"
    try:
        argv = shlex.split(setting)
    except ValueError as err:
        raise _reject("Malformed editor command.") from err
    if not argv or not setting.isprintable() or argv[0] in {":", "true"}:
        raise _reject("Configure an editor command that waits for the message file.")
    return argv


@dataclass(frozen=True)
class FixupTarget:
    commit: Commit
    lines: int


async def fixup_targets(git: Git, review: CommitReview) -> list[FixupTarget]:
    """Find commits owning the lines replaced by the staged patch.

    Restrict blame to the original ranges and run it once per file. For
    insertions there may be no original line. Offer recent file history
    separately, without claiming those commits authored the new text.
    """
    if not review.tip:
        raise _reject("No commits to fix up yet.")
    raw, capped = await git.run(
        "diff",
        "--cached",
        "--no-color",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "-U0",
        review.tip,
        "--",
        max_output_bytes=_LIMIT,
    )
    files = parse_diff(raw, max_rows=4000, max_files=32, truncated=capped)
    if capped or any(fd.truncated for fd in files) or len(review.paths) > 32:
        raise _reject("Stage a smaller patch or choose the target in Commits.")
    counts: Counter[str] = Counter()
    for fd in files:
        ranges = [f"-L{h.old_start},+{h.old_count}" for h in fd.hunks if h.old_count]
        if not ranges:
            continue
        if len(ranges) > 128:
            raise _reject("Too many changed ranges to inspect. Choose a target in Commits.")
        blame, capped = await git.run(
            "--literal-pathspecs",
            "blame",
            "--no-textconv",
            "--porcelain",
            *ranges,
            review.tip,
            "--",
            fd.old_path,
            max_output_bytes=_LIMIT,
        )
        if capped:
            raise _reject("Blame output too large. Choose a target in Commits.")
        counts.update(_BLAME_ROW.findall(blame))

    options = ["log", "--no-merges", "--no-color", "--no-show-signature", f"--format={FORMAT}"]
    if counts:
        options.extend(["--no-walk=unsorted", *(sha for sha, _ in counts.most_common(100)), "--"])
    else:
        options.extend(["-n", "100", review.tip, "--", *review.paths])
    log, capped = await git.run("--literal-pathspecs", *options, max_output_bytes=_LIMIT)
    if capped:
        raise _reject("History too large. Choose a target in Commits.")
    targets = [FixupTarget(commit, counts[commit.sha]) for commit in parse_log(log)]
    if not targets:
        raise _reject("No matching file history. Choose a target in Commits.")
    return targets
