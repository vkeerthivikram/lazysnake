"""Interactive-rebase plumbing via the ``GIT_SEQUENCE_EDITOR`` trick.

The UI writes a plan (commit sha → todo verb) to a JSON file and launches
``git rebase -i`` with ``GIT_SEQUENCE_EDITOR`` pointed at
``python -m lazysnake.sequence_editor <plan>``.  Git invokes that "editor"
on the todo file; we rewrite the ``pick`` lines per the plan and exit, and
git performs the rebase non-interactively.

Plans may also use the pseudo-verbs ``move-up`` / ``move-down``, which swap
the matching todo entry with its neighbour instead of changing its verb.
Rewords additionally pass a message through ``python -m lazysnake.msg_editor``
as ``GIT_EDITOR``.
"""

from __future__ import annotations

import json
import os
import shlex
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lazysnake.git.runner import Git, GitError
from lazysnake.launch import module_command

FOLD_OPS = ("squash", "fixup", "fixup -C")
SUPPORTED_OPS = ("drop", *FOLD_OPS, "edit", "reword", "move-up", "move-down")
TODO_VERBS = ("pick", "reword", "edit", *FOLD_OPS, "drop")


@dataclass
class TodoEntry:
    """One line of an interactive-rebase todo."""

    sha: str
    subject: str
    verb: str = "pick"
    original_pos: int = 0  # index in the original (oldest-first) todo
    message: str = ""


@dataclass
class TodoPlan:
    """A user-editable rebase plan, oldest commit first.

    ``squash``/``fixup`` fold into the *previous* entry; moves reorder
    entries directly. ``build`` returns the verb ops and the desired sha
    order that ``rebase_with_ops`` carries into the todo rewrite.
    """

    entries: list[TodoEntry] = field(default_factory=list)
    reword_message: str | None = None
    reword_sha: str | None = None
    from_root: bool = False

    def set_verb(self, index: int, verb: str, *, message: str | None = None) -> None:
        if verb not in TODO_VERBS:
            raise ValueError(f"unknown todo verb: {verb}")
        if not 0 <= index < len(self.entries):
            return
        entry = self.entries[index]
        if verb == "reword" and self.reword_sha not in (None, entry.sha):
            return  # one reword per run (single GIT_EDITOR message)
        entry.verb = verb
        if verb == "reword":
            self.reword_sha = entry.sha
            self.reword_message = message or self.reword_message or entry.message or entry.subject
        elif self.reword_sha == entry.sha:
            self.reword_sha = self.reword_message = None

    def move(self, index: int, direction: int) -> int:
        """Swap neighbours and return the selected commit's new index."""
        target = index + direction
        if not (0 <= index < len(self.entries) and 0 <= target < len(self.entries)):
            return index
        if direction < 0 and self.entries[index].verb in FOLD_OPS:
            return index  # squash cannot move above its anchor
        self.entries[index], self.entries[target] = self.entries[target], self.entries[index]
        return target

    def build(self) -> tuple[dict[str, str], list[str]]:
        """Return ``(verb_ops, sha_order)`` for ``rebase_with_ops``."""
        verbs = [entry.verb for entry in self.entries if entry.verb != "drop"]
        if not self.entries or (self.from_root and not verbs):
            raise ValueError("Keep at least one commit when rebasing from the root.")
        if verbs and verbs[0] in FOLD_OPS:
            raise ValueError("Squash and fixup need an earlier commit that is not dropped.")
        if "reword" in verbs:
            if verbs.count("reword") > 1:
                raise ValueError("Reword only one commit per rebase.")
            if "squash" in verbs:
                raise ValueError("Run reword and squash separately. They share one message editor.")
            if "edit" in verbs[: verbs.index("reword")]:
                raise ValueError("Reword before the edit stop, or use a separate rebase.")
        ops = {e.sha: e.verb for e in self.entries if e.verb != "pick"}
        order = [e.sha for e in self.entries]
        return ops, order


async def rebase_base(git: Git, sha: str) -> str:
    """Distinguish a genuine root commit from a failed parent lookup."""
    parents, _ = await git.run("rev-list", "-1", "--parents", sha, "--", max_output_bytes=256)
    fields = parents.split()
    if not fields:
        raise GitError(["rev-list", sha], 1, "", "The selected commit is no longer available.")
    if len(fields) > 2:
        raise GitError(["rebase"], 1, "", "Cannot rewrite a merge commit in a linear rebase.")
    return fields[1] if len(fields) > 1 else "--root"


async def checked_rebase_tip(
    git: Git, base: str, ops: dict[str, str], order: list[str] | None = None
) -> str:
    """Reject hidden merges and stale selections before making an undo checkpoint.

    Normal interactive rebase omits merges, including any changes made while
    resolving them. Inspect the actual parent lists before asking Git for a todo.
    """
    selection = "HEAD" if base == "--root" else f"{base}..HEAD"
    raw, truncated = await git.run(
        "rev-list", "--parents", selection, "--", max_output_bytes=8 * 1024 * 1024
    )
    if truncated:
        raise GitError(["rebase"], 1, "", "Too many revisions. Select a shorter range.")
    rows = raw.splitlines()
    if any(row.count(" ") > 1 for row in rows):
        raise GitError(
            ["rebase"], 1, "", "Range includes a merge. Select commits after the last merge."
        )
    commits = {row.partition(" ")[0] for row in rows}
    if (
        not rows
        or not ops.keys() <= commits
        or (order is not None and (len(order) != len(commits) or set(order) != commits))
    ):
        raise GitError(["rebase"], 1, "", "Commit range changed. Review the history again.")
    return rows[0].partition(" ")[0]


async def _messages(git: Git, *args: str) -> str:
    # A truncated message would silently discard body text on save.
    raw, truncated = await git.run(
        "log", "--no-show-signature", *args, "--", max_output_bytes=8 * 1024 * 1024
    )
    if truncated:
        raise GitError(["log"], 1, "", "Commit messages exceed 8 MiB. Select a shorter range.")
    return raw


async def commit_message(git: Git, sha: str) -> str:
    return (await _messages(git, "-1", "--format=%B", sha)).rstrip("\n")


async def load_todo(git: Git, base: str) -> TodoPlan:
    """Fetch subjects and complete messages together, including the root when selected."""
    root = base == "--root"
    tip = await checked_rebase_tip(git, base, {})
    raw = await _messages(
        git,
        "--reverse",
        "--topo-order",
        "-z",
        "--format=%H%x00%s%x00%B",
        tip if root else f"{base}..{tip}",
    )
    fields = raw.split("\0")[:-1]
    if len(fields) % 3:
        raise GitError(["log"], 1, "", "Could not read all rebase entries.")
    entries = [
        TodoEntry(fields[i], fields[i + 1], original_pos=i // 3, message=fields[i + 2].rstrip("\n"))
        for i in range(0, len(fields), 3)
    ]
    return TodoPlan(entries=entries, from_root=root)


def _sequence_editor_command(plan_path: Path) -> str:
    return shlex.join(module_command("lazysnake.sequence_editor", str(plan_path)))


def _message_editor_command(message_path: Path) -> str:
    return shlex.join(module_command("lazysnake.msg_editor", str(message_path)))


async def rebase_with_ops(
    git: Git,
    base: str | list[str],
    ops: dict[str, str],
    *,
    message: str | None = None,
    order: list[str] | None = None,
    prepare: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """Rebase interactively from ``base``, rewriting commits per ``ops``.

    ``base`` is passed to ``git rebase -i`` after ``base_args`` conversion —
    normally the parent of the oldest commit being rewritten (``<sha>^``).
    For squash/fixup the parent itself must appear in the todo as the
    anchor, so pass the grandparent (``<sha>^^``) or ``["--root"]``.

    ``message`` (with a ``reword`` op) is piped through a msg-editor hook so
    the reworded commit gets exactly that message.  ``order`` gives the
    desired sha sequence for the whole todo (used by the todo editor).
    The app supplies an undo checkpoint as the prepare callback. Recheck
    HEAD after capture in case another Git process moved it in the meantime.
    """
    bad = set(ops.values()) - set(SUPPORTED_OPS)
    if bad:
        raise ValueError(f"unsupported rebase ops: {sorted(bad)}")

    verbs = list(ops.values())
    if "reword" in verbs and (verbs.count("reword") > 1 or "squash" in verbs):
        raise GitError(["rebase"], 1, "", "Only one reword and no squash can share the editor.")

    base_args = [base] if isinstance(base, str) else list(base)
    if len(base_args) != 1:
        raise GitError(["rebase"], 1, "", "Expected a single rebase base.")
    tip = await checked_rebase_tip(git, base_args[0], ops, order)
    if prepare is not None:
        await prepare()
        if (await git.run("rev-parse", "--verify", "HEAD")).strip() != tip:
            raise GitError(["rebase"], 1, "", "HEAD changed. Review the history again.")

    plan_path = _tempfile(suffix=".json")
    plan: dict[str, Any] = {"ops": ops}
    if order is not None:
        plan["order"] = order
    plan_path.write_text(json.dumps(plan), encoding="utf-8", newline="\n")
    message_path = None
    if message is not None and "reword" in ops.values():
        message_path = _tempfile(suffix=".msg")
        message_path.write_text(message, encoding="utf-8", newline="\n")

    env_extra = {
        "GIT_SEQUENCE_EDITOR": _sequence_editor_command(plan_path),
        "GIT_EDITOR": _message_editor_command(message_path) if message_path else "true",
    }
    try:
        # Undo rewinds the checked-out branch only. Never let a local
        # rebase.updateRefs setting move other branches behind its back.
        index = int(os.environ.get("GIT_CONFIG_COUNT") or "0")
        env_extra["GIT_CONFIG_COUNT"] = str(index + 1)
        env_extra[f"GIT_CONFIG_KEY_{index}"] = "rebase.updateRefs"
        env_extra[f"GIT_CONFIG_VALUE_{index}"] = "false"
        if message_path is not None:
            # The editor supplies only the user's message. Git's normal cleanup
            # would strip lines such as "# Ticket 42" from the original body.
            index += 1
            env_extra["GIT_CONFIG_COUNT"] = str(index + 1)
            env_extra[f"GIT_CONFIG_KEY_{index}"] = "commit.cleanup"
            env_extra[f"GIT_CONFIG_VALUE_{index}"] = "verbatim"
        # Keep the planned picks intact even when the user has configured
        # automatic folds or merge reconstruction for normal CLI rebases.
        return await git.run(
            "rebase",
            "-i",
            "--no-autosquash",
            "--no-rebase-merges",
            *base_args,
            env_extra=env_extra,
            timeout=300,
        )
    finally:
        plan_path.unlink(missing_ok=True)
        if message_path is not None:
            message_path.unlink(missing_ok=True)


def _tempfile(*, suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        "w", suffix=suffix, prefix="lazysnake-rebase-", delete=False
    ) as fh:
        return Path(fh.name)


def rewrite_todo(todo_text: str, ops: dict[str, str], order: list[str] | None = None) -> str:
    """Rewrite ``pick`` lines whose sha matches a planned op.

    Used by ``sequence_editor``; exposed here for testing.  Todo shas are
    abbreviated, so ops keys match by prefix.  ``move-up``/``move-down``
    swap the matching entry with the previous/next entry.  ``order``, when
    given, defines the final entry sequence outright.
    """
    lines = todo_text.splitlines()
    for sha, op in ops.items():
        idx = _find_entry(lines, sha)
        if idx is None:
            raise ValueError(f"Selected commit {sha} is missing from the rebase plan")
        if op == "move-up":
            swap = _neighbour_entry(lines, idx, -1)
            if swap is not None:
                lines[idx], lines[swap] = lines[swap], lines[idx]
        elif op == "move-down":
            swap = _neighbour_entry(lines, idx, +1)
            if swap is not None:
                lines[idx], lines[swap] = lines[swap], lines[idx]
        else:
            todo_sha, rest = _entry_fields(lines[idx])
            lines[idx] = f"{op} {todo_sha} {rest}".rstrip()
    if order is not None:
        lines = _reorder_entries(lines, order)
    trailing = "\n" if todo_text.endswith("\n") else ""
    return "\n".join(lines) + trailing


def _reorder_entries(lines: list[str], order: list[str]) -> list[str]:
    """Sort todo entries into ``order`` (prefix-matched), comments on top."""
    first = next((i for i, line in enumerate(lines) if _is_entry(line)), len(lines))
    head = lines[:first]
    rest = lines[first:]
    entries = [line for line in rest if _is_entry(line)]
    tail = [line for line in rest if not _is_entry(line)]

    # Pair Git's unique abbreviated IDs with the full ones in sorted
    # order. A missing or extra row means this is not the reviewed plan.
    if len(entries) != len(order) or len(set(order)) != len(order):
        raise ValueError("The rebase plan no longer matches the reviewed commits")
    by_sha = sorted((_entry_fields(line)[0], line) for line in entries)
    for (sha, line), (want, pos) in zip(
        by_sha, sorted((s, i) for i, s in enumerate(order)), strict=True
    ):
        if not (want.startswith(sha) or sha.startswith(want)):
            raise ValueError("The rebase plan no longer matches the reviewed commits")
        entries[pos] = line
    return head + entries + tail


# Verbs that can open a todo entry, long or single-letter form.
_ENTRY_PREFIXES = (
    "pick ",
    "p ",
    "drop ",
    "d ",
    "squash ",
    "s ",
    "fixup ",
    "f ",
    "edit ",
    "e ",
    "reword ",
    "r ",
)


def _is_entry(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith(_ENTRY_PREFIXES) and not stripped.startswith("#")


def _entry_fields(line: str) -> tuple[str, str]:
    """Extract a todo ID and subject, including a fixup's message option."""
    verb, rest = line.strip().split(maxsplit=1)
    if verb in ("fixup", "f") and rest.startswith(("-C ", "-c ")):
        rest = rest[3:].lstrip()
    sha, _, subject = rest.partition(" ")
    return sha, subject


def _find_entry(lines: list[str], sha: str) -> int | None:
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _is_entry(stripped):
            todo_sha, _ = _entry_fields(stripped)
            if todo_sha and (sha.startswith(todo_sha) or todo_sha.startswith(sha)):
                return i
    return None


def _neighbour_entry(lines: list[str], idx: int, direction: int) -> int | None:
    i = idx + direction
    while 0 <= i < len(lines):
        if _is_entry(lines[i]):
            return i
        i += direction
    return None
