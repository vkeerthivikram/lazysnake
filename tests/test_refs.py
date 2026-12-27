"""Selections identify a specific Git object, including during confirmation."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import InputScreen


@pytest.mark.parametrize(
    ("panel", "move", "key"), [("3", "j", "n"), ("2", "j", "N"), ("5", "", "N")]
)
async def test_branch_from_selected_tip(repo, eventually, panel, move, key) -> None:
    start = repo.git("rev-parse", "HEAD").strip()
    repo.git("branch", "anchor")
    repo.git("tag", "-a", "anchor", "-m", "same name")
    repo.write("another", "two\n")
    repo.commit_all("later")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.tags) == 1 and len(app.commits) == 2)
        await pilot.press(panel)
        if move:
            await pilot.press(move)
        if panel != "3":
            await pilot.press("y")
            await eventually(lambda: app.clipboard == "anchor")
        await pilot.press(key)
        await eventually(lambda: isinstance(app.screen, InputScreen))
        assert start[:12] in app.screen.prompt
        await pilot.press("n", "e", "w", "enter")
        await eventually(lambda: app.snapshot.branch == "new")
        assert repo.git("rev-parse", "HEAD").strip() == start


async def test_delete_rejects_replaced_local_branch_and_tag(repo, eventually) -> None:
    repo.git("tag", "-a", "anchor", "-m", "original")
    repo.git("branch", "anchor")
    repo.write("other", "two\n")
    repo.commit_all("later")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.tags) == 1 and len(app.branches) == 2)
        branch = next(b for b in app.branches if b.name == "anchor")
        tag = app.tags[0]
        repo.git("tag", "-fa", "anchor", "HEAD~1", "-m", "changed tag, same commit")
        updated = repo.git("rev-parse", "refs/tags/anchor")
        repo.git("branch", "-f", "anchor", "HEAD")
        await app.delete_tag(tag).wait()
        await app.delete_branch(branch, force=True).wait()
        assert repo.git("rev-parse", "refs/tags/anchor") == updated
        assert repo.git("rev-parse", "refs/heads/anchor") == repo.git("rev-parse", "HEAD")


async def test_failed_guard_preserves_redo(repo, eventually):
    repo.git("branch", "other")
    repo.write("file", "one\n")
    repo.commit_all("second")
    repo.write("file", "two\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.branches) == 2)
        branch = next(b for b in app.branches if b.name == "other")
        await app.toggle_stage(app.snapshot.files[0], staged_view=False).wait()
        await app.undo().wait()
        assert not app._undo_stack and len(app._redo_stack) == 1
        repo.git("branch", "-f", "other", "HEAD")
        await app.delete_branch(branch, force=True).wait()
        assert not app._undo_stack and len(app._redo_stack) == 1
        await app.redo().wait()
        assert repo.git("show", ":file") == "two\n"
        assert repo.git("rev-parse", "other") == repo.git("rev-parse", "HEAD")


async def test_remote_alias_and_stale_delete(remote_repo, eventually):
    repo = remote_repo
    repo.git("push", "origin", "main", "main:feature")
    repo.git("remote", "set-head", "origin", "main")
    repo.write("other", "two\n")
    repo.commit_all("later")
    repo.git("push", "origin", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        panel = app.branches_panel
        await eventually(lambda: len(panel.children) >= 5)
        remote = [row for row in panel._all_rows if not isinstance(row, str) and row.is_remote]
        assert {b.name for b in remote} == {"origin/main", "origin/feature"}
        selected = next(b for b in remote if b.short_name == "feature")
        # Another developer advanced feature since our last fetch.
        origin = repo.git("remote", "get-url", "origin").strip()
        repo.git("-C", origin, "update-ref", "refs/heads/feature", "refs/heads/main")
        await app.delete_branch(selected).wait()
        assert repo.git("-C", origin, "rev-parse", "refs/heads/feature") == repo.git(
            "rev-parse", "HEAD"
        )
