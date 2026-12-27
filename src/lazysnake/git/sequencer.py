"""Recognize operations in this worktree, including a paused multi-commit sequence."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.runner import Git, GitError

_MARKERS = {
    "merge": ("MERGE_HEAD",),
    "cherry-pick": ("CHERRY_PICK_HEAD", "sequencer/todo"),
    "revert": ("REVERT_HEAD", "sequencer/todo"),
    "rebase": ("REBASE_HEAD", "rebase-merge/msgnum", "rebase-apply/next"),
}


async def active_sequencer(git: Git) -> str | None:
    """A rebase can itself use cherry-picks and merges. Git am shares rebase-apply."""
    root = await git.git_dir()
    if (root / "rebase-merge").is_dir() or (
        (root / "rebase-apply").is_dir() and not (root / "rebase-apply/applying").exists()
    ):
        return "rebase"
    for kind, names in _MARKERS.items():
        if kind != "rebase" and (root / names[0]).is_file():
            return kind
    # A manual commit removes CHERRY_PICK_HEAD or REVERT_HEAD, but the
    # todo is still pending until the sequencer processes the next step.
    todo = root / "sequencer/todo"
    if todo.is_file():
        try:
            with todo.open("rb") as stream:
                verb = stream.read(16).partition(b" ")[0]
        except OSError:
            return None
        return {b"pick": "cherry-pick", b"revert": "revert"}.get(verb)
    return None


@dataclass(frozen=True)
class SequencerStep:
    kind: str
    markers: tuple[tuple[str, int, int, int], ...]


async def current_step(git: Git) -> SequencerStep | None:
    """A confirmation is for this step, not another operation of the same kind."""
    kind = await active_sequencer(git)
    if not kind:
        return None
    root = await git.git_dir()
    markers = []
    for name in ("HEAD", *_MARKERS[kind]):
        try:
            info = (root / name).stat()
        except FileNotFoundError:
            continue
        except OSError as err:
            raise GitError([kind], 1, "", str(err)) from err
        markers.append((name, info.st_ino, info.st_mtime_ns, info.st_size))
    return SequencerStep(kind, tuple(markers))


async def empty_pick(git: Git) -> bool:
    """Auto-skip only a pending pick with no tracked edits or unresolved entries."""
    if not (await git.state_file("CHERRY_PICK_HEAD")).is_file():
        return False
    status, truncated = await git.run(
        "status", "--porcelain", "--untracked-files=no", "-z", max_output_bytes=1
    )
    return not (status or truncated)
