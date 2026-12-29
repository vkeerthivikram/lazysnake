"""Render parsed diffs as styled rich Text for the main view."""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Event

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from lazysnake.git.branch import Branch
from lazysnake.git.diff import FileDiff, Hunk, LineKind, PatchLine
from lazysnake.git.log import Commit
from lazysnake.git.stash import StashEntry
from lazysnake.git.tags import Tag

ADD = "rgb(63,185,80)"  # green
DEL = "rgb(248,81,73)"  # red
CONTEXT = ""
META = "dim cyan"
HEADER = "bold cyan"
FILE_HEADER = "bold yellow"
NOTE = "dim italic"

# Rendered-line budget for the main view. One giant file must not build a
# million styled rows on the event loop (grep results cap at 200 rows for
# the same reason — see modals.GrepScreen).
MAX_RENDER_LINES = 2000


def _cap_note(more: int) -> str:
    unit = "line" if more == 1 else "lines"
    return f"... ({more} more {unit} not shown)"


def num_column(n: int | None, width: int = 4) -> str:
    """Right-aligned line-number column (blank for absent sides)."""
    if n is None:
        return " " * width
    return str(n).rjust(width)


def render_hunk(hunk: Hunk) -> Text:
    out = Text()
    out.append(hunk.raw_header + "\n", style=HEADER)
    for pl in hunk.lines:
        if pl.kind is LineKind.CONTEXT:
            out.append(f" {num_column(pl.old_no)} {num_column(pl.new_no)} ", style="dim")
            out.append(pl.content + "\n")
        elif pl.kind is LineKind.ADDITION:
            out.append(f" {num_column(pl.old_no)} {num_column(pl.new_no)} ", style="dim")
            out.append("+" + pl.content + "\n", style=ADD)
        elif pl.kind is LineKind.DELETION:
            out.append(f" {num_column(pl.old_no)} {num_column(pl.new_no)} ", style="dim")
            out.append("-" + pl.content + "\n", style=DEL)
        else:  # META: "\ No newline at end of file"
            out.append("  " + pl.content + "\n", style=META)
    return out


def render_file_diff(fd: FileDiff, *, note: str | None = None) -> Text:
    out = Text()
    change = fd.path
    if fd.rename_from:
        change = f"{fd.rename_from} → {fd.rename_to}"
    if fd.is_new:
        change = f"new file: {fd.path}"
    elif fd.is_deleted:
        change = f"deleted: {fd.path}"
    out.append(f"{change}  (+{fd.additions} -{fd.deletions})\n", style=FILE_HEADER)
    if note:
        out.append(note + "\n", style=NOTE)
    if fd.is_binary:
        out.append("  (binary file)\n", style=NOTE)
        return out
    for hunk in fd.hunks:
        out.append(render_hunk(hunk))
    return out


def render_file_diffs(
    fds: list[FileDiff], *, note: str | None = None, renderer: str = "numbered"
) -> Text:
    """Render file diffs, capped at ``MAX_RENDER_LINES`` rendered lines.

    Beyond the cap a trailing "(N more lines)" note replaces the rest, so
    one enormous diff cannot freeze the view. Lines are appended directly;
    no whole-file or whole-hunk Rich ``Text`` is built first.
    """
    out = Text()
    total_rows = max(0, len(fds) - 1) + sum(
        1
        + (1 if i == 0 and note else 0)
        + (1 if fd.is_binary else sum(1 + len(hunk.lines) for hunk in fd.hunks))
        for i, fd in enumerate(fds)
    )
    source_truncated = any(fd.truncated for fd in fds)
    capped = source_truncated or total_rows > MAX_RENDER_LINES
    content_limit = MAX_RENDER_LINES - (1 if capped else 0)
    used = 0

    for i, fd in enumerate(fds):
        if i:
            if used >= content_limit:
                break
            out.append("\n")
            used += 1
        if used >= content_limit:
            break

        change = fd.path
        if fd.rename_from:
            change = f"{fd.rename_from} → {fd.rename_to}"
        if fd.is_new:
            change = f"new file: {fd.path}"
        elif fd.is_deleted:
            change = f"deleted: {fd.path}"
        title_style = Style.parse(FILE_HEADER) + Style(meta={"diff_path": fd.path})
        out.append(f"{change}  (+{fd.additions} -{fd.deletions})\n", style=title_style)
        used += 1
        if i == 0 and note and used < content_limit:
            out.append(note + "\n", style=NOTE)
            used += 1
        if fd.is_binary:
            if used < content_limit:
                out.append("  (binary file)\n", style=NOTE)
                used += 1
            continue

        for hunk in fd.hunks:
            if used >= content_limit:
                break
            out.append(hunk.raw_header + "\n", style=HEADER)
            used += 1
            for pl in hunk.lines:
                if used >= content_limit:
                    break
                append_patch_line(out, pl, renderer)
                used += 1

    if capped:
        if source_truncated:
            out.append("... (diff truncated; additional hunks or files hidden)\n", style=NOTE)
        else:
            out.append(_cap_note(total_rows - used) + "\n", style=NOTE)
    return out


@dataclass(frozen=True)
class UntrackedPreview:
    """Physical lines ready for the non-wrapping preview."""

    rows: list[list[Segment] | str]
    width: int

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> list[Segment]:
        row = self.rows[index]
        if not isinstance(row, str):
            return row
        # The first two rows are headers. Only number and style lines that
        # enter the viewport, where MainView caches the resulting strips.
        no = (index if index >= 0 else len(self) + index) - 1
        return [Segment(_untracked_prefix(no), Style.parse("dim")), Segment(row, Style.parse(ADD))]

    @property
    def plain(self) -> str:
        return "\n".join("".join(segment.text for segment in self[i]) for i in range(len(self)))


def _untracked_prefix(no: int) -> str:
    return f"      {num_column(no)} "


def _display_line(value: str) -> str:
    if value.isprintable() or ("\t" in value and value.replace("\t", "").isprintable()):
        return value
    return "".join(c if c.isprintable() or c == "\t" else ascii(c)[1:-1] for c in value)


def _expand_preview_tabs(body: str, prefix: str) -> str:
    if body.isascii():
        return (prefix + body).expandtabs(8)[len(prefix) :]
    # Use terminal cells for wide characters. After each tab the next field
    # starts on a multiple of eight, independent of all earlier fields.
    fields = body.split("\t")
    offset = len(prefix)
    for i in range(len(fields) - 1):
        field = fields[i] + " "
        fields[i] = field + " " * (-(offset + cell_len(field)) % 8)
        offset = 0
    return "".join(fields)


def render_untracked(
    path: str,
    content: str | Sequence[str],
    *,
    total_lines: int | None = None,
    stop: Event | None = None,
) -> UntrackedPreview:
    """Build bounded, independently styled rows without a multi-line span sort."""
    if isinstance(content, str):
        lines: Sequence[str] | io.StringIO = io.StringIO(content)
        total = (
            total_lines
            if total_lines is not None
            else (content.count("\n") + (1 if content and not content.endswith("\n") else 0))
        )
    else:
        lines = content
        total = total_lines if total_lines is not None else len(content)
    title = Text(f"new file: {_display_line(path)}")
    title.expand_tabs()
    name = Segment(title.plain, Style.parse(FILE_HEADER))
    header = Segment(f"@@ -0,0 +1,{total} @@", Style.parse(HEADER))
    rows: list[list[Segment] | str] = [[name], [header]]
    width = max(name.cell_length, header.cell_length)
    # Every retained number fits in the same four cells.
    prefix = _untracked_prefix(1)
    for no, line in enumerate(lines, start=1):
        if stop is not None and stop.is_set():
            return UntrackedPreview([], 0)
        if no > MAX_RENDER_LINES:
            break
        body = "+" + _display_line(line.rstrip("\r\n"))
        if "\t" in body:
            body = _expand_preview_tabs(body, prefix)
        cells = len(body) if body.isascii() else cell_len(body)
        width = max(width, len(prefix) + cells)
        rows.append(body)
    if total > MAX_RENDER_LINES:
        note = Segment(_cap_note(total - MAX_RENDER_LINES), Style.parse(NOTE))
        rows.append([note])
        width = max(width, note.cell_length)
    rows.append([])
    return UntrackedPreview(rows, width)


def append_patch_line(out: Text, pl: PatchLine, renderer: str, *, end: str = "\n") -> None:
    """Only the displayed text changes. Patch assembly always uses the original line."""
    if pl.kind is LineKind.META:
        out.append("  " + pl.content + end, style=META)
        return
    if renderer != "compact":
        out.append(f" {num_column(pl.old_no)} {num_column(pl.new_no)} ", style="dim")
    content = pl.content
    if renderer == "whitespace":
        content = content.replace(" ", "·").replace("\t", "→\t").replace("\r", "␍")
    if pl.kind is LineKind.ADDITION:
        out.append("+" + content + end, style=ADD)
    elif pl.kind is LineKind.DELETION:
        out.append("-" + content + end, style=DEL)
    else:
        out.append((" " if renderer == "compact" else "") + content + end)


def render_message(message: str) -> Text:
    """Plain informational text for the main view."""
    return Text(message + "\n", style=NOTE)


def render_commit(
    commit: Commit, files: list[FileDiff], *, message: str = "", renderer: str = "numbered"
) -> Text:
    out = Text()
    out.append(f"commit {commit.sha}\n", style="bold yellow")
    out.append(f"Author: {commit.author}\n", style="")
    out.append(f"Date:   {commit.when}\n", style="")
    if commit.refs:
        out.append(f"Refs:   {commit.refs}\n", style="bold cyan")
    out.append("\n")
    body = (message or commit.subject).strip().replace("\n", "\n    ")
    out.append(f"    {body}\n\n")
    if files:
        out.append(render_file_diffs(files, renderer=renderer))
    else:
        out.append("    (no textual diff)\n", style=NOTE)
    return out


def render_branch_view(branch: Branch, commits: list[Commit]) -> Text:
    out = Text()
    marker = "* " if branch.is_head else "  "
    out.append(f"{marker}{branch.name}", style="bold cyan")
    if branch.upstream:
        out.append(f"  → {branch.upstream}", style="dim")
    if branch.track:
        out.append(f"  ({branch.track})", style="yellow")
    out.append(f"\n  {branch.sha[:12]}\n\n")
    if not commits:
        out.append("  (no commits)\n", style=NOTE)
    for c in commits:
        out.append(f"  {c.short_sha} ", style="yellow")
        out.append(f"{c.subject}\n")
        out.append(f"        {c.author}, {c.when}\n", style="dim")
    return out


def render_stash_view(
    entry: StashEntry, files: list[FileDiff], *, renderer: str = "numbered"
) -> Text:
    out = Text()
    out.append(f"{entry.name}\n", style="bold magenta")
    out.append(f"{entry.subject}\n", style="dim")
    out.append(f"{entry.when}\n\n", style="dim")
    if files:
        out.append(render_file_diffs(files, renderer=renderer))
    else:
        out.append("  (no textual diff)\n", style=NOTE)
    return out


def render_tag_view(tag: Tag, commits: list[Commit]) -> Text:
    out = Text()
    out.append(f"tag {tag.name}\n", style="bold yellow")
    out.append(f"commit {tag.sha}\n", style="dim")
    if tag.annotated:
        out.append("annotated tag\n", style="dim")
    if tag.subject:
        out.append(f"\n    {tag.subject}\n", style="")
    out.append("\n")
    if not commits:
        out.append("  (no commits)\n", style=NOTE)
    for c in commits:
        out.append(f"  {c.short_sha} ", style="yellow")
        out.append(f"{c.subject}\n")
        out.append(f"        {c.author}, {c.when}\n", style="dim")
    return out


def preview_locations(text: Text) -> dict[str, int]:
    """Use actual rendered headers, never header-like text from messages or source."""
    locations: dict[str, int] = {}
    plain = text.plain
    offset = number = 0
    for span in text.spans:
        if isinstance(span.style, Style) and (path := span.style.meta.get("diff_path")):
            number += plain.count("\n", offset, span.start)
            locations[path] = number
            offset = span.start
    return locations
