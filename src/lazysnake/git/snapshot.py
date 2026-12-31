"""Full-state snapshots for undo/redo.

A snapshot captures everything a mutating git action is about to disturb:

* ``HEAD`` position,
* the index, as a tree (``git write-tree``),
* tracked and non-ignored untracked working files, as a commit built
  through a temporary index so the real one is never touched,
* the stash list.

Restore replays all four: reset to HEAD, remove files the snapshot says
were gone, reload the snapshot index, overlay the snapshot worktree via
``git restore -s <snapshot> -W`` (which also resurrects untracked files),
and repair the stash list. The snapshot chain is anchored on
``refs/lazysnake/snapshots`` so the objects stay reachable for the session.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from lazysnake.git.runner import Git, GitError
from lazysnake.git.stash import StashList, read_stashes

if TYPE_CHECKING:
    from lazysnake.git.move_commits import MovedBranches

SNAPSHOT_REF = "refs/lazysnake/snapshots"

_STATE_FILES = (
    "AUTO_MERGE",
    "BISECT_ANCESTORS_OK",
    "BISECT_EXPECTED_REV",
    "BISECT_FIRST_PARENT",
    "BISECT_HEAD",
    "BISECT_LOG",
    "BISECT_NAMES",
    "BISECT_START",
    "BISECT_TERMS",
    "CHERRY_PICK_HEAD",
    "FETCH_HEAD",
    "MERGE_HEAD",
    "MERGE_MODE",
    "MERGE_MSG",
    "MERGE_RR",
    "ORIG_HEAD",
    "REBASE_HEAD",
    "REVERT_HEAD",
    "SQUASH_MSG",
)
_STATE_DIRS = ("bisect", "rebase-apply", "rebase-merge", "sequencer")


@dataclass
class IndexScope:
    """Compare entries outside one fallback staging selection across two captures."""

    paths: frozenset[str]
    unchanged: bool = False
    _previous: bytes | None = None

    def observe(self, listing: str) -> None:
        # NUL records contain the flags, mode, object, conflict stage and
        # path. Only the first tab separates the path, which may contain
        # further tabs or newlines. Avoid a second full list of entries.
        digest = hashlib.sha256()
        start = 0
        while start < len(listing):
            end = listing.find("\0", start)
            tab = listing.find("\t", start, end)
            if end < 0 or tab <= start or tab + 1 == end:
                raise _snapshot_error("verify index", "Incomplete index entry.")
            if listing[tab + 1 : end] not in self.paths:
                digest.update(listing[start : end + 1].encode("utf-8", "surrogateescape"))
            start = end + 1
        current = digest.digest()
        self.unchanged = self._previous == current
        self._previous = current


@dataclass
class Snapshot:
    head: str | None  # HEAD sha, None when the symbolic branch was unborn
    index_tree: str | None  # None when the index was conflicted
    worktree_commit: str
    stashes: StashList = ()  # object IDs and reflog messages, newest first
    # Tree behind ``worktree_commit``, recorded by ``capture`` for free —
    # the content identity used to dedupe checkpoints.
    worktree_tree: str = ""
    head_ref: str | None = None  # symbolic HEAD target; None means detached
    refs: dict[str, str] = field(default_factory=dict)
    index_data: bytes | None = None  # exact index, including conflict stages
    git_state: dict[str, bytes | None] = field(default_factory=dict)
    remove_paths: tuple[str, ...] = ()  # app-created untracked files owned by this action
    move: MovedBranches | None = None
    index_entries: bytes = b""
    worktree_bytes: bytes = b""
    expected: tuple[object, ...] | None = field(default=None, repr=False, compare=False)

    def non_index_key(self) -> tuple[object, ...]:
        """Everything a full restore can affect outside the index."""
        return (
            self.head,
            self.head_ref,
            self.worktree_tree,
            self.worktree_bytes,
            tuple(self.stashes),
            tuple(sorted(self.refs.items())),
            tuple(sorted(self.git_state.items())),
        )

    def restore_key(self) -> tuple[object, ...]:
        """Compare repository content, excluding action metadata and the snapshot chain."""
        return (
            *self.non_index_key(),
            self.index_tree,
            self.index_data if self.index_tree is None else self.index_entries,
        )

    async def verify_current(self, git: Git, current: Snapshot) -> None:
        if self.expected is None or current.restore_key() != self.expected:
            raise _snapshot_error(
                "restore",
                "Repository changed. Undo or redo blocked to preserve later work.",
            )

        await _check_ignored_collisions(git, self)

    @property
    def content_key(self) -> tuple[object, ...]:
        """Content identity of the snapshot, ignoring the snapshot chain.

        ``capture`` parents every snapshot commit on the previous one, so
        identical states produce different ``worktree_commit`` SHAs and
        plain equality never dedupes. The tree each commit points at is
        the actual content, so the key is (head, index, worktree tree,
        stashes). Computed from values ``capture`` already has — no extra
        git invocation at compare time.
        """
        return (*self.restore_key(), self.remove_paths, self.move)


async def _worktree_bytes(git: Git, env: dict[str, str]) -> bytes:
    """Include bytes hidden by clean filters and end-of-line normalization.

    Use the temporary index *after* add, including nonignored untracked
    files. Git's quoted path format is also the input to --stdin-paths,
    including embedded tabs and newlines. Never dereference symlinks or
    descend into submodules. Skip absent sparse-checkout entries.
    """
    limit = 32 * 1024 * 1024
    records, truncated = await git.run(
        "-c",
        "core.quotePath=true",
        "ls-files",
        "-t",
        "--stage",
        env_extra=env,
        max_output_bytes=limit,
    )
    if truncated:
        raise _snapshot_error("verify files", "File list exceeds the safety limit.")
    paths = [row.partition("\t")[2] for row in records.split("\n") if row.startswith("H 100")]
    if not paths:
        return b""
    hashes, truncated = await git.run(
        "hash-object",
        "--no-filters",
        "--stdin-paths",
        input="\n".join(paths) + "\n",
        max_output_bytes=limit,
    )
    if truncated or hashes.count("\n") != len(paths):
        raise _snapshot_error("verify files", "Incomplete worktree byte comparison.")
    return hashlib.sha256(hashes.encode("ascii")).digest()


async def capture(
    git: Git,
    previous_snapshot: str | None,
    *,
    remove_paths: tuple[str, ...] = (),
    index_scope: IndexScope | None = None,
) -> Snapshot:
    """Snapshot the repository state.

    ``previous_snapshot`` is the commit of the prior snapshot in the chain
    (parent of the new one) — pass the app's last snapshot commit. Any
    incomplete capture raises :class:`GitError`; callers must not mutate
    until the snapshot is complete.
    """
    # Only metadata reads overlap. TaskGroup joins cancelled siblings
    # before the caller can release the index lock on error.
    try:
        async with asyncio.TaskGroup() as reads:
            head_state = reads.create_task(_head_state(git))
            refs_read = reads.create_task(_read_refs(git))
            directory = reads.create_task(git.git_dir(strict=True))
            index = reads.create_task(_index_path(git))
            entries = reads.create_task(
                git.run(
                    "ls-files",
                    "-v",
                    "--stage",
                    "--resolve-undo",
                    "-z",
                    # Use the same budget for sealing and verifying undo.
                    # The limit decides whether we compare entries or bytes.
                    max_output_bytes=32 * 1024 * 1024,
                )
            )
            ignored_entries = reads.create_task(
                git.run(
                    "ls-files",
                    "--cached",
                    "--ignored",
                    "--exclude-standard",
                    "--stage",
                    "-z",
                    max_output_bytes=16 * 1024 * 1024,
                )
            )
            stash = reads.create_task(read_stashes(git))
    except ExceptionGroup as errors:
        # Callers report the failing Git command and block the mutation.
        raise errors.exceptions[0] from errors
    head, head_ref = head_state.result()
    refs = refs_read.result()
    git_dir = directory.result()
    index_path = index.result()
    try:
        index_data = index_path.read_bytes() if index_path.exists() else None
    except OSError as err:
        raise _snapshot_error("read index", str(err)) from err

    # write-tree omits assume-unchanged, skip-worktree, intent-to-add and
    # resolve-undo records. Include the logical entries without stat cache
    # churn. For very large or unmerged indexes compare exact bytes instead.
    ignored, incomplete = ignored_entries.result()
    if incomplete:
        raise _snapshot_error("read index", "Incomplete list of tracked ignored paths.")
    listing, truncated = entries.result()
    if index_scope is not None:
        if truncated:
            raise _snapshot_error("verify index", "Index entries exceed the safety limit.")
        await asyncio.to_thread(index_scope.observe, listing)
    unmerged = listing.startswith(("M ", "m ")) or "\0M " in listing or "\0m " in listing
    if truncated and not unmerged:
        first_conflict, _ = await git.run("ls-files", "-u", "-z", max_output_bytes=1)
        unmerged = bool(first_conflict)
    index_tree = None if unmerged else (await git.run("write-tree")).strip()
    index_entries = hashlib.sha256(
        (index_data or b"") if truncated else listing.encode("utf-8", "surrogateescape")
    ).digest()
    git_state = _capture_git_state(git_dir)
    stashes = stash.result()

    # Worktree content via a temporary index (real index untouched):
    # seed from HEAD, then absorb worktree changes incl. untracked files.
    try:
        with tempfile.NamedTemporaryFile(
            prefix="lazysnake-snap-", suffix=".index", delete=False
        ) as fh:
            tmp_index = Path(fh.name)
    except OSError as err:
        raise _snapshot_error("create temporary index", str(err)) from err

    try:
        env = {"GIT_INDEX_FILE": str(tmp_index)}
        if head:
            await git.run("read-tree", "HEAD", env_extra=env)
        else:
            await git.run("read-tree", "--empty", env_extra=env)
        # HEAD lacks newly force-added paths. Without them, add -A skips
        # their working copies, so undo can erase an unstaged or later edit.
        # Seed only tracked entries, never force-add an ignored directory.
        if ignored:
            await git.run(
                "update-index",
                "--add",
                "--replace",
                "-z",
                "--index-info",
                input=ignored,
                env_extra=env,
            )
        await git.run("add", "-A", "--", ":/", env_extra=env)
        tree = (await git.run("write-tree", env_extra=env)).strip()
        raw_digest = await _worktree_bytes(git, env)
    finally:
        tmp_index.unlink(missing_ok=True)

    # Anchor the snapshot in a commit chain for reachability.
    args = ["commit-tree", tree, "-m", "lazysnake snapshot"]
    parent = previous_snapshot or head
    if parent:
        args.extend(["-p", parent])
    # Private checkpoints must also work in fresh installations where Git
    # has no author identity. Never change identity for actual user commits.
    identity = {
        "GIT_AUTHOR_NAME": "lazysnake",
        "GIT_AUTHOR_EMAIL": "snapshot@lazysnake.invalid",
        "GIT_COMMITTER_NAME": "lazysnake",
        "GIT_COMMITTER_EMAIL": "snapshot@lazysnake.invalid",
    }
    worktree_commit = (await git.run(*args, env_extra=identity)).strip()
    await git.run("update-ref", SNAPSHOT_REF, worktree_commit)

    return Snapshot(
        head=head,
        index_tree=index_tree,
        worktree_commit=worktree_commit,
        stashes=stashes,
        worktree_tree=tree,
        head_ref=head_ref,
        refs=refs,
        index_data=index_data,
        index_entries=index_entries,
        worktree_bytes=raw_digest,
        git_state=git_state,
        remove_paths=remove_paths,
    )


def _created_path(root: Path, rel_path: str) -> Path:
    # A parent directory may have been replaced since the action. Unlinking
    # a symlink itself is safe, but following one to delete a child isn't.
    path = Path(rel_path)
    if (
        not path.parts
        or path.anchor
        or ".." in path.parts
        or any((root / parent).is_symlink() for parent in path.parents if parent.parts)
    ):
        raise _snapshot_error("remove app-created path", f"unsafe path: {rel_path}")
    return root / path


async def restore(git: Git, snap: Snapshot) -> None:
    """Return the repository to the snapshotted state.

    Untracked files created *after* the snapshot are left alone; everything
    the snapshot knew about is put back exactly, including index vs worktree
    splits, untracked file contents, and the stash list.
    """
    for rel_path in snap.remove_paths:
        _created_path(git.repo_root, rel_path)
    head_before, branch_before = await _head_state(git)
    git_dir = await git.git_dir(strict=True)
    snapshot_tree = (
        snap.worktree_tree
        or (await git.run("rev-parse", f"{snap.worktree_commit}^{{tree}}")).strip()
    )

    current_refs = await _read_refs(git)
    # While paused, rebase detaches HEAD and stores the branch it will
    # move on completion. Undoing that completion must also rewind the
    # checked-out branch, otherwise --continue rejects the new tip.
    active_ref = snap.head_ref
    if not active_ref and branch_before and branch_before.startswith("refs/heads/"):
        for directory in ("rebase-merge", "rebase-apply"):
            original = snap.git_state.get(f"{directory}/head-name")
            if original and os.fsdecode(original.rstrip(b"\r\n")) == branch_before:
                active_ref = branch_before
                break
    # Bisect's per-worktree refs are part of its state, like BISECT_LOG.
    # Leaving a later verdict behind changes which commit Git tests next.
    for ref, tip in current_refs.items():
        if ref.startswith("refs/bisect/") and ref not in snap.refs:
            await git.run("update-ref", "-d", ref, tip)
    # Restore the active branch tip and recreate refs deleted since capture.
    # Leave every other existing tip alone: it may have advanced outside this
    # action, and undo must not silently rewind unrelated refs.
    for ref, sha in snap.refs.items():
        current = current_refs.get(ref)
        if (
            current is None
            or (ref == active_ref and snap.head is not None)
            or ref.startswith("refs/bisect/")
        ):
            if current != sha:
                await git.run("update-ref", ref, sha)

    _clear_git_state(git_dir)
    compare_head = snap.head or head_before
    if snap.head is not None:
        if snap.head_ref:
            await git.run("symbolic-ref", "HEAD", snap.head_ref)
        else:
            await git.run("update-ref", "--no-deref", "HEAD", snap.head)
        await git.run("reset", "--hard", snap.head)
        # reset writes ORIG_HEAD even when there was none in the snapshot.
        # Leaving it behind would make the next guarded undo look stale.
        if "ORIG_HEAD" not in snap.git_state:
            orig_path = git_dir / "ORIG_HEAD"
            if orig_path.is_file() and orig_path.read_bytes().strip() == snap.head.encode():
                orig_path.unlink()

    # `git diff A B --diff-filter=D` names paths present in A and absent
    # from B. Compare the restored HEAD (or the pre-restore HEAD when the
    # snapshot was unborn) to the snapshot worktree tree.
    if compare_head:
        gone = await git.run(
            "diff", "--name-only", "--diff-filter=D", "-z", compare_head, snapshot_tree
        )
    else:
        gone = ""
    victims = [p for p in gone.split("\0") if p]
    if victims:
        for i in range(0, len(victims), 100):
            chunk = [f":(literal){path}" for path in victims[i : i + 100]]
            await git.run("rm", "-q", "-f", "--ignore-unmatch", "--", *chunk)

    if snap.head is None:
        # The branch may no longer be checked out, but a commit created on
        # its formerly-unborn ref still belongs to this snapshot's state.
        # Compare-and-delete only that one ref; leave every other ref alone.
        if snap.head_ref and snap.head_ref not in snap.refs:
            ref_tip = current_refs.get(snap.head_ref)
            if ref_tip is not None:
                await git.run("update-ref", "-d", snap.head_ref, ref_tip)
        if snap.head_ref:
            await git.run("symbolic-ref", "HEAD", snap.head_ref)
        await git.run("read-tree", "--empty")

    # Worktree back to the snapshot: modifications, and resurrection of
    # files the snapshot knew (verified: restore -W recreates untracked).
    if (await git.run("ls-tree", snapshot_tree)).strip():
        await git.run("restore", "-s", snap.worktree_commit, "-W", "--", ":/")

    # Put the exact index back after reset/restore, including conflict stages.
    index_path = await _index_path(git)
    if snap.index_data is None:
        index_path.unlink(missing_ok=True)
    else:
        _atomic_write(index_path, snap.index_data)

    _restore_git_state(git_dir, snap.git_state)

    for rel_path in snap.remove_paths:
        _created_path(git.repo_root, rel_path).unlink(missing_ok=True)

    await _restore_stashes(git, snap.stashes)


async def _head_state(git: Git) -> tuple[str | None, str | None]:
    """Return ``(HEAD sha, symbolic ref)``; only a missing branch tip is unborn."""
    try:
        head_ref = (await git.run("symbolic-ref", "-q", "HEAD")).strip()
    except GitError as err:
        if err.returncode != 1:
            raise
        head_ref = None

    try:
        head = (await git.run("rev-parse", "--verify", "-q", "HEAD")).strip()
    except GitError as head_error:
        if head_ref is None:
            raise
        try:
            await git.run("show-ref", "--verify", "--quiet", head_ref)
        except GitError as ref_error:
            if ref_error.returncode == 1:
                return None, head_ref
        raise head_error
    return head, head_ref


async def _read_refs(git: Git) -> dict[str, str]:
    output = await git.run(
        "for-each-ref",
        "--format=%(refname)%00%(objectname)%00%(symref)",
        "refs/heads",
        "refs/remotes",
        "refs/tags",
        "refs/bisect",
    )
    refs: dict[str, str] = {}
    for row in output.splitlines():
        ref, separator, rest = row.partition("\0")
        sha, separator2, symref = rest.partition("\0")
        if separator and separator2 and ref and sha and not symref:
            refs[ref] = sha
    return refs


async def _index_path(git: Git) -> Path:
    raw = (await git.run("rev-parse", "--git-path", "index")).removesuffix("\n")
    path = Path(raw)
    return path if path.is_absolute() else git.repo_root / path


def _capture_git_state(git_dir: Path) -> dict[str, bytes | None]:
    state: dict[str, bytes | None] = {}
    for name in _STATE_FILES:
        path = git_dir / name
        try:
            mode = os.lstat(path).st_mode
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as err:
            raise _snapshot_error("capture git state", str(err)) from err
        if not stat.S_ISREG(mode):
            raise _snapshot_error("capture git state", f"unexpected state file: {path}")
        try:
            state[name] = path.read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as err:
            raise _snapshot_error("capture git state", str(err)) from err

    for name in _STATE_DIRS:
        root = git_dir / name
        try:
            mode = os.lstat(root).st_mode
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as err:
            raise _snapshot_error("capture git state", str(err)) from err
        if not stat.S_ISDIR(mode):
            raise _snapshot_error("capture git state", f"unexpected state directory: {root}")
        _scan_state_directory(root, root.name, state)
    return state


def _scan_state_directory(path: Path, rel_dir: str, state: dict[str, bytes | None]) -> None:
    try:
        with os.scandir(path) as entries:
            state[rel_dir] = None
            for entry in entries:
                child = Path(entry.path)
                rel = f"{rel_dir}/{entry.name}"
                try:
                    if entry.is_symlink():
                        raise _snapshot_error("capture git state", f"unexpected symlink: {child}")
                    if entry.is_dir(follow_symlinks=False):
                        _scan_state_directory(child, rel, state)
                    elif entry.is_file(follow_symlinks=False):
                        state[rel] = child.read_bytes()
                    else:
                        raise _snapshot_error(
                            "capture git state", f"unexpected state entry: {child}"
                        )
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as err:
                    raise _snapshot_error("capture git state", str(err)) from err
    except (FileNotFoundError, NotADirectoryError):
        state.pop(rel_dir, None)
    except OSError as err:
        raise _snapshot_error("capture git state", str(err)) from err


def _clear_git_state(git_dir: Path) -> None:
    for name in (*_STATE_FILES, *_STATE_DIRS):
        path = git_dir / name
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as err:
            raise _snapshot_error("clear git operation state", str(err)) from err


def _restore_git_state(git_dir: Path, state: dict[str, bytes | None]) -> None:
    for rel, data in sorted(state.items(), key=lambda item: (item[0].count("/"), item[0])):
        path = git_dir / rel
        if data is None:
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as err:
                raise _snapshot_error("restore git operation state", str(err)) from err
        else:
            _atomic_write(path, data)


def _atomic_write(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = path.stat().st_mode & 0o777 if path.exists() else None
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as fh:
            temporary = Path(fh.name)
            fh.write(data)
        if mode is not None:
            temporary.chmod(mode)
        os.replace(temporary, path)
    except OSError as err:
        raise _snapshot_error("write repository state", str(err)) from err
    finally:
        if "temporary" in locals():
            temporary.unlink(missing_ok=True)


def _snapshot_error(action: str, detail: str) -> GitError:
    return GitError(["snapshot", action], 128, "", detail)


async def _restore_stashes(git: Git, wanted: StashList) -> None:
    """Make the stash list equal ``wanted`` (newest first)."""

    have = await read_stashes(git)
    remaining = len(wanted)
    extras = []
    for index in range(len(have) - 1, -1, -1):
        if remaining and have[index] == wanted[remaining - 1]:
            remaining -= 1
        else:
            extras.append(index)
    # To undo dropping a middle row, rebuild the missing prefix over the
    # existing list before dropping superseded rows. Position matters when
    # two entries reference the same stash object.
    prefix = wanted[:remaining]
    for sha, message in reversed(prefix):
        await git.run("stash", "store", "-m", message, sha)
        have = ((sha, message), *have)
        if await read_stashes(git) != have:
            raise _snapshot_error("stash", "Could not recreate the saved stash order.")
    for extra in extras:
        if await read_stashes(git) != have:
            raise _snapshot_error("stash", "Stash changed during restore.")
        index = len(prefix) + extra
        await git.run("stash", "drop", f"stash@{{{index}}}")
        have = have[:index] + have[index + 1 :]
    if extras and await read_stashes(git) != wanted:
        raise _snapshot_error("stash", "Could not restore the saved stash list.")


async def _check_ignored_collisions(git: Git, target: Snapshot) -> None:
    """Ignored files do not contribute to a worktree tree, but reset can delete them."""
    from bisect import bisect_left
    from unicodedata import normalize

    def key(path: str) -> str:
        return normalize("NFC", path).casefold()

    limit = 8 * 1024 * 1024
    raw, truncated = await git.run(
        "ls-files",
        "--others",
        "--ignored",
        "--exclude-standard",
        "--directory",
        "-z",
        max_output_bytes=limit,
    )
    if truncated:
        raise _snapshot_error("restore", "Too many ignored paths to verify.")
    if not raw:
        return
    ignored = sorted(key(path.rstrip("/")) for path in raw.split("\0") if path)

    names = set(ignored)

    def check(path: str) -> None:
        name = key(path)
        parent = name
        while parent:
            if parent in names:
                raise _snapshot_error(
                    "restore", f"An ignored path could be overwritten at {path!r}."
                )
            parent = parent.rpartition("/")[0]
        child = bisect_left(ignored, name + "/")
        if child < len(ignored) and ignored[child].startswith(name + "/"):
            raise _snapshot_error("restore", f"An ignored file could be overwritten at {path!r}.")

    for path in target.remove_paths:
        check(path)
    for tree in (target.head, target.worktree_tree):
        if not tree:
            continue
        paths, truncated = await git.run(
            "ls-tree", "-r", "--name-only", "-z", tree, max_output_bytes=limit
        )
        if truncated:
            raise _snapshot_error("restore", "Too many paths to verify ignored files.")
        for path in paths.split("\0"):
            if not path:
                continue
            # Adding an ignore rule can hide an untracked file already in the
            # checkpoint. Only accept the very same bytes at a regular path.
            if tree == target.worktree_tree and key(path) in names:
                file = _created_path(git.repo_root, path)
                if file.is_file() and not file.is_symlink():
                    old = await git.run("rev-parse", "--verify", f"{tree}:{path}")
                    now = await git.run("hash-object", "--no-filters", "--", path)
                    if old == now:
                        continue
            check(path)
