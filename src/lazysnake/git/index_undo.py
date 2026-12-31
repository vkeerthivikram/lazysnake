"""Atomic undo for commands whose only target is the Git index.

Run Git against a private copy under Git's normal index.lock. The worktree,
refs, stashes and sequencer are never restored for a staging action. A
cancelled command can only have changed the copy. Publication and recording
the undo entry have no intervening await.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.status import parse_status

Stamp = tuple[int, int, int, int, int]


def file_id(path: Path) -> Stamp | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _error(reason: str) -> GitError:
    return GitError(["index"], 1, "", reason)


def is_index_command(args: tuple[str, ...]) -> bool:
    """Recognize only the staging commands emitted by FilesActions."""
    if args[:3] == ("apply", "--cached", "--whitespace=nowarn"):
        # Line and hunk staging write only the index. Restoring a full
        # snapshot here would also undo subsequent worktree edits.
        return args[3:] in ((), ("--reverse",))
    if args == ("add", "-A") or (args[:2] == ("add", "--") and len(args) > 2):
        return True
    if args[:1] == ("--literal-pathspecs",):
        return args[1:-2] in (("add",), ("reset", "-q")) and args[-2:] == (
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
        )
    if args[:2] != ("reset", "-q"):
        return False
    paths = args[2:]
    if paths and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", paths[0]):
        paths = paths[1:]
    return len(paths) > 1 and paths[0] == "--"


@dataclass
class _Pending:
    path: Path
    published: bool = False

    def publish(self, index: Path) -> None:
        self.path.replace(index)
        self.published = True


# A read-only status may replace the file to refresh stat entries. Compare
# the index entries through Git in this case, keeping all flags (including
# intent-to-add), modes, stages, object IDs, paths and resolve-undo data.
# Only match stat fields directly following the NUL path terminator.
_STAT = re.compile(
    r"\0  ctime: \d+:\d+\n  mtime: \d+:\d+\n  dev: \d+\tino: \d+\n"
    r"  uid: \d+\tgid: \d+\n  size: \d+\tflags: "
)


async def _entries(git: Git, path: Path) -> str:
    data, truncated = await git.run(
        "ls-files",
        "--stage",
        "--debug",
        "-v",
        "--resolve-undo",
        "-z",
        env_extra={"GIT_INDEX_FILE": str(path)},
        max_output_bytes=16 * 1024 * 1024,
    )
    if truncated:
        raise _error("Index changed and is too large to compare safely.")
    return _STAT.sub("\0", data)


@contextmanager
def _locked_index(index: Path) -> Iterator[_Pending]:
    lock = index.with_name(index.name + ".lock")
    try:
        # The copy may contain names hidden by a restrictive index mode.
        os.close(os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError as err:
        raise _error("Another Git operation holds index.lock. Try again when it finishes.") from err
    except OSError as err:
        raise _error(str(err)) from err
    pending = _Pending(lock)
    nested = lock.with_name(lock.name + ".lock")
    try:
        try:
            if os.path.lexists(nested):
                raise _error("Existing Git lock. Check the previous operation first.")
            try:
                yield pending
            finally:
                if not pending.published:
                    nested.unlink(missing_ok=True)
        finally:
            # After replacement a new writer may already own index.lock.
            if not pending.published:
                lock.unlink(missing_ok=True)
    except OSError as err:
        raise _error(str(err)) from err


async def verify_index_head(git: Git, branch: str, oid: str | None) -> None:
    """A ref-only update can change the base without ever touching index.lock."""
    if oid and branch and branch != "(detached)":
        # Read both the object and the full symbolic name without scanning
        # the index. The trailing -- disambiguates a file named HEAD.
        head = await git.run("rev-parse", "HEAD", "--symbolic-full-name", "HEAD", "--")
        head = head.replace("\r\n", "\n")
        if head == f"{oid}\nrefs/heads/{branch}\n--\n":
            return
        # A second ref named HEAD can make Git omit the symbolic name
        # despite a successful exit. Never accept just a matching object.
        if head != f"{oid}\n--\n":
            raise _error("HEAD changed. Keeping current staged changes.")
    # Resolve ambiguous, detached and unborn identities through the same
    # porcelain fields used for review.
    records = await git.run(
        "status",
        "--porcelain=v2",
        "-z",
        "--branch",
        "--no-ahead-behind",
        "-uno",
        "--",
        ":(exclude,glob)**",
    )
    status = parse_status(records)
    if branch and (status.branch, status.oid) == (branch, oid):
        return
    raise _error("HEAD changed. Keeping current staged changes.")


@dataclass(frozen=True, slots=True)
class IndexChange:
    index: Path
    branch: str
    oid: str | None
    before: bytes
    after: bytes
    before_time: int
    after_time: int

    async def restore(self, git: Git, *, redo: bool) -> None:
        """Compare and swap. Refuse to overwrite intervening staging or a checkout."""
        expected, target = (self.before, self.after) if redo else (self.after, self.before)
        mtime = self.after_time if redo else self.before_time
        with _locked_index(self.index) as pending:
            lock = pending.path
            stamp = file_id(self.index)
            if stamp is None:
                raise _error("Index changed outside the action. Keeping current staged changes.")
            if self.index.read_bytes() != expected:
                lock.write_bytes(expected)
                if await _entries(git, self.index) != await _entries(git, lock):
                    raise _error(
                        "Index changed outside the action. Keeping current staged changes."
                    )
            await verify_index_head(git, self.branch, self.oid)
            lock.write_bytes(target)
            # Preserve Git's racy-clean safeguard for edits in the same clock tick.
            os.utime(lock, ns=(mtime, mtime))
            lock.chmod(stat.S_IMODE(self.index.stat().st_mode))
            if file_id(self.index) != stamp:
                raise _error("Index changed during restore.")
            pending.publish(self.index)


async def change_index(
    git: Git,
    state: RepoSnapshot,
    args: tuple[str, ...],
    *,
    prepare: Callable[[], Awaitable[None]] | None,
    data: str | None,
) -> tuple[str, IndexChange | None] | None:
    """Return None to use the full snapshot path for nonstandard index layouts."""
    if "GIT_INDEX_FILE" in os.environ or not state.branch or state.in_conflict:
        return None
    index = await git.git_dir(strict=True) / "index"
    stamp = file_id(index)
    # Large index copies should not block the UI or double the history budget.
    if stamp is None or stamp[2] > 2 * 1024 * 1024:
        return None
    with _locked_index(index) as pending:
        lock = pending.path
        if stamp != file_id(index):
            raise _error("Index changed. Refresh before staging.")
        before = index.read_bytes()
        # Split indexes can depend on expiring sharedindex files.
        if b"link\0\0" in before or b"sdir\0\0" in before:
            return None
        lock.write_bytes(before)
        os.utime(lock, ns=(stamp[3], stamp[3]))
        if prepare is not None:
            await prepare()
        out = await git.run(*args, input=data, env_extra={"GIT_INDEX_FILE": str(lock)})
        # Validate after the private write, before the final stamp check.
        # There must be no more awaits through publication and undo recording.
        await verify_index_head(git, state.branch, state.oid)
        if stamp != file_id(index):
            raise _error("Index changed during staging.")
        after = lock.read_bytes()
        if after == before:
            return out, None
        if not after.startswith(b"DIRC"):
            raise _error("Git returned an invalid index.")
        change = IndexChange(
            index, state.branch, state.oid, before, after, stamp[3], lock.stat().st_mtime_ns
        )
        lock.chmod(stat.S_IMODE(index.stat().st_mode))
        pending.publish(index)
        return out, change
