"""Remote settings, review links and live fetch, pull and push output."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.branch import Branch
from lazysnake.git.remote import Remote, read_remotes, review_url, safe_url, valid_name
from lazysnake.git.runner import GitError

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.config import Config
    from lazysnake.git.diff import PatchLine
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.git.stack import StackPlan
    from lazysnake.ui.panels import (
        BranchesPanel,
        CommandLog,
        CommitsPanel,
        DiffView,
        FilesPanel,
        TagsPanel,
    )
    from lazysnake.ui.remotes import RemoteChoice


class RemoteActions:
    """Fetch/pull/push and the streaming runner they share."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        config: Config
        git: Git
        snapshot: RepoSnapshot
        command_log: CommandLog
        branches_panel: BranchesPanel
        commits_panel: CommitsPanel
        diff_view: DiffView
        diff_context: int
        files_panel: FilesPanel
        tags_panel: TagsPanel
        main_source: str
        screen: Any
        _last_status_raw: str | None
        _git_lock: Any
        notify: Callable[..., Any]
        confirm: Callable[..., Any]
        copy_to_clipboard: Callable[..., Any]
        push_screen: Callable[..., Any]
        mutate: Callable[..., Any]
        run_worker: Callable[..., Any]
        _checkpoint: Callable[..., Any]
        _seal_checkpoint: Callable[..., Any]
        _remote_for: Callable[..., Any]
        refresh_state: Callable[..., Any]
        _refreshed: Callable[..., Any]

    @work(exclusive=True, group="remote-picker")
    async def manage_remotes(self) -> None:
        from lazysnake.ui.remotes import RemotesScreen

        try:
            remotes = await read_remotes(self.git)
        except GitError as err:
            self.notify(str(err), severity="error")
            return
        self.push_screen(RemotesScreen(list(remotes.values())), self._remote_choice)

    def _remote_choice(self, choice: RemoteChoice | None) -> None:
        from lazysnake.ui.modals import InputScreen

        if choice is None:
            return
        remote = choice.remote
        if remote is None:
            self.push_screen(InputScreen("New remote name"), self._remote_url_prompt)
        elif not valid_name(remote.name):
            self.notify("Manage this nonstandard remote name with Git.", severity="warning")
        elif choice.action == "branches":
            self.branches_panel.filter_remote(remote.name)
        elif choice.action == "fork":
            self._fork_prompt(remote)
        elif choice.action == "fetch":
            self.fetch(remote)
        elif choice.action == "rename":
            self.push_screen(
                InputScreen("Rename remote", prefill=remote.name),
                lambda name: (
                    self.review_remote_rename(remote, name)
                    if name and name != remote.name
                    else None
                ),
            )
        elif choice.action == "remove":
            self.confirm(
                f"Remove {remote.name} and its tracking refs?\n"
                "Undo cannot restore remote settings.",
                lambda: self.change_remote(remote.name, remote, None),
            )
        elif choice.action == "set-url":
            if sum(key == "url" for key, _ in remote.settings) > 1:
                self.notify("Use Git to edit a remote with multiple URLs.", severity="warning")
                return
            self._remote_url_prompt(remote.name, remote)

    async def _remote_rename_state(self, remote: Remote, name: str) -> str:
        if not valid_name(name) or name.casefold() == remote.name.casefold():
            raise GitError(["remote"], 1, "", "Choose a distinct, simple remote name.")
        await self.git.run("check-ref-format", f"refs/remotes/{name}/check")
        remotes = await read_remotes(self.git)
        if remotes.get(remote.name) != remote:
            raise GitError(["remote"], 1, "", "Remote changed. Review its settings again.")
        if any(key.casefold() == name.casefold() for key in remotes):
            raise GitError(["remote"], 1, "", "That remote name is already in use.")
        existing = await self.git.run("for-each-ref", "--count=1", f"refs/remotes/{name}")
        if existing:
            raise GitError(["remote"], 1, "", "Remote-tracking refs already exist there.")
        state, truncated = await self.git.run(
            "for-each-ref",
            "--format=%(refname)%00%(objectname)%00%(symref)%00%(upstream)",
            "refs/heads",
            f"refs/remotes/{remote.name}",
            max_output_bytes=8 * 1024 * 1024,
        )
        if truncated:
            raise GitError(["remote"], 1, "", "Cannot verify all remote-tracking refs.")
        return state

    @work(exclusive=True, group="action")
    async def review_remote_rename(self, remote: Remote, name: str) -> None:
        try:
            async with self._git_lock:
                state = await self._remote_rename_state(remote, name)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        self.confirm(
            f"Rename {remote.name} to {name} locally?\n"
            "Git will update remote-tracking refs and branch settings.\n"
            "Undo cannot restore remote settings.",
            lambda: self.rename_remote(remote, name, state),
        )

    @work(exclusive=True, group="action")
    async def rename_remote(self, remote: Remote, name: str, state: str) -> None:
        async def verify() -> None:
            if await self._remote_rename_state(remote, name) != state:
                raise GitError(["remote"], 1, "", "Branch changed. Review the rename again.")

        await self.mutate(
            "rename remote",
            "remote",
            "rename",
            "--",
            remote.name,
            name,
            checkpoint=False,
            prepare=verify,
            refresh_on_error=True,
            success=f"Renamed {remote.name} to {name}",
        )

    def _fork_prompt(self, remote: Remote) -> None:
        from lazysnake.git.remote import fork_url
        from lazysnake.ui.modals import InputScreen

        def submit(owner: str | None) -> None:
            if not owner:
                return
            url = fork_url(remote.url, owner)
            if not url:
                self.notify("Use a simple owner and a GitHub.com or GitLab.com clone URL.")
                return
            self.confirm(
                f"Add local remote {owner} for this existing fork?\n{url}\n"
                "No server changes. Undo cannot restore remote settings.",
                lambda: self.change_remote(owner, None, url, source=remote),
            )

        self.push_screen(InputScreen("Fork owner (also used as the remote name)"), submit)

    def _remote_url_prompt(self, name: str | None, remote: Remote | None = None) -> None:
        from lazysnake.ui.modals import InputScreen

        if not name:
            return
        if not valid_name(name):
            self.notify("Use letters, numbers, dots, underscores or dashes.", severity="warning")
            return

        def submit(url: str | None) -> None:
            if not url:
                return
            if not safe_url(url):
                self.notify(
                    "Use a clone URL without credentials or a local path.", severity="warning"
                )
                return
            if remote is None:
                self.change_remote(name, None, url)
            else:
                self.confirm(
                    f"Change {name}'s fetch URL to {url}?\nUndo cannot restore remote settings.",
                    lambda: self.change_remote(name, remote, url),
                )

        self.push_screen(
            InputScreen(
                f"URL for {name} (no credentials)",
                prefill=remote.url if remote and safe_url(remote.url) else "",
            ),
            submit,
        )

    async def _verify_remote(self, name: str, expected: Remote | None) -> None:
        if (await read_remotes(self.git)).get(name) != expected:
            raise GitError(["remote"], 1, "", "Remote changed. Review its settings again.")

    @work(exclusive=True, group="action")
    async def change_remote(
        self, name: str, expected: Remote | None, url: str | None, *, source: Remote | None = None
    ) -> None:
        if not valid_name(name) or (url is not None and not safe_url(url)):
            self.notify("Invalid remote name or URL.", severity="warning")
            return
        verb = "remove" if url is None else "add" if expected is None else "set-url"

        async def verify() -> None:
            if source:
                await self._verify_remote(source.name, source)
            await self._verify_remote(name, expected)

        # Snapshots do not cover Git configuration. Avoid an empty undo entry.
        await self.mutate(
            "remote " + verb,
            "remote",
            verb,
            "--",
            name,
            *([url] if url else []),
            checkpoint=False,
            prepare=verify,
            success=f"Remote {name} {'removed' if url is None else 'saved'}",
            refresh_on_error=True,
        )

    def action_host_links(self) -> None:
        self.request_host_links()

    @work(exclusive=True, group="host-links")
    async def request_host_links(
        self,
        *,
        sha: str | None = None,
        path: str | None = None,
        commit_line: PatchLine | None = None,
        base: str | None = None,
    ) -> None:
        from lazysnake.git.hosting import LinkTarget
        from lazysnake.ui.host_links import HostLinksScreen

        screen = self.screen
        branch = self.snapshot.branch
        tracking = self.snapshot.upstream or ""
        preferred = ""
        line = None
        review_commit = None
        if commit_line is not None and sha and path:
            # Other comparisons may show arbitrary ranges or reversed
            # revisions. Never label their coordinates as a commit's own.
            try:
                parents, truncated = await self.git.run(
                    "rev-list", "--parents", "-n", "1", sha, "--", max_output_bytes=256
                )
            except GitError as err:
                self.notify(str(err), severity="warning")
                return
            if self.screen is not screen:
                return
            if truncated or parents.split() != ([sha, base] if base else [sha]):
                self.notify("Select a single commit diff to link a line.", severity="warning")
                return
            review_commit = sha
            line = commit_line.new_no
            if line is None:
                sha, line = base, commit_line.old_no
            if not sha or not line:
                return
            branch = ""
        elif sha is None:
            sha = self.snapshot.oid
            if self.main_source == "branches" and (row := self.branches_panel.selected_item):
                selected = row.branch
                sha = selected.sha
                branch = selected.short_name
                tracking = selected.name if selected.is_remote else selected.upstream
                preferred = "search"
            elif self.main_source == "commits" and (commit := self.commits_panel.selected_item):
                sha = commit.commit.sha
            elif self.main_source == "tags" and (tag := self.tags_panel.selected_item):
                sha = tag.tag.sha
            elif self.main_source == "files" and (file := self.files_panel.selected_item):
                entry = file.entry
                if not entry.untracked and not entry.unmerged and entry.index_status != "A":
                    path = entry.orig_path or entry.path
                    if sha and self.diff_view.has_focus:
                        line = await self._committed_line(sha, path, entry.path)
        name, _, source = tracking.partition("/")
        if not source:
            name = ""
            source = "" if branch in {"(detached)", "(initial)"} else branch
        target = LinkTarget("" if review_commit else source, sha, path, line, review_commit)
        try:
            remotes = await read_remotes(self.git)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        if self.screen is not screen:
            return
        supported = [r for r in remotes.values() if valid_name(r.name) and target.links(r)]
        if not supported or (name and remotes.get(name) not in supported):
            self.notify(
                "Use a github.com or gitlab.com remote with one credential-free URL.",
                severity="warning",
            )
            return
        supported.sort(key=lambda r: r.name != (name or "origin"))
        self.push_screen(HostLinksScreen(self.git, supported, target, preferred=preferred))

    async def _committed_line(self, sha: str, path: str, current_path: str) -> int | None:
        """Never link additions or an index coordinate that moved since HEAD."""
        from lazysnake.ui.actions.views import read_file_diff
        from lazysnake.ui.diff_tools import head_line

        fd = self.diff_view.current_fd
        line = self.diff_view.selected_line
        staged = self.diff_view.reverse
        if not fd or fd.path != current_path or not line or not line.old_no:
            return None
        number = line.old_no
        try:
            if not staged:
                index = await read_file_diff(self.git, current_path, True, 3)
                if index:
                    origin = head_line(number, index[0])
                    if origin is None:
                        return None
                    number = origin
            content, truncated = await self.git.run(
                "cat-file", "blob", f"{sha}:{path}", max_output_bytes=2 * 1024 * 1024
            )
            lines = content.split("\n", number)
            if (
                number > len(lines)
                or (truncated and number == len(lines))
                or lines[number - 1] != line.content
                or await read_file_diff(self.git, current_path, staged, self.diff_context) != [fd]
                or self.snapshot.oid != sha
                or self.diff_view.selected_line != line
            ):
                return None
            return number
        except (GitError, ValueError):
            return None

    @work(exclusive=True, group="review-url")
    async def copy_review_url(self, branch: Branch) -> None:
        tracking = branch.name if branch.is_remote else branch.upstream
        name, _, source = tracking.partition("/")
        if not source:
            name, source = await self._remote_for(branch), branch.name
        try:
            remote = (await read_remotes(self.git)).get(name)
            link = review_url(remote.url, source) if remote else None
        except GitError:
            link = None
        if link is None:
            self.notify(
                "Use a github.com or gitlab.com remote without credentials.", severity="warning"
            )
            return
        self.copy_to_clipboard(link)
        self.notify(f"Copied review link for {name}/{source}")

    async def run_git_stream(
        self,
        *args: str,
        reviewed: RepoSnapshot | None = None,
        selected: Remote | None = None,
        stack: StackPlan | None = None,
    ) -> int:
        """Run git with live output streaming into the command log.

        Snapshots state first (like run_git), streams each output line as
        it arrives, and returns the exit code without raising. Checkpoint
        and stream both touch the index, so both run under the app's git
        lock (the poll timer's status refresh must not collide).
        """
        display = "git " + " ".join(args)
        try:
            async with self._git_lock:
                if selected is not None:
                    await self._verify_remote(selected.name, selected)
                    # Git can rewrite the fetch URL via url.*.insteadOf.
                    effective = await self.git.run("remote", "get-url", "--", selected.name)
                    if not safe_url(selected.url) or not safe_url(effective.removesuffix("\n")):
                        raise GitError(["fetch"], 1, "", "Unsupported or credentialed remote URL.")
                if stack:
                    await stack.check(self.git)
                if selected and reviewed and args[0] == "pull":
                    ref = f"refs/heads/{reviewed.branch}"
                    if (await self.git.run("for-each-ref", "--format=%(upstream)", ref)).strip():
                        raise GitError(["pull"], 1, "", "The upstream changed. Review again.")
                try:
                    snapshot = await self._checkpoint()
                except GitError as err:
                    self.command_log.write_command(
                        "checkpoint (snapshot failed; action blocked)",
                        ok=False,
                        detail=str(err)[:300],
                    )
                    raise
                if reviewed is not None and (
                    snapshot.head_ref != f"refs/heads/{reviewed.branch}"
                    or snapshot.head != reviewed.oid
                ):
                    raise GitError(
                        list(args), 1, "", "Branch or commit changed. Review the current tip."
                    )
                if stack:
                    await stack.check(self.git)
                self.command_log.write_output(f"▸ {display}")
                try:
                    code, _combined = await self.git.run_streaming(
                        *args,
                        capture_output=False,
                        max_line_bytes=4096,
                        on_line=lambda text, is_err: self.command_log.write_output(
                            text, is_stderr=is_err
                        ),
                    )
                finally:
                    await self._seal_checkpoint(snapshot)
        except GitError as err:
            self.command_log.write_command(display, ok=False, detail=str(err)[:500])
            return err.returncode or 1
        if code != 0:
            self.command_log.write_output(f"✗ {display}: exit code {code}", is_stderr=True)
        else:
            self.command_log.write_command(display, ok=True)
        return code

    @work(exclusive=True, group="action")
    async def fetch(self, remote: Remote | None = None) -> int:
        if remote is None:
            code = await self.run_git_stream("fetch", "--all", "--progress")
        else:
            code = await self.run_git_stream(
                "fetch", "--progress", "--no-recurse-submodules", "--", remote.name, selected=remote
            )
        if code != 0:
            self.notify("Fetch failed — see command log", severity="error", timeout=10)
            self._last_status_raw = None
            await self._refreshed()
            return code
        self.notify("Fetched")
        self._last_status_raw = None
        await self._refreshed()
        return 0

    @work(exclusive=True, group="action")
    async def pull(
        self, *, setup: Remote | None = None, reviewed: RepoSnapshot | None = None
    ) -> int:
        reviewed = reviewed or self.snapshot
        if not reviewed.upstream and not setup:
            self.notify("No upstream configured for this branch", severity="warning")
            return 1
        args = ["pull"]
        if setup:
            args.extend(["--set-upstream", "--", setup.name, f"refs/heads/{reviewed.branch}"])
        code = await self.run_git_stream(*args, reviewed=reviewed, selected=setup)
        if code != 0:
            self.notify("Pull failed — see command log", severity="error", timeout=10)
            self._last_status_raw = None
            await self._refreshed()
            return code
        self.notify("Pulled")
        self._last_status_raw = None
        await self._refreshed()
        if self.snapshot.branch == reviewed.branch:
            await self._review_stack(self.snapshot, push=False)
        return 0

    def action_fetch(self) -> None:
        self.fetch()

    def action_pull(self) -> None:
        if self.snapshot.upstream:
            self.pull()
        elif not self.snapshot.oid or self.snapshot.branch == "(detached)":
            self.notify("Check out a local branch before pulling.", severity="warning")
        else:
            self.run_worker(self._pull_setup_flow(self.snapshot), group="action")

    async def _pull_setup_flow(self, reviewed: RepoSnapshot) -> None:
        try:
            name = await self._remote_for()
            remote = (await read_remotes(self.git)).get(name)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        if not remote or not valid_name(name):
            self.notify("Configure a remote before pulling.", severity="warning")
            return
        self.confirm(
            f"Set upstream and pull {name}/{reviewed.branch} into {reviewed.branch} "
            f"({(reviewed.oid or '')[:12]})?\nUndo cannot restore tracking settings.",
            lambda: self.pull(setup=remote, reviewed=reviewed),
        )

    async def _review_stack(
        self, reviewed: RepoSnapshot, *, push: bool, setup: str | None = None
    ) -> None:
        from lazysnake.git.stack import StackPlan
        from lazysnake.ui.modals import InputScreen

        try:
            async with self._git_lock:
                plan = await StackPlan.review(
                    self.git,
                    reviewed,
                    push=push,
                    setup=setup,
                    main_branches=self.config.main_branches,
                )
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        if not plan:
            if push and setup is None:
                self.push(reviewed=reviewed)
            return
        if not push:
            rows = "\n".join(
                f"{c.local.name} {c.local.sha[:12]} → {c.target.name} {c.target.sha[:12]}"
                for c in plan.updates
            )
            self.confirm(
                f"Also fast-forward these stacked branches?\n{rows}\n"
                "Each update has its own undo. Stops on the first failure.",
                lambda: self.run_worker(self._advance_stack(plan), group="action"),
            )
            return

        def choose(value: str | None) -> None:
            if value not in ("1", "2"):
                return
            selected = plan.current_only() if value == "1" else plan
            rows = "\n".join(
                f"{c.local.name} {c.local.sha[:12]} → {c.target.name} ({c.outgoing} outgoing)"
                for c in selected.updates
            )
            if selected.setup:
                top = selected.current
                rows = (
                    f"{top.name} {top.sha[:12]} → {selected.remote.name}/{top.name} "
                    f"(set upstream)\n{rows}"
                ).rstrip()
            self.confirm(
                f"Push to {selected.destination}?\n{rows}\nRemote changes cannot be undone.",
                lambda: self.push(reviewed=reviewed, stack=selected),
            )

        if not plan.lower_count:
            choose("1")
            return
        self.push_screen(
            InputScreen(
                f"Push {plan.current.name} alone (1) or include {plan.lower_count} stacked "
                "branch(es) (2)? Review destinations next."
            ),
            choose,
        )

    async def _advance_stack(self, plan: StackPlan) -> None:
        try:
            async with self._git_lock:
                await plan.check(self.git)
        except GitError as err:
            self.notify(str(err), severity="warning")
            return
        for change in plan.updates:
            if not await self.mutate(
                "update stacked branch",
                ref_change=change,
                success=f"Updated {change.local.name}",
                refresh_on_error=True,
            ):
                return

    def action_push(self) -> None:
        if not self.snapshot.oid or self.snapshot.branch == "(detached)":
            self.notify("Check out a branch with a commit before pushing.", severity="warning")
            return
        if self.snapshot.upstream:
            self.run_worker(self._review_stack(self.snapshot, push=True), group="action")
            return
        self.run_worker(self._push_setup_flow(), group="action")

    async def _push_setup_flow(self) -> None:
        reviewed = self.snapshot
        await self._review_stack(reviewed, push=True, setup=await self._remote_for())

    @work(exclusive=True, group="action")
    async def push(
        self,
        *,
        stack: StackPlan | None = None,
        set_upstream: bool = False,
        remote: str | None = None,
        reviewed: RepoSnapshot | None = None,
    ) -> int:
        reviewed = reviewed or self.snapshot
        if set_upstream:
            from lazysnake.git.stack import StackPlan

            try:
                async with self._git_lock:
                    plan = await StackPlan.review(
                        self.git,
                        reviewed,
                        push=True,
                        setup=remote or await self._remote_for(),
                        main_branches=self.config.main_branches,
                    )
            except GitError as err:
                self.notify(str(err), severity="warning")
                return 1
            if not plan:
                return 1
            stack = plan.current_only()
        args = stack.push_args() if stack else ["push", "--progress"]
        code = await self.run_git_stream(*args, reviewed=reviewed, stack=stack)
        if code != 0:
            self.notify("Push failed — see command log", severity="error", timeout=10)
            self._last_status_raw = None
            await self._refreshed()
            return code
        self.notify("Pushed")
        self._last_status_raw = None
        await self._refreshed()
        return 0
