"""Exercise history replacements with real trees, conflict replay and undo."""

import pytest
from textual.widgets import Input

from lazysnake.git.comparison import compare
from lazysnake.git.rewrite import Replacement
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.actions.application import ApplicationMenu
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen


@pytest.mark.parametrize("mode", ["a", "c", "r"])
async def test_author_dialog_preserves_descendants_and_undo(repo, eventually, mode):
    repo.write("change", "text\n")
    repo.git("add", "change")
    repo.git("commit", "--author=Earlier <old@example.org>", "-m", "subject\n\nbody")
    repo.git("branch", "unrelated")
    repo.write("later", "after\n")
    repo.commit_all("later")
    tip = repo.git("rev-parse", "HEAD").strip()
    tree = repo.git("rev-parse", "HEAD^{tree}")
    original = repo.git("rev-parse", "unrelated")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("3", "j", "alt+a")
        await eventually(lambda: isinstance(app.screen, ApplicationMenu))
        await pilot.press(mode)
        if mode != "r":
            await eventually(lambda: isinstance(app.screen, InputScreen))
            app.screen.query_one(Input).value = "New Person <person@example.org>"
            await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert original[:10] in app.screen.prompt
        assert repo.git("rev-parse", "HEAD").strip() == tip
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid != tip and not app.workers)
        assert repo.git("rev-parse", "HEAD^{tree}") == tree
        assert repo.git("rev-parse", "unrelated") == original
        assert repo.git("log", "-1", "--format=%s").strip() == "later"
        author = repo.git("show", "-s", "--format=%an <%ae>", "HEAD^").strip()
        message = repo.git("show", "-s", "--format=%B", "HEAD^").strip()
        if mode == "c":
            assert author == "Earlier <old@example.org>"
            assert message == "subject\n\nbody\n\nCo-authored-by: New Person <person@example.org>"
        else:
            expected = (
                "New Person <person@example.org>"
                if mode == "a"
                else repo.git("show", "-s", "--format=%cn <%ce>", "HEAD").strip()
            )
            assert author == expected
            assert message == "subject\n\nbody"
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == tip


@pytest.mark.parametrize("change", ["add", "delete", "rename", "modify", "root"])
async def test_discard_from_commit_preserves_unselected_paths(repo, eventually, change):
    if change != "root":
        repo.write("zkeep", "unchanged\n")
        if change == "add":
            repo.write("-literal[2]", "added\n")
        elif change == "delete":
            repo.git("rm", "README.md")
        elif change == "rename":
            repo.git("mv", "README.md", "moved.md")
        else:
            repo.write("README.md", "edited\n")
        repo.commit_all("edit")
    tip = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("3", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        assert app.screen.selected.path != "zkeep"
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Discard changes" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid != tip and not app.workers)
        if change == "root":
            assert repo.git("ls-tree", "HEAD") == ""
        else:
            assert repo.git("show", "HEAD:README.md") == "initial\n"
            assert repo.git("show", "HEAD:zkeep") == "unchanged\n"
            assert not (repo.root / "moved.md").exists()
            assert not (repo.root / "-literal[2]").exists()
        assert repo.git("status", "--porcelain") == ""
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == tip


@pytest.mark.parametrize("event", ["switch", "stage", "unstaged", "ignored"])
async def test_stale_replacement_keeps_external_work(repo, event):
    repo.write("risk", "keep\n")
    repo.commit_all("first")
    repo.git("rm", "risk")
    repo.commit_all("later")
    tip = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        edit = await Replacement.review(
            app.git, app.snapshot, app.commits[1], "author", "Name <test@example.org>"
        )
        if event == "switch":
            repo.git("switch", "-c", "same-tip")
        elif event == "ignored":
            repo.write(".gitignore", "risk\n")
            repo.write("risk", "ignored\n")
        else:
            repo.write("README.md", "edited\n")
            if event == "stage":
                repo.git("add", "README.md")
        before = repo.git("status", "--porcelain")
        await app.apply_replacement(edit).wait()
        assert repo.git("rev-parse", "HEAD") == tip
        assert repo.git("status", "--porcelain") == before
        assert not app._undo_stack
        if event == "ignored":
            assert (repo.root / "risk").read_bytes() == b"ignored\n"


async def test_conflicting_replay_has_native_abort_and_undo(repo):
    repo.write("README.md", "first\n")
    repo.commit_all("first")
    repo.write("README.md", "second\n")
    repo.commit_all("second")
    tip = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        target = app.commits[1]
        comparison = await compare(app.git, target.sha)
        changes, _ = await comparison.files(app.git)
        edit = await Replacement.review(
            app.git, app.snapshot, target, "discard", comparison=comparison, rows=tuple(changes)
        )
        await app.apply_replacement(edit).wait()
        assert app.snapshot.rebasing and app.snapshot.in_conflict
        assert (repo.root / ".git/rebase-merge").exists()
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD") == tip
        assert not app.snapshot.rebasing
        assert repo.git("status", "--porcelain") == ""


async def test_invalid_identity_fails_before_rewrite(repo):
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        for value in ("x", "a <>", "n\nb <b@x>", "n <a> <b>"):
            with pytest.raises(GitError):
                await Replacement.review(app.git, app.snapshot, app.commits[0], "author", value)
