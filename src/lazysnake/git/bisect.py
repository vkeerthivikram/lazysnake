"""Read Git's bisect decisions, current test and remaining candidate range."""

from __future__ import annotations

import re
from dataclasses import dataclass

from lazysnake.git.merge import bisect_in_progress
from lazysnake.git.runner import Git, GitError

MAX_CANDIDATES = 200
_MAX_OUTPUT = 512 * 1024
_LOG_ENTRY = re.compile(r"# ([^:]+): \[([a-f0-9]{40}|[a-f0-9]{64})\] ?(.*)")


@dataclass(frozen=True)
class BisectCommit:
    sha: str
    subject: str
    verdict: str = ""


@dataclass(frozen=True)
class BisectState:
    log: str | None = None
    marks: tuple[BisectCommit, ...] = ()
    current: BisectCommit | None = None
    candidates: tuple[BisectCommit, ...] = ()
    more: bool = False
    result: BisectCommit | None = None
    ambiguous: tuple[BisectCommit, ...] = ()
    test_ref: str = "HEAD"

    @property
    def active(self) -> bool:
        return self.log is not None


async def _log(git: Git) -> str:
    log, truncated = await git.run("bisect", "log", max_output_bytes=_MAX_OUTPUT)
    if truncated:
        raise GitError(["bisect", "log"], 1, "", "Bisect log too large to review safely")
    return log


async def _test_ref(git: Git) -> str:
    return "BISECT_HEAD" if (await git.state_file("BISECT_HEAD")).exists() else "HEAD"


async def bisect_state(git: Git) -> BisectState:
    if not await bisect_in_progress(git):
        return BisectState()
    log = await _log(git)
    marks: list[BisectCommit] = []
    result = None
    ambiguous: list[BisectCommit] = []
    for line in log.split("\n"):
        if match := _LOG_ENTRY.fullmatch(line):
            verdict, sha, subject = match.groups()
            entry = BisectCommit(sha, subject, verdict)
            if verdict in ("first 'bad' commit", "first bad commit"):
                result = entry
            elif verdict in ("possible first 'bad' commit", "possible first bad commit"):
                ambiguous.append(entry)
            else:
                result = None
                ambiguous.clear()
                marks.append(entry)
    if result or ambiguous or not {"good", "bad"} <= {m.verdict for m in marks}:
        return BisectState(log, tuple(marks), result=result, ambiguous=tuple(ambiguous))

    ref = await _test_ref(git)
    head, _ = await git.run(
        "log",
        "-1",
        "--no-show-signature",
        "--format=%H%x00%s",
        ref,
        "--",
        max_output_bytes=_MAX_OUTPUT,
    )
    sha, _, subject = head.partition("\0")
    # Git can leave HEAD at the last tested commit when it stops. Never
    # invite a second verdict on an already classified revision.
    current = None if any(m.sha == sha for m in marks) else BisectCommit(sha, subject.rstrip())

    # Explicit git-log options keep 'visualize' in the terminal even on a
    # graphical desktop and honor paths supplied at 'bisect start'.
    data, truncated = await git.run(
        "bisect",
        "visualize",
        "--no-color",
        "--no-show-signature",
        "--topo-order",
        "--format=%H%x00%s",
        "-z",
        f"--max-count={MAX_CANDIDATES + 1}",
        max_output_bytes=_MAX_OUTPUT,
    )
    fields = data.split("\0")
    entries = tuple(
        BisectCommit(fields[i], fields[i + 1])
        for i in range(0, min(len(fields) - 2, 2 * MAX_CANDIDATES), 2)
    )
    return BisectState(
        log,
        tuple(marks),
        current,
        entries,
        more=truncated or len(fields) > 2 * MAX_CANDIDATES + 1,
        test_ref=ref,
    )


async def verify_bisect_test(git: Git, state: BisectState) -> None:
    """Do not record a verdict if a terminal changed the test under the modal."""
    if (
        not state.current
        or not await bisect_in_progress(git)
        or await _log(git) != state.log
        or await _test_ref(git) != state.test_ref
        or (await git.run("rev-parse", "--verify", state.test_ref)).strip() != state.current.sha
    ):
        raise GitError(["bisect"], 1, "", "Test changed. Review the new bisect state")
