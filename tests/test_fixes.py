"""Regression tests for the T5 audit-fix batch.

Covers: linked-worktree state detection, non-origin remotes, undo dedupe
and failure handling, render caps, custom-command logging, and the grep
no-match vs real-error distinction.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

import pytest
from textual.widgets import Input

import lazysnake.ui.actions.views as views_module
import lazysnake.ui.app as app_module
import lazysnake.ui.diff_render as diff_render_module
import lazysnake.ui.panels as panels_module
from lazysnake.config import Config, CustomCommand
from lazysnake.git.diff import FileDiff, Hunk, LineKind, PatchLine
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.diff_render import MAX_RENDER_LINES, render_file_diffs, render_untracked
from lazysnake.ui.modals import ConfirmScreen, GrepScreen, InputScreen, SubmodulesScreen
from lazysnake.ui.panels import BranchItem, CommitItem, DiffRow


def _log_text(widget) -> str:
    return "\n".join(strip.text for strip in widget.lines)


# ---------------------------------------------------------------- item 1


async def test_linked_worktree_merge_state_and_continue(repo) -> None:
    # A linked worktree: .git is a FILE pointing at the per-worktree git dir.
    wt = repo.root.parent / f"{repo.root.name}-t5-linked"
    repo.git("worktree", "add", str(wt), "-b", "linked")
    assert (wt / ".git").is_file()

    # Diverge both sides of README.md, then merge main inside the worktree.
    (wt / "README.md").write_text("their version\n")
    repo.git("-C", str(wt), "add", "-A")
    repo.git("-C", str(wt), "commit", "-m", "their change")
    repo.write("README.md", "our version\n")
    repo.commit_all("our change")
    repo.git("-C", str(wt), "merge", "--no-edit", "main", check=False)

    app = LazysnakeApp(Git(wt))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        # The status bar is driven by these flags ( StatusBar shows "MERGING").
        assert app.snapshot.merging
        assert app.snapshot.in_conflict

        # R must target the merge, not fall through to `rebase --continue`.
        calls: list[tuple[str, ...]] = []
        inner_run = app.git.run

        async def spy_run(*args, **kwargs):
            calls.append(args)
            return await inner_run(*args, **kwargs)

        app.git.run = spy_run  # type: ignore[method-assign]
        await app._sequencer_continue()
        assert ("merge", "--continue") in calls
        assert ("rebase", "--continue") not in calls


# ---------------------------------------------------------------- item 2


async def test_delete_remote_branch_on_non_origin_remote(remote_repo, tmp_path) -> None:
    mirror = tmp_path / "mirror.git"
    mirror.mkdir()
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(mirror)],
        check=True,
        capture_output=True,
        text=True,
    )
    remote_repo.git("remote", "add", "mirror", str(mirror))
    remote_repo.git("push", "mirror", "main")
    remote_repo.git("switch", "-c", "sentinel")
    remote_repo.write("s.txt", "s\n")
    remote_repo.commit_all("sentinel work")
    remote_repo.git("push", "-u", "mirror", "sentinel")
    remote_repo.git("switch", "main")

    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        doomed = next(
            child.branch
            for child in app.branches_panel.children
            if isinstance(child, BranchItem) and child.branch.name == "mirror/sentinel"
        )
        await app.delete_branch(doomed).wait()
        await pilot.pause()

    # The branch must be gone from mirror (by URL) and never have touched origin.
    assert "sentinel" not in remote_repo.git("ls-remote", "--heads", str(mirror))
    assert "sentinel" not in remote_repo.git("ls-remote", "--heads", "origin")


async def test_set_upstream_targets_sole_non_origin_remote(remote_repo, tmp_path) -> None:
    mirror = tmp_path / "only-remote.git"
    mirror.mkdir()
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(mirror)],
        check=True,
        capture_output=True,
        text=True,
    )
    remote_repo.git("remote", "remove", "origin")
    remote_repo.git("remote", "add", "mirror", str(mirror))
    remote_repo.git("push", "mirror", "main")

    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        main = next(b for b in app.branches if b.name == "main")
        await app.set_upstream(main).wait()
        await pilot.pause()

    upstream = remote_repo.git("rev-parse", "--abbrev-ref", "main@{upstream}").strip()
    assert upstream == "mirror/main"


async def test_push_set_upstream_targets_sole_non_origin_remote(remote_repo, tmp_path) -> None:
    mirror = tmp_path / "push-target.git"
    mirror.mkdir()
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(mirror)],
        check=True,
        capture_output=True,
        text=True,
    )
    remote_repo.git("remote", "remove", "origin")
    remote_repo.git("remote", "add", "mirror", str(mirror))

    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        assert app.snapshot.upstream is None
        code = await app.push(set_upstream=True).wait()
        await pilot.pause()
        assert code == 0

    upstream = remote_repo.git("rev-parse", "--abbrev-ref", "main@{upstream}").strip()
    assert upstream == "mirror/main"
    heads = remote_repo.git("ls-remote", "--heads", str(mirror))
    assert "main" in heads


# ---------------------------------------------------------------- item 3


async def test_undo_stack_dedupes_identical_state(repo) -> None:
    repo.write("a.txt", "a\n")
    repo.git("add", "-A")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()

        # Two consecutive actions whose starting state is identical: the
        # second checkpoint must dedupe by content (the chained snapshot
        # commit SHA always differs, so the old check never fired).
        await app.run_git("add", "--", "a.txt")
        assert len(app._undo_stack) == 1
        await app.run_git("add", "--", "a.txt")
        assert len(app._undo_stack) == 1


async def test_undo_failure_keeps_entry(repo, monkeypatch) -> None:
    repo.write("a.txt", "a\n")
    repo.git("add", "-A")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        await app.run_git("stash", "push")
        await pilot.pause()
        assert len(app._undo_stack) == 1

        async def exploding_restore(git, snap):
            raise GitError(["restore"], 128, "", "boom")

        monkeypatch.setattr(app_module, "restore", exploding_restore)
        await app.undo().wait()
        # The entry was pushed back instead of being lost, and nothing
        # was recorded as undone.
        assert len(app._undo_stack) == 1
        assert len(app._redo_stack) == 0
        assert len(app._recovery_snapshots) == 1


# ---------------------------------------------------------------- item 4


async def test_untracked_render_capped_and_responsive(repo) -> None:
    repo.write("big.txt", "".join(f"line {i}\n" for i in range(3000)))

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        started = time.monotonic()
        # set_files auto-highlights the first FileItem (big.txt).
        assert app.files_panel.selected_item is not None
        await app.refresh_main().wait()
        await pilot.pause()
        text = _log_text(app.main_view)
        assert "new file: big.txt" in text
        assert f"... ({3000 - MAX_RENDER_LINES} more lines" in text
        assert "line 1999" in text
        assert "line 2000" not in text
        assert len(text.splitlines()) <= MAX_RENDER_LINES + 3
        # Capped render keeps the loop responsive (would hang without the cap).
        assert time.monotonic() - started < 10


def test_render_file_diffs_caps_total_lines(monkeypatch) -> None:
    lines = [PatchLine(kind=LineKind.ADDITION, content=f"l{i}", new_no=i + 1) for i in range(3000)]
    hunk = Hunk(
        old_start=0,
        old_count=0,
        new_start=1,
        new_count=3000,
        raw_header="@@ -0,0 +1,3000 @@",
        lines=lines,
    )
    fd = FileDiff(old_path="b/big.txt", new_path="b/big.txt", is_new=True, hunks=[hunk])

    def must_render_incrementally(*args, **kwargs):
        pytest.fail("capped file diffs must not materialize a complete file or hunk")

    monkeypatch.setattr(diff_render_module, "render_file_diff", must_render_incrementally)
    plain = render_file_diffs([fd]).plain
    assert len(plain.splitlines()) <= MAX_RENDER_LINES + 1
    assert "more lines not shown" in plain
    assert "l2999" not in plain


async def test_diff_view_caps_rows_and_stages_only_a_visible_complete_line(
    repo, monkeypatch
) -> None:
    original: list[str] = []
    changed: list[str] = []
    for block in range(4):
        original.append(f"target-{block}\n")
        changed.append(f"changed-{block}\n")
        for line in range(10):
            shared = f"context-{block}-{line}\n"
            original.append(shared)
            changed.append(shared)
    repo.write("large.txt", "".join(original))
    repo.commit_all("seed separated hunks")
    repo.write("large.txt", "".join(changed))
    monkeypatch.setattr(panels_module, "MAX_DIFF_ROWS", 12, raising=False)
    monkeypatch.setattr(views_module, "MAX_DIFF_ROWS", 12, raising=False)

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        app.main_source = "files"
        await app.refresh_main().wait()
        await pilot.pause()

        rows = app.diff_view.page_rows
        assert len(rows) <= 12
        assert app.diff_view.current_fd is not None
        assert len(app.diff_view.current_fd.hunks) < 4
        addition_index = next(
            i
            for i, row in enumerate(rows)
            if isinstance(row, DiffRow)
            and row.line_index is not None
            and app.diff_view.current_fd.hunks[row.hunk_index].lines[row.line_index].content
            == "changed-0"
        )
        app.diff_view.index = addition_index
        await app.stage_from_diff("line").wait()
        await pilot.pause()

        staged = await app.git.run("diff", "--no-color", "--cached", "--", "large.txt")
        assert "+changed-0" in staged
        assert "+changed-1" not in staged


async def test_giant_tracked_diff_and_show_are_bounded_and_not_stageable(repo, monkeypatch) -> None:
    cap = 1024
    large_line = "changed-" + "x" * (2 * 1024 * 1024) + "\n"
    repo.write("large.txt", "base\n")
    repo.commit_all("seed large diff")
    repo.write("large.txt", large_line)
    monkeypatch.setattr(views_module, "MAX_DIFF_OUTPUT_BYTES", cap, raising=False)

    app = LazysnakeApp(Git(repo.root))
    real_run = app.git.run
    bounded_reads: list[tuple[tuple[str, ...], int, bool]] = []

    async def observe_bounded_run(*args, **kwargs):
        result = await real_run(*args, **kwargs)
        if kwargs.get("max_output_bytes") is not None:
            output, truncated = result
            bounded_reads.append((args, len(output.encode("utf-8", "surrogateescape")), truncated))
        return result

    monkeypatch.setattr(app.git, "run", observe_bounded_run)
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        app.main_source = "files"
        await app.refresh_main().wait()
        await pilot.pause()

        assert any(args[0] == "diff" and truncated for args, _, truncated in bounded_reads)
        assert all(size <= cap for _, size, _ in bounded_reads)
        assert "diff truncated" in _log_text(app.main_view).lower()
        assert app.diff_view.current_fd is None
        await app.stage_from_diff("line").wait()
        assert (await real_run("diff", "--cached", "--name-only")).strip() == ""

        repo.commit_all("commit giant line")
        app.main_source = "commits"
        await app.refresh_state(force=True).wait()
        await pilot.pause()
        latest = repo.git("rev-parse", "HEAD").strip()
        app.commits_panel.index = next(
            i
            for i, item in enumerate(app.commits_panel.children)
            if isinstance(item, CommitItem) and item.commit.sha == latest
        )
        await app.refresh_main().wait()
        await pilot.pause()
        assert "diff truncated" in _log_text(app.main_view).lower()

    assert any(args[0] == "show" and truncated for args, _, truncated in bounded_reads)
    assert all(size <= cap for _, size, _ in bounded_reads)


async def test_untracked_preview_retains_bounded_lines_and_counts_in_worker(
    repo, monkeypatch
) -> None:
    long_line_chars = 100_000
    total_lines = MAX_RENDER_LINES + 3
    repo.write("huge.txt", "x" * long_line_chars + "\n" + "short\n" * (total_lines - 1))
    observed: list[tuple[object, dict[str, object]]] = []
    real_render = views_module.render_untracked

    def observe_preview(path, lines, **kwargs):
        observed.append((lines, kwargs))
        return real_render(path, lines, **kwargs)

    monkeypatch.setattr(views_module, "render_untracked", observe_preview)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        app.main_source = "files"
        await app.refresh_main().wait()
        await pilot.pause()

    lines, options = observed[0]
    assert isinstance(lines, list)
    assert len(lines) == MAX_RENDER_LINES
    assert options["total_lines"] == total_lines
    assert len(lines[0]) <= 4096 + 32


def test_render_untracked_reports_true_total() -> None:
    text = render_untracked("f.txt", "a\nb\n").plain
    assert "@@ -0,0 +1,2 @@" in text
    assert "more lines" not in text


def test_render_cap_note_singular_and_plural() -> None:
    singular = render_untracked("one.txt", "x\n" * (MAX_RENDER_LINES + 1)).plain
    assert "(1 more line not shown)" in singular
    assert "1 more lines" not in singular
    plural = render_untracked("many.txt", "x\n" * (MAX_RENDER_LINES + 2)).plain
    assert "(2 more lines not shown)" in plural


# ---------------------------------------------------------------- item 5


async def test_poll_gated_under_any_modal(repo) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        # A modal the old four-class allowlist missed.
        await app.push_screen(SubmodulesScreen([]))
        calls: list[bool] = []
        app.refresh_state = lambda force=False: calls.append(force)  # type: ignore[method-assign]
        app._poll_status()
        assert calls == []

        await app.pop_screen()
        # A real interval tick can run during dismissal. Count just the
        # explicit synchronous poll once the main screen owns input again.
        calls.clear()
        app._poll_status()
        assert calls == [False]


async def test_custom_key_ignored_under_modal(repo, eventually, monkeypatch) -> None:
    marker = repo.root / "custom-ran.txt"
    custom = CustomCommand(key="!", command="echo ran>custom-ran.txt")
    config = Config(custom_commands=(custom,))
    app = LazysnakeApp(Git(repo.root), config=config)
    requests = []
    request = app.request_custom

    def record(command):
        requests.append(command)
        request(command)

    monkeypatch.setattr(app, "request_custom", record)
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        modal = ConfirmScreen("hold")
        await app.push_screen(modal)
        await pilot.press("!")
        assert app.screen is modal
        assert not requests
        assert not marker.exists()

        await app.pop_screen()
        await pilot.press("!")
        await eventually(lambda: marker.exists() and not app.workers)
        assert requests == [custom]
        assert marker.read_text().strip() == "ran"


# ---------------------------------------------------------------- items 6 + 9


async def test_custom_command_logs_once_with_real_outcome(repo) -> None:
    fail = CustomCommand(key="!", command="false")
    good = CustomCommand(key="Y", command="true")
    app = LazysnakeApp(Git(repo.root), config=Config(custom_commands=(fail, good)))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()

        await app.run_custom(fail).wait()
        await pilot.pause()
        log = _log_text(app.command_log)
        assert log.count("$ false") == 1  # logged once, not twice
        assert "✗ $ false" in log
        assert "✓ $ false" not in log

        await app.run_custom(good).wait()
        await pilot.pause()
        log = _log_text(app.command_log)
        assert "✓ $ true" in log


@pytest.mark.skipif(
    os.name != "posix" or not Path("/proc/self/stat").exists(),
    reason="requires POSIX shell process groups and Linux /proc",
)
async def test_custom_command_timeout_kills_child_after_shell_exits(repo, monkeypatch) -> None:
    monkeypatch.setattr(app_module, "CUSTOM_COMMAND_TIMEOUT", 0.5)
    slow = CustomCommand(
        key="Z",
        command="sleep 30 & echo $! > descendant.pid; exit 0",
    )
    app = LazysnakeApp(Git(repo.root), config=Config(custom_commands=(slow,)))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        started = time.monotonic()
        await app.run_custom(slow).wait()
        elapsed = time.monotonic() - started
        # If the child were not killed+reaped, proc.wait() would block ~5s.
        assert elapsed < 3
        log = _log_text(app.command_log)
        assert "✗ $ sleep 30 & echo" in log
        assert "timed out" in log
        # The shell leader has exited while its background child holds the
        # pipes open. A zombie is no longer running; do not assume PID 1
        # reaps it immediately in containers.
        pid_file = repo.root / "descendant.pid"
        deadline = time.monotonic() + 2
        while not pid_file.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        pid = int(pid_file.read_text().strip())
        while time.monotonic() < deadline:
            try:
                stat = Path(f"/proc/{pid}/stat").read_text()
            except ProcessLookupError:
                break
            except FileNotFoundError:
                break
            if stat.rsplit(")", 1)[1].strip().split()[0] == "Z":
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError(f"descendant {pid} survived the timeout kill")


async def test_custom_command_cleanup_bounds_pipes_that_never_eof(repo, monkeypatch) -> None:
    import lazysnake.git.runner as runner_module

    release = asyncio.Event()

    class NeverEOF:
        async def read(self, _size: int) -> bytes:
            await release.wait()
            return b""

    class FakeTransport:
        closed = False

        def close(self) -> None:
            self.closed = True
            release.set()

    class FakeProcess:
        pid = None
        returncode = None
        stdout = NeverEOF()
        stderr = NeverEOF()

        def __init__(self) -> None:
            self._transport = FakeTransport()
            self.communicate_calls = 0
            self.killed = False

        def kill(self) -> None:
            self.killed = True
            self.returncode = -9

        async def communicate(self):
            self.communicate_calls += 1
            if self.communicate_calls == 1:
                await asyncio.Event().wait()
            await release.wait()
            return b"", b""

        async def wait(self) -> int:
            return self.returncode or 0

    process = FakeProcess()

    async def spawn(*args, **kwargs):
        return process

    monkeypatch.setattr(app_module, "CUSTOM_COMMAND_TIMEOUT", 0.01)
    monkeypatch.setattr(app_module.asyncio, "create_subprocess_shell", spawn)
    monkeypatch.setattr(runner_module, "_CLEANUP_TIMEOUT", 0.02, raising=False)
    monkeypatch.setattr(runner_module, "_kill_process_group", lambda proc: proc.kill())
    app = LazysnakeApp(Git(repo.root))

    async def release_later() -> None:
        await asyncio.sleep(0.2)
        release.set()

    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        release_task = asyncio.create_task(release_later())
        started = time.monotonic()
        await app.run_custom(CustomCommand(key="X", command="sleep 30")).wait()
        elapsed = time.monotonic() - started
        release_task.cancel()
        await asyncio.gather(release_task, return_exceptions=True)

    assert elapsed < 0.12
    assert process.killed
    assert process._transport.closed


# ---------------------------------------------------------------- item 7


async def test_grep_no_match_vs_real_error(repo) -> None:
    repo.write("f.txt", "hello world\n")
    repo.commit_all("seed")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        notes: list[str] = []
        inner_notify = app.notify

        def spy_notify(message="", **kwargs):
            notes.append(str(message))
            return inner_notify(message, **kwargs)

        app.notify = spy_notify  # type: ignore[method-assign]

        # Exit 1: genuinely no matches → friendly notice, no screen.
        await app._grep_flow("zzz-no-such-thing")
        await pilot.pause()
        assert any("No matches" in n for n in notes)
        assert not isinstance(app.screen, GrepScreen)

        # Any other non-zero code: a real failure, reported as an error.
        async def broken_stream(*args, **kwargs):
            return 128, "fatal: unable to read"

        app.git.run_streaming = broken_stream  # type: ignore[method-assign]
        notes.clear()
        await app._grep_flow("hello")
        await pilot.pause()
        assert any("grep failed" in n for n in notes)
        assert not isinstance(app.screen, GrepScreen)

        # run_streaming *raising* GitError (e.g. the runner's timeout):
        # an error toast, never "No matches" and never an escaping
        # worker exception.
        async def exploding_stream(*args, **kwargs):
            raise GitError(["grep", "-n"], -1, "", "timed out after 60.0s")

        app.git.run_streaming = exploding_stream  # type: ignore[method-assign]
        notes.clear()
        await app._grep_flow("hello")
        await pilot.pause()
        assert any("grep failed" in n for n in notes)
        assert not any("No matches" in n for n in notes)
        assert not isinstance(app.screen, GrepScreen)


# ---------------------------------------------------------------- T7 round 1


async def test_filter_key_opens_prefilled_input_screen(repo) -> None:
    """Regression: `/` used to crash with TypeError — request_filter passed
    a `prefill` kwarg InputScreen did not accept. The screen must open with
    the active filter preloaded into the input (empty when no filter)."""
    repo.write("alpha.txt", "a\n")
    repo.write("beta.txt", "b\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()

        # Files panel, no filter yet: empty prefill, not a crash.
        app.files_panel.focus()
        await pilot.press("/")
        await pilot.pause()
        assert isinstance(app.screen, InputScreen)
        assert app.screen.query_one("#input-field", Input).value == ""
        await pilot.press("escape")
        await pilot.pause()

        # Round-trip: with an active filter, `/` preloads it.
        app.set_filter("files", "alpha")
        app.files_panel.focus()
        await pilot.press("/")
        await pilot.pause()
        assert isinstance(app.screen, InputScreen)
        assert app.screen.query_one("#input-field", Input).value == "alpha"
        await pilot.press("escape")
        await pilot.pause()

        # Commits panel flows through the same screen with its own filter.
        app.commits_panel.focus()
        await pilot.press("/")
        await pilot.pause()
        assert isinstance(app.screen, InputScreen)
        assert app.screen.query_one("#input-field", Input).value == ""


# ------------------------------------------------------- CI stability fixes


async def test_poll_skips_while_refresh_in_flight(repo) -> None:
    """The poll timer must not cancel a running refresh (exclusive group);
    on slow CI machines that killed live actions with WorkerCancelled."""
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        calls: list[bool] = []
        app.refresh_state = lambda force=False: calls.append(force)  # type: ignore[method-assign]
        app._refresh_running = True
        app._poll_status()
        assert calls == []  # refresh busy: this tick is skipped
        app._refresh_running = False
        app._poll_status()
        assert calls == [False]  # idle: poll refreshes again


async def test_refreshed_swallows_superseded_refresh(repo) -> None:
    """_refreshed treats WorkerCancelled as success: a newer refresh
    (poll or newer action) supersedes the awaited one and lands the same
    state — the action worker must not die with WorkerFailed."""
    from textual.worker import WorkerCancelled

    app = LazysnakeApp(Git(repo.root))

    class _CancelledWorker:
        async def wait(self) -> None:
            raise WorkerCancelled("superseded")

    def fake_refresh(force: bool = True) -> _CancelledWorker:
        return _CancelledWorker()

    app.refresh_state = fake_refresh  # type: ignore[method-assign]
    await app._refreshed()  # must not raise


# --------------------------------------------------- git serialization lock


async def test_poll_storm_never_blocks_or_corrupts_actions(repo) -> None:
    """A 20x-faster poll timer overlapping rapid mutations must never
    cancel an action worker nor block a checkpoint with index.lock.

    This is the regression test for the whole CI-storm class: git's index
    allows one writer, `git status` (poll) and write-tree (checkpoint)
    both write it, and only the app-wide git lock keeps them apart.
    """
    config = Config(poll_seconds=0.05)  # direct ctor skips the 0.5s clamp
    app = LazysnakeApp(Git(repo.root), config=config)
    async with app.run_test():
        await app.refresh_state().wait()

        repo.write("storm.txt", "one\n")
        await app.stash_push().wait()  # .wait() raises on WorkerCancelled
        await app.create_branch("storm/x").wait()
        repo.write("storm.txt", "two\n")
        await app.stash_push().wait()
        await app.checkout_branch(next(b for b in app.branches if b.name == "main")).wait()
        repo.write("storm.txt", "three\n")
        await app.stash_push().wait()
        await app.undo().wait()

        log = "\n".join(line.text for line in app.command_log.lines)
        assert "snapshot failed" not in log, log
        assert "index.lock" not in log, log
        # Storm survived: stashes happened and undo worked (exact stash
        # bookkeeping is test_snapshot_undo's territory).
        stash_list = (await app.git.run("stash", "list")).strip()
        assert "stash@" in stash_list


@pytest.mark.parametrize(
    "tail",
    [
        b"",
        b"\n",
        b"last",
        b"last\r",
        b"a\r\nb\rc",
        # pytest exports the case ID in PYTEST_CURRENT_TEST, which has a size limit on Windows.
        pytest.param(b"x" * 131072, id="128-KiB-line"),
    ],
)
def test_untracked_line_count_beyond_retained_rows(tmp_path, tail):
    from threading import Event

    path = tmp_path / "lines"
    path.write_bytes(b"kept\n" * MAX_RENDER_LINES + tail)
    lines, total = views_module._read_untracked_preview(tmp_path, path.name, Event())
    assert lines == ["kept"] * MAX_RENDER_LINES
    assert total == MAX_RENDER_LINES + len(tail.splitlines())


@pytest.mark.parametrize("width", [4095, 4096, 4097, 150000])
@pytest.mark.parametrize("tail", ["", "\r\nlast\rfinal\n"])
def test_untracked_line_split_between_chunks(tmp_path, width, tail):
    from threading import Event

    # Universal newline decoding leaves exactly half a retained line in
    # the first 64 KiB of text. The next read must carry its prefix.
    path = tmp_path / "split"
    start = "p" * (65536 - 2048 - 1)
    body = "界" * width
    path.write_bytes((start + "\r\n" + body + tail).encode())
    lines, total = views_module._read_untracked_preview(tmp_path, path.name, Event())
    notice = " ... [line truncated]"
    expected = [start[:4096] + notice, body[:4096] + (notice if width > 4096 else "")]
    if tail:
        expected.extend(["last", "final"])
    assert lines == expected
    assert total == len(expected)


def test_cancelled_untracked_preview_stops_before_reading_another_chunk(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from threading import Event
    from types import SimpleNamespace

    path = tmp_path / "cancel"
    path.write_bytes(b"x" * (256 * 1024))
    stop = Event()
    open_file = type(path).open

    @contextmanager
    def observe(file, *args, **kwargs):
        with open_file(file, *args, **kwargs) as stream:

            def read(size):
                assert 0 < size <= 64 * 1024 and not stop.is_set()
                chunk = stream.read(size)
                stop.set()
                return chunk

            yield SimpleNamespace(read=read)

    monkeypatch.setattr(type(path), "open", observe)
    views_module._read_untracked_preview(tmp_path, path.name, stop)
    assert stop.is_set()


async def test_navigation_signals_cancelled_untracked_scan(repo, eventually, monkeypatch):
    from threading import Event

    repo.write("a", "first\n")
    repo.write("b", "destination\n")
    started, stopped = Event(), Event()
    original = views_module._read_untracked_preview

    def scan(root, name, stop):
        if name == "a":
            started.set()
            if stop.wait(15):
                stopped.set()
            return ["obsolete"], 1
        return original(root, name, stop)

    monkeypatch.setattr(views_module, "_read_untracked_preview", scan)
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        await eventually(started.is_set)
        await pilot.press("j")
        await eventually(stopped.is_set)
        await eventually(lambda: "destination" in _log_text(app.main_view))
        assert "obsolete" not in _log_text(app.main_view)


async def test_preformatted_preview_preserves_cells_styles_and_scroll_width(repo, eventually):
    from rich.text import Text

    repo.write("new", "preview\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(80, 24)):
        view = app.main_view
        await eventually(lambda: view.display and "preview" in _log_text(view) and not app.workers)
        text = Text()
        for index in range(80):
            text.append(f"{index}\t界 Ω ", style="dim")
            text.append("wide " * 35 + "\n\n", style="bold red")
        text.append("last", style="cyan")
        from textual.widgets import RichLog

        reference = RichLog(wrap=False, auto_scroll=False)
        await app.screen.mount(reference)
        await app.wait_for_refresh()
        reference.write(text.copy())
        await eventually(lambda: reference.lines)
        expected = [(row.text, row.cell_length, list(row)) for row in reference.lines]
        size = reference.virtual_size
        await reference.remove()
        view.show(text)
        assert view.virtual_size == size
        assert [(row.text, row.cell_length, list(row)) for row in view.lines] == expected
        assert size.width > view.size.width


def test_untracked_controls_are_printable_with_numbered_tabs():
    preview = render_untracked("a\nb", ["x\x1b[31m\0", "a\tend", "界\tend"], total_lines=3)
    assert preview.plain.splitlines() == [
        r"new file: a\nb",
        "@@ -0,0 +1,3 @@",
        r"         1 +x\x1b[31m\x00",
        "         2 +a   end",
        "         3 +界  end",
    ]


async def test_preview_scroll_reveals_last_row_and_clears_previous_styling(repo, eventually):
    from rich.style import Style

    repo.write("a", "short\n" * 150 + "last line\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(80, 24)) as pilot:
        view = app.main_view
        await eventually(lambda: view.max_scroll_y > 100 and not app.workers)
        await pilot.press("enter", "end")
        await eventually(lambda: view.scroll_y == view.max_scroll_y)
        await app.wait_for_refresh()
        assert any("last line" in row.text for row in app.screen._compositor.render_strips())
        view.show(diff_render_module.render_message("another preview"))
        await eventually(lambda: view.scroll_y == 0)
        assert next(iter(view.lines[0])).style == Style.parse(diff_render_module.NOTE)


async def test_preview_skips_replaced_parent_after_status(repo, tmp_path_factory, eventually):
    repo.write("a", "first file\n")
    repo.write("b/file", "inside\n")
    outside = tmp_path_factory.mktemp("elsewhere")
    (outside / "file").write_bytes(b"unrelated content\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        await eventually(lambda: "first file" in _log_text(app.main_view) and not app.workers)
        folder = repo.root / "b"
        folder.rename(repo.root / "moved")
        try:
            folder.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("Directory symlinks unavailable")
        await pilot.press("j")
        await eventually(lambda: "new file: b/file" in _log_text(app.main_view))
        assert "unrelated content" not in _log_text(app.main_view)
        assert "parent directory changed" in _log_text(app.main_view)


def test_preview_accepts_linked_checkout_and_shows_leaf_link_only(tmp_path):
    from threading import Event

    root = tmp_path / "repo"
    root.mkdir()
    (root / "file").write_bytes(b"local\n")
    other = tmp_path / "outside"
    other.write_bytes(b"unrelated\n")
    checkout = tmp_path / "checkout"
    try:
        checkout.symlink_to(root, target_is_directory=True)
        (root / "link").symlink_to(other)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable")
    read = views_module._read_untracked_preview
    assert read(checkout, "file", Event()) == (["local"], 1)
    assert read(checkout, "link", Event()) == ([f"→ {(root / 'link').readlink()}"], 1)
    for invalid in ("", "../outside", str(other)):
        assert read(checkout, invalid, Event()) == (["(unsafe path)"], 1)


async def test_untracked_formatting_yields_to_navigation(repo, monkeypatch, eventually):
    from threading import Event, get_ident

    owner = get_ident()
    entered, cancelled = Event(), Event()
    initial = views_module.render_untracked
    calls = []

    def delayed(name, lines, **options):
        if name == "a":
            calls.append(get_ident())
            entered.set()
            if get_ident() != owner and options["stop"].wait(15):
                cancelled.set()
        return initial(name, lines, **options)

    monkeypatch.setattr(views_module, "render_untracked", delayed)
    repo.write("a", "bulk\n" * 1000)
    repo.write("b", "next 界\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        await eventually(entered.is_set)
        assert owner not in calls
        await pilot.press("j")
        await eventually(cancelled.is_set)
        await eventually(lambda: "next 界" in _log_text(app.main_view))
        assert "bulk" not in _log_text(app.main_view)


@pytest.mark.parametrize(
    ("name", "lines", "total"),
    [
        ("title" * 20, [], 0),
        ("x", ["界" * 41 + "\twide", "\t" * 20, "a\t\tb\t"], 3),
        ("x", [""] * MAX_RENDER_LINES, MAX_RENDER_LINES + 20),
    ],
)
def test_untracked_worker_width_includes_tabs_title_and_omission_notice(name, lines, total):
    from rich.cells import cell_len

    preview = render_untracked(name, lines, total_lines=total)
    assert preview.width == max(map(cell_len, preview.plain.splitlines()))
    assert "\t" not in preview.plain


def test_untracked_formatting_stops_between_retained_lines(monkeypatch):
    from threading import Event

    stop = Event()
    seen = []
    original = diff_render_module._display_line

    def interrupt(line):
        seen.append(line)
        if line == "first":
            stop.set()
        return original(line)

    monkeypatch.setattr(diff_render_module, "_display_line", interrupt)
    preview = render_untracked("name", ["first", "obsolete"], stop=stop)
    assert seen == ["name", "first"]
    assert not preview.rows


def test_untracked_scroll_retains_numbers_width_and_escaped_controls():
    from rich.cells import cell_len
    from rich.style import Style

    lines = [f"{i}\tdata" for i in range(1, MAX_RENDER_LINES + 1)]
    lines[999] = "before\t\x1b[31m\x00after"
    lines[-1] = "界" * 20 + "\tend"
    preview = render_untracked("new", lines, total_lines=len(lines) + 1)
    for no in (MAX_RENDER_LINES, 10, 1, 999, 1000):
        number, addition = preview[no + 1]
        assert number.text == f"      {no:4} "
        assert number.style == Style.parse("dim")
        assert addition.style == Style.parse(diff_render_module.ADD)
        assert "\t" not in addition.text
    assert preview[1001][1].text == r"+before      \x1b[31m\x00after"
    assert preview[-3] == preview[MAX_RENDER_LINES + 1]
    assert preview[-2][0].text == "... (1 more line not shown)"
    assert preview[-1] == []
    assert preview.width == max(map(cell_len, preview.plain.splitlines()))


@pytest.mark.parametrize(
    "line",
    ["名前\t値\t", "a\t\t界\tend", "👩\t表\t\t\t", "e\u0301\t⚙️\t12345678\tnext", "界\t" * 35],
)
def test_untracked_unicode_tabs_match_rich_cell_stops(line):
    from rich.text import Text

    expected = Text(f"         1 +{line}")
    expected.expand_tabs()
    assert render_untracked("name", [line]).plain.splitlines()[2] == expected.plain
