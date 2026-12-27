"""Exercise selected-branch upstream updates against local tracking refs."""

import pytest
from textual.widgets import Input

from lazysnake.git.branch import named_branch
from lazysnake.git.runner import Git, GitError
from lazysnake.git.upstream import UpstreamUpdate
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.branch import TrackingScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen
from lazysnake.ui.remotes import RemotesScreen
from lazysnake.ui.reset import ResetScreen


def fixture(repo, branch="topic"):
    old = repo.git("rev-parse", "HEAD").strip()
    repo.git("remote", "add", "origin", "../unused.git")
    repo.git("switch", "-c", "source")
    repo.write("feature", "new\n")
    repo.commit_all("upstream")
    new = repo.git("rev-parse", "HEAD").strip()
    repo.git("update-ref", "refs/remotes/origin/topic", new)
    repo.git("switch", "main")
    repo.git("branch", "-D", "source")
    if branch == "topic":
        repo.git("branch", branch)
    repo.git("branch", "--set-upstream-to=origin/topic", branch)
    return old, new


@pytest.mark.parametrize("operation", ["r", "f"])
async def test_inactive_branch_update_and_guarded_undo(repo, eventually, operation):
    old, new = fixture(repo)
    repo.write("local", "staged\n")
    repo.git("add", "local")
    repo.write("local", "later\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("2", "j", "alt+u")
        await eventually(lambda: isinstance(app.screen, TrackingScreen))
        await pilot.press(operation)
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "refs/remotes/origin/topic" in app.screen.prompt
        assert repo.git("rev-parse", "topic").strip() == old
        await pilot.press("y")
        await eventually(lambda: repo.git("rev-parse", "topic").strip() == new and not app.workers)
        assert repo.git("rev-parse", "HEAD").strip() == old
        assert not (repo.root / "feature").exists()
        await app.undo().wait()
        assert repo.git("rev-parse", "topic").strip() == old
        await app.redo().wait()
        assert repo.git("rev-parse", "topic").strip() == new
        assert repo.git("show", ":local") == "staged\n"
        assert (repo.root / "local").read_bytes() == b"later\n"
        repo.git("update-ref", "refs/heads/topic", old)
        await app.undo().wait()
        assert app._undo_stack
        assert repo.git("rev-parse", "topic").strip() == old


@pytest.mark.parametrize("operation", ["r", "f"])
async def test_current_branch_update_and_undo(repo, eventually, operation):
    old, new = fixture(repo, "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("2", "alt+u", operation)
        if operation == "r":
            await eventually(lambda: isinstance(app.screen, ResetScreen))
            await pilot.press("h")
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))
            await pilot.press("y")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid == new and not app.workers)
        assert (repo.root / "feature").read_bytes() == b"new\n"
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == old
        assert not (repo.root / "feature").exists()


@pytest.mark.parametrize("current", [True, False])
async def test_upstream_moved_after_review(repo, eventually, current):
    branch = "main" if current else "topic"
    old, new = fixture(repo, branch)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await app.review_upstream(
            next(b for b in app.branches if b.name == branch), advance=False
        ).wait()
        if current:
            await eventually(lambda: isinstance(app.screen, ResetScreen))
            await pilot.press("s")
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))
            await pilot.press("y")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("update-ref", "refs/remotes/origin/topic", old, new)
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert repo.git("rev-parse", branch).strip() == old
        assert not app._undo_stack


async def test_tracking_settings_changed_while_both_tips_match(repo):
    old, new = fixture(repo)
    git = Git(repo.root)
    change = await UpstreamUpdate.review(git, await named_branch(git, "topic"))
    repo.git("remote", "set-url", "origin", "../elsewhere")
    with pytest.raises(GitError, match="Upstream changed"):
        await change.restore(git, redo=True)
    assert repo.git("rev-parse", "topic").strip() == old
    assert repo.git("rev-parse", "topic@{u}").strip() == new


async def test_local_upstream_disambiguates_matching_tag(repo):
    old, new = fixture(repo)
    repo.git("branch", "base", new)
    repo.git("branch", "--set-upstream-to=base", "topic")
    repo.git("tag", "base", old)
    git = Git(repo.root)
    change = await UpstreamUpdate.review(git, await named_branch(git, "topic"))
    assert change.target.ref == "refs/heads/base"
    await change.restore(git, redo=True)
    assert repo.git("rev-parse", "topic").strip() == new
    assert repo.git("rev-parse", "refs/tags/base").strip() == old


async def test_rewritten_upstream_needs_reflog_evidence(repo):
    old, new = fixture(repo)
    git = Git(repo.root)
    repo.git("switch", "topic")
    repo.write("mine", "only here")
    repo.commit_all("private work")
    repo.git("switch", "main")
    topic = await named_branch(git, "topic")
    with pytest.raises(GitError, match="Local commits"):
        await UpstreamUpdate.review(git, topic, advance=True)
    repo.git("update-ref", "refs/remotes/origin/topic", topic.sha)
    repo.git("update-ref", "refs/remotes/origin/topic", new)
    change = await UpstreamUpdate.review(git, topic, advance=True)
    assert (change.incoming, change.outgoing) == (1, 1)
    await change.restore(git, redo=True)
    assert repo.git("rev-parse", "topic").strip() == new
    assert repo.git("rev-parse", "HEAD").strip() == old
    await change.restore(git, redo=False)
    assert repo.git("rev-parse", "topic").strip() == topic.sha


async def test_other_worktree_blocks_update_and_undo(repo, tmp_path_factory):
    fixture(repo)
    git = Git(repo.root)
    change = await UpstreamUpdate.review(git, await named_branch(git, "topic"))
    await change.restore(git, redo=True)
    repo.git("worktree", "add", str(tmp_path_factory.mktemp("linked")), "topic")
    with pytest.raises(GitError, match="worktree"):
        await change.restore(git, redo=False)
    with pytest.raises(GitError, match="worktree"):
        await UpstreamUpdate.review(git, await named_branch(git, "topic"))


@pytest.mark.parametrize("stale", ["", "url", "collision", "ref"])
async def test_remote_rename_preserves_tracking_and_rejects_races(repo, eventually, stale):
    old, new = fixture(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("r")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        app.screen.query_one(Input).value = "team"
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Undo cannot" in app.screen.prompt
        if stale == "url":
            repo.git("remote", "set-url", "origin", "../other.git")
        elif stale == "collision":
            repo.git("update-ref", "refs/remotes/team/topic", old)
        elif stale == "ref":
            repo.git("update-ref", "refs/remotes/origin/topic", old)
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        name = "origin" if stale else "team"
        assert repo.git("remote").strip() == name
        assert repo.git("config", "branch.topic.remote").strip() == name
        assert repo.git("rev-parse", "topic@{u}").strip() == (old if stale == "ref" else new)
        assert not app._undo_stack
