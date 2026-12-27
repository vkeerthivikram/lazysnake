"""Branch names, upstream choices and immutable reference history in real repositories."""

import pytest
from textual.widgets import Input

from lazysnake.git.branch import ref_commits
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.branch import RefHistoryScreen, TrackingScreen
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen
from lazysnake.ui.reset import ResetScreen


def _log(app):
    return "\n".join(line.text for line in app.command_log.lines)


async def _submit(app, pilot, eventually, text):
    await eventually(lambda: isinstance(app.screen, InputScreen))
    app.screen.query_one(Input).value = text
    await pilot.press("enter")


async def test_named_switch_and_previous_do_not_guess_or_accept_options(repo, eventually):
    repo.git("branch", "topic/x")
    repo.git("remote", "add", "mirror", "../mirror.git")
    repo.git("update-ref", "refs/remotes/mirror/feature", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.remote_branches)
        await pilot.press("2", "c")
        await _submit(app, pilot, eventually, "topic/x")
        await eventually(lambda: app.snapshot.branch == "topic/x")
        await pilot.press("-")
        await eventually(lambda: app.snapshot.branch == "main")
        for name in ("feature", "topic", "--detach", "HEAD~0", "topic/*"):
            await app.checkout_by_name(name).wait()
            assert repo.git("branch", "--show-current").strip() == "main"
        await pilot.press("c")
        await _submit(app, pilot, eventually, "mirror/feature")
        await eventually(lambda: app.snapshot.branch == "feature")
        assert app.snapshot.upstream == "mirror/feature"
        await app.undo().wait()
        assert repo.git("branch", "--show-current").strip() == "main"


async def test_switch_rejects_stale_and_ignored_destinations(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("private", "tracked\n")
    repo.commit_all("tracked")
    repo.git("switch", "main")
    repo.write(".gitignore", "/private\n")
    path = repo.write("private", "local ignored\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.branches) == 2)
        topic = app.branches[1]
        await app.checkout_branch(topic).wait()
        assert repo.git("branch", "--show-current").strip() == "main"
        assert path.read_bytes() == b"local ignored\n"
        repo.git("branch", "-f", "topic", "main")
        await app.checkout_branch(topic).wait()
        assert repo.git("branch", "--show-current").strip() == "main"
        assert "Branch changed" in _log(app)


async def test_confirmed_rename_retains_tracking_and_undo_restores_head(repo, eventually):
    repo.git("remote", "add", "up", "../up.git")
    repo.git("update-ref", "refs/remotes/up/feature", "HEAD")
    repo.git("branch", "--set-upstream-to=up/feature")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.upstream == "up/feature")
        await pilot.press("2", "e")
        await _submit(app, pilot, eventually, "topic/renamed")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "keeps the new name" in app.screen.prompt
        assert repo.git("branch", "--show-current").strip() == "main"
        await pilot.press("y")
        await eventually(lambda: app.snapshot.branch == "topic/renamed")
        assert repo.git("config", "branch.topic/renamed.remote").strip() == "up"
        assert not repo.git("branch", "--list", "main")
        await app.undo().wait()
        assert repo.git("branch", "--show-current").strip() == "main"
        assert repo.git("rev-parse", "main") == repo.git("rev-parse", "topic/renamed")


@pytest.mark.parametrize("hazard", ["existing", "tip", "linked", "invalid"])
async def test_rename_rejects_unreviewed_destinations(repo, eventually, hazard):
    repo.git("branch", "topic")
    repo.write("other", "later\n")
    repo.commit_all("later")
    if hazard == "linked":
        repo.git("worktree", "add", str(repo.root.parent / "linked"), "topic")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.branches) == 2)
        topic = app.branches[1]
        if hazard == "tip":
            repo.git("branch", "-f", "topic", "HEAD")
        before = repo.git("show-ref", "--heads")
        name = {"existing": "main", "invalid": "@{-1}"}.get(hazard, "renamed")
        await app.rename_branch(topic, name).wait()
        assert repo.git("show-ref", "--heads") == before
        assert not app._undo_stack


async def test_sort_keeps_selection_and_remote_filter_survives_refresh(
    repo, eventually, monkeypatch
):
    monkeypatch.setenv("GIT_COMMITTER_DATE", "1700000000 +0000")
    repo.git("commit", "--allow-empty", "-m", "earlier")
    repo.git("branch", "alpha")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "1700000600 +0000")
    repo.git("commit", "--allow-empty", "-m", "later")
    repo.git("branch", "zulu")
    repo.git("update-ref", "refs/remotes/one/feature", "HEAD")
    repo.git("update-ref", "refs/remotes/two/feature", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.remote_branches) == 2)
        panel = app.branches_panel
        alpha = app.branches[1]
        await pilot.press("2", "j", "s")
        await eventually(lambda: panel.rows[2].name == "zulu")
        assert panel.selected_item.branch == alpha
        await pilot.press("s")
        await eventually(lambda: panel.rows[2].name == "alpha")
        panel.filter_remote("two")
        await app._refreshed()
        assert panel.rows == ["Remotes", app.remote_branches[-1]]
        await pilot.press("escape")
        await eventually(lambda: len(panel.rows) == 7)
        assert panel.selected_item.branch.name == "two/feature"


async def test_choose_then_clear_upstream_of_non_current_branch(repo, eventually):
    repo.git("branch", "topic")
    repo.git("remote", "add", "one", "../one.git")
    repo.git("remote", "add", "two", "../two.git")
    repo.git("update-ref", "refs/remotes/one/topic", "HEAD")
    repo.git("update-ref", "refs/remotes/two/feature", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.remote_branches) == 2)
        await pilot.press("2", "j", "alt+u")
        await eventually(lambda: isinstance(app.screen, TrackingScreen))
        await pilot.press("/")
        await _submit(app, pilot, eventually, "feat")
        await eventually(
            lambda: isinstance(app.screen, TrackingScreen) and len(app.screen.matches) == 1
        )
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "'topic' to 'two/feature'" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: app.branches[1].upstream == "two/feature")
        assert not app.snapshot.upstream
        await pilot.press("alt+u", "d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: not app.branches[1].upstream)
        assert not repo.git("config", "branch.topic.remote", check=False)
        assert not app._undo_stack


async def test_ref_history_fixed_after_branch_moves_and_files_open(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("feature", "branch content\n")
    repo.commit_all("feature subject")
    sha = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    one, more = await ref_commits(app.git, sha, 1)
    assert len(one) == 1 and one[0].sha == sha and more
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "j", "h")
        await eventually(lambda: isinstance(app.screen, RefHistoryScreen) and app.screen.selected)
        history = app.screen
        repo.git("branch", "-f", "topic", "main")
        await eventually(lambda: any("branch content" in line.text for line in history.patch.lines))
        await pilot.press("j")
        await eventually(lambda: history.selected.sha != sha)
        await pilot.press("alt+left")
        await eventually(lambda: history.selected.sha == sha)
        await pilot.press("alt+right")
        await eventually(lambda: history.selected.sha != sha)
        await pilot.press("/")
        await _submit(app, pilot, eventually, "FEATURE")
        await eventually(lambda: len(history.matches) == 1 and history.selected.sha == sha)
        await pilot.press("Y")
        await eventually(lambda: app.clipboard == sha)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen))
        assert app.screen.target == sha
        await pilot.press("escape", "escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not repo.git("status", "--porcelain") and app.snapshot.branch == "main"


async def test_reset_target_is_selected_tip(repo, eventually):
    repo.git("branch", "old")
    repo.write("later", "later\n")
    repo.commit_all("later")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "j", "g")
        await eventually(lambda: isinstance(app.screen, ResetScreen))
        assert app.screen.target == repo.git("rev-parse", "--short", "old").strip()
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert repo.git("rev-parse", "HEAD") != repo.git("rev-parse", "old")
