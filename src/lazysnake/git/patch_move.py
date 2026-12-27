"""Prepare linear history edits entirely in new objects before a guarded ref update."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.branch import ref_commits
from lazysnake.git.commit_tools import CommitDetails
from lazysnake.git.comparison import Comparison, SelectedPatch
from lazysnake.git.diff import parse_diff
from lazysnake.git.history import DIFF_FLAGS, MAX_HISTORY_BYTES
from lazysnake.git.history_actions import HistoryAction
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.rewrite import Replacement, identity, patched_tree
from lazysnake.git.runner import Git, GitError


def _error(reason: str) -> GitError:
    return GitError(["patch"], 1, "", reason)


async def _check_context(
    git: Git, original: str, target: str, patch: SelectedPatch, *, reverse: bool
) -> None:
    """Refuse relocation even if applying the patch twice would round-trip.

    Git may search for another copy of the same context when the reviewed
    lines have changed. Require the source ranges to retain their positions
    and contents on every tree through which the selection travels.
    """
    if target == original:
        return
    delta, truncated = await git.run(
        "--literal-pathspecs",
        "diff",
        *DIFF_FLAGS,
        "--no-renames",
        "--no-relative",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--unified=0",
        "--ignore-submodules=none",
        original,
        target,
        "--",
        *patch.paths,
        max_output_bytes=MAX_HISTORY_BYTES,
    )
    if truncated:
        raise _error("Too many changes to check the patch context.")
    if not delta:
        return
    reviewed = {fd.path: fd for fd in parse_diff(patch.text)}
    changes = parse_diff(delta, max_rows=5000, max_files=len(patch.paths))
    if not changes:
        raise _error("Cannot verify the selected patch context.")
    for change in changes:
        fd = reviewed.get(change.path)
        if not fd or not fd.hunks or change.truncated or not change.hunks:
            raise _error("Cannot verify the selected patch context.")
        remaining = iter(change.hunks)
        edit = next(remaining, None)
        for selected in fd.hunks:
            start = selected.new_start if reverse else selected.old_start
            count = selected.new_count if reverse else selected.old_count
            while edit:
                if edit.old_start + edit.old_count <= start and edit.old_count == edit.new_count:
                    edit = next(remaining, None)
                    continue
                if edit.old_start >= start + count and count:
                    break
                raise _error("Patch context changed in another commit. Select a shorter range.")


@dataclass(frozen=True)
class PatchMove:
    plan: HistoryAction
    source: str
    mode: str
    patch: SelectedPatch
    destination: str
    message: str
    earlier: bool
    description: str

    @classmethod
    async def review(
        cls,
        git: Git,
        snapshot: RepoSnapshot,
        comparison: Comparison,
        forward: SelectedPatch,
        reverse: SelectedPatch,
        mode: str,
        destination: str = "",
        message: str = "",
    ) -> PatchMove:
        source = comparison.target
        details = await CommitDetails.read(git, source)
        if (
            not snapshot.branch
            or snapshot.branch == "(detached)"
            or not comparison.base
            or comparison.base != details.parents
        ):
            raise _error("Select a single non-merge commit on your checked-out branch.")
        earlier = False
        if mode == "move":
            if not destination or source == destination:
                raise _error("Select a different destination commit in Commits first.")
            base = (await git.run("merge-base", source, destination)).strip()
            if base not in (source, destination):
                raise _error("Both commits must be in the same linear history.")
            earlier = base == destination
            description = f"Move into {destination[:12]}"
        elif mode in ("before", "after"):
            if not message.strip() or not message.isprintable():
                raise _error("Enter a one-line commit message.")
            description = f"Create a new commit {mode} the source with message {message!r}"
        elif mode == "index":
            description = "Leave these changes staged in the index"
        elif mode == "delete":
            description = "Delete the selected changes from history and working files"
        else:
            raise _error("Unknown patch operation.")
        start = destination if earlier else source
        commits, _ = await ref_commits(git, start, 1)
        if not commits or commits[0].sha != start:
            raise _error("Cannot resolve the selected commit.")
        plan = await HistoryAction.review(git, snapshot, commits[0], "replace")
        if source not in plan.order or (mode == "move" and destination not in plan.order):
            raise _error("Select commits on the current branch.")
        if len(plan.order) > 100:
            raise _error("Choose a shorter history (up to 100 commits).")
        patch = forward if earlier or mode == "before" else reverse
        return cls(plan, source, mode, patch, destination, message, earlier, description)

    async def removal(self, git: Git) -> Replacement:
        details = await CommitDetails.read(git, self.source)
        return Replacement(
            self.plan, details.author, details.date, details.message, self.description, self.patch
        )

    async def build(self, git: Git) -> str:
        await self.plan.check(git)
        if self.mode == "delete":
            raise _error("Use the reviewed removal and replay operation.")
        signing = await git.run("config", "--bool", "--default=false", "--get", "commit.gpgsign")
        flags = ("-S",) if signing.strip() == "true" else ()
        parent = "" if self.plan.base == "--root" else self.plan.base
        previous = parent

        async def append(tree: str, details: CommitDetails | None) -> str:
            env = {}
            if details:
                name, email = identity(details.author)
                env = {
                    "GIT_AUTHOR_NAME": name,
                    "GIT_AUTHOR_EMAIL": email,
                    "GIT_AUTHOR_DATE": details.date,
                }
            text = details.message if details else self.message.strip() + "\n"
            parents = ("-p", parent) if parent else ()
            new = (
                await git.run("commit-tree", *flags, tree, *parents, input=text, env_extra=env)
            ).strip()
            result = await CommitDetails.read(git, new)
            if (
                result.message != text
                or result.parents != parent
                or (details and (result.author, result.date) != (details.author, details.date))
            ):
                raise _error("Git changed commit metadata. History left untouched.")
            return new

        if self.mode == "before":
            parent = await append(await patched_tree(git, parent, self.patch, reverse=False), None)
        changing = self.mode in ("index", "after", "move")
        stop = self.source if self.earlier else self.destination
        original = f"{self.source}^" if self.earlier else self.source
        for sha in self.plan.order:
            details = await CommitDetails.read(git, sha)
            if details.parents != previous:
                raise _error("Only linear commit ranges can be moved.")
            if sha == stop:
                changing = False
            tree = (await git.run("rev-parse", f"{sha}^{{tree}}")).strip()
            if changing:
                await _check_context(git, original, sha, self.patch, reverse=not self.earlier)
                adjusted = await patched_tree(git, sha, self.patch, reverse=not self.earlier)
                if await patched_tree(git, adjusted, self.patch, reverse=self.earlier) != tree:
                    raise _error("The patch does not round-trip on this commit.")
                parent = await append(adjusted, details)
                if self.mode == "after":
                    parent = await append(tree, None)
                    changing = False
            else:
                parent = await append(tree, details)
            previous = sha
        if self.mode != "index" and await git.run(
            "diff-tree", "--no-commit-id", "--name-only", "-r", self.plan.tip, parent, "--"
        ):
            raise _error("Unexpected final tree. History left untouched.")
        return parent
