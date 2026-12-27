"""Stash listing via ``git stash list --format=...``."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from lazysnake.git.runner import Git, GitError

SEP = "\x1f"
FORMAT = f"%gd{SEP}%H{SEP}%gs{SEP}%ci"

_INDEX_RE = re.compile(r"stash@\{(\d+)\}")


async def _tracked_patch(git: Git, *refs: str) -> str:
    patch, truncated = await git.run(
        "diff",
        "--binary",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--ignore-submodules=all",
        *refs,
        "--",
        max_output_bytes=8 * 1024 * 1024,
    )
    if truncated or not patch:
        raise GitError(["stash"], 1, "", "Unstaged diff empty or larger than 8 MiB.")
    return patch


@dataclass(frozen=True)
class UnstagedStash:
    """Use the index commit as stash base without ever moving HEAD."""

    oid: str
    patch: str

    @classmethod
    async def create(cls, git: Git, message: str) -> UnstagedStash:
        patch = await _tracked_patch(git)
        source = (await git.run("stash", "create")).strip()
        if not source or await _tracked_patch(git, source + "^2", source) != patch:
            raise GitError(["stash"], 1, "", "Stash did not capture exactly the unstaged edits.")
        base = source + "^2"
        # A normal stash has an index parent based on its first parent.
        # Here that parent repeats the base tree, so --index stages nothing.
        index = (
            await git.run(
                "commit-tree", base + "^{tree}", "-p", base, input="index for unstaged edits\n"
            )
        ).strip()
        oid = await git.run(
            "commit-tree", source + "^{tree}", "-p", base, "-p", index, input=message + "\n"
        )
        return cls(oid.strip(), patch)

    async def verify(self, git: Git) -> None:
        if await _tracked_patch(git) != self.patch:
            raise GitError(["stash"], 1, "", "Unstaged edits changed. Review the files again.")
        await git.run("apply", "--reverse", "--check", input=self.patch)


@dataclass
class StashEntry:
    index: int
    name: str  # stash@{0}
    sha: str
    subject: str
    when: str


def parse_stash(data: str) -> list[StashEntry]:
    entries: list[StashEntry] = []
    for line in data.splitlines():
        if not line.strip():
            continue
        fields = (line.split(SEP) + [""] * 4)[:4]
        name, sha, subject, when = fields
        m = _INDEX_RE.search(name)
        index = int(m.group(1)) if m else len(entries)
        entries.append(
            StashEntry(
                index=index,
                name=name or f"stash@{{{index}}}",
                sha=sha,
                subject=subject,
                when=when,
            )
        )
    return entries


StashList = tuple[tuple[str, str], ...]


def _error(message: str) -> GitError:
    return GitError(["stash"], 1, "", message)


async def read_stashes(git: Git) -> StashList:
    raw = await git.run("stash", "list", "-z", "--format=%H%x00%gs")
    fields = raw.split("\0")
    if fields.pop() or len(fields) % 2:
        raise _error("Could not read the complete stash list.")
    return tuple(zip(fields[::2], fields[1::2], strict=True))


@contextmanager
def _lock(path: Path, *, publish: bool = False) -> Iterator[Path]:
    lock = path.with_name(path.name + ".lock")
    try:
        os.close(os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError as err:
        raise _error("Another Git operation holds the stash lock.") from err
    published = False
    try:
        yield lock
        if publish:
            lock.replace(path)
            published = True
    finally:
        if not published:
            lock.unlink(missing_ok=True)


@dataclass(frozen=True)
class StashRename:
    """One reflog message change. Never pop, rewrite or recreate the stash commit."""

    before: StashList
    index: int
    message: str

    async def restore(self, git: Git, *, redo: bool) -> None:
        if (
            not 0 <= self.index < len(self.before)
            or not self.message.strip()
            or "  " in self.message
            or self.message != self.message.strip(" ")
            or not self.message.isprintable()
            or len(self.message.encode("utf-8")) > 4096
        ):
            raise _error("Use a nonempty stash name with single spaces, up to 4096 bytes.")
        sha, old = self.before[self.index]
        after = list(self.before)
        after[self.index] = (sha, self.message)
        expected = self.before if redo else tuple(after)
        new = self.message if redo else old
        # The common directory owns refs/stash even from a linked worktree.
        raw = await git.run("rev-parse", "--git-common-dir")
        root = git.repo_root / raw.removesuffix("\n")
        log = root / "logs/refs/stash"
        ref = root / "refs/stash"
        try:
            if (
                not log.is_file()
                or log.is_symlink()
                or ref.is_symlink()
                or not log.resolve().is_relative_to(root.resolve())
                or not ref.resolve().is_relative_to(root.resolve())
            ):
                raise _error("Rename requires a standard file-backed stash reflog.")
            # Git serializes reflog updates with the ref lock. Also exclude
            # reflog maintenance. Do not yield between replacement and return.
            with _lock(ref), _lock(log, publish=True) as temporary:
                if await read_stashes(git) != expected:
                    raise _error("Stash list changed. Refresh before renaming.")
                info = log.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
                    raise _error("Stash log cannot be safely edited.")
                lines = log.read_bytes().split(b"\n")
                if lines.pop() or len(lines) != len(expected):
                    raise _error("Unexpected stash log format.")
                position = len(lines) - 1 - self.index
                prefix, tab, previous = lines[position].partition(b"\t")
                if (
                    not tab
                    or prefix.split(b" ")[1:2] != [sha.encode()]
                    or previous.decode("utf-8", "surrogateescape") != expected[self.index][1]
                ):
                    raise _error("Stash identity or message changed. Refresh and retry.")
                lines[position] = prefix + tab + new.encode("utf-8", "surrogateescape")
                with temporary.open("wb") as stream:
                    stream.write(b"\n".join(lines) + b"\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.chmod(stat.S_IMODE(info.st_mode))
        except OSError as err:
            raise _error(str(err)) from err
