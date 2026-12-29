"""File history, blame and tracked-file finder entry points."""

from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable
    from typing import Any

    from lazysnake.config import Config
    from lazysnake.git.branch import Branch
    from lazysnake.git.comparison import Change, Comparison, SelectedPatch
    from lazysnake.git.difftool import DiffTool
    from lazysnake.git.log import Commit
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.rewrite import Replacement
    from lazysnake.git.runner import Git
    from lazysnake.ui.custom_patch import CustomPatch
    from lazysnake.ui.panels import BranchesPanel, CommitsPanel, StashPanel, TagsPanel


class HistoryActions:
    if TYPE_CHECKING:
        git: Git
        snapshot: RepoSnapshot
        config: Config
        push_screen: Callable[..., Any]
        notify: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        _notify_error: Callable[..., Any]
        _git_lock: asyncio.Lock
        main_source: str
        branches_panel: BranchesPanel
        commits_panel: CommitsPanel
        tags_panel: TagsPanel
        stash_panel: StashPanel
        rename_similarity: int
        refresh_state: Callable[..., Any]

    @cached_property
    def custom_patch(self) -> CustomPatch:
        """Load the patch picker and its table only when a patch is first used."""
        from lazysnake.ui.custom_patch import CustomPatch

        return CustomPatch()

    def request_author(self, commit: Commit) -> None:
        from lazysnake.ui.actions.application import ApplicationMenu, MenuChoice
        from lazysnake.ui.modals import InputScreen

        snapshot = self.snapshot

        def choose(option: MenuChoice | None) -> None:
            if not option:
                return
            if option.key == "r":
                self.review_replacement(commit.sha, snapshot, "reset")
                return
            mode = "author" if option.key == "a" else "coauthor"
            self.push_screen(
                InputScreen(option.label, placeholder="Name <email>"),
                lambda text: (
                    self.review_replacement(commit.sha, snapshot, mode, text) if text else None
                ),
            )

        self.push_screen(
            ApplicationMenu(
                f"Author · {commit.short_sha}",
                MenuChoice("a", "Set author"),
                MenuChoice("r", "Reset to current committer"),
                MenuChoice("c", "Add co-author"),
            ),
            choose,
        )

    @work(exclusive=True, group="review-replacement")
    async def review_replacement(
        self,
        sha: str,
        snapshot: RepoSnapshot,
        mode: str,
        value: str = "",
        *,
        comparison: Comparison | None = None,
        rows: tuple[Change, ...] = (),
    ) -> None:
        from lazysnake.git.branch import ref_commits
        from lazysnake.git.rewrite import Replacement
        from lazysnake.ui.comparison import ComparisonScreen

        app = self.commits_panel.app
        origin = app.screen
        try:
            async with self._git_lock:
                commits, _ = await ref_commits(self.git, sha, 1)
                if not commits or commits[0].sha != sha:
                    raise GitError(["rewrite"], 1, "", "Commit changed. Refresh first.")
                edit = await Replacement.review(
                    self.git, snapshot, commits[0], mode, value, comparison, rows
                )
        except GitError as err:
            self._notify_error("review change", err)
            return
        if app.screen is not origin:
            return

        def apply() -> None:
            if isinstance(origin, ComparisonScreen):
                origin.dismiss()
            self.apply_replacement(edit)

        self.confirm(
            f"{edit.description} in {sha[:10]}?\n"
            f"Rewrite {len(edit.plan.order)} commit(s) on {snapshot.branch}. "
            "Later changes may conflict. Existing signatures will change.",
            apply,
        )

    @work(exclusive=True, group="action")
    async def apply_replacement(self, edit: Replacement) -> None:
        try:
            async with self._git_lock:
                replacement = await edit.build(self.git)
        except GitError as err:
            self._notify_error("replace commit", err)
            return
        await self.mutate(
            "replace commit",
            "-c",
            "rebase.updateRefs=false",
            "rebase",
            "--no-autostash",
            "--no-rebase-merges",
            "--no-fork-point",
            "--reapply-cherry-picks",
            "--empty=keep",
            "--onto",
            replacement,
            edit.plan.target.sha,
            prepare=lambda: edit.plan.check(self.git),
            refresh_on_error=True,
            conflict_hint="If the rebase stopped, resolve conflicts or abort it.",
            success=f"Replaced {edit.plan.target.short_sha} with {replacement[:10]}",
        )

    def action_rename_similarity(self, delta: int) -> None:
        current = self.rename_similarity
        step = 5 * delta
        self.rename_similarity = min(100, max(1, (0 if current == 1 else current) + step))
        self.notify(f"Rename similarity: {self.rename_similarity}%")
        if current != self.rename_similarity:
            self.refresh_state(force=True)

    @work(exclusive=True, group="commit-difftool")
    async def request_commit_difftool(self, commit: Commit) -> None:
        from lazysnake.git.comparison import compare

        try:
            comparison = await compare(self.git, commit.sha)
        except GitError as err:
            self._notify_error("diff", err)
            return
        item = self.commits_panel.selected_item
        if item and item.commit == commit and self.commits_panel.has_focus:
            self.request_difftool(comparison=comparison)

    def action_compare_revisions(self) -> None:
        from lazysnake.ui.modals import RevisionPair, RevisionsScreen

        target = "HEAD"
        if self.main_source == "branches" and (branch := self.branches_panel.selected_item):
            target = branch.branch.sha
        elif self.main_source == "commits" and (commit := self.commits_panel.selected_item):
            target = commit.commit.sha
        elif self.main_source == "tags" and (tag := self.tags_panel.selected_item):
            target = tag.tag.sha
        elif self.main_source == "stash" and (stash := self.stash_panel.selected_item):
            target = stash.entry.sha

        def compare(pair: RevisionPair | None) -> None:
            if pair:
                self._compare_revisions(pair.base, pair.target)

        self.push_screen(RevisionsScreen(target), compare)

    @work(exclusive=True, group="compare-revisions")
    async def _compare_revisions(self, base: str, target: str) -> None:
        from lazysnake.git.comparison import resolve_commit
        from lazysnake.ui.comparison import ComparisonScreen

        try:
            left = await resolve_commit(self.git, base)
            right = await resolve_commit(self.git, target)
        except GitError as err:
            self._notify_error("compare", err)
            return
        self.push_screen(
            ComparisonScreen(self.git, right, f"{base} → {target}", head=left, direct=True)
        )

    def action_browse_files(self) -> None:
        from lazysnake.ui.history import TrackedFilesScreen

        self.push_screen(TrackedFilesScreen(self.git))

    def show_file_history(self, path: str) -> None:
        self._open_history(path, blame=False)

    def show_blame(self, path: str) -> None:
        self._open_history(path, blame=True)

    def _open_history(self, path: str, *, blame: bool) -> None:
        from lazysnake.ui.history import FileHistoryScreen

        entry = next((item for item in self.snapshot.files if item.path == path), None)
        if entry and entry.untracked:
            self.notify("Untracked files have no Git history.")
            return
        revision = None
        if entry:
            if blame and "D" in entry.display:
                revision = "HEAD"
            # Log and historical blame use the path at HEAD. Worktree blame
            # needs the new name to include any edits since the rename.
            if not blame or revision:
                path = entry.orig_path or path
        self.push_screen(
            FileHistoryScreen(
                self.git, path, blame=blame, revision=revision, limit=self.config.log_limit
            )
        )

    def show_commit_files(self, commit: Commit) -> None:
        from lazysnake.ui.comparison import ComparisonScreen

        title = f"Files · {commit.short_sha} · {commit.subject}"
        self.push_screen(ComparisonScreen(self.git, commit.sha, title))

    @work(exclusive=True, group="review-difftool")
    async def request_difftool(
        self,
        path: str | None = None,
        *,
        staged: bool = False,
        comparison: Comparison | None = None,
        old_path: str | None = None,
    ) -> None:
        from lazysnake.git.difftool import DiffTool

        try:
            tool = await DiffTool.read(self.git)
        except GitError as err:
            self._notify_error("read diff tool", err)
            return
        paths = tuple(name for name in (old_path, path) if name)
        scope = repr(path) if path else "all changed files"
        self.confirm(
            f"Open {scope} in {tool.name}?\n"
            "Git will run the configured external tool. Only proceed if you trust it.",
            lambda: self._open_difftool(tool, paths, staged, comparison),
        )

    @work(group="difftool")
    async def _open_difftool(
        self, tool: DiffTool, paths: tuple[str, ...], staged: bool, comparison: Comparison | None
    ) -> None:
        try:
            await tool.run(self.git, paths, staged, comparison)
        except GitError as err:
            self._notify_error("open diff tool", err)

    @work(exclusive=True, group="action")
    async def restore_historical_file(
        self, revision: str, path: str, destination: RepoSnapshot, *, staged: bool = False
    ) -> None:
        from lazysnake.git.comparison import historical_patch, require_clean_path
        from lazysnake.git.selection import check_worktree_patch, verify_destination

        if not destination.oid:
            self.notify("Create a commit before restoring a historical file.", severity="warning")
            return
        try:
            patch = await historical_patch(self.git, destination.oid, revision, path)
        except GitError as err:
            self._notify_error("restore file", err)
            return

        async def prepare() -> None:
            await verify_destination(self.git, destination, clean=False)
            await require_clean_path(self.git, patch)
            await check_worktree_patch(self.git, patch)

        await self.mutate(
            "checkout file" if staged else "restore file",
            "apply",
            *(["--index"] if staged else []),
            "--whitespace=nowarn",
            input=patch.text,
            remove_paths=patch.additions,
            prepare=prepare,
            success=f"Restored {path} from {revision[:12]}",
        )

    @work(exclusive=True, group="action")
    async def apply_selected_files(
        self, comparison: Comparison, chosen: tuple[Change, ...], destination: RepoSnapshot
    ) -> None:
        from lazysnake.git.selection import check_worktree_patch, verify_destination

        try:
            patch = await comparison.selected_patch(self.git, chosen)
        except GitError as err:
            self._notify_error("build patch", err)
            return

        async def prepare() -> None:
            await verify_destination(self.git, destination, clean=False)
            await check_worktree_patch(self.git, patch)

        await self.mutate(
            "apply selected files",
            "apply",
            "--whitespace=nowarn",
            input=patch.text,
            remove_paths=patch.additions,
            prepare=prepare,
            success=f"Applied {len(chosen)} selected changes to the worktree",
        )

    @work(exclusive=True, group="action")
    async def split_selected_files(
        self,
        comparison: Comparison,
        chosen: tuple[Change, ...],
        destination: RepoSnapshot,
        message: str,
    ) -> None:
        from lazysnake.git.selection import split_tip, verify_destination

        if destination.oid != comparison.target or destination.branch in ("", "(detached)"):
            self.notify("Select the tip of a local branch to split.", severity="warning")
            return

        async def prepare() -> None:
            await verify_destination(self.git, destination, clean=True)

        try:
            # Don't sign even temporary objects for an already stale selection.
            async with self._git_lock:
                await prepare()
            patch = await comparison.selected_patch(self.git, chosen)
            tip = await split_tip(self.git, comparison, patch, message)
        except GitError as err:
            self._notify_error("split commit", err)
            return

        await self.mutate(
            "split commit",
            "update-ref",
            "--no-deref",
            "-m",
            "lazysnake: split HEAD",
            f"refs/heads/{destination.branch}",
            tip,
            comparison.target,
            prepare=prepare,
            success=f"Split {comparison.target[:8]} into two commits",
        )

    def compare_branch(self, branch: Branch) -> None:
        self.compare_ref(branch.sha, branch.name)

    def compare_ref(self, sha: str, name: str) -> None:
        from lazysnake.ui.comparison import ComparisonScreen

        if self.snapshot.oid is None:
            self.notify("HEAD has no commit to compare yet.")
            return
        self.push_screen(ComparisonScreen(self.git, sha, f"HEAD → {name}", head=self.snapshot.oid))

    def action_custom_patch_menu(self) -> None:
        from lazysnake.ui.custom_patch import PatchReview

        if not self.custom_patch.parts:
            self.notify(
                "In commit files, press l to select lines and s to save.", severity="warning"
            )
            return
        try:
            self.push_screen(PatchReview(self.custom_patch))
        except ValueError as err:
            self.notify(str(err), severity="warning")

    @work(exclusive=True, group="action")
    async def apply_custom_patch(
        self, patch: SelectedPatch, destination: RepoSnapshot, reverse: bool
    ) -> None:
        from lazysnake.git.comparison import SelectedPatch, require_clean_path
        from lazysnake.git.selection import check_worktree_patch, verify_destination

        async def prepare() -> None:
            await verify_destination(self.git, destination, clean=False)
            for path in patch.paths:
                added = (path,) if path in patch.additions else ()
                await require_clean_path(self.git, SelectedPatch("", (path,), added))
            await check_worktree_patch(self.git, patch, reverse=reverse)

        await self.mutate(
            "custom patch",
            "apply",
            *(["--reverse"] if reverse else []),
            "--whitespace=nowarn",
            input=patch.text,
            remove_paths=patch.additions,
            prepare=prepare,
            success="Updated working files",
        )

    def action_reflog(self) -> None:
        from lazysnake.ui.history import ReflogScreen

        self.push_screen(ReflogScreen(self.git, limit=self.config.log_limit))

    def request_recovery_branch(self, sha: str) -> None:
        # Never re-resolve HEAD@{n}. Another checkout while the prompt is open
        # would make the same selector point at a different commit.
        from lazysnake.ui.modals import InputScreen

        self.push_screen(
            InputScreen(
                f"New branch at {sha[:12]} (stay on current branch)",
                placeholder="rescue/…",
            ),
            lambda name: self.create_recovery_branch(name, sha) if name else None,
        )

    @work(exclusive=True, group="action")
    async def create_recovery_branch(self, name: str, sha: str) -> None:
        await self.mutate(
            "recover branch",
            "branch",
            "--no-track",
            "--",
            name,
            sha,
            success=f"Created {name} at {sha[:8]}",
        )
