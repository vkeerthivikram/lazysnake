"""Comparisons pinned to the two objects shown in the browser."""

from __future__ import annotations

from dataclasses import dataclass
from unicodedata import normalize

from lazysnake.git.history import DIFF_FLAGS, MAX_HISTORY_BYTES
from lazysnake.git.runner import Git, GitError

MAX_FILES = 1000
MAX_PATCH_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Change:
    status: str
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class SelectedPatch:
    text: str
    paths: tuple[str, ...]
    additions: tuple[str, ...]


@dataclass(frozen=True)
class Comparison:
    """A missing base means a root commit, compared against an empty tree."""

    base: str | None
    target: str
    similarity: int = 50

    def revision(self, change: Change) -> str:
        """Deleted files are still readable on the older side."""
        return self.base if self.base and change.status == "D" else self.target

    def _args(self, *flags: str) -> tuple[str, ...]:
        options = (*DIFF_FLAGS, f"--find-renames={self.similarity}%", *flags)
        if self.base:
            return "diff", *options, self.base, self.target, "--"
        return "show", "--format=", "--no-show-signature", "--root", *options, self.target, "--"

    async def files(self, git: Git) -> tuple[list[Change], bool]:
        raw, truncated = await git.run(
            *self._args("--name-status", "-z"), max_output_bytes=MAX_HISTORY_BYTES
        )
        # Discard any path cut short by the byte limit. A rename consumes
        # three NUL-terminated fields, including both old and new names.
        fields = iter(raw.split("\0", (MAX_FILES + 1) * 3)[:-1])
        changes: list[Change] = []
        for status in fields:
            if len(changes) == MAX_FILES:
                return changes, True
            old_path = next(fields, None) if status.startswith(("R", "C")) else None
            path = next(fields, None)
            if path is None:
                return changes, True
            changes.append(Change(status, path, old_path))
        return changes, truncated

    async def complete_patch(self, git: Git) -> str:
        """Copy only complete patches, including binary data and full object IDs."""
        text, truncated = await git.run(
            *self._args(
                "--binary",
                "--full-index",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--ignore-submodules=none",
                "-p",
            ),
            max_output_bytes=MAX_PATCH_BYTES,
        )
        if truncated:
            raise GitError(["diff"], 1, "", "Patch exceeds 8 MiB. Copy individual files.")
        if not text:
            raise GitError(["diff"], 1, "", "This commit has no file changes.")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError as err:
            raise GitError(["diff"], 1, "", "Clipboard cannot represent this patch.") from err
        return text

    async def patch(
        self, git: Git, change: Change, *, ignore_space: bool = False
    ) -> tuple[str, bool]:
        # Passing only the new name turns a rename into a whole-file addition.
        paths = (change.old_path, change.path) if change.old_path else (change.path,)
        return await git.run(
            "--literal-pathspecs",
            *self._args("-p", *(["-w"] if ignore_space else [])),
            *paths,
            max_output_bytes=MAX_HISTORY_BYTES,
        )

    async def selected_patch(self, git: Git, changes: tuple[Change, ...]) -> SelectedPatch:
        """Read one complete patch and verify its actual paths against the marked rows.

        Even literal pathspecs can expand a directory. Disable rename detection
        so that a rename has an explicit deletion and a separately undoable
        addition. A copy never includes a change to its source.
        """
        paths = tuple(
            path
            for row in changes
            for path in (row.old_path if row.status.startswith("R") else None, row.path)
            if path
        )
        aliases = {normalize("NFC", name).casefold() for name in paths}
        if not paths or len(aliases) != len(paths):
            raise GitError(["diff"], 1, "", "Select distinct, non-overlapping paths.")
        raw, truncated = await git.run(
            "--literal-pathspecs",
            *self._args(
                "--no-renames",
                "--raw",
                "-z",
                "--binary",
                "--full-index",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--ignore-submodules=none",
            ),
            *paths,
            max_output_bytes=MAX_PATCH_BYTES,
        )
        if truncated:
            raise GitError(["diff"], 1, "", "Patch exceeds 8 MiB. Select fewer files.")
        if not raw:
            raise GitError(["diff"], 1, "", "No changes between these versions.")
        metadata, _, patch = raw.partition("\0\0")
        fields = metadata.split("\0")
        if not patch or len(fields) != 2 * len(paths) or set(fields[1::2]) != set(paths):
            raise GitError(["diff"], 1, "", "Patch paths differ from the selection.")
        additions = []
        for header, name in zip(fields[::2], fields[1::2], strict=True):
            modes = header.removeprefix(":").split()
            if len(modes) != 5 or not set(modes[:2]) <= {"000000", "100644", "100755"}:
                raise GitError(["diff"], 1, "", "Select only regular files.")
            if modes[-1] == "A":
                additions.append(name)
        return SelectedPatch(patch, paths, tuple(additions))


async def historical_patch(git: Git, head: str, revision: str, path: str) -> SelectedPatch:
    """Restore one blob relative to the destination HEAD, never its rename source."""
    raw, truncated = await git.run(
        "--literal-pathspecs", "ls-tree", "-z", revision, "--", path, max_output_bytes=65536
    )
    header, _, name = raw.partition("\t")
    if truncated or name != path + "\0" or not header.startswith(("100644 blob ", "100755 blob ")):
        raise GitError(["restore"], 1, "", "Choose a regular file in that revision.")
    return await Comparison(head, revision).selected_patch(git, (Change("M", path),))


async def require_clean_path(git: Git, patch: SelectedPatch) -> None:
    """Reject staged, untracked and hidden edits even if this patch would apply."""
    (path,) = patch.paths
    listed, truncated = await git.run(
        "--literal-pathspecs", "ls-files", "-v", "-z", "--", path, max_output_bytes=65536
    )
    # A lower-case tag means assume-unchanged; S means skip-worktree.
    expected = "" if patch.additions else "H " + path + "\0"
    if truncated or listed != expected:
        raise GitError(["restore"], 1, "", "This file has local changes or hidden index flags.")
    status = await git.run(
        "--literal-pathspecs",
        "status",
        "--porcelain=v2",
        "-z",
        "--untracked-files=all",
        "--",
        path,
    )
    if status:
        raise GitError(["restore"], 1, "", "Commit or stash local changes to this path first.")


async def resolve_commit(git: Git, revision: str) -> str:
    """Resolve once. Navigation and patch creation must keep using the reviewed objects."""
    if not revision or revision.startswith("-") or "\0" in revision:
        raise GitError(["rev-parse"], 1, "", "Enter a branch, tag or commit.")
    raw, truncated = await git.run(
        "rev-parse",
        "--verify",
        "--end-of-options",
        f"{revision}^{{commit}}",
        max_output_bytes=128,
    )
    oid = raw.strip()
    if truncated or len(oid) not in (40, 64) or not all(c in "0123456789abcdef" for c in oid):
        raise GitError(["rev-parse"], 1, "", "Expected a single commit.")
    return oid


async def compare(
    git: Git, target: str, *, head: str | None = None, direct: bool = False
) -> Comparison:
    if head is None:
        parents, _ = await git.run(
            "rev-list", "-1", "--parents", target, "--", max_output_bytes=256
        )
        # Even an octopus merge only needs its first parent.
        fields = parents.split()
        return Comparison(fields[1] if len(fields) > 1 else None, target)
    if direct:
        return Comparison(head, target)
    base, _ = await git.run("merge-base", head, target, max_output_bytes=256)
    return Comparison(base.strip(), target)
