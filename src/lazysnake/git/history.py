"""Bounded, read-only queries for file history, blame and the HEAD reflog."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

from lazysnake.git.runner import Git

MAX_TRACKED = 100_000
MAX_HISTORY_BYTES = 2 * 1024 * 1024
BLAME_PAGE = 300
DIFF_FLAGS = ("--no-color", "--no-ext-diff", "--no-textconv")


@dataclass(frozen=True)
class FileRevision:
    """The path is the name *at this commit*, even for a pre-rename line."""

    sha: str | None
    path: str
    author: str
    subject: str
    date: str = ""
    number: int | None = None
    content: str = ""
    original_number: int | None = None
    committed_at: int = 0
    deleted: bool = False
    related: tuple[int, ...] = ()


async def tracked_files(git: Git) -> tuple[list[str], bool]:
    raw, truncated = await git.run("ls-files", "--cached", "-z", max_output_bytes=8 * 1024 * 1024)
    # Only complete paths. Unmerged paths can occupy three index stages.
    fields = raw.split("\0", MAX_TRACKED + 1)[:-1]
    return list(dict.fromkeys(fields[:MAX_TRACKED])), truncated or len(fields) > MAX_TRACKED


async def file_history(
    git: Git, path: str, limit: int, *, revision: str | None = None
) -> tuple[list[FileRevision], bool]:
    # --name-only supplies the name for each commit; the current name isn't a
    # valid pathspec for git show on the far side of a rename.
    raw, truncated = await git.run(
        "--literal-pathspecs",
        "log",
        *DIFF_FLAGS,
        "--no-show-signature",
        "--follow",
        "--find-renames",
        "--name-only",
        "-z",
        "--format=%H%x00%as%x00%an%x00%s",
        "-n",
        str(limit + 1),
        *([revision] if revision else []),
        "--",
        path,
        max_output_bytes=MAX_HISTORY_BYTES,
    )
    fields = raw.split("\0")[:-1]
    entries = []
    i = 0
    while i + 4 < len(fields):
        sha, date, author, subject = fields[i : i + 4]
        i += 4
        # A merge without a per-path diff has no name field.
        if fields[i].startswith("\n"):
            name = fields[i][1:]
            i += 1
            entries.append(FileRevision(sha, name, author, subject, date))
    return entries[:limit], truncated or len(entries) > limit


def _blame_path(path: str) -> str:
    """Porcelain blame uses Git's C-quoted filenames, including octal UTF-8."""
    if not path.startswith('"'):
        return path
    raw = path[1:-1].encode("utf-8", "surrogateescape")
    return codecs.escape_decode(raw)[0].decode("utf-8", "surrogateescape")


async def blame_lines(
    git: Git, path: str, *, revision: str | None = None, start: int = 1
) -> tuple[list[FileRevision], bool]:
    """Ask for one extra line to detect more pages without counting the file."""
    entries, truncated = await _blame(git, path, revision, ["-L", f"{start},+{BLAME_PAGE + 1}"])
    return entries[:BLAME_PAGE], truncated or len(entries) > BLAME_PAGE


async def recent_origin(
    git: Git, path: str, revision: str, selected: dict[int, str]
) -> FileRevision | None:
    """Blame only selected HEAD coordinates, including disjoint hunks."""
    ranges: list[tuple[int, int]] = []
    for number in sorted(selected):
        if ranges and ranges[-1][1] + 1 == number:
            ranges[-1] = ranges[-1][0], number
        else:
            ranges.append((number, number))
    # Bound argument length even on Windows. Never choose a winner from
    # incomplete output or from a different version of the file.
    newest: FileRevision | None = None
    for offset in range(0, len(ranges), 128):
        chunk = ranges[offset : offset + 128]
        args = [arg for a, b in chunk for arg in ("-L", f"{a},{b}")]
        lines, truncated = await _blame(git, path, revision, args)
        if truncated or len(lines) != sum(b - a + 1 for a, b in chunk):
            return None
        for line in lines:
            if line.number is None or selected.get(line.number) != line.content:
                return None
            if (
                newest is None
                or line.committed_at > newest.committed_at
                or (line.committed_at == newest.committed_at and line.sha == revision)
            ):
                newest = line
    return newest


async def _blame(
    git: Git, path: str, revision: str | None, ranges: list[str]
) -> tuple[list[FileRevision], bool]:
    raw, truncated = await git.run(
        "--literal-pathspecs",
        "blame",
        "--no-textconv",
        "--line-porcelain",
        *ranges,
        *([revision] if revision else []),
        "--",
        path,
        max_output_bytes=MAX_HISTORY_BYTES,
    )
    if "\0" in raw:
        return [], False
    lines = iter(raw.split("\n")[:-1])
    entries = []
    for header in lines:
        sha, original, number, *_ = header.split()
        metadata: dict[str, str] = {}
        for line in lines:
            if line.startswith("\t"):
                # A zero object id denotes worktree edits with no commit to copy.
                committed = sha.strip("0") != ""
                entries.append(
                    FileRevision(
                        sha if committed else None,
                        _blame_path(metadata["filename"]),
                        metadata["author"] if committed else "Working tree",
                        metadata["summary"] if committed else "Uncommitted changes",
                        number=int(number),
                        original_number=int(original),
                        committed_at=int(metadata.get("committer-time", "0")),
                        content=line[1:].removesuffix("\r"),
                    )
                )
                break
            key, _, value = line.partition(" ")
            metadata[key] = value
    return entries, truncated


@dataclass(frozen=True)
class ReflogEntry:
    sha: str
    selector: str
    author: str
    action: str
    subject: str


async def reflog(git: Git, limit: int) -> tuple[list[ReflogEntry], bool]:
    """Return the object at each reflog position, independent of later HEAD moves."""
    raw, truncated = await git.run(
        "reflog",
        "show",
        "--no-color",
        "--no-show-signature",
        "--no-patch",
        "-z",
        "--format=%H%x00%gd%x00%gn%x00%gs%x00%s",
        "-n",
        str(limit + 1),
        "HEAD",
        "--",
        max_output_bytes=MAX_HISTORY_BYTES,
    )
    fields = raw.split("\0")[:-1]
    entries = [ReflogEntry(*fields[i : i + 5]) for i in range(0, len(fields) - 4, 5)]
    return entries[:limit], truncated or len(entries) > limit


async def revision_patch(
    git: Git, entry: FileRevision | ReflogEntry, *, ignore_space: bool = False
) -> tuple[str, bool]:
    args: tuple[str, ...]
    flags = (*DIFF_FLAGS, *(["-w"] if ignore_space else []))
    show = ("show", "--format=", "--no-show-signature", *flags)
    if isinstance(entry, ReflogEntry):
        args = (*show, entry.sha, "--")
    elif entry.sha:
        args = (*show, "--follow", "--find-renames", entry.sha, "--", entry.path)
    else:
        args = ("diff", *flags, "HEAD", "--", entry.path)
    return await git.run("--literal-pathspecs", *args, max_output_bytes=MAX_HISTORY_BYTES)
