"""Replace a reviewed commit, then let Git replay its descendants."""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from lazysnake.git.commit_tools import CommitDetails
from lazysnake.git.comparison import Change, Comparison, SelectedPatch
from lazysnake.git.history_actions import HistoryAction
from lazysnake.git.log import Commit
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError


def _error(message: str) -> GitError:
    return GitError(["rewrite"], 1, "", message)


def identity(text: str) -> tuple[str, str]:
    match = re.fullmatch(r"([^<>\r\n]+?)\s*<([^<>\s]+)>", text.strip())
    if not match or not text.isprintable() or not match[1].strip() or len(text) > 1024:
        raise _error("Enter a name and email as Name <address>.")
    return match[1].strip(), match[2]


async def patched_tree(git: Git, target: str, patch: SelectedPatch, *, reverse: bool) -> str:
    """Apply the exact file delta from the selected tree, never the live index."""
    try:
        with tempfile.TemporaryDirectory(prefix="lazysnake-discard-") as folder:
            env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
            await git.run("read-tree", target, env_extra=env)
            await git.run(
                "apply",
                "--cached",
                *(("--reverse",) if reverse else ()),
                "--whitespace=nowarn",
                input=patch.text,
                env_extra=env,
            )
            return (await git.run("write-tree", env_extra=env)).strip()
    except OSError as exc:
        raise _error(str(exc)) from exc


@dataclass(frozen=True)
class Replacement:
    plan: HistoryAction
    author: str
    date: str
    message: str
    description: str
    patch: SelectedPatch | None = None

    @classmethod
    async def review(
        cls,
        git: Git,
        snapshot: RepoSnapshot,
        target: Commit,
        mode: str,
        value: str = "",
        comparison: Comparison | None = None,
        rows: tuple[Change, ...] = (),
    ) -> Replacement:
        if not snapshot.branch or snapshot.branch == "(detached)":
            raise _error("Check out the branch you want to rewrite first.")
        plan = await HistoryAction.review(git, snapshot, target, "replace")
        details = await CommitDetails.read(git, target.sha)
        author, date, message = details.author, details.date, details.message
        patch = None
        if mode == "discard":
            if (
                not comparison
                or not rows
                or comparison.target != target.sha
                or (comparison.base or "") != details.parents
            ):
                raise _error("Select changes from a single commit.")
            patch = await comparison.selected_patch(git, rows)
            description = "Discard changes to " + ", ".join(repr(p) for p in patch.paths)
        elif mode == "coauthor":
            name, email = identity(value)
            trailer = f"Co-authored-by: {name} <{email}>"
            if trailer.casefold() in message.casefold().splitlines():
                raise _error("This commit already lists that co-author.")
            # Parse only. Configured trailer commands must never run during review.
            trailers = await git.run("interpret-trailers", "--parse", "--no-divider", input=message)
            separator = "\n" if trailers else "\n\n"
            message = message.rstrip("\n") + separator + trailer + "\n"
            description = f"Add {trailer}"
        elif mode in ("author", "reset"):
            if mode == "reset":
                ident = (await git.run("var", "GIT_COMMITTER_IDENT")).strip()
                value, timestamp, zone = ident.rsplit(" ", 2)
                date = f"@{timestamp} {zone}"
            name, email = identity(value)
            author = f"{name} <{email}>"
            if mode == "author" and author == details.author:
                raise _error("The author is unchanged.")
            description = f"Change author from {details.author} to {author}"
            if mode == "reset":
                description += " and reset the author date"
        else:
            raise _error("Unknown commit change.")
        identity(author)
        return cls(plan, author, date, message, description, patch)

    async def build(self, git: Git) -> str:
        """Only create objects here. Publishing uses the ordinary checkpointed Git worker."""
        await self.plan.check(git)
        target = self.plan.target.sha
        tree = (
            await patched_tree(git, target, self.patch, reverse=True)
            if self.patch
            else (await git.run("rev-parse", f"{target}^{{tree}}")).strip()
        )
        parents = () if self.plan.base == "--root" else ("-p", self.plan.base)
        name, email = identity(self.author)
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": self.date}
        signing = await git.run("config", "--bool", "--default=false", "--get", "commit.gpgsign")
        args = ("-S",) if signing.strip() == "true" else ()
        new = (
            await git.run("commit-tree", *args, tree, *parents, input=self.message, env_extra=env)
        ).strip()
        if new == target:
            raise _error("The commit is unchanged.")
        result = await CommitDetails.read(git, new)
        if result.author != self.author or result.message != self.message:
            raise _error("Git changed the author or message. History was left untouched.")
        return new
