"""Read, resolve and safely replace the marker blocks of an unmerged file."""

from __future__ import annotations

import asyncio
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from lazysnake.git.history import FileRevision, blame_lines
from lazysnake.git.merge import BASE, OURS, SEP, THEIRS
from lazysnake.git.runner import Git, GitError

MAX_CONFLICT_BYTES = 2 * 1024 * 1024
MAX_BLOCK_LINES = 2000
MAX_LINE_CHARS = 4096


@dataclass(frozen=True)
class ConflictBlock:
    """A complete marker block, with inclusive zero-based source line indices."""

    start: int
    end: int
    ours: str
    theirs: str
    base: str | None

    def resolve(self, choice: str | None) -> str:
        if choice == "ours":
            return self.ours
        if choice == "theirs":
            return self.theirs
        if choice == "both":
            return self.ours + self.theirs
        raise ValueError("Choose ours, theirs or both for each conflict")


@dataclass(frozen=True)
class ConflictFile:
    path: str
    stages: str
    lines: tuple[str, ...]
    blocks: tuple[ConflictBlock, ...]

    @property
    def original(self) -> bytes:
        return "".join(self.lines).encode()

    def resolve(self, choices: tuple[str | None, ...]) -> bytes:
        output: list[str] = []
        previous = 0
        for block, choice in zip(self.blocks, choices, strict=True):
            output.extend(self.lines[previous : block.start])
            output.append(block.resolve(choice))
            previous = block.end + 1
        output.extend(self.lines[previous:])
        return "".join(output).encode()


def parse_conflicts(path: str, stages: str, data: bytes) -> ConflictFile:
    """Accept ordinary merge and diff3 markers. Reject ambiguous or incomplete files.

    Split only at LF and retain line endings. Text mode, including splitlines(),
    can silently change CRLF or split a source line at a Unicode separator.
    """
    if len(data) > MAX_CONFLICT_BYTES:
        raise ValueError("Conflict editor supports files up to 2 MiB")
    try:
        text = data.decode()
    except UnicodeDecodeError as err:
        raise ValueError("Conflict editor requires UTF-8 text") from err
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]|\r(?!\n)", text):
        raise ValueError("Binary or control data in conflict. Use an external editor")
    lines = tuple(StringIO(text))
    blocks: list[ConflictBlock] = []
    start = ancestor = separator = -1
    for i, line in enumerate(lines):
        if not line.startswith((OURS, BASE, SEP, THEIRS)):
            continue
        marker = line[:7]
        rest = line[7:].removesuffix("\n").removesuffix("\r")
        if rest and (not rest.startswith(" ") or marker == SEP):
            raise ValueError(f"Unsupported conflict marker on line {i + 1}")
        if marker == OURS and start < 0:
            start = i
        elif marker == BASE and start >= 0 and ancestor < 0 and separator < 0:
            ancestor = i
        elif marker == SEP and start >= 0 and separator < 0:
            separator = i
        elif marker == THEIRS and separator >= 0:
            if i - start + 1 > MAX_BLOCK_LINES:
                raise ValueError(f"Conflict on line {start + 1} exceeds {MAX_BLOCK_LINES} lines")
            if any(len(row) > MAX_LINE_CHARS for row in lines[start : i + 1]):
                raise ValueError(f"Conflict on line {start + 1} contains an overlong line")
            blocks.append(
                ConflictBlock(
                    start,
                    i,
                    ours="".join(lines[start + 1 : ancestor if ancestor >= 0 else separator]),
                    theirs="".join(lines[separator + 1 : i]),
                    base="".join(lines[ancestor + 1 : separator]) if ancestor >= 0 else None,
                )
            )
            start = ancestor = separator = -1
        else:
            raise ValueError(f"Malformed or nested conflict markers on line {i + 1}")
    if start >= 0:
        raise ValueError(f"Incomplete conflict starting on line {start + 1}")
    if not blocks:
        raise ValueError("No standard conflict markers found. Resolve this file externally")
    return ConflictFile(path, stages, lines, tuple(blocks))


def _target(root: Path, path: str) -> Path:
    root = root.resolve(strict=True)
    target = root / path
    try:
        resolved = target.resolve(strict=True)
    except RuntimeError as err:  # Python < 3.13 reports symlink loops as RuntimeError.
        raise ValueError("Cannot resolve conflict path") from err
    if not target.is_relative_to(root) or resolved != target:
        raise ValueError("Conflict editor cannot follow links or paths outside the repository")
    return target


def _read(root: Path, path: str) -> tuple[bytes, int]:
    target = _target(root, path)
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Conflict editor requires a regular file")
    with target.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("File changed while reading. Reopen the conflict editor")
        data = stream.read(MAX_CONFLICT_BYTES + 1)
    return data, stat.S_IMODE(info.st_mode) & 0o777


async def _stages(git: Git, path: str) -> str:
    data, truncated = await git.run(
        "ls-files", "-u", "-z", "--", f":(literal){path}", max_output_bytes=64 * 1024
    )
    if truncated:
        raise ValueError("Unable to read all index stages")
    return data


async def load_conflicts(git: Git, path: str) -> ConflictFile:
    stages = await _stages(git, path)
    numbers: set[str] = set()
    for record in stages.rstrip("\0").split("\0"):
        if not record:
            continue
        metadata, _, name = record.partition("\t")
        mode, _, stage = metadata.split()
        if name != path or mode not in ("100644", "100755"):
            raise ValueError("Conflict editor requires regular files on both sides")
        numbers.add(stage)
    if not {"2", "3"}.issubset(numbers):
        raise ValueError("No two-sided conflict at this path. Refresh or resolve externally")
    data, _ = await asyncio.to_thread(_read, git.repo_root, path)
    return await asyncio.to_thread(parse_conflicts, path, stages, data)


async def check_conflicts(git: Git, file: ConflictFile) -> None:
    """Check before a checkpoint so an already-stale choice cannot clear redo."""
    if await _stages(git, file.path) != file.stages:
        raise ValueError("Index changed. Reopen the conflict editor")
    data, _ = await asyncio.to_thread(_read, git.repo_root, file.path)
    if data != file.original:
        raise ValueError("File changed. Reopen the conflict editor")


async def block_origin(git: Git, file: ConflictFile, index: int, *, ours: bool) -> str:
    """Attribute only text uniquely located in the indexed side of this conflict.

    Marker labels can be arbitrary text. Even HEAD may no longer contain the
    reviewed file. Check the tree and use the verified commit ID for blame.
    """
    stage = "2" if ours else "3"
    blob = next(
        meta.split()[1]
        for record in file.stages.split("\0")
        if (meta := record.partition("\t")[0]).endswith(" " + stage)
    )
    source = f"Stage {stage} · blob {blob[:12]}"
    try:
        _, lines = await block_lines(git, file, index, ours=ours)
    except ValueError as err:
        return f"{source} · {err}"
    origins = {
        row.sha: f"{row.sha[:10]} {row.author[:80]} · {row.subject[:160]}"
        for row in lines
        if row.sha
    }
    return "\n".join(origins.values()) or f"{source} · no verified commit"


async def block_lines(
    git: Git, file: ConflictFile, index: int, *, ours: bool
) -> tuple[str, list[FileRevision]]:
    """Return the verified side commit and the lines attributed to it or its ancestors."""
    stage = "2" if ours else "3"
    blobs = {
        meta.split()[2]: meta.split()[1]
        for record in file.stages.split("\0")
        if (meta := record.partition("\t")[0])
    }
    blob = blobs[stage]
    block = file.blocks[index]
    content = block.ours if ours else block.theirs
    candidates = (
        ("HEAD",) if ours else ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REBASE_HEAD", "REVERT_HEAD^")
    )
    for revision in candidates:
        try:
            sha = (await git.run("rev-parse", "--verify", "-q", revision + "^{commit}")).strip()
        except GitError as err:
            if err.returncode == 1:
                continue
            raise
        tree = await git.run("--literal-pathspecs", "ls-tree", "-z", sha, "--", file.path)
        if not tree.partition("\t")[0].endswith(" blob " + blob):
            continue
        if not content:
            return sha, await _deletion_lines(git, file, block, sha, blobs, stage)
        break
    else:
        raise ValueError("no verified commit")
    raw, truncated = await git.run("cat-file", "blob", blob, max_output_bytes=MAX_CONFLICT_BYTES)
    if truncated:
        raise ValueError("file too large for attribution")
    # Include line boundaries so that a partial match inside another word
    # cannot become the origin. Git inserts a final LF before the markers.
    text = "\n" + _marker_text(raw)
    needle = "\n" + _marker_text(content)
    offset = text.find(needle)
    if offset < 0:
        raise ValueError("no unique match")
    if text.find(needle, offset + 1) < 0:
        start = text.count("\n", 0, offset) + 1
    else:
        # Repeated lines are safe only if projecting every block onto
        # this side reconstructs the entire indexed blob. A cleanly
        # merged edit elsewhere can otherwise shift the coordinates.
        side = "ours" if ours else "theirs"
        projected = file.resolve((side,) * len(file.blocks)).decode()
        if _marker_text(projected) != _marker_text(raw):
            raise ValueError("no unique match")
        removed = sum(
            b.end + 1 - b.start - b.resolve(side).count("\n") for b in file.blocks[:index]
        )
        start = block.start + 1 - removed
    end = start + content.count("\n")
    result: list[FileRevision] = []
    while start < end:
        rows, _ = await blame_lines(git, file.path, revision=sha, start=start)
        if not rows or rows[0].number != start:
            raise ValueError("blame incomplete")
        result.extend(rows[: end - start])
        start += len(rows)
    return sha, result


def _marker_text(text: str) -> str:
    """Match the newline Git supplies before a marker, without changing stored bytes."""
    text = text.replace("\r\n", "\n")
    return text + "\n" if text and not text.endswith("\n") else text


async def _deletion_lines(
    git: Git, file: ConflictFile, block: ConflictBlock, sha: str, blobs: dict[str, str], stage: str
) -> list[FileRevision]:
    """Verify the base text against the other side before searching the deleting commit."""
    from lazysnake.git.diff import LineKind, parse_diff
    from lazysnake.git.history import DIFF_FLAGS

    base = _marker_text(block.base or "")
    if not base and "1" in blobs:
        changed = _marker_text(block.theirs if stage == "2" else block.ours)
        opposite = blobs["3" if stage == "2" else "2"]
        raw, truncated = await git.run(
            "diff", *DIFF_FLAGS, "-U0", blobs["1"], opposite, max_output_bytes=MAX_CONFLICT_BYTES
        )
        if not truncated:
            matches = [
                "".join(line.content + "\n" for line in h.lines if line.kind == LineKind.DELETION)
                for fd in parse_diff(raw.replace("\r\n", "\n"))
                for h in fd.hunks
                if "".join(
                    line.content + "\n" for line in h.lines if line.kind == LineKind.ADDITION
                )
                == changed
            ]
            if len(matches) == 1:
                base = matches[0]
    if not base or len(base) > 2048 or "1" not in blobs:
        raise ValueError("no unique base text")
    original, truncated = await git.run(
        "cat-file", "blob", blobs["1"], max_output_bytes=MAX_CONFLICT_BYTES
    )
    haystack, needle = "\n" + _marker_text(original), "\n" + base
    offset = haystack.find(needle)
    if truncated or offset < 0 or haystack.find(needle, offset + 1) >= 0:
        raise ValueError("ambiguous base text")
    raw, truncated = await git.run(
        "--literal-pathspecs",
        "log",
        "--no-show-signature",
        "--no-merges",
        "--format=%x00%H%x00%an%x00%s%x00",
        "-p",
        *DIFF_FLAGS,
        "-64",
        sha,
        "--",
        file.path,
        max_output_bytes=MAX_CONFLICT_BYTES,
    )
    # Keep the base text out of process arguments. Never use a partial patch.
    records = raw.split("\0")[1:]
    if truncated or len(records) % 4:
        raise ValueError("incomplete deletion history")
    for i in range(0, len(records), 4):
        commit, author, subject, patch = records[i : i + 4]
        if not any(line.startswith("-" + base.partition("\n")[0]) for line in patch.splitlines()):
            continue
        result = _deleted_block(base, file.path, commit, author, subject, patch)
        if result:
            return result
    raise ValueError("no verified deletion")


def _deleted_block(
    base: str, path: str, commit: str, author: str, subject: str, patch: str
) -> list[FileRevision]:
    from lazysnake.git.diff import LineKind, parse_diff

    lines = [
        line
        for fd in parse_diff(patch.replace("\r\n", "\n"))
        for h in fd.hunks
        for line in h.lines
        if line.kind is LineKind.DELETION
    ]
    text = base.removesuffix("\n").split("\n")
    matches_at = [
        i
        for i in range(len(lines))
        if lines[i].content == text[0]
        and [line.content for line in lines[i : i + len(text)]] == text
    ]
    if not matches_at:
        return []
    if len(matches_at) != 1:
        raise ValueError("no unique deletion")
    start = matches_at[0]
    first = lines[start].old_no
    if first is None or any(
        line.old_no != first + i for i, line in enumerate(lines[start : start + len(text)])
    ):
        raise ValueError("noncontiguous deletion")
    return [
        FileRevision(
            commit,
            path,
            author,
            subject,
            number=line.old_no,
            original_number=line.old_no,
            content=line.content,
            deleted=True,
        )
        for line in lines[start : start + len(text)]
    ]


def _replace(root: Path, path: str, expected: bytes, replacement: bytes) -> None:
    """Only replace the bytes that were reviewed, never write through a symlink."""
    target = _target(root, path)
    pending: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=target.parent, prefix=".lazysnake-", delete=False
        ) as fh:
            pending = Path(fh.name)
            fh.write(replacement)
        current, mode = _read(root, path)
        if current != expected:
            raise ValueError("File changed. Reopen the conflict editor")
        pending.chmod(mode)
        os.replace(pending, target)
        pending = None
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


async def replace_conflicts(
    git: Git, file: ConflictFile, expected: bytes, replacement: bytes
) -> None:
    """Run under the app's Git lock after checkpointing, or on failed add."""
    try:
        if await _stages(git, file.path) != file.stages:
            raise ValueError("Index changed. Reopen the conflict editor")
        task = asyncio.create_task(
            asyncio.to_thread(_replace, git.repo_root, file.path, expected, replacement)
        )
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await task
            finally:
                raise
    except (ValueError, OSError) as err:
        raise GitError(["resolve", file.path], 1, "", str(err)) from err
