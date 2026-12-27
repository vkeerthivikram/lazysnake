"""Move an unpublished suffix onto a different base without losing the source."""

import pytest
from textual.widgets import Input

from lazysnake.git.move_commits import MoveCommits
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen, MoveBranchScreen


def diverge(repo, *, conflict=False):
    root = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "-c", "topic")
    repo.write("topic-only", "first\n")
    repo.commit_all("topic one")
    repo.write("last", "second\n")
    repo.commit_all("topic two")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    repo.write("last" if conflict else "main-only", "base\n")
    repo.commit_all("base work")
    base = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "topic")
    return root, tip, base


async def review(pilot, app, eventually, *, all_commits=True):
    await app._refreshed()
    await pilot.press("3", "alt+m")
    await eventually(lambda: isinstance(app.screen, MoveBranchScreen))
    if all_commits:
        await pilot.press("ctrl+g")
    await pilot.press(*"save", "ctrl+b")
    await eventually(lambda: type(app.screen) is InputScreen)
    app.screen.query_one(Input).value = "main"
    await pilot.press("enter")
    await eventually(lambda: isinstance(app.screen, MoveBranchScreen))
    assert app.screen.query_one(Input).value == "save"
    await pilot.press("enter")
    await eventually(lambda: isinstance(app.screen, ConfirmScreen))
    assert f"Move {2 if all_commits else 1} commit(s)" in app.screen.prompt
    assert "Replay onto main" in app.screen.prompt


@pytest.mark.parametrize("all_commits", [True, False])
async def test_choose_main_and_preserve_source_until_replay(repo, eventually, all_commits):
    root, tip, base = diverge(repo)
    repo.git("config", "rebase.updateRefs", "true")
    repo.git("branch", "pinned", root)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await review(pilot, app, eventually, all_commits=all_commits)
        await pilot.press("y")
        await eventually(lambda: app.snapshot.branch == "save" and not app.workers)
        count = 2 if all_commits else 1
        assert repo.git("rev-parse", f"HEAD~{count}").strip() == base
        assert (
            repo.git("rev-parse", "topic").strip()
            == repo.git("rev-parse", f"{tip}~{count}").strip()
        )
        assert repo.git("rev-parse", "pinned").strip() == root
        assert repo.git("rev-parse", "main").strip() == base
        assert (repo.root / "topic-only").exists() == all_commits
        assert (repo.root / "last").read_bytes() == b"second\n"
        assert (repo.root / "main-only").read_bytes() == b"base\n"
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        assert app.snapshot.branch == "topic"
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert not (repo.root / "main-only").exists()
        assert repo.git("status", "--short") == ""
        await app.redo().wait()
        assert app.snapshot.branch == "save"
        assert (
            repo.git("rev-parse", "topic").strip()
            == repo.git("rev-parse", f"{tip}~{count}").strip()
        )
        assert repo.git("rev-parse", f"HEAD~{count}").strip() == base
        repo.git("update-ref", "refs/heads/topic", base)
        await app.undo().wait()
        assert app.snapshot.branch == "save"
        assert repo.git("rev-parse", "topic").strip() == base


async def test_conflict_at_second_pick_leaves_source_and_can_undo(repo, eventually):
    _, tip, base = diverge(repo, conflict=True)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await review(pilot, app, eventually)
        await pilot.press("y")
        await eventually(lambda: app.snapshot.rebasing and not app.workers)
        assert repo.git("rev-parse", "topic").strip() == tip
        assert repo.git("rev-parse", "HEAD^").strip() == base
        assert repo.git("ls-files", "-u")
        await app.undo().wait()
        assert not app.snapshot.rebasing
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert app.snapshot.branch == "topic"
        assert repo.git("status", "--short") == ""


async def test_base_moved_before_confirm_leaves_source_and_no_new_branch(repo, eventually):
    root, tip, base = diverge(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await review(pilot, app, eventually)
        repo.git("update-ref", "refs/heads/main", root, base)
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert not repo.git("branch", "--list", "save")
        assert not app._undo_stack


async def test_ignored_path_collision_prevents_replay(repo):
    diverge(repo)
    (repo.root / ".git/info/exclude").write_text("main-only\n")
    repo.write("main-only", "private\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        async with app._git_lock:
            with pytest.raises(GitError, match="ignored"):
                await MoveCommits.review(app.git, app.snapshot, "save", None, 30, onto="main")
        assert (repo.root / "main-only").read_bytes() == b"private\n"
