"""Exercise the status, reset and rebase paths through the real application."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.reset import ResetScreen
from lazysnake.ui.status import StatusScreen


async def test_fixup_with_child_message_preserves_tree_and_undo(repo, eventually):
    repo.write("parent", "one\n")
    repo.commit_all("parent message")
    repo.write("child", "two\n")
    repo.commit_all("child message")
    tip = repo.git("rev-parse", "HEAD")
    tree = repo.git("rev-parse", "HEAD^{tree}")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("3", "alt+c", "y")
        await eventually(lambda: len(app.commits) == 2)
        assert repo.git("log", "-1", "--format=%s").strip() == "child message"
        assert repo.git("rev-parse", "HEAD^{tree}") == tree
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD") == tip


async def test_status_controls_are_explicit(repo, eventually, monkeypatch):
    from lazysnake.ui import status

    calls = []
    monkeypatch.setattr(status, "latest_release", lambda: calls.append(True) or "Current")
    repo.write("README.md", "modified\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("0")
        await eventually(lambda: isinstance(app.screen, StatusScreen))
        await pilot.press("a")
        await eventually(lambda: app.log_options.local_only)
        await pilot.press("A")
        await eventually(lambda: not app.log_options.branches)
        assert not calls
        await pilot.press("u")
        await eventually(lambda: app.screen.version_info == "Current")
        assert calls == [True]
        await pilot.press("0")
        await eventually(lambda: app.diff_view.has_focus)


async def test_reset_modes_require_review(repo, eventually):
    repo.git("branch", "other")
    repo.git("branch", "--set-upstream-to=other")
    repo.write("README.md", "unsaved\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        for key in ("g", "alt+r"):
            await pilot.press(key)
            await eventually(lambda: isinstance(app.screen, ResetScreen))
            await pilot.press("escape")
            await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
        assert (repo.root / "README.md").read_bytes() == b"unsaved\n"


@pytest.mark.parametrize("changed", [True, False])
async def test_mark_base_rebases_only_commits_above_it(repo, changed):
    repo.git("switch", "-c", "target")
    repo.write("target", "target\n")
    repo.commit_all("target")
    repo.git("switch", "main")
    repo.write("excluded", "excluded\n")
    repo.commit_all("base")
    repo.write("kept", "kept\n")
    repo.commit_all("kept")
    old = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        branch = next(b for b in app.branches if b.name == "target")
        app.mark_rebase_base(app.commits[1])
        expected = app.snapshot
        if changed:
            repo.git("switch", "-c", "other")
        await app.rebase_onto(branch, app._rebase_base, expected).wait()
        if changed:
            assert repo.git("rev-parse", "HEAD") == old
            assert repo.git("branch", "--show-current").strip() == "other"
            assert (repo.root / "excluded").exists()
        else:
            assert repo.git("rev-parse", "HEAD^") == repo.git("rev-parse", "target")
            assert not (repo.root / "excluded").exists()
            assert (repo.root / "kept").read_bytes() == b"kept\n"
            assert app._rebase_base is None
            await app.undo().wait()
            assert repo.git("rev-parse", "HEAD") == old
