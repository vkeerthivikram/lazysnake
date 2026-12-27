"""Validate selected patches and construct split commits without moving a ref."""

from __future__ import annotations

import asyncio
import stat
import tempfile
from pathlib import Path

from lazysnake.git.comparison import Comparison, SelectedPatch
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.sequencer import active_sequencer
from lazysnake.git.status import parse_status


async def verify_destination(git: Git, expected: RepoSnapshot, *, clean: bool) -> None:
    """Recheck the destination after confirmation and checkpoint, under the writer lock."""
    raw, truncated = await git.run(
        "status",
        "--porcelain=v2",
        "--branch",
        "-z",
        "--ignore-submodules=none",
        "--untracked-files=all" if clean else "--untracked-files=no",
        max_output_bytes=1024 * 1024,
    )
    current = parse_status(raw)
    if truncated or (current.branch, current.oid) != (expected.branch, expected.oid):
        raise GitError(["status"], 1, "", "Destination changed. Refresh and review it again.")
    if clean and current.files:
        raise GitError(["status"], 1, "", "This action requires a clean index and worktree.")
    root = await git.git_dir()
    if (
        current.in_conflict
        or await active_sequencer(git)
        or any(
            (root / name).exists()
            for name in ("BISECT_START", "BISECT_LOG", "rebase-apply", "sequencer")
        )
    ):
        raise GitError(["status"], 1, "", "Finish the current Git operation first.")


def _check_paths(root: Path, patch: SelectedPatch) -> None:
    # Never mark a pre-existing file (including a broken symlink) for removal
    # by Undo. Reject symlink parents before checking any child.
    additions = set(patch.additions)
    try:
        for name in patch.paths:
            path = root
            parts = name.split("/")
            if any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts):
                raise GitError(["apply"], 1, "", "Unsafe patch path.")
            for i, part in enumerate(parts):
                path /= part
                try:
                    mode = path.lstat().st_mode
                except FileNotFoundError:
                    break
                if i == len(parts) - 1:
                    if name in additions or not stat.S_ISREG(mode):
                        raise GitError(["apply"], 1, "", f"Destination already occupied: {name}")
                elif not stat.S_ISDIR(mode):
                    raise GitError(["apply"], 1, "", f"Unsafe parent directory: {name}")
    except OSError as err:
        raise GitError(["apply"], 1, "", str(err)) from err


async def check_worktree_patch(git: Git, patch: SelectedPatch, *, reverse: bool = False) -> None:
    await asyncio.to_thread(_check_paths, git.repo_root, patch)
    # Ignored paths are excluded from the undo and redo snapshots.
    try:
        ignored = await git.run(
            "check-ignore", "--stdin", "-z", input="".join(f"./{p}\0" for p in patch.paths)
        )
    except GitError as err:
        if err.returncode != 1:
            raise
    else:
        if ignored:
            raise GitError(["apply"], 1, "", "Cannot undo changes to ignored files.")
    await git.run(
        "apply",
        "--check",
        *(["--reverse"] if reverse else []),
        "--whitespace=nowarn",
        input=patch.text,
    )


async def split_tip(git: Git, comparison: Comparison, patch: SelectedPatch, message: str) -> str:
    """Build both objects off to the side. The caller publishes with one guarded update-ref.

    A temporary index holds the selected subset above the original parent.
    Reusing the original final tree preserves all unselected changes, including
    binaries and file modes. No reset, checkout or working index write is needed.
    """
    target, base = comparison.target, comparison.base
    raw, truncated = await git.run(
        "show",
        "-s",
        "--no-show-signature",
        "--no-color",
        "--format=format:%P%x00%T%x00%an%x00%ae%x00%aI%x00%B",
        target,
        "--",
        max_output_bytes=1024 * 1024,
    )
    fields = raw.split("\0")
    if truncated or len(fields) != 6 or not base or fields[0] != base:
        raise GitError(["split"], 1, "", "Need one parent and a complete commit message.")
    _, tree, name, email, date, original = fields
    try:
        with tempfile.TemporaryDirectory(prefix="lazysnake-split-") as directory:
            env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}
            await git.run("read-tree", base, env_extra=env)
            await git.run(
                "apply", "--cached", "--whitespace=nowarn", input=patch.text, env_extra=env
            )
            subset = (await git.run("write-tree", env_extra=env)).strip()
    except OSError as err:
        raise GitError(["split"], 1, "", str(err)) from err
    if subset in (tree, (await git.run("rev-parse", f"{base}^{{tree}}")).strip()):
        raise GitError(["split"], 1, "", "Both commits must contain changes.")
    author = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date}
    signing = await git.run("config", "--bool", "--default=false", "--get", "commit.gpgsign")
    args = ("commit-tree", "-S") if signing.strip() == "true" else ("commit-tree",)
    first = await git.run(
        *args, subset, "-p", base, input=message.rstrip() + "\n", env_extra=author
    )
    second = await git.run(*args, tree, "-p", first.strip(), input=original, env_extra=author)
    return second.strip()
