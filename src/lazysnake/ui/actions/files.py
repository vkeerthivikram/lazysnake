"""Files-panel actions: staging, discarding, conflict resolution, ignore.

``FilesActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm``/``_notify_error``,
``run_git``, ``refresh_state``, ``notify``, ``snapshot``, ``diff_view``,
``git`` and ``_editor_task``.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.diff import FileDiff, LineKind
from lazysnake.git.index_undo import Stamp, file_id
from lazysnake.git.models import FileEntry
from lazysnake.git.runner import GitError, start_process
from lazysnake.git.status import parse_status
from lazysnake.staging import hunk_patch, line_patch, selection_patch
from lazysnake.ui.actions.views import file_stamp, read_file_diff

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from typing import Any

    from textual.worker import Worker

    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.ui.panels import DiffView, FilesPanel


def build_editor_command() -> list[str] | None:
    """Split ``$EDITOR`` into an argv we can exec; None when unset."""
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL")
    if not editor:
        return None
    try:
        parts = shlex.split(editor)
    except ValueError:
        return None
    return parts or None


def _ignore_pattern(path: str) -> str:
    return "/" + "".join("\\" + ch if ch in "\\*?[]#! " else ch for ch in path)


def _append_exclude(path: Path, name: str) -> None:
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError("Unsafe info/exclude path")
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as stream:
        separator = b""
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                separator = b"\n"
        stream.write(separator + _ignore_pattern(name).encode("utf-8", "surrogateescape") + b"\n")


class FilesActions:
    """Stage/unstage, discard, resolve conflicts, ignore, open in editor."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        git: Git
        snapshot: RepoSnapshot
        diff_view: DiffView
        files_panel: FilesPanel
        diff_context: int
        _editor_task: asyncio.Task[None] | None
        notify: Callable[..., Any]
        copy_to_clipboard: Callable[..., Any]
        _notify_error: Callable[..., Any]
        run_git: Callable[..., Any]
        mutate: Callable[..., Any]
        _checkpoint: Callable[..., Any]
        _seal_checkpoint: Callable[..., Any]
        _undo_stack: list[Any]
        _redo_stack: list[Any]
        resolve_conflicts: Callable[..., Worker[None]]
        _file_write_lock: asyncio.Lock
        _git_lock: asyncio.Lock
        _status_index: Stamp | None
        confirm: Callable[..., Any]
        refresh_state: Callable[..., Any]
        _refreshed: Callable[..., Any]

    # partial staging ---------------------------------------------------------

    @work(exclusive=True, group="action")
    async def stage_from_diff(self, mode: str) -> None:
        """Stage (or unstage, when viewing the staged side) hunks/lines."""
        dv = self.diff_view
        fd = dv.current_fd
        row = dv.selected_row
        item = self.files_panel.selected_item
        if (
            not dv.display
            or fd is None
            or row is None
            or item is None
            or (fd.path, dv.reverse) != item.key
        ):
            self.notify("Nothing selected in the diff", severity="warning")
            return
        if item.staged_view and item.entry.orig_path:
            self.notify("Unstage the whole rename from Files first.", severity="warning")
            return
        hunk = fd.hunks[row.hunk_index]
        try:
            if dv.selection_anchor is not None:
                patch = selection_patch(fd, dv.selected_lines(), reverse=dv.reverse)
                # The range now belongs to this patch. Esc must return to
                # Files even while Git is refreshing the other panels.
                dv.action_mark_lines()
            elif mode == "hunk":
                patch = hunk_patch(fd, hunk, reverse=dv.reverse)
            elif row.line_index is not None and row.row_kind in (
                LineKind.ADDITION,
                LineKind.DELETION,
            ):
                patch = line_patch(fd, hunk, {row.line_index}, reverse=dv.reverse)
            else:
                self.notify("Move to a +/- line to stage a single line", severity="warning")
                return
        except ValueError as err:
            self._notify_error("partial stage", err)
            return
        await self.stage_patch(fd, patch, reverse=dv.reverse, context=self.diff_context)

    async def _verify_diff(self, fd: FileDiff, staged: bool, context: int) -> None:
        """Reject stale selections before Git can relocate a patch to similar context."""
        if await read_file_diff(self.git, fd.path, staged, context) != [fd]:
            raise GitError(["apply"], 1, "", "Diff changed. Review the refreshed file.")

    async def stage_patch(
        self, fd: FileDiff, patch: str, *, reverse: bool, context: int, index_preimage: bool = False
    ) -> bool:
        args = ["apply", "--cached", "--whitespace=nowarn"]
        if reverse and not index_preimage:
            args.append("--reverse")
        ok: bool = await self.mutate(
            "partial stage",
            *args,
            index_only=True,
            input=patch,
            index_paths=(fd.path,),
            prepare=lambda: self._verify_diff(fd, reverse, context),
            refresh_on_error=True,
            success="Updated index" if index_preimage else "Unstaged" if reverse else "Staged",
        )
        return ok

    # staging -------------------------------------------------------------

    @work(exclusive=True, group="action")
    async def toggle_stage(
        self,
        entry: FileEntry,
        *,
        staged_view: bool,
        prepare: Callable[[], Awaitable[None]] | None = None,
    ) -> bool:
        if entry.unmerged:
            self.notify("Press Enter to resolve this conflict first", severity="warning")
            return False
        selected = file_paths([entry], include_renames=staged_view)
        paths = [f":(literal){path}" for path in selected]
        guard = file_guard(self.git, selected, prepare)
        tip = self.snapshot.oid

        async def check() -> None:
            # For a simple tracked modification the reviewed index already
            # proves there are no staged descendants. A replaced directory,
            # rename or changed index still needs the full path collision check.
            if (
                prepare is None
                and tip is not None
                and entry.display in (" M", "M ", "MM")
                and not entry.orig_path
                and self._status_index is not None
                and entry in self.snapshot.files
                and tip == self.snapshot.oid
                and "GIT_INDEX_FILE" not in os.environ
                and file_id(await self.git.git_dir(strict=True) / "index") == self._status_index
                and file_id(self.git.repo_root / entry.path) is not None
            ):
                return
            await guard()

        if staged_view:
            # Path-limited reset also works before a branch's first commit.
            ok: bool = await self.mutate(
                "unstage",
                "reset",
                "-q",
                *([tip] if tip else []),
                "--",
                *paths,
                prepare=check,
                index_only=True,
                index_paths=tuple(selected),
            )
        else:
            ok = await self.mutate(
                "stage",
                "add",
                "--",
                *paths,
                prepare=check,
                index_only=True,
                index_paths=tuple(selected),
            )
        return ok

    @work(exclusive=True, group="action")
    async def change_index(self, entries: list[FileEntry], *, staged: bool) -> None:
        if not entries or any(entry.unmerged for entry in entries):
            return
        command = ["reset", "-q"] if staged else ["add"]
        verb = "Unstage" if staged else "Stage"
        paths = file_paths(entries, include_renames=staged)
        await self.mutate(
            verb.lower(),
            "--literal-pathspecs",
            *command,
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            input=pathspec_input(paths),
            index_only=True,
            index_paths=tuple(paths),
            prepare=file_guard(self.git, paths),
            success=f"{verb}d {len(entries)} files",
        )

    @work(exclusive=True, group="action")
    async def toggle_stage_all(self) -> None:
        if self.snapshot.in_conflict:
            self.notify("Resolve conflicts before staging all files", severity="warning")
        elif files := self.snapshot.unstaged_files:
            await self.mutate(
                "stage all",
                "add",
                "-A",
                index_only=True,
                index_paths=tuple(file_paths(files, include_renames=False)),
            )
        elif files := self.snapshot.staged_files:
            await self.mutate(
                "unstage all",
                "reset",
                "-q",
                "--",
                ":/",
                index_only=True,
                index_paths=tuple(file_paths(files, include_renames=True)),
            )

    # discard ---------------------------------------------------------------

    def request_discard_from_diff(self) -> None:
        """Freeze the displayed change and its side before asking for confirmation."""
        dv = self.diff_view
        fd, row, staged = dv.current_fd, dv.selected_row, dv.reverse
        item = self.files_panel.selected_item
        if (
            not dv.display
            or fd is None
            or row is None
            or item is None
            or item.key != (fd.path, staged)
            or item.entry.unmerged
        ):
            self.notify("Select a text hunk to discard.", severity="warning")
            return
        if fd.truncated:
            self.notify("Cannot discard from a truncated diff.", severity="warning")
            return
        if staged and (item.entry.unstaged or item.entry.orig_path):
            self.notify("Unstage this change before discarding it.", severity="warning")
            return
        try:
            if dv.selection_anchor is None and dv.line_mode:
                if row.line_index is None or row.row_kind not in (
                    LineKind.ADDITION,
                    LineKind.DELETION,
                ):
                    self.notify("Select a changed line first.", severity="warning")
                    return
                hunk = fd.hunks[row.hunk_index]
                patch = line_patch(fd, hunk, {row.line_index}, reverse=True)
                count = 1
                target = "the selected change"
            elif dv.selection_anchor is None:
                hunk = fd.hunks[row.hunk_index]
                patch = hunk_patch(fd, hunk, reverse=True)
                count = hunk.additions + hunk.deletions
                target = f"hunk {row.hunk_index + 1}"
            else:
                selected = dv.selected_lines()
                patch = selection_patch(fd, selected, reverse=True)
                count = sum(map(len, selected.values()))
                target = "the selected change" if count == 1 else f"{count} selected changes"
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return
        scope = "Updates both index and working file." if staged else "Keeps staged changes."
        if fd.is_new and count == fd.additions:
            scope = "Deletes the new file from the working tree" + (
                " and index." if staged else "."
            )
        context = self.diff_context
        self.confirm(
            f"Discard {target} in {fd.path!r}?\n{scope}",
            lambda: self._discard_patch(fd, patch, staged, context),
        )

    @work(exclusive=True, group="action")
    async def _discard_patch(self, fd: FileDiff, patch: str, staged: bool, context: int) -> None:
        # --index checks that the working file matches the index and applies
        # both changes in one command. Never unstage first and discard later.
        args = ["apply", "--reverse", "--whitespace=nowarn"]
        if staged:
            args.append("--index")

        async def prepare() -> None:
            await self._verify_diff(fd, staged, context)
            # Even "apply --index --check" can recreate a missing working
            # file from the index. Check both presence and contents first.
            missing = file_stamp(self.git, fd.path) is None
            if missing != fd.is_deleted or (
                staged and await read_file_diff(self.git, fd.path, False, context)
            ):
                raise GitError(["apply"], 1, "", "Working file changed. Review it first.")

        await self.mutate(
            "partial discard",
            *args,
            input=patch,
            prepare=prepare,
            refresh_on_error=True,
            success=f"Discarded changes in {fd.path}",
        )

    def request_discard(self, entry: FileEntry, *, staged_view: bool = True) -> None:
        if entry.unmerged:
            self.notify("Resolve the conflict first", severity="warning")
            return
        worktree_only = not staged_view and not entry.untracked
        if entry.untracked:
            prompt = f"Delete untracked file '{entry.path}'?"
        elif worktree_only:
            prompt = f"Discard unstaged changes in '{entry.path}'?\nKeeps the index intact."
        elif entry.orig_path or self.snapshot.oid is None:
            self.notify("Unstage this file before discarding it.", severity="warning")
            return
        else:
            prompt = f"Discard ALL staged and working changes in '{entry.path}'?"
        self.confirm(prompt, lambda: self.discard(entry, worktree_only=worktree_only))

    @work(exclusive=True, group="action")
    async def discard(self, entry: FileEntry, *, worktree_only: bool = False) -> None:
        check = file_guard(self.git, [entry.path])
        if entry.untracked:
            await self.mutate(
                "discard",
                "clean",
                "-f",
                "--",
                f":(literal){entry.path}",
                prepare=check,
                success=f"Discarded changes in {entry.path}",
            )
        else:
            await self.mutate(
                "discard",
                "restore",
                *([] if worktree_only else ["--source=HEAD", "--staged"]),
                "--worktree",
                "--",
                f":(literal){entry.path}",
                prepare=check,
                success=f"Discarded changes in {entry.path}",
            )

    # conflicts ----------------------------------------------------------------

    def resolve_conflict_union(self, entry: FileEntry) -> Worker[None]:
        """Choose both sides for every block without opening the editor."""
        return self.resolve_conflicts(entry, keep_both=True)

    @work(exclusive=True, group="action")
    async def resolve_conflict(self, entry: FileEntry, side: str) -> None:
        """Resolve a conflicted file by taking ours/theirs, then stage it."""
        if side not in ("ours", "theirs"):
            raise ValueError(f"unknown conflict side: {side}")
        flag = "--ours" if side == "ours" else "--theirs"
        # Two commands with one error label and a single trailing refresh —
        # kept explicit rather than folded into two mutate() calls.
        try:
            await self.run_git("checkout", flag, "--", f":(literal){entry.path}")
            await self.run_git(
                "add", "--", f":(literal){entry.path}", checkpoint=False, continuation=True
            )
        except GitError as err:
            self._notify_error(f"resolve ({side})", err)
            return
        self.notify(f"Resolved {entry.path} with {side}")
        await self._refreshed()

    # files extras --------------------------------------------------------------

    @work(exclusive=True, group="copy-diff")
    async def copy_file_diff(self, entry: FileEntry | None, staged: bool) -> None:
        paths = file_paths([entry], include_renames=staged) if entry else []
        try:
            patch, truncated = await self.git.run(
                "--literal-pathspecs",
                "diff",
                "--binary",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                *(["--cached"] if staged else []),
                "--",
                *paths,
                max_output_bytes=8 * 1024 * 1024,
            )
            patch.encode("utf-8")
        except GitError as err:
            self._notify_error("copy diff", err)
            return
        except UnicodeEncodeError:
            self.notify("Diff contains non-UTF-8 text. Clipboard unchanged.", severity="warning")
            return
        if truncated or not patch:
            self.notify("Diff empty or over 8 MiB. Clipboard unchanged.", severity="warning")
            return
        self.copy_to_clipboard(patch)
        self.notify("Copied staged diff" if staged else "Copied unstaged diff")

    @work(exclusive=True, group="action")
    async def exclude_file(self, entry: FileEntry) -> None:
        if not entry.untracked or "\n" in entry.path or "\r" in entry.path:
            self.notify("Cannot safely exclude this path.", severity="warning")
            return
        try:
            async with self._file_write_lock, self._git_lock:
                raw = await self.git.run(
                    "--literal-pathspecs",
                    "status",
                    "--porcelain=v2",
                    "-z",
                    "--untracked-files=all",
                    "--",
                    entry.path,
                )
                if raw != f"? {entry.path}\0":
                    self.notify("File changed. Review it again.", severity="warning")
                    return
                location = await self.git.run("rev-parse", "--git-path", "info/exclude")
                path = self.git.repo_root / location.removesuffix("\n")
                await asyncio.to_thread(_append_exclude, path, entry.path)
        except GitError as err:
            self._notify_error("exclude", err)
            return
        except OSError as err:
            self.notify(f"Could not update info/exclude: {err}", severity="error")
            return
        self.notify(f"Excluded {entry.path} locally")
        await self._refreshed()

    @work(exclusive=True, group="action")
    async def ignore_file(self, entry: FileEntry) -> None:
        gitignore = self.git.repo_root / ".gitignore"
        if not entry.untracked:
            self.notify("Ignore applies to untracked files only.", severity="warning")
            return
        if "\n" in entry.path or "\r" in entry.path or entry.path.casefold() == ".gitignore":
            self.notify("Cannot safely add this path to .gitignore", severity="warning")
            return
        pattern = _ignore_pattern(entry.path)
        try:
            async with self._file_write_lock, self._git_lock:
                previous = await asyncio.to_thread(_read_optional_text, gitignore)
                try:
                    await self.git.run("check-ignore", "-q", "--", ".gitignore")
                except GitError as err:
                    if err.returncode != 1:
                        raise
                else:
                    self.notify("Cannot undo edits to an ignored .gitignore.", severity="warning")
                    return
                existed, existing = previous
                stacks = self._undo_stack.copy(), self._redo_stack.copy()
                checkpoint = await self._checkpoint(remove_paths=() if existed else (".gitignore",))
                content = (
                    existing
                    + ("" if existing.endswith("\n") or not existing else "\n")
                    + pattern
                    + "\n"
                )
                try:
                    await _atomic_write_async(gitignore, content, previous)
                except asyncio.CancelledError:
                    # The shielded writer finished under the lock. A later
                    # ignore must not strand this edit without a usable undo.
                    await self._seal_checkpoint(checkpoint)
                    raise
                except OSError:
                    # A rejected write must not claim ownership of a file
                    # another process created, or discard a pending redo.
                    self._undo_stack[:], self._redo_stack[:] = stacks
                    raise
                await self._seal_checkpoint(checkpoint)
        except GitError as err:
            self._notify_error("ignore", err)
            return
        except OSError as err:
            self.notify(f"could not update .gitignore: {err}", severity="error")
            return
        self.notify(f"Ignored {entry.path}")
        await self._refreshed()

    @work(exclusive=True, group="action")
    async def open_in_editor(self, path: str) -> None:
        command = build_editor_command()
        if command is None:
            self.notify("$EDITOR is not set — configure it to open files", severity="warning")
            return
        try:
            proc = await start_process(
                asyncio.create_subprocess_exec(*command, str(self.git.repo_root / path))
            )
        except OSError as err:
            self.notify(f"could not start editor: {err}", severity="error")
            return
        self.notify(f"Opened {path} ({' '.join(command)})")

        async def _reap() -> None:
            try:
                await proc.wait()
            except asyncio.CancelledError:
                # Same contract as the git runner: a cancelled wait kills
                # and reaps the child so no orphan editor is left behind.
                proc.kill()
                await proc.wait()
                raise

        # No timeout by design: $EDITOR follows interactive-editor
        # semantics, so a timeout would kill a legitimate editing session
        # mid-flight. Cancellation is still cleaned up above. The UI is
        # not blocked: the wait lives in its own task.
        self._editor_task = asyncio.create_task(_reap())


def file_paths(entries: list[FileEntry], *, include_renames: bool) -> list[str]:
    paths = [entry.path for entry in entries]
    if include_renames:
        paths.extend(
            entry.orig_path for entry in entries if entry.orig_path and entry.index_status == "R"
        )
    return list(dict.fromkeys(paths))


def pathspec_input(paths: list[str]) -> str:
    """NUL-delimit whole paths so a batch stays one command and one undo."""
    return "".join(path + "\0" for path in paths)


def _directory_error(path: str) -> GitError:
    return GitError(
        ["status"],
        1,
        "",
        f"'{path}' is a directory or a file/directory replacement. "
        "Handle this change explicitly in Git to avoid affecting other paths.",
    )


def _directory_targets(root: Path, paths: list[str], status: str) -> list[str]:
    """Detect path collisions even when the staged children no longer exist on disk."""
    selected = set(paths)
    changed = {entry.path for entry in parse_status(status).files}
    for path in selected | changed:
        parent = path.rpartition("/")[0]
        while parent:
            if parent in selected or (path in selected and parent in changed):
                raise _directory_error(parent)
            parent = parent.rpartition("/")[0]

    directories: list[str] = []
    for path in paths:
        try:
            mode = (root / path).lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError as err:
            raise GitError(["status"], 1, "", str(err)) from err
        if stat.S_ISDIR(mode):
            directories.append(path)
    return directories


def file_guard(
    git: Git,
    paths: list[str],
    prepare: Callable[[], Awaitable[None]] | None = None,
) -> Callable[[], Awaitable[None]]:
    """Literal Git pathspecs still match descendants. Recheck inside the writer lock."""

    async def verify() -> None:
        if prepare is not None:
            await prepare()
        # Include possible ancestors and descendants in a single tracked-only
        # read. Huge batches still need to fit the platform's argv limit.
        roots = {path.partition("/")[0] for path in paths}
        scope = [f":(literal){root}" for root in sorted(roots)] if len(roots) <= 16 else []
        status = await git.run(
            "status", "--porcelain=v2", "-z", "-uno", "--no-renames", "--", *scope
        )
        directories = await asyncio.to_thread(_directory_targets, git.repo_root, paths, status)
        for path in directories:
            # An indexed submodule is one gitlink, even though it looks like a directory.
            index, truncated = await git.run(
                "ls-files", "--stage", "-z", "--", f":(literal){path}", max_output_bytes=8192
            )
            if (
                truncated
                or index.count("\0") != 1
                or not index.startswith("160000 ")
                or not index.endswith(f" 0\t{path}\0")
            ):
                raise _directory_error(path)

    return verify


def _read_optional_text(path: Path) -> tuple[bool, str]:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise OSError("Refusing to edit a nonregular .gitignore")
        return True, path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return False, ""


async def _atomic_write_async(path: Path, text: str, previous: tuple[bool, str]) -> None:
    task = asyncio.create_task(asyncio.to_thread(_atomic_write_text, path, text, previous))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


def _atomic_write_text(path: Path, text: str, previous: tuple[bool, str]) -> None:
    target = path
    if target.is_symlink():
        raise OSError("Refusing to replace a symbolic link")
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else None
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb", dir=target.parent, prefix=f".{target.name}.", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text.encode("utf-8", "surrogateescape"))
        if mode is not None:
            temporary.chmod(mode)
        if _read_optional_text(target) != previous:
            raise OSError(".gitignore changed during capture. Review the new content.")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
