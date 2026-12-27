"""Repository navigation: worktrees, submodules, recent-repos switching.

``WorktreeActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm``, ``run_git``, ``notify``,
``refresh_state``, ``git`` and ``submodules``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.models import FileEntry, RepoSnapshot
from lazysnake.git.remote import safe_url
from lazysnake.git.runner import GitError
from lazysnake.git.stash import StashEntry
from lazysnake.git.submodule import submodule_identity, submodules
from lazysnake.git.worktree import Worktree, parse_worktrees
from lazysnake.launch import module_command
from lazysnake.recent import load_recent, record_recent

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.runner import Git
    from lazysnake.ui.modals import SubmoduleResult, WorktreeResult


class WorktreeActions:
    """Worktree browser, submodule manager, and repo switching."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        git: Git
        snapshot: RepoSnapshot
        submodules: list[str]
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        run_worker: Callable[..., Any]
        run_git: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        _notify_error: Callable[..., Any]
        refresh_state: Callable[..., Any]
        _refreshed: Callable[..., Any]
        open_in_editor: Callable[..., Any]
        _verify_stash: Callable[..., Any]

    def switch_repo(self, path: str) -> None:
        """Relaunch lazysnake inside another repository."""
        record_recent(self.git.repo_root)
        os.execv(sys.executable, module_command("lazysnake", "--", path))

    # recent repos -------------------------------------------------------------

    def action_recent_repos(self) -> None:
        from lazysnake.ui.modals import RecentReposScreen

        paths = load_recent()
        if not paths:
            self.notify("No recent repositories recorded yet", severity="warning")
            return
        self.push_screen(
            RecentReposScreen(paths, str(self.git.repo_root)),
            lambda path: self.switch_repo(path) if path else None,
        )

    # worktrees ----------------------------------------------------------------

    def action_worktrees(self) -> None:
        self.run_worker(self._worktree_flow(), exclusive=True, group="action")

    async def _worktree_flow(self) -> None:
        from lazysnake.ui.modals import WorktreeScreen

        try:
            data = await self.git.run("worktree", "list", "--porcelain", "-z")
        except GitError as err:
            self._notify_error("list worktrees", err)
            return
        worktrees = parse_worktrees(data)
        self.push_screen(
            WorktreeScreen(worktrees),
            lambda result: self._worktree_act(result) if result else None,
        )

    def _worktree_act(self, result: WorktreeResult) -> None:
        if result.action == "add":
            self.request_worktree()
        elif (path := result.path) is None:
            return
        elif result.action == "edit":
            self.open_in_editor(path)
        elif result.action == "switch":
            if Path(path, ".git").exists():
                self.switch_repo(path)
            else:
                self.notify("This worktree is missing or bare.", severity="warning")
        elif result.action == "delete":
            if result.selected and result.selected.is_main:
                self.notify("Cannot remove the main worktree.", severity="warning")
                return
            self.confirm(
                f"Remove worktree '{path}'?\nUndo cannot restore this directory.",
                lambda: self.worktree_delete(path, result.selected),
            )

    def request_worktree(
        self, start: str | None = None, *, stash: StashEntry | None = None
    ) -> None:
        from lazysnake.ui.modals import InputScreen

        target = f"{stash.sha}^1" if stash else start or self.snapshot.oid
        if not target:
            self.notify("Create a commit before adding a worktree.", severity="warning")
            return
        label = f"{stash.name} base" if stash else target[:12]

        def submit(name: str | None) -> None:
            if not name:
                return
            if stash:
                self.confirm(
                    f"Create '{name}' in a new worktree and apply {stash.name} with its index?\n"
                    "The stash is kept. Conflicts leave the new worktree in place.",
                    lambda: self.worktree_add(name, target, stash=stash),
                )
            else:
                self.worktree_add(name, target)

        self.push_screen(InputScreen(f"New worktree branch at {label}"), submit)

    @work(exclusive=True, group="action")
    async def worktree_add(
        self, name: str, start: str = "HEAD", *, stash: StashEntry | None = None
    ) -> None:
        path = self.git.repo_root.parent / f"{self.git.repo_root.name}-{name.replace('/', '-')}"

        async def verify() -> None:
            if (await self.git.run("check-ref-format", "--branch", name)).strip() != name:
                raise GitError(["worktree"], 1, "", "Use a literal branch name.")
            if os.path.lexists(path):
                raise GitError(["worktree"], 1, "", f"Directory already exists: {path}")
            if stash:
                await self._verify_stash(stash)

        created = await self.mutate(
            "worktree add",
            "worktree",
            "add",
            "-b",
            name,
            "--",
            str(path),
            start,
            prepare=verify,
            success=f"Worktree created at {path}",
        )
        if created and stash:

            async def verify_tree() -> None:
                branch = await self.git.run("-C", str(path), "symbolic-ref", "HEAD")
                head = await self.git.run("-C", str(path), "rev-parse", "HEAD")
                if branch.strip() != f"refs/heads/{name}" or head != await self.git.run(
                    "rev-parse", start
                ):
                    raise GitError(["stash"], 1, "", "New worktree changed before apply.")

            await self.mutate(
                "apply stash in new worktree",
                "-C",
                str(path),
                "stash",
                "apply",
                "--index",
                stash.sha,
                prepare=verify_tree,
                checkpoint=False,
                success=f"Restored {stash.name} at {path}",
            )

    @work(exclusive=True, group="action")
    async def worktree_delete(self, path: str, selected: Worktree | None = None) -> None:
        async def verify() -> None:
            trees = parse_worktrees(await self.git.run("worktree", "list", "--porcelain", "-z"))
            row = next((tree for tree in trees if Path(tree.path) == Path(path)), None)
            if not row or row.is_main or Path(path).resolve() == self.git.repo_root.resolve():
                raise GitError(["worktree"], 1, "", "Select another linked worktree.")
            if selected is not None and selected != row:
                raise GitError(["worktree"], 1, "", "Worktree changed. Review it again.")

        await self.mutate(
            "worktree remove",
            "worktree",
            "remove",
            "--",
            path,
            prepare=verify,
            success=f"Removed {path}",
        )

    # submodules ---------------------------------------------------------------

    def enter_if_submodule(self, entry: FileEntry) -> None:
        if entry.path.rstrip("/") in self.submodules:
            self.switch_repo(str(self.git.repo_root / entry.path.rstrip("/")))
        else:
            self.notify("Enter only works inside a submodule directory")

    def action_submodules(self) -> None:
        self.run_worker(self._submodule_flow(), exclusive=True, group="action")

    async def _submodule_flow(self) -> None:
        from lazysnake.ui.modals import SubmodulesScreen

        try:
            subs = await submodules(self.git)
        except GitError as err:
            self._notify_error("list submodules", err)
            return
        self.push_screen(
            SubmodulesScreen(subs),
            lambda result: self._submodule_act(result) if result else None,
        )

    def _submodule_act(self, result: SubmoduleResult) -> None:
        from lazysnake.ui.modals import InputScreen

        if result.action == "enter":
            if result.path is not None:
                self.switch_repo(str(self.git.repo_root / result.path))
        elif result.action == "update":
            self.submodule_update()
        elif result.action == "init" and result.path:
            self.submodule_update(result.path)
        elif result.action == "register" and result.path:
            self.review_submodules("init", result.path)
        elif result.action.startswith("bulk-"):
            self.review_submodules(result.action.removeprefix("bulk-"))
        elif result.action == "url" and result.path:
            self.request_submodule_url(result.path)
        elif result.action in ("deinit", "remove") and result.path:
            self.request_submodule_removal(result.path, remove=result.action == "remove")
        elif result.action == "add":
            self.push_screen(
                InputScreen("Submodule URL:"),
                lambda url: self._submodule_add_path(url) if url else None,
            )

    def _submodule_add_path(self, url: str) -> None:
        from lazysnake.ui.modals import InputScreen

        if not safe_url(url):
            self.notify("Use a clone URL without credentials or a local path.", severity="warning")
            return

        def review(path: str | None) -> None:
            if path:
                self.confirm(
                    f"Add {url} at {path} and stage the submodule and .gitmodules?\n"
                    "Review the staged changes in Files before committing.",
                    lambda: self.submodule_add(url, path, stage_only=True),
                )

        self.push_screen(
            InputScreen("Submodule path (inside the repo):"),
            review,
        )

    @work(exclusive=True, group="action")
    async def submodule_update(self, path: str | None = None) -> None:
        await self.mutate(
            "submodule update",
            "--literal-pathspecs",
            "submodule",
            "update",
            "--init",
            "--recursive",
            *(["--", path] if path else []),
            success="Submodules updated",
        )

    @work(exclusive=True, group="submodule-review")
    async def review_submodules(self, operation: str, path: str | None = None) -> None:
        """Review an explicit path list so a late addition can never join a bulk action."""
        commands = {
            "init": ("init",),
            "update": ("update",),
            "recursive": ("update", "--init", "--recursive"),
            "deinit": ("deinit",),
        }
        args = commands[operation]
        try:
            paths = [path] if path else [sub.path for sub in await submodules(self.git)]
        except GitError as err:
            self._notify_error("list submodules", err)
            return
        if not paths:
            self.notify("No submodules to review.")
            return

        async def identity() -> tuple[str, str]:
            manifest = await self.git.run("hash-object", "--", ".gitmodules")
            links = await self.git.run("--literal-pathspecs", "ls-files", "-s", "-z", "--", *paths)
            resolved = {
                row.partition("\t")[2]
                for row in links.split("\0")
                if row.startswith("160000 ") and row.partition("\t")[0].endswith(" 0")
            }
            if resolved != set(paths):
                raise GitError(
                    ["submodule"], 1, "", "Review unresolved or missing submodules first."
                )
            return manifest, links

        try:
            reviewed = await identity()
        except GitError as err:
            self._notify_error("review submodules", err)
            return

        async def verify() -> None:
            if await identity() != reviewed:
                raise GitError(["submodule"], 1, "", "Submodules changed. Review them again.")
            if operation == "deinit" and await self.git.run(
                "--literal-pathspecs",
                "status",
                "--porcelain",
                "--ignore-submodules=none",
                "-z",
                "--",
                *paths,
            ):
                raise GitError(
                    ["submodule"], 1, "", "Review dirty submodules before deinitializing."
                )

        action = "submodule " + " ".join(args)
        note = {
            "init": "Register URLs in local configuration without fetching.",
            "update": "Fetch as needed and update registered checkouts.",
            "recursive": "Register, fetch and update checkouts including nested submodules.",
            "deinit": "Remove checkouts without force. Git may skip dirty paths.",
        }[operation]
        self.confirm(
            f"git {action} for {len(paths)} path(s)?\n{note}\n"
            "Session undo cannot restore submodule configuration or checkouts.\n"
            + "\n".join(repr(p) for p in paths),
            lambda: self.run_worker(
                self.mutate(
                    action,
                    "--literal-pathspecs",
                    "submodule",
                    *args,
                    "--",
                    *paths,
                    prepare=verify,
                    refresh_on_error=True,
                    success=f"Finished {action}",
                ),
                exclusive=True,
                group="action",
            ),
        )

    @work(exclusive=True, group="submodule-url")
    async def request_submodule_url(self, path: str) -> None:
        from lazysnake.ui.modals import InputScreen

        try:
            before = await submodule_identity(self.git, path)
        except GitError as err:
            self._notify_error("read .gitmodules", err)
            return

        def submit(url: str | None) -> None:
            if not url:
                return
            if not safe_url(url):
                self.notify(
                    "Use a clone URL without credentials or a local path.", severity="warning"
                )
                return
            self.confirm(
                f"Set {path} URL to {url}?\nGit will also sync local configuration outside undo.",
                lambda: self.submodule_url(path, url, before),
            )

        self.push_screen(InputScreen(f"New URL for {path}"), submit)

    @work(exclusive=True, group="action")
    async def submodule_url(self, path: str, url: str, before: tuple[str, str]) -> None:
        async def verify() -> None:
            if not safe_url(url) or await submodule_identity(self.git, path) != before:
                raise GitError(["submodule"], 1, "", "Check the URL and review .gitmodules again.")

        await self.mutate(
            "submodule URL",
            "--literal-pathspecs",
            "submodule",
            "set-url",
            "--",
            path,
            url,
            prepare=verify,
            success=f"Updated URL for {path}",
        )

    @work(exclusive=True, group="submodule-review")
    async def request_submodule_removal(self, path: str, *, remove: bool) -> None:
        try:
            reviewed = await submodule_identity(self.git, path)
        except GitError as err:
            self._notify_error("review submodule", err)
            return
        prompt = "Stage removal of" if remove else "Deinitialize"
        self.confirm(
            f"{prompt} {path} ({reviewed[0][:12]})?\n"
            "The submodule checkout will be removed. Undo cannot restore it.",
            lambda: self.submodule_deinit(path, reviewed, remove=remove),
        )

    @work(exclusive=True, group="action")
    async def submodule_deinit(
        self, path: str, reviewed: tuple[str, str] | None = None, *, remove: bool = False
    ) -> None:
        async def verify() -> None:
            if reviewed is not None and await submodule_identity(self.git, path) != reviewed:
                raise GitError(["submodule"], 1, "", "Submodule changed. Review it again.")

        await self.mutate(
            "remove submodule" if remove else "submodule deinit",
            "--literal-pathspecs",
            *(["rm"] if remove else ["submodule", "deinit"]),
            "--",
            path,
            prepare=verify,
            success=f"Staged removal of {path}" if remove else f"Submodule {path} deinitialized",
        )

    @work(exclusive=True, group="action")
    async def submodule_add(self, url: str, path: str, *, stage_only: bool = False) -> None:
        args = ["submodule", "add"]
        # An explicitly typed local path (POSIX prefix, Windows drive/UNC,
        # or any existing directory): opt into the file transport, which
        # git blocks by default (it only blocks file:// URLs).
        if Path(url).exists() or url.startswith(("/", "./", "../", "~/")) or url[1:3] == ":\\":
            args = ["-c", "protocol.file.allow=always", *args]
        args.extend(["--", url, path])

        async def verify() -> None:
            status = await self.git.run(
                "--literal-pathspecs", "status", "--porcelain", "-z", "--", ".gitmodules", path
            )
            if status or (not stage_only and await self.git.run("diff", "--cached", "--name-only")):
                raise GitError(
                    ["submodule"], 1, "", "Review pending index or manifest changes first."
                )

        # Interactive adds always leave the index ready to review. Preserve
        # the programmatic shortcut only when the index started empty.
        if stage_only:
            await self.mutate(
                "add submodule",
                *args,
                prepare=verify,
                refresh_on_error=True,
                success=f"Staged submodule at {path}",
            )
            return
        # Two commands, one error label, one trailing refresh — kept
        # explicit rather than folded into two mutate() calls.
        try:
            await self.run_git(*args, prepare=verify)
            await self.run_git(
                "commit", "-m", f"Add submodule {path}", checkpoint=False, continuation=True
            )
        except GitError as err:
            self._notify_error("submodule add", err)
            return
        self.notify(f"Submodule added at {path}")
        await self._refreshed()
