"""Project Git's paths into folders without consulting the filesystem."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from lazysnake.git.models import FileEntry

CONFLICTS = "Conflicts"
STAGED = "Staged changes"
UNSTAGED = "Unstaged changes"

FolderKey = tuple[str, str]


@dataclass(frozen=True)
class Directory:
    """Never substitute a folder for a file in a Git action.

    A deleted file and a folder replacing it can share a path, and a
    single folder can appear in three independent status groups.
    """

    group: str
    path: str
    collapsed: bool

    @property
    def key(self) -> FolderKey:
        return self.group, self.path


FileRow = tuple[FileEntry, bool] | Directory


def file_group(entry: FileEntry, staged: bool) -> str:
    return CONFLICTS if entry.unmerged else STAGED if staged else UNSTAGED


def groups(
    files: list[FileEntry], filter_text: str | None
) -> Iterator[tuple[str, list[FileEntry]]]:
    needle = (filter_text or "").casefold()
    if needle:
        files = [f for f in files if needle in f.path.casefold()]
    yield CONFLICTS, [f for f in files if f.unmerged]
    yield STAGED, [f for f in files if f.staged]
    yield UNSTAGED, [f for f in files if f.unstaged and not f.unmerged]


def parents(group: str, path: str) -> Iterator[FolderKey]:
    """A trailing slash on an embedded repository still denotes a leaf."""
    path = path.rstrip("/")
    offset = path.find("/")
    while offset >= 0:
        yield group, path[:offset]
        offset = path.find("/", offset + 1)


def tree_rows(group: str, entries: list[FileEntry], folded: set[FolderKey]) -> Iterator[FileRow]:
    # Tracked and untracked siblings can be far apart in porcelain output.
    # Sorting full paths groups every prefix without building a nested tree.
    seen: set[FolderKey] = set()
    for entry in sorted(entries, key=lambda f: f.path):
        for key in parents(group, entry.path):
            if key not in seen:
                seen.add(key)
                yield Directory(group, key[1], key in folded)
            if key in folded:
                break
        else:
            yield entry, group == STAGED


@dataclass(frozen=True)
class FileFilter:
    key: str
    title: str

    def includes(self, entry: FileEntry, staged: bool) -> bool:
        return {
            "a": True,
            "s": staged,
            "u": not staged and not entry.unmerged,
            "t": not entry.untracked,
            "n": entry.untracked,
            "c": entry.unmerged,
        }[self.key]


FILTERS = (
    FileFilter("a", "All"),
    FileFilter("s", "Staged"),
    FileFilter("u", "Unstaged"),
    FileFilter("t", "Tracked"),
    FileFilter("n", "Untracked"),
    FileFilter("c", "Conflicts"),
)
