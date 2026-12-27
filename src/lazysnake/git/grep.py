"""Bounded, literal Git searches of the working tree and the index."""

from __future__ import annotations

from collections import deque

from lazysnake.git.runner import Git, GitError

MAX_GREP_LINE_BYTES = 4096
MAX_GREP_DIAGNOSTIC_CHARS = 4096


async def grep(
    git: Git,
    term: str,
    *,
    cached: bool,
    limit: int,
    only: tuple[str, int] | None = None,
) -> tuple[list[tuple[str, int, str]], bool]:
    """Drain all results but keep at most limit rows, optionally checking a single hit."""
    matches: list[tuple[str, int, str]] = []
    diagnostics: deque[str] = deque(maxlen=8)
    truncated = False
    prefix = ""

    def collect(raw: str, is_stderr: bool) -> None:
        nonlocal truncated, prefix
        if is_stderr:
            diagnostics.append(raw)
            return
        if len(matches) >= limit:
            truncated = True
            return
        path, separator, remainder = raw.partition("\0")
        if not separator:
            # -z leaves embedded newlines in paths verbatim. The line-based
            # reader can deliver several fragments before the first NUL.
            if len(prefix) <= MAX_GREP_LINE_BYTES:
                prefix += raw + "\n"
            return
        path, prefix = prefix + path, ""
        number, separator, text = remainder.partition("\0")
        if not separator or not number.isdecimal() or len(path) > MAX_GREP_LINE_BYTES:
            truncated = True
            return
        line = int(number)
        if only is not None and only != (path, line):
            return
        matches.append((path, line, text))

    args = [
        "grep",
        "-n",
        "-z",
        "-I",
        "--no-color",
        "--no-column",
        "--no-textconv",
        "--fixed-strings",
    ]
    if cached:
        args.append("--cached")
    args.extend(["-e", term, "--"])
    if only is not None:
        args.append(f":(literal){only[0]}")
    code, _ = await git.run_streaming(
        *args,
        on_line=collect,
        capture_output=False,
        max_line_bytes=MAX_GREP_LINE_BYTES,
    )
    if code == 1:
        return [], False
    if code:
        raise GitError(args, code, "", "\n".join(diagnostics)[-MAX_GREP_DIAGNOSTIC_CHARS:])
    return matches, truncated
