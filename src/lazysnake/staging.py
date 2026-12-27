"""Construct partial unified patches for git apply --cached [--reverse]."""

from __future__ import annotations

from dataclasses import replace

from lazysnake.git.diff import FileDiff, Hunk, LineKind, PatchLine

_CHANGE = (LineKind.ADDITION, LineKind.DELETION)


def hunk_patch(fd: FileDiff, hunk: Hunk, *, reverse: bool = False) -> str:
    """An appliable patch containing only this complete hunk."""
    return _build_patch(fd, [(hunk, set(range(len(hunk.lines))))], reverse)


def check_edit_text(text: str) -> None:
    """Reject text the editor would split or normalize before showing it."""
    if len(text) > 64 * 1024 or text.removesuffix("\n").count("\n") >= 500:
        raise ValueError("Edit at most 500 lines and 64 KiB at once.")
    if not text.replace("\n", "").replace("\t", "").isprintable():
        raise ValueError("Editing requires plain UTF-8 text with LF line endings.")
    if len(text.encode()) > 64 * 1024:
        raise ValueError("Edit at most 64 KiB at once.")
    if any(len(line) > 4096 for line in text.split("\n")):
        raise ValueError("Edit lines up to 4096 characters long.")


def editable_hunk_body(fd: FileDiff, hunk: Hunk) -> str:
    """Only expose complete hunks of existing, unchanged-mode regular files."""
    if (
        fd.truncated
        or fd.is_binary
        or fd.is_new
        or fd.is_deleted
        or fd.rename_from
        or fd.rename_to
        or fd.old_path != fd.new_path
        or len(fd.header_lines) != 3
        or not fd.header_lines[0].startswith("index ")
        or not fd.header_lines[0].endswith((" 100644", " 100755"))
        or not fd.header_lines[1].startswith("--- ")
        or not fd.header_lines[2].startswith("+++ ")
        or hunk not in fd.hunks
        or not hunk.lines
    ):
        raise ValueError("Edit a complete text diff of an existing regular file.")
    _check_complete(hunk)
    if any(line.kind is LineKind.META for line in hunk.lines):
        raise ValueError("Cannot edit a hunk with a missing final newline.")
    start = hunk.old_start + (hunk.old_count == 0)
    if start > 1 and hunk.lines[0].kind is not LineKind.CONTEXT:
        raise ValueError("Select a hunk with surrounding context.")
    body = hunk.to_patch().partition("\n")[2]
    check_edit_text(body)
    return body


def edited_hunk_patch(fd: FileDiff, hunk: Hunk, body: str) -> str:
    """Rebuild one hunk from editable additions and an immutable index preimage.

    Verify every source row in order, allowing '-' to become context but never
    the reverse. Coordinates and file headers come only from the original diff.
    """
    editable_hunk_body(fd, hunk)
    check_edit_text(body)
    source = [line for line in hunk.lines if line.kind is not LineKind.ADDITION]
    lines: list[PatchLine] = []
    target: list[str] = []
    cursor = 0
    start = hunk.old_start + (hunk.old_count == 0)
    for number, row in enumerate(body.splitlines(), 1):
        marker, content = row[:1], row[1:]
        if marker not in ("+", "-", " ") or row.startswith(("+++ ", "+++\t")):
            raise ValueError(f"Line {number} must start with +, - or a space. Omit headers.")
        new_no = start + len(target)
        if marker == "+":
            lines.append(PatchLine(LineKind.ADDITION, content, new_no=new_no))
        else:
            if cursor >= len(source) or content != source[cursor].content:
                raise ValueError(f"Line {number} must match the original source text.")
            old = source[cursor]
            cursor += 1
            if marker == "-":
                if old.kind is not LineKind.DELETION:
                    raise ValueError(f"Line {number} must remain context.")
                lines.append(old)
                continue
            lines.append(PatchLine(LineKind.CONTEXT, content, old.old_no, new_no))
        target.append(content)
    if cursor != len(source):
        raise ValueError("Keep every original source line, in order.")
    if target == [line.content for line in source]:
        raise ValueError("No changes to stage.")
    # Git interprets a patch without trailing context as anchored at EOF.
    # Appending after that context could relocate a repeated block there.
    if hunk.lines[-1].kind is LineKind.CONTEXT and lines[-1].kind is LineKind.ADDITION:
        raise ValueError("Insert + lines before the last context line.")
    edited = replace(hunk, new_count=len(target), lines=lines)
    return hunk_patch(fd, edited)


def line_patch(
    fd: FileDiff,
    hunk: Hunk,
    selected: set[int],
    context: int = 3,
    *,
    reverse: bool = False,
) -> str:
    """Stage a logical line. Pair old/new lines in equal-size replacement runs.

    For an explicit selection of individual +/- rows use selection_patch.
    """
    if not selected:
        raise ValueError("no valid lines selected")
    return _build_patch(fd, [(hunk, selected)], reverse, pair=True, context=context)


def selection_patch(fd: FileDiff, selected: dict[int, set[int]], *, reverse: bool = False) -> str:
    """Stage exactly the selected +/- rows, keyed by hunk and line indexes.

    Include real context and keep *unselected* source lines as context.
    In reverse the index is the new side, so additions become context and
    deletions disappear. Git still applies this patch with --reverse.
    """
    if any(i < 0 or i >= len(fd.hunks) for i in selected):
        raise ValueError("invalid hunk selected")
    return _build_patch(fd, [(fd.hunks[i], selected[i]) for i in sorted(selected)], reverse)


def _check_complete(hunk: Hunk) -> None:
    if (
        sum(line.old_no is not None for line in hunk.lines) != hunk.old_count
        or sum(line.new_no is not None for line in hunk.lines) != hunk.new_count
    ):
        raise ValueError("cannot stage an incomplete hunk")


def _pair_replacement(lines: list[PatchLine], order: list[int], target: int) -> set[int]:
    """Keep adjacent swaps in source order, e.g. -A -B +C +D becomes -A +C -B +D."""
    start = order.index(target)
    end = start + 1
    while start and lines[order[start - 1]].kind in _CHANGE:
        start -= 1
    while end < len(order) and lines[order[end]].kind in _CHANGE:
        end += 1
    removed = [i for i in order[start:end] if lines[i].kind is LineKind.DELETION]
    added = [i for i in order[start:end] if lines[i].kind is LineKind.ADDITION]
    if len(removed) != len(added):
        return {target}
    pairs = list(zip(removed, added, strict=True))
    order[start:end] = [i for pair in pairs for i in pair]
    return next(set(pair) for pair in pairs if target in pair)


def _selected_lines(
    lines: list[PatchLine], selected: set[int], reverse: bool, pair: bool
) -> list[PatchLine]:
    if any(i < 0 or i >= len(lines) for i in selected):
        raise ValueError("invalid line selected")
    chosen = {i for i in selected if lines[i].kind in _CHANGE}
    if not chosen:
        return []
    order = [i for i, line in enumerate(lines) if line.kind is not LineKind.META]
    if pair and len(chosen) == 1:
        chosen = _pair_replacement(lines, order, next(iter(chosen)))

    source = LineKind.ADDITION if reverse else LineKind.DELETION
    kept: list[PatchLine] = []
    ended_old = ended_new = False
    for i in order:
        line = lines[i]
        if i in chosen or line.kind is LineKind.CONTEXT:
            kept.append(line)
        elif line.kind is source:
            kept.append(PatchLine(LineKind.CONTEXT, line.content))
        else:
            continue
        # Git accepts context with no final newline followed by an addition,
        # silently concatenating the two lines. Require a wider selection.
        kind = kept[-1].kind
        if (ended_old and kind is not LineKind.ADDITION) or (
            ended_new and kind is not LineKind.DELETION
        ):
            raise ValueError("Include the final newline change or select the whole hunk")
        # The no-newline marker belongs to its preceding line only.
        if i + 1 < len(lines) and lines[i + 1].kind is LineKind.META:
            ended_old |= kind is not LineKind.ADDITION
            ended_new |= kind is not LineKind.DELETION
            kept.append(lines[i + 1])
    return kept


def _build_patch(
    fd: FileDiff,
    selections: list[tuple[Hunk, set[int]]],
    reverse: bool,
    *,
    pair: bool = False,
    context: int | None = None,
) -> str:
    if (
        fd.is_binary
        or fd.rename_from
        or any(
            line.startswith("copy from ") or line.endswith((" 120000", " 160000"))
            for line in fd.header_lines
        )
    ):
        raise ValueError("use whole-file staging for this change")

    hunks: list[Hunk] = []
    shift = 0
    for hunk, selected in selections:
        _check_complete(hunk)
        lines = _selected_lines(hunk.lines, selected, reverse, pair)
        if not lines:
            continue
        source_start = (
            hunk.new_start + (hunk.new_count == 0)
            if reverse
            else hunk.old_start + (hunk.old_count == 0)
        )
        if context is not None:
            # Keep at least one anchor. Dropping all context would require
            # --unidiff-zero, which disables Git's safety check.
            changed = [i for i, line in enumerate(lines) if line.kind in _CHANGE]
            start = max(0, changed[0] - max(1, context))
            end = changed[-1] + max(1, context) + 1
            if end < len(lines) and lines[end].kind is LineKind.META:
                end += 1
            source_start += start
            lines = lines[start:end]

        old = sum(line.kind in (LineKind.CONTEXT, LineKind.DELETION) for line in lines)
        new = sum(line.kind in (LineKind.CONTEXT, LineKind.ADDITION) for line in lines)
        # Position each hunk against the real index. Earlier *omitted*
        # hunks must not shift repeated identical context to the wrong row.
        old_start = source_start + (shift if reverse else 0) - (old == 0)
        new_start = source_start + (0 if reverse else shift) - (new == 0)
        shift += old - new if reverse else new - old
        header = f"@@ -{old_start},{old} +{new_start},{new} @@"
        hunks.append(Hunk(old_start, old, new_start, new, header, lines=lines))

    if not hunks:
        raise ValueError("no valid lines selected")
    if (fd.is_new and reverse and sum(h.additions for h in hunks) < fd.additions) or (
        fd.is_deleted and not reverse and sum(h.deletions for h in hunks) < fd.deletions
    ):
        # Removing only some lines must leave the file in the index.
        # Reuse the raw (possibly C-quoted) path on both sides.
        prefix = "+++ " if fd.is_new else "--- "
        path = next(line[4:] for line in fd.header_lines if line.startswith(prefix))
        fd = replace(fd, header_lines=[f"--- {path}", f"+++ {path}"])
    elif not fd.is_new and not fd.is_deleted:
        # A neighbouring executable-bit change isn't part of a text selection.
        fd = replace(
            fd, header_lines=[s for s in fd.header_lines if s.startswith(("--- ", "+++ "))]
        )
    return fd.to_patch(hunks)


def index_preimage(fd: FileDiff, hunk: Hunk) -> tuple[FileDiff, Hunk]:
    """Orient a staged hunk from index to HEAD so only the proposed result is editable."""
    editable_hunk_body(fd, hunk)
    kinds = {LineKind.ADDITION: LineKind.DELETION, LineKind.DELETION: LineKind.ADDITION}
    lines = [
        PatchLine(kinds.get(row.kind, row.kind), row.content, row.new_no, row.old_no)
        for row in hunk.lines
    ]
    inverse = Hunk(
        hunk.new_start,
        hunk.new_count,
        hunk.old_start,
        hunk.old_count,
        f"@@ -{hunk.new_start},{hunk.new_count} +{hunk.old_start},{hunk.old_count} @@",
        lines=lines,
    )
    return replace(fd, hunks=[inverse]), inverse
