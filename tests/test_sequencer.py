"""Continue, abort or skip only the paused operation the user reviewed."""

from __future__ import annotations

import pytest

from lazysnake.git.runner import Git
from lazysnake.git.sequencer import active_sequencer
from lazysnake.ui.actions.application import ApplicationMenu
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen


def _conflict(repo, kind: str) -> str:
    if kind == "revert":
        repo.write("README.md", "introduced\n")
        repo.commit_all("introduced")
        args = ["revert", "--no-edit", "HEAD~1"]
    else:
        repo.git("switch", "-c", "other")
        repo.write("README.md", "incoming\n")
        repo.commit_all("incoming")
        repo.git("switch", "main")
        args = [kind, "other"]
    repo.write("README.md", "local\n")
    repo.commit_all("local")
    start = repo.git("rev-parse", "HEAD").strip()
    repo.git(*args, check=False)
    assert repo.git("ls-files", "-u")
    return start


async def test_merge_menu_omits_skip_and_checks_the_selected_operation(repo, eventually):
    _conflict(repo, "merge")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.merging)
        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, ApplicationMenu))
        assert [item.key for item in app.screen.choices] == ["c", "a"]
        repo.git("merge", "--abort")
        repo.git("cherry-pick", "other", check=False)
        await pilot.press("a")
        await eventually(lambda: app.screen is app.default_screen)
        await app.workers.wait_for_complete()
        assert app.screen is app.default_screen
        assert await active_sequencer(app.git) == "cherry-pick"
        assert not app._undo_stack
        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, ApplicationMenu))
        await pilot.press("s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Skip this cherry-pick" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: not app.snapshot.in_conflict)
        assert await active_sequencer(app.git) is None


async def test_merge_menu_continues_the_resolved_operation(repo, eventually):
    _conflict(repo, "merge")
    repo.write("README.md", "result\n")
    repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.merging)
        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, ApplicationMenu))
        await pilot.press("enter")
        await eventually(lambda: not app.snapshot.merging)
        assert repo.git("show", "HEAD:README.md") == "result\n"
        assert len(repo.git("show", "-s", "--format=%P").split()) == 2


async def test_undo_finished_rebase_then_resume_again(repo, eventually):
    original = _conflict(repo, "rebase")
    repo.write("README.md", "final resolution\n")
    repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.rebasing)
        await pilot.press("R")
        await eventually(lambda: not app.snapshot.rebasing)
        assert repo.git("rev-parse", "refs/heads/main").strip() != original
        await app.undo().wait()
        await eventually(lambda: app.snapshot.rebasing)
        assert repo.git("rev-parse", "refs/heads/main").strip() == original
        await pilot.press("R")
        await eventually(lambda: not app.snapshot.rebasing)
        assert repo.git("branch", "--show-current").strip() == "main"
        assert repo.git("show", "main:README.md") == "final resolution\n"


async def test_external_bisect_updates_unchanged_status(repo, eventually):
    repo.git("commit", "--allow-empty", "-m", "next")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.commits) == 2)
        assert not app.snapshot.bisecting
        repo.git("bisect", "start", "HEAD")
        await app.refresh_state(force=False).wait()
        assert app.snapshot.bisecting
        repo.git("bisect", "reset")
        await app.refresh_state(force=False).wait()
        assert not app.snapshot.bisecting


@pytest.mark.parametrize("kind", ["merge", "cherry-pick", "rebase", "revert"])
async def test_abort_confirms_the_actual_operation(repo, kind, eventually) -> None:
    original = _conflict(repo, kind)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        assert await active_sequencer(app.git) == kind
        if kind == "merge":
            await app.action_sequencer_skip().wait()
            assert app.screen is app.default_screen
        await pilot.press("K")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert kind in app.screen.prompt
        await pilot.press("n")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
        assert repo.git("ls-files", "-u")
        await pilot.press("K")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: not app.snapshot.in_conflict)
        assert await active_sequencer(app.git) is None
        assert repo.git("rev-parse", "HEAD").strip() == original
        assert (repo.root / "README.md").read_text() == "local\n"


@pytest.mark.parametrize("kind", ["cherry-pick", "rebase", "revert"])
async def test_confirm_skip_and_undo(repo, kind, eventually) -> None:
    _conflict(repo, kind)
    original = repo.git("ls-files", "-u", "-z")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("ctrl+s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert f"Skip this {kind}" in app.screen.prompt
        assert repo.git("ls-files", "-u", "-z") == original
        await pilot.press("y")
        await eventually(lambda: not app.snapshot.in_conflict)
        assert await active_sequencer(app.git) is None
        await app.undo().wait()
        assert await active_sequencer(app.git) == kind
        assert repo.git("ls-files", "-u", "-z") == original


async def test_revert_continue_in_linked_worktree(repo, eventually) -> None:
    repo.write("README.md", "introduced\n")
    repo.commit_all("introduced")
    repo.write("README.md", "later\n")
    repo.commit_all("later")
    linked = repo.root.with_name(repo.root.name + "-linked")
    repo.git("worktree", "add", "-b", "linked", str(linked))
    repo.git("-C", str(linked), "revert", "--no-edit", "HEAD~1", check=False)
    app = LazysnakeApp(Git(linked))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.reverting)
        assert await active_sequencer(Git(repo.root)) is None
        await app.resolve_conflict(app.snapshot.conflict_files[0], "theirs").wait()
        await pilot.press("R")
        await eventually(lambda: not app.snapshot.reverting)
        assert await active_sequencer(app.git) is None
        assert (linked / "README.md").read_text() == "initial\n"
        assert (repo.root / "README.md").read_text() == "later\n"


async def test_manual_commit_leaves_the_next_pick_to_continue(repo) -> None:
    repo.git("switch", "-c", "other")
    repo.write("README.md", "incoming\n")
    repo.commit_all("incoming")
    repo.write("second.txt", "second\n")
    repo.commit_all("second")
    repo.git("switch", "main")
    repo.write("README.md", "local\n")
    repo.commit_all("local")
    repo.git("cherry-pick", "other~1", "other", check=False)
    repo.write("README.md", "resolved\n")
    repo.commit_all("resolved manually")
    app = LazysnakeApp(Git(repo.root))
    assert not (await app.git.state_file("CHERRY_PICK_HEAD")).exists()
    assert await active_sequencer(app.git) == "cherry-pick"
    async with app.run_test():
        await app._sequencer_continue()
        assert await active_sequencer(app.git) is None
        assert (repo.root / "second.txt").read_text() == "second\n"


async def test_stale_abort_never_targets_another_pick(repo, eventually) -> None:
    repo.git("switch", "-c", "replacement")
    repo.write("README.md", "replacement\n")
    repo.commit_all("replacement")
    repo.git("switch", "main")
    _conflict(repo, "cherry-pick")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("K")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("cherry-pick", "--abort")
        repo.git("cherry-pick", "replacement", check=False)
        await pilot.press("y")
        await eventually(
            lambda: any("Operation changed" in row.text for row in app.command_log.lines)
        )
        assert repo.git("rev-parse", "CHERRY_PICK_HEAD") == repo.git("rev-parse", "replacement")
        assert repo.git("ls-files", "-u")


async def test_patch_and_interactive_rebase_own_index_lock(repo, monkeypatch) -> None:
    repo.write("README.md", "new\n")
    repo.commit_all("new")
    repo.write("one", "1\n")
    repo.commit_all("one")
    repo.write("two", "2\n")
    repo.commit_all("two")
    app = LazysnakeApp(Git(repo.root))
    events = []
    checkpoint = app._checkpoint
    run = app.git.run

    async def checked_checkpoint():
        assert app._git_lock.locked()
        events.append("snapshot")
        return await checkpoint()

    async def checked_run(*args, **kwargs):
        if args[0] in ("apply", "rebase"):
            assert app._git_lock.locked()
            events.append(args[0])
        return await run(*args, **kwargs)

    monkeypatch.setattr(app, "_checkpoint", checked_checkpoint)
    monkeypatch.setattr(app.git, "run", checked_run)
    async with app.run_test():
        await app._refreshed()
        await app.reword_commit(app.commits[0], "reworded").wait()
        assert repo.git("log", "-1", "--format=%s").strip() == "reworded"
        app.patch_range = app.commits[:2]
        repo.git("switch", "-c", "target", "HEAD~2")
        await app.patch_apply().wait()
        assert events == ["snapshot", "rebase", "snapshot", "apply", "apply"]
        assert (repo.root / "two").read_text() == "2\n"
