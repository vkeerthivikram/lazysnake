"""Commits-panel actions: commit/amend, history surgery (revert, rebase ops,
reword, fixup, move), bisect, patch-apply, the todo editor, and patch mode.

``CommitsActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm``, ``run_git``,
``_notify_error``, ``notify``, ``refresh_state``, ``snapshot``, ``git``,
``graph``, ``commits_panel`` and the patch-range state.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.commit_tools import CommitDetails, LogOptions, branch_commits, check_picks
from lazysnake.git.log import Commit
from lazysnake.git.runner import GitError
from lazysnake.git.sequencer import SequencerStep, active_sequencer, current_step, empty_pick
from lazysnake.git.upstream import UpstreamUpdate

MAX_PATCH_BYTES = 8 * 1024 * 1024

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable
    from typing import Any

    from lazysnake.config import Config
    from lazysnake.git.history_actions import HistoryAction
    from lazysnake.git.log import GraphCommit
    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.move_commits import MoveCommits
    from lazysnake.git.runner import Git
    from lazysnake.ui.commit_tools import LogChoice, PickList
    from lazysnake.ui.modals import RebaseTodoResult
    from lazysnake.ui.panels import CommandLog, CommitsPanel
    from lazysnake.ui.reset import ResetMode


class CommitsActions:
    """Everything the Commits panel triggers."""

    log_options = LogOptions()

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        config: Config
        git: Git
        snapshot: RepoSnapshot
        graph: list[GraphCommit]
        commits_panel: CommitsPanel
        command_log: CommandLog
        _git_lock: asyncio.Lock
        patch_anchor: Commit | None
        patch_range: list[Commit]
        notify: Callable[..., Any]
        push_screen: Callable[..., Any]
        run_worker: Callable[..., Any]
        run_git: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        _checkpoint: Callable[..., Any]
        _continued_checkpoint: Callable[..., Any]
        _seal_checkpoint: Callable[..., Any]
        _notify_error: Callable[..., Any]
        refresh_state: Callable[..., Any]
        _refreshed: Callable[..., Any]

    def request_log_options(self) -> None:
        from lazysnake.ui.commit_tools import LogScreen

        self.push_screen(LogScreen(self.log_options), self._choose_log_option)

    def _choose_log_option(self, choice: LogChoice | None) -> None:
        from lazysnake.ui.modals import InputScreen

        if choice is None:
            return
        options = self.log_options
        if choice.action == "clear":
            self._set_log_options(LogOptions())
        elif choice.action == "graph":
            self._set_log_options(replace(options, hide_graph=not options.hide_graph))
        elif choice.action == "order":
            self._set_log_options(replace(options, date_order=not options.date_order))
        elif choice.action == "first_parent":
            self._set_log_options(replace(options, first_parent=not options.first_parent))
        elif choice.action == "branches":
            self._set_log_options(options.with_branches(not options.branches))
        else:
            path = choice.action == "path"

            def entered(value: str | None) -> None:
                if value is not None:
                    self._set_log_options(
                        replace(options, path=value) if path else replace(options, author=value)
                    )

            prompt = "Repository-relative file or folder" if path else "Author name or email"
            self.push_screen(
                InputScreen(
                    prompt + " (empty clears)", prefill=options.path if path else options.author
                ),
                entered,
            )

    def _set_log_options(self, options: LogOptions) -> None:
        self.log_options = options
        self.refresh_state(force=True)

    def toggle_log_ref(self, ref: str) -> None:
        if not ref.startswith(("refs/heads/", "refs/remotes/", "refs/tags/")):
            self.notify("Choose a named branch or tag.", severity="warning")
            return
        if ref == f"refs/heads/{self.snapshot.branch}":
            self.notify("The current tip is always included.")
            return
        opts = self.log_options
        selected = ref not in opts.refs
        refs = (*opts.refs, ref) if selected else tuple(r for r in opts.refs if r != ref)
        if sum(len(r) + 20 for r in refs) > 24000:
            self.notify("Too many named refs. Clear some log options first.", severity="warning")
            return
        show = not selected if opts.is_exclusion(ref) else selected
        self._set_log_options(replace(opts, refs=refs))
        self.notify(("Included " if show else "Excluded ") + ref + " in the commit log.")

    @work(exclusive=True, group="commit-details")
    async def request_commit_details(
        self, commit: Commit | str, rows: list[tuple[str, str]] | None = None
    ) -> None:
        from lazysnake.ui.commit_tools import CommitDetailsScreen

        origin = self.commits_panel.app.screen
        try:
            details = await CommitDetails.read(
                self.git, commit if isinstance(commit, str) else commit.sha
            )
        except GitError as err:
            self._notify_error("read commit", err)
            return
        if self.commits_panel.app.screen is origin:
            if rows is None:
                rows = [
                    (g.commit.sha, g.commit.subject)
                    for g in self.commits_panel.rows
                    if not isinstance(g, str)
                ]
            self.push_screen(CommitDetailsScreen(details, rows))

    # commit ----------------------------------------------------------------

    def request_commit(self) -> None:
        from lazysnake.ui.modals import CommitScreen

        if not self.snapshot.staged_files:
            self.notify("Nothing staged — stage files with space first", severity="warning")
            return
        self.push_screen(CommitScreen(), lambda result: self.commit(result) if result else None)

    def request_amend(self) -> None:
        if self.snapshot.oid is None:
            self.notify("No commits yet — nothing to amend", severity="warning")
            return
        self.run_worker(self._amend_flow(), exclusive=True, group="action")

    async def _amend_flow(self) -> None:
        from lazysnake.ui.modals import CommitScreen

        try:
            last_message = (await self.git.run("log", "-1", "--pretty=%B")).strip()
        except GitError:
            last_message = ""
        self.push_screen(
            CommitScreen(prefill=last_message, verb="Amend"),
            lambda result: self.commit(result, amend=True) if result else None,
        )

    @work(exclusive=True, group="action")
    async def commit(self, message: str, *, amend: bool = False) -> None:
        message = message.strip()
        if not message:
            return
        args = ["commit"]
        if amend:
            args.append("--amend")
        args.extend(["-m", message])
        await self.mutate(
            "commit",
            *args,
            success=("Amended" if amend else "Committed") + f": {message.splitlines()[0]}",
        )

    # history surgery ----------------------------------------------------------

    @work(exclusive=True, group="action")
    async def cherry_pick(self, commit: Commit) -> None:
        await self.mutate(
            "cherry-pick",
            "cherry-pick",
            commit.sha,
            success=f"Cherry-picked {commit.short_sha}",
            refresh_on_error=True,
            conflict_hint="Conflicts? Resolve with o/t/b then press R",
        )

    def request_revert(self, commit: Commit) -> None:
        self.confirm(
            f"Revert '{commit.subject}'?\nThis creates a new commit.",
            lambda: self.revert(commit),
        )

    @work(exclusive=True, group="action")
    async def revert(self, commit: Commit) -> None:
        await self.mutate(
            "revert",
            "revert",
            "--no-edit",
            commit.sha,
            success=f"Reverted {commit.short_sha}",
            refresh_on_error=True,
        )

    def request_drop_commit(self, commit: Commit) -> None:
        self.confirm(
            f"Drop commit '{commit.subject}'?\nHistory will be rewritten.",
            lambda: self._do_rebase_op(commit, "drop"),
        )

    def request_squash_commit(self, commit: Commit) -> None:
        self.confirm(
            f"Squash '{commit.subject}' into its parent?\nHistory will be rewritten.",
            lambda: self._do_rebase_op(commit, "squash"),
        )

    def request_fixup_parent(self, commit: Commit, *, keep_message: bool = False) -> None:
        verb = "keep" if keep_message else "discard"
        self.confirm(
            f"Fold {commit.short_sha} into its parent and {verb} this message?\n"
            "History will be rewritten.",
            lambda: self._do_rebase_op(commit, "fixup -C" if keep_message else "fixup"),
        )

    @work(exclusive=True, group="action")
    async def _do_rebase_op(self, commit: Commit, op: str) -> None:
        from lazysnake.rebase import FOLD_OPS, rebase_base

        # rebase_with_ops drives git itself (not run_git), so this worker
        # keeps its explicit error/refresh tail instead of mutate().
        try:
            if op in FOLD_OPS:
                # The parent must be in the todo as the squash anchor.
                parent = await rebase_base(self.git, commit.sha)
                if parent == "--root":
                    self.notify("The first commit has no parent to fold into.", severity="warning")
                    return
                base = [await rebase_base(self.git, parent)]
            else:
                base = [f"{commit.sha}^"]
            await self._rebase_with_checkpoint(base, {commit.sha: op})
        except GitError as err:
            await self._rebase_failure(f"rebase {op}", err)
            return
        self.notify(f"Rebase done ({op} {commit.short_sha})")
        await self._refreshed()

    async def _rebase_with_checkpoint(
        self,
        base: str | list[str],
        ops: dict[str, str],
        *,
        message: str | None = None,
        order: list[str] | None = None,
        reviewed: RepoSnapshot | None = None,
    ) -> None:
        from lazysnake.rebase import rebase_with_ops

        # The sequence editor invokes git outside run_git. Hold the same
        # lock from capture until the rebase subprocess has been reaped.
        checkpoint = None

        async def prepare() -> None:
            nonlocal checkpoint
            from lazysnake.git.selection import verify_destination

            if reviewed:
                await verify_destination(self.git, reviewed, clean=False)
            try:
                snap = await self._checkpoint()
            except GitError as err:
                self.command_log.write_command(
                    "checkpoint (snapshot failed; action blocked)", ok=False, detail=str(err)[:300]
                )
                raise
            if reviewed:
                await verify_destination(self.git, reviewed, clean=False)

            checkpoint = snap

        async with self._git_lock:
            try:
                await rebase_with_ops(
                    self.git, base, ops, message=message, order=order, prepare=prepare
                )
            finally:
                if checkpoint is not None:
                    await self._seal_checkpoint(checkpoint)

    async def _rebase_failure(self, action: str, err: GitError) -> None:
        self._notify_error(action, err)
        if await active_sequencer(self.git) == "rebase":
            self.notify("Fix conflicts or press K to abort the rebase", timeout=10)
        await self._refreshed()

    def action_rebase_continue(self) -> None:
        self.run_worker(self._sequencer_continue(), exclusive=True, group="action")

    async def _sequencer_continue(self) -> None:
        await self._request_sequencer("continue")

    @work(exclusive=True, group="action")
    async def action_rebase_abort(self) -> None:
        await self._request_sequencer("abort")

    @work(exclusive=True, group="action")
    async def action_sequencer_skip(self) -> None:
        await self._request_sequencer("skip")

    async def _request_sequencer(
        self, action: str, *, reviewed: SequencerStep | None = None
    ) -> None:
        try:
            step = await current_step(self.git)
        except GitError as err:
            self._notify_error(action, err)
            return
        if step is None:
            self.notify("No merge, rebase, cherry-pick or revert in progress", severity="warning")
            return
        if reviewed is not None and reviewed != step:
            self.notify("Operation changed. Review it again.", severity="warning")
            return
        if action == "continue":
            await self._finish_sequencer(step, action)
            return
        if action == "skip" and step.kind == "merge":
            self.notify("A merge cannot be skipped. Continue or abort it.", severity="warning")
            return
        if action == "abort":
            prompt = f"Abort the {step.kind}?\nThis can discard edits made during the operation."
        else:
            prompt = f"Skip this {step.kind} step?\nGit will discard its changes and resolutions."
        self.confirm(
            prompt,
            lambda: self.run_worker(
                self._finish_sequencer(step, action), exclusive=True, group="action"
            ),
        )

    async def _finish_sequencer(self, step: SequencerStep, action: str) -> None:
        kind = step.kind
        auto_skip = False
        if kind == "cherry-pick" and action == "continue":
            try:
                async with self._git_lock:
                    auto_skip = await empty_pick(self.git)
            except GitError as err:
                self._notify_error("check empty cherry-pick", err)
                return
        if auto_skip:
            action = "skip"

        async def validate() -> None:
            if await current_step(self.git) != step or (
                auto_skip and not await empty_pick(self.git)
            ):
                raise GitError([kind, f"--{action}"], 1, "", "Operation changed. Review it again")

        success = {
            "continue": f"Continued {kind}",
            "abort": f"Aborted {kind}",
            "skip": "Skipped empty cherry-pick" if auto_skip else f"Skipped a {kind} step",
        }
        await self.mutate(
            f"{kind} {action}",
            kind,
            f"--{action}",
            success=success[action],
            prepare=validate,
            refresh_on_error=True,
        )

    # history extras -----------------------------------------------------------

    def request_checkout_commit(self, commit: Commit) -> None:
        self.confirm(
            f"Checkout '{commit.subject}' (detached HEAD)?",
            lambda: self.checkout_detached(commit.sha, label=commit.short_sha),
        )

    @work(exclusive=True, group="action")
    async def checkout_detached(self, sha: str, *, label: str) -> None:
        await self.mutate(
            "checkout", "switch", "--detach", sha, success=f"Detached HEAD at {label}"
        )

    def request_reword_commit(self, commit: Commit, *, external: bool = False) -> None:
        self.run_worker(self._reword_flow(commit, external), exclusive=True, group="action")

    async def _reword_flow(self, commit: Commit, external: bool = False) -> None:
        import shlex

        from lazysnake.git.commit_review import editor_command
        from lazysnake.rebase import checked_rebase_tip, commit_message, rebase_base
        from lazysnake.ui.commit_flow import edit_message
        from lazysnake.ui.modals import CommitScreen

        snapshot = self.snapshot
        try:
            base = await rebase_base(self.git, commit.sha)
            await checked_rebase_tip(self.git, base, {commit.sha: "reword"})
            message = await commit_message(self.git, commit.sha)
            command = await editor_command(self.git) if external else []
        except GitError as err:
            self._notify_error("read commit message", err)
            return

        def review(text: str) -> None:
            self.push_screen(
                CommitScreen(prefill=text, verb="Reword"),
                lambda msg: self.reword_commit(commit, msg, snapshot) if msg else None,
            )

        async def edit() -> None:
            text = await edit_message(self.commits_panel.app, command, message + "\n")
            if text and "\0" not in text and text != message:
                review(text)
            elif text is not None:
                self.notify("Empty, invalid or unchanged message. Reword cancelled.")

        if command:
            self.confirm(
                f"Edit the message of {commit.short_sha} with {shlex.join(command)}?\n"
                "Run only a trusted editor. Review the result before rewriting history.",
                lambda: self.run_worker(edit(), exclusive=True, group="commit-editor"),
            )
        else:
            review(message)

    @work(exclusive=True, group="action")
    async def reword_commit(
        self,
        commit: Commit,
        message: str,
        reviewed: RepoSnapshot | None = None,
    ) -> None:
        from lazysnake.rebase import rebase_base

        message = message.strip()
        if not message:
            return
        try:
            base = await rebase_base(self.git, commit.sha)
            await self._rebase_with_checkpoint(
                base, {commit.sha: "reword"}, message=message, reviewed=reviewed
            )
        except GitError as err:
            await self._rebase_failure("reword", err)
            return
        self.notify(f"Reworded {commit.short_sha}")
        await self._refreshed()

    @work(exclusive=True, group="action")
    async def fixup_commit(self, commit: Commit) -> None:
        await self.mutate(
            "fixup",
            "commit",
            "--fixup",
            commit.sha,
            success=f"Fixup commit created for {commit.short_sha}",
        )

    def request_reset(
        self,
        commit: Commit,
        *,
        destination: RepoSnapshot | None = None,
        tracking: UpstreamUpdate | None = None,
    ) -> None:
        from lazysnake.ui.reset import ResetScreen

        snapshot = destination or self.snapshot

        def choose(mode: ResetMode | None) -> None:
            if mode:
                self._review_history(commit, snapshot, mode.name, mode.effect, tracking)

        label = f"{tracking.target.name} ({commit.short_sha})" if tracking else commit.short_sha
        self.push_screen(ResetScreen(label), choose)

    def request_move_to_branch(self, commit: Commit | None = None) -> None:
        from lazysnake.ui.modals import MoveBranchScreen

        snapshot = self.snapshot
        screen = MoveBranchScreen(commit.sha if commit else None)
        self.push_screen(
            screen,
            lambda name: (
                self._review_move(snapshot, screen.first, name, screen.onto) if name else None
            ),
        )

    @work(exclusive=True, group="action")
    async def _review_move(
        self, snapshot: RepoSnapshot, first: str | None, name: str, onto: str
    ) -> None:
        from lazysnake.git.move_commits import MoveCommits

        try:
            async with self._git_lock:
                plan = await MoveCommits.review(
                    self.git, snapshot, name, first, self.config.log_limit, onto=onto
                )
        except GitError as err:
            self._notify_error("move commits", err)
            return
        placement = f"Switch to {name} at {plan.tip[:12]}."
        if plan.onto:
            placement = (
                f"Replay onto {plan.onto.name} ({plan.onto.sha[:12]}). Commit IDs may change."
            )
        self.confirm(
            f"Move {plan.count} commit(s) from {plan.source} to new branch {name}?\n"
            f"{placement} Move {plan.source} back to {plan.base[:12]}.\n"
            "Checked local remote-tracking refs only. No fetch or push.",
            lambda: self._move_commits(plan),
        )

    @work(exclusive=True, group="action")
    async def _move_commits(self, plan: MoveCommits) -> None:
        from lazysnake.git.move_commits import MovedBranches

        # A combined symbolic HEAD and current-tip update would double-lock HEAD.
        # First switch at the unchanged tip. The second step only moves the old ref.
        switched = await self.mutate(
            "create destination branch",
            "switch",
            "--no-track",
            "-c",
            plan.target,
            plan.tip,
            prepare=lambda: plan.check(self.git, switched=False),
            refresh_on_error=True,
        )
        replayed = None
        if switched and plan.onto:
            ok = await self.mutate(
                "replay moved commits",
                "-c",
                "rebase.updateRefs=false",
                "rebase",
                "--no-autostash",
                "--no-fork-point",
                "--no-rebase-merges",
                "--reapply-cherry-picks",
                "--empty=keep",
                "--onto",
                plan.onto.sha,
                plan.base,
                prepare=lambda: plan.check(self.git, switched=True),
                checkpoint=False,
                continuation=True,
                refresh_on_error=True,
                conflict_hint="Source unchanged. Finish or abort any paused replay.",
            )
            if not ok or not self.snapshot.oid:
                return
            replayed = self.snapshot.oid
        if switched:
            moved = await self.mutate(
                "move commits",
                "update-ref",
                "--no-deref",
                "-m",
                f"lazysnake: move commits to {plan.target}",
                "--stdin",
                input=plan.transaction(replayed),
                finish_move=MovedBranches(plan, replayed or plan.tip),
                checkpoint=False,
                continuation=True,
                prepare=lambda: plan.check(self.git, switched=True, replayed=replayed),
                success=f"Moved {plan.count} commit(s) to {plan.target}",
                refresh_on_error=True,
            )
            if not moved:
                self.notify(
                    f"Created {plan.target}. The source was not rewound. Check both branch tips.",
                    severity="warning",
                )

    def request_history_action(self, commit: Commit, mode: str) -> None:
        self._review_history(commit, self.snapshot, mode, "")

    @work(exclusive=True, group="action")
    async def _review_history(
        self,
        commit: Commit,
        snapshot: RepoSnapshot,
        mode: str,
        effect: str,
        tracking: UpstreamUpdate | None = None,
    ) -> None:
        from lazysnake.git.history_actions import HistoryAction

        try:
            async with self._git_lock:
                plan = await HistoryAction.review(self.git, snapshot, commit, mode)
                if tracking:
                    await tracking.check(self.git)
                    plan = replace(plan, tracking=tracking)
        except GitError as err:
            self._notify_error(mode, err)
            return
        if mode == "amend":
            prompt = f"Fold staged changes into {commit.short_sha}?"
        elif mode == "autosquash":
            prompt = f"Autosquash fixups from {commit.short_sha} through HEAD?"
        else:
            prompt = f"Reset {plan.branch} to {commit.short_sha} ({mode})?\n{effect}"
            if tracking:
                prompt += f"\nUpstream: {tracking.target.ref}"
        if plan.order:
            prompt += f"\nThis rewrites {len(plan.order)} commit(s) on {plan.branch}."
        if plan.incoming:
            self.confirm(
                f"Move {plan.branch} from {plan.tip[:12]} to {commit.short_sha}?\n"
                f"{plan.outgoing} commit(s) leave this history. {plan.incoming} enter it.\n"
                f"Continue to review the {plan.mode} reset?",
                lambda: self.confirm(prompt, lambda: self._apply_history(plan)),
            )
            return
        self.confirm(prompt, lambda: self._apply_history(plan))

    @work(exclusive=True, group="action")
    async def _apply_history(self, plan: HistoryAction) -> None:
        from lazysnake.rebase import rebase_with_ops

        async def verify() -> None:
            await plan.check(self.git)

        if not plan.order:
            await self.mutate(
                "reset",
                "reset",
                f"--{plan.mode}",
                "--no-recurse-submodules",
                plan.target.sha,
                "--",
                prepare=verify,
                refresh_on_error=True,
                success=f"Reset to {plan.target.short_sha} ({plan.mode})",
            )
            return
        made_fixup = False
        try:
            if plan.mode == "autosquash":
                await self.run_git(
                    "-c",
                    "rebase.updateRefs=false",
                    "rebase",
                    "-i",
                    "--autosquash",
                    "--no-rebase-merges",
                    "--no-autostash",
                    plan.base,
                    env_extra={"GIT_SEQUENCE_EDITOR": "true"},
                    timeout=300,
                    prepare=verify,
                )
            else:
                # One checkpoint covers both commands. Explicit SHA order
                # avoids Git matching another commit with the same subject.
                await self.run_git("commit", "--fixup", plan.target.sha, prepare=verify)
                made_fixup = True
                async with self._git_lock:
                    fixup = (await self.git.run("rev-parse", "--verify", "HEAD")).strip()

                    checkpoint = await self._continued_checkpoint()

                    async def verify_fixup() -> None:
                        await plan.check(self.git, fixup=fixup)

                    try:
                        await rebase_with_ops(
                            self.git,
                            plan.base,
                            {fixup: "fixup"},
                            order=[plan.target.sha, fixup, *plan.order[1:]],
                            prepare=verify_fixup,
                        )
                    finally:
                        await self._seal_checkpoint(checkpoint)
        except GitError as err:
            if made_fixup:
                self.notify(
                    "Fixup created. Undo (z) restores the original staged changes.", timeout=10
                )
            await self._rebase_failure(plan.mode, err)
            return
        self.notify(
            "Autosquash finished" if plan.mode == "autosquash" else "Amended selected commit"
        )
        await self._refreshed()

    @work(exclusive=True, group="action")
    async def move_commit(self, commit: Commit, direction: str) -> None:
        from lazysnake.rebase import rebase_base

        if direction not in ("move-up", "move-down"):
            raise ValueError(f"unknown move direction: {direction}")
        try:
            base = await rebase_base(self.git, commit.sha)
            if direction == "move-up" and base != "--root":
                base = await rebase_base(self.git, base)
            await self._rebase_with_checkpoint(base, {commit.sha: direction})
        except GitError as err:
            await self._rebase_failure(direction, err)
            return
        self.notify(f"Moved commit {'up' if direction == 'move-up' else 'down'}")
        await self._refreshed()

    # bisect ---------------------------------------------------------------

    @work(exclusive=True, group="action")
    async def bisect_mark(self, commit: Commit, verdict: str) -> None:
        if verdict not in ("good", "bad"):
            raise ValueError(f"unknown bisect verdict: {verdict}")
        if not self.snapshot.bisecting and verdict == "bad":
            args = ["bisect", "start", commit.sha]
        else:
            args = ["bisect", verdict, commit.sha]
        try:
            out = await self.run_git(*args)
        except GitError as err:
            self._notify_error(f"bisect {verdict}", err)
            return
        for line in out.splitlines():
            found_bad = line.startswith(("# first bad commit", f"{verdict} commit"))
            if found_bad or "is the first" in line:
                self.notify(line.strip(), timeout=10)
                break
        else:
            self.notify(f"Marked {commit.short_sha} {verdict}")
        await self._refreshed()

    # patch apply ---------------------------------------------------------

    async def _commit_patch(self, commit: Commit) -> str:
        raw, truncated = await self.git.run(
            "show",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--binary",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--pretty=format:",
            commit.sha,
            max_output_bytes=MAX_PATCH_BYTES,
        )
        if truncated:
            raise GitError(["show", commit.short_sha], 1, "", "Patch exceeds 8 MiB.")
        return raw

    @work(exclusive=True, group="action")
    async def apply_commit_patch(self, commit: Commit) -> None:
        try:
            raw = await self._commit_patch(commit)
        except GitError as err:
            self._notify_error("apply patch", err)
            return
        if not raw.strip():
            self.notify("That commit has no textual diff", severity="warning")
            return
        await self.mutate(
            "apply patch",
            "apply",
            input=raw,
            success=f"Applied patch of {commit.short_sha} to the worktree",
        )

    # rebase todo editor ------------------------------------------------------

    def request_todo_editor(self, commit: Commit) -> None:
        self.run_worker(self._todo_editor_flow(commit), exclusive=True, group="action")

    async def _todo_editor_flow(self, commit: Commit) -> None:
        from lazysnake.rebase import load_todo, rebase_base
        from lazysnake.ui.modals import RebaseTodoScreen

        try:
            base = await rebase_base(self.git, commit.sha)
            plan = await load_todo(self.git, base)
        except GitError as err:
            self._notify_error("log for todo", err)
            return
        if not any(entry.sha == commit.sha for entry in plan.entries):
            self.notify("Select a non-merge commit in the current history.", severity="warning")
            return
        self.push_screen(
            RebaseTodoScreen(plan),
            lambda result: self._run_todo(base, result) if result else None,
        )

    def _run_todo(self, base: str, result: RebaseTodoResult) -> None:
        self.run_worker(self._run_todo_worker(base, result), exclusive=True, group="action")

    async def _run_todo_worker(self, base: str, result: RebaseTodoResult) -> None:
        ops = {sha: verb for sha, verb in result.ops.items() if sha}
        try:
            await self._rebase_with_checkpoint(
                base, ops, message=result.message, order=result.order
            )
        except GitError as err:
            await self._rebase_failure("rebase", err)
            return
        self.notify("Rebase done")
        await self._refreshed()

    # patch copy mode ---------------------------------------------------------

    def _sync_commits_title(self) -> None:
        count = len(self.patch_range)
        self.commits_panel.patch_suffix = f"  ⎇ patch({count})" if count else ""
        self.commits_panel.set_marked({c.sha for c in self.patch_range})

    def toggle_cherry_pick(self, commit: Commit) -> None:
        """Keep explicit picks independent of hidden commits and range anchors."""
        self.patch_anchor = None
        chosen = {c.sha: c for c in self.patch_range}
        if commit.sha in chosen:
            del chosen[commit.sha]
        else:
            chosen[commit.sha] = commit
        # Displayed commits follow the graph even if marked in reverse order.
        # Keep earlier selections from other branches when changing views.
        visible = [chosen.pop(g.commit.sha) for g in self.graph if g.commit.sha in chosen]
        self.patch_range = visible + list(chosen.values())
        self._sync_commits_title()
        self.notify(f"Marked {len(self.patch_range)} commit(s). Review before cherry-picking.")

    @work(exclusive=True, group="commit-selection")
    async def select_branch_commits(self) -> None:
        snapshot = self.snapshot
        previous = self.patch_range
        try:
            selected = await branch_commits(self.git, snapshot, self.config.log_limit)
        except GitError as err:
            self._notify_error("select branch", err)
            return
        if previous is not self.patch_range or (self.snapshot.branch, self.snapshot.oid) != (
            snapshot.branch,
            snapshot.oid,
        ):
            self.notify("The branch or selection changed. Try again.", severity="warning")
            return
        if not selected:
            self.notify(f"No commits unique to {snapshot.branch}.")
            return
        self.patch_anchor = None
        self.patch_range = selected
        self._sync_commits_title()
        self.notify(f"Marked all {len(selected)} commit(s) unique to {snapshot.branch}.")

    def patch_mark(self, commit: Commit) -> None:
        """First mark sets the anchor; the second selects the range between."""
        if self.patch_anchor is None:
            self.patch_anchor = commit
            self.patch_range = [commit]
            self.notify(f"Patch anchor {commit.short_sha} — mark the other end next")
        else:
            commits = [row.commit for row in self.commits_panel.rows if not isinstance(row, str)]
            shas = [c.sha for c in commits]
            if self.patch_anchor.sha not in shas or commit.sha not in shas:
                self.notify(
                    "Marked commit left the log — clear (x) and re-mark",
                    severity="warning",
                )
                return
            i1 = shas.index(self.patch_anchor.sha)
            i2 = shas.index(commit.sha)
            lo, hi = sorted((i1, i2))
            self.patch_range = commits[lo : hi + 1]
            self.notify(
                f"Patch: {len(self.patch_range)} commit(s) — a apply · c cherry-pick · x clear"
            )
        self._sync_commits_title()

    def patch_clear(self) -> None:
        self.patch_anchor = None
        self.patch_range = []
        self._sync_commits_title()
        self.notify("Patch cleared")

    @work(exclusive=True, group="action")
    async def patch_apply(self) -> None:
        """Apply the marked range as patches onto the current worktree."""
        if not self.patch_range:
            self.notify("No patch marked — press m on a commit first", severity="warning")
            return
        applied = 0
        for commit in reversed(self.patch_range):  # oldest first
            try:
                raw = await self._commit_patch(commit)
                if raw.strip():
                    await self.run_git(
                        "apply", input=raw, checkpoint=applied == 0, continuation=applied > 0
                    )
                    applied += 1
            except GitError as err:
                self._notify_error("patch apply", err)
                self.notify(
                    f"Stopped after {applied}/{len(self.patch_range)}",
                    severity="error",
                    timeout=10,
                )
                await self._refreshed()
                return
        self.notify(f"Applied {applied} commit patch(es) to the worktree")
        await self._refreshed()

    def request_patch_cherry(self) -> None:
        from lazysnake.ui.commit_tools import PickListScreen

        if not self.patch_range:
            self.notify("Mark individual commits or a range first.", severity="warning")
            return
        snapshot = self.snapshot
        destination = f"{snapshot.branch} at {(snapshot.oid or 'unborn')[:12]}"

        def review(result: PickList | None) -> None:
            if result:
                self.confirm(
                    f"Cherry-pick {len(result.commits)} commit(s) onto {destination} as reviewed?",
                    lambda: self.patch_cherry(result.commits, snapshot),
                )

        self.push_screen(PickListScreen(self.patch_range, destination), review)

    @work(exclusive=True, group="action")
    async def patch_cherry(
        self, commits: tuple[Commit, ...] | None = None, expected: RepoSnapshot | None = None
    ) -> None:
        """Send the reviewed list to Git as one undoable sequencer operation."""
        if commits is None:
            commits = tuple(reversed(self.patch_range))
        if not commits:
            self.notify("Mark individual commits or a range first.", severity="warning")
            return
        destination = expected or self.snapshot
        chosen = tuple(commit.sha for commit in commits)

        async def prepare() -> None:
            await check_picks(self.git, destination, chosen)

        ok = await self.mutate(
            "cherry-pick range",
            "cherry-pick",
            "--stdin",
            input="".join(f"{sha}\n" for sha in chosen),
            prepare=prepare,
            refresh_on_error=True,
            conflict_hint=lambda: (
                "Conflicts? Resolve with o/t/b then press R" if self.snapshot.in_conflict else None
            ),
        )
        if ok:
            # mutate() already refreshed; split from mutate() to keep the
            # old notification order (clear notice, then cherry-pick count).
            self.patch_clear()
            self.notify(f"Cherry-picked {len(chosen)} commit(s)")
