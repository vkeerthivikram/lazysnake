"""Local Git Flow and force checkout confirmation boundaries."""

import pytest
from textual.widgets import Input

from lazysnake.git.branch import named_branch
from lazysnake.git.flow import FlowConfig, FlowPlan
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.flow import FlowScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen


def _log(app):
    return "\n".join(line.text for line in app.command_log.lines)


async def _flow(app, pilot, eventually, key, suffix=None):
    await pilot.press("2", "home", "alt+f")
    await eventually(lambda: isinstance(app.screen, FlowScreen))
    await pilot.press(key)
    if suffix:
        await eventually(lambda: isinstance(app.screen, InputScreen))
        app.screen.query_one(Input).value = suffix
        await pilot.press("enter")
    await eventually(lambda: isinstance(app.screen, ConfirmScreen))


@pytest.mark.parametrize(
    ("key", "prefix", "base"),
    [("f", "feature/", "develop"), ("r", "release/", "develop"), ("h", "hotfix/", "main")],
)
async def test_flow_start_and_finish(repo, eventually, key, prefix, base):
    repo.git("switch", "-c", "develop")
    repo.write("development", "development only\n")
    repo.commit_all("new work")
    repo.git("switch", "main")
    initial = repo.git("rev-parse", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await _flow(app, pilot, eventually, key, "example")
        assert prefix + "example" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: app.snapshot.branch == prefix + "example")
        assert repo.git("rev-parse", "HEAD") == repo.git("rev-parse", base)
        repo.write("file", "change\n")
        repo.commit_all("real change")
        sha = repo.git("rev-parse", "HEAD")
        await app._refreshed()
        await _flow(app, pilot, eventually, "x")
        assert "Keep the source branch" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: "git merge" in _log(app) and app.snapshot.branch == "develop")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert repo.git("rev-parse", "develop^2") == sha
        assert repo.git("rev-parse", prefix + "example") == sha
        if key == "f":
            assert not repo.git("tag", "--list")
            assert repo.git("rev-parse", "main") == initial
        else:
            assert repo.git("rev-parse", "main^2") == sha
            assert repo.git("rev-parse", "example^{}") == sha
            assert repo.git("cat-file", "-t", "example").strip() == "tag"
        assert not repo.git("status", "--porcelain")
        assert not repo.git("remote")


async def test_flow_honors_config_and_rejects_changed_target_before_switch(repo, eventually):
    repo.git("branch", "trunk")
    repo.git("branch", "integration")
    for name, value in {
        "branch.master": "trunk",
        "branch.develop": "integration",
        "prefix.release": "ship-",
        "prefix.versiontag": "v",
    }.items():
        repo.git("config", "gitflow." + name, value)
    repo.git("switch", "-c", "ship-2")
    repo.write("new", "new\n")
    repo.commit_all("version two")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 4)
        await _flow(app, pilot, eventually, "x")
        assert "tag v2" in app.screen.prompt and "trunk" in app.screen.prompt
        repo.git("branch", "-f", "integration", "HEAD")
        before = repo.git("show-ref", "--heads")
        await pilot.press("y")
        await eventually(lambda: "Branch integration changed" in _log(app))
        assert repo.git("branch", "--show-current").strip() == "ship-2"
        assert repo.git("show-ref", "--heads") == before
        assert not repo.git("tag") and not app._undo_stack


async def test_flow_conflict_stops_before_tag_or_next_target(repo, eventually):
    repo.git("branch", "develop")
    repo.git("branch", "release/1")
    repo.write("README.md", "production\n")
    repo.commit_all("production")
    repo.git("switch", "release/1")
    repo.write("README.md", "release\n")
    repo.commit_all("release")
    before = repo.git("rev-parse", "develop")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 3)
        await _flow(app, pilot, eventually, "x")
        await pilot.press("y")
        await eventually(lambda: app.snapshot.merging and app.snapshot.in_conflict)
        assert repo.git("branch", "--show-current").strip() == "main"
        assert repo.git("rev-parse", "develop") == before
        assert not repo.git("tag")
        await app.undo().wait()
        assert repo.git("show", ":README.md") == "production\n"
        assert not repo.git("status", "--porcelain")


async def test_existing_tag_blocks_flow_before_any_switch(repo):
    repo.git("branch", "develop")
    repo.git("tag", "1")
    repo.git("switch", "-c", "release/1")
    repo.git("commit", "--allow-empty", "-m", "version one")
    git = Git(repo.root)
    source = await named_branch(git, "release/1")
    with pytest.raises(GitError, match="already used"):
        await FlowPlan.finish(git, await FlowConfig.read(git), source)
    assert repo.git("branch", "--show-current").strip() == "release/1"


@pytest.mark.parametrize("hazard", ["none", "edits", "tip"])
async def test_force_checkout_reviews_and_revalidates(repo, eventually, hazard):
    repo.git("branch", "topic")
    repo.git("commit", "--allow-empty", "-m", "later")
    repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    file = repo.write("README.md", "unstaged\n")
    unrelated = repo.write("other", "unrelated\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "j", "F")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Discard ALL" in app.screen.prompt
        if hazard == "edits":
            repo.write("README.md", "new edit\n")
        elif hazard == "tip":
            repo.git("branch", "-f", "topic", "HEAD")
        expected = file.read_bytes()
        await pilot.press("y")
        if hazard == "none":
            await eventually(lambda: app.snapshot.branch == "topic")
            assert file.read_bytes() == b"initial\n"
            await app.undo().wait()
        else:
            await eventually(lambda: "changed" in _log(app))
            assert not app._undo_stack
        assert file.read_bytes() == expected
        assert repo.git("show", ":README.md") == "staged\n"
        assert unrelated.read_bytes() == b"unrelated\n"
        assert repo.git("branch", "--show-current").strip() == "main"


async def test_force_checkout_rejects_ignored_file_after_review(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("private", "upstream data\n")
    repo.commit_all("tracked")
    repo.git("switch", "main")
    repo.write(".gitignore", "/private\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "j", "F")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        file = repo.write("private", "local ignored\n")
        await pilot.press("y")
        await eventually(lambda: "ignored files" in _log(app))
        assert file.read_bytes() == b"local ignored\n"
        assert repo.git("branch", "--show-current").strip() == "main"
        assert not app._undo_stack
