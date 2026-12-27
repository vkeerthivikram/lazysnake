"""Keyboard tests for remote settings, local fetch and review links."""

import pytest
from textual.widgets import Input

from lazysnake.git.remote import read_remotes, review_url, safe_url
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen
from lazysnake.ui.remotes import RemotesScreen


async def test_manage_remotes(repo, eventually):
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.branches)
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        assert not app.screen.remotes
        await pilot.press("n")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("u", "p", "enter")
        await eventually(lambda: isinstance(app.screen, InputScreen) and "URL" in app.screen.prompt)
        app.screen.query_one(Input).value = "../origin with spaces.git"
        await pilot.press("enter")
        await eventually(lambda: repo.git("remote").strip() == "up")
        assert repo.git("remote", "get-url", "up").strip() == "../origin with spaces.git"

        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("e")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        assert app.screen.query_one(Input).value == "../origin with spaces.git"
        app.screen.query_one(Input).value = "git@github.com:user/review.git"
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: "review.git" in repo.git("remote", "get-url", "up"))

        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Undo cannot" in app.screen.prompt
        await pilot.press("escape")
        assert repo.git("remote").strip() == "up"
        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("remote", "set-url", "up", "../new")
        await pilot.press("y")
        await eventually(lambda: "Remote changed" in log(app))
        assert repo.git("remote", "get-url", "up").strip() == "../new"

        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: not repo.git("remote"))
        assert not app._undo_stack


def log(app):
    return "\n".join(line.text for line in app.command_log.lines)


async def test_fetch_only_selected_remote(remote_repo, eventually):
    repo = remote_repo
    repo.git("push", "origin", "main")
    repo.git("remote", "add", "backup", repo.git("remote", "get-url", "origin").strip())
    repo.git("remote", "add", "spare", repo.git("remote", "get-url", "origin").strip())
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.branches)
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        assert [r.name for r in app.screen.remotes] == ["backup", "origin", "spare"]
        await pilot.press("f")
        await eventually(lambda: any(b.name == "backup/main" for b in app.remote_branches))
        assert {b.name for b in app.remote_branches} == {"backup/main", "origin/main"}
        assert "git fetch --progress" in log(app)


async def test_review_link_from_selected_tracking_branch(repo, eventually):
    repo.git("remote", "add", "up", "git@github.com:owner/project.git")
    repo.git("update-ref", "refs/remotes/up/topic/one#2", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.remote_branches)
        await pilot.press("2", "end", "o")
        await eventually(
            lambda: app.clipboard == "https://github.com/owner/project/compare/topic/one%232"
        )
        assert not app._undo_stack
    assert review_url("https://gitlab.com/team/sub/project.git", "topic/#2") == (
        "https://gitlab.com/team/sub/project/-/merge_requests/new?"
        "merge_request%5Bsource_branch%5D=topic%2F%232"
    )


@pytest.mark.parametrize(
    "url",
    [
        "ext::echo nope",
        "custom://invalid/transport",
        "--upload-pack=unexpected",
        "https://user:secret@github.com/team/repo",
        "https://secret@github.com/team/repo",
        "https://github.com/team/repo?token=secret",
        "ssh://git:secret@github.com/team/repo",
        "ssh://-invalid/team/repo",
        "https://bad/\nname",
    ],
)
def test_unsupported_urls(url):
    assert not safe_url(url)
    assert review_url(url, "branch") is None


async def test_hidden_credentials_and_rejected_update(repo, eventually):
    original = "https://user:secret@github.com/team/repo.git"
    repo.git("remote", "add", "up", original)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.branches)
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        remote = app.screen.remotes[0]
        assert "secret" not in remote.label + repr(remote)
        await pilot.press("e")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        assert app.screen.query_one(Input).value == ""
        app.screen.query_one(Input).value = "https://another:secret@example.org/repo"
        await pilot.press("enter")
        await eventually(lambda: app.screen is app.default_screen)
        assert (await read_remotes(app.git))["up"].url == original
        assert "secret" not in log(app)


async def test_fetch_refuses_credentialed_rewrite_before_checkpoint(repo, eventually):
    repo.git("remote", "add", "up", "alias")
    repo.git("config", "url.file:///private/path?token=secret.insteadOf", "alias")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.branches)
        selected = (await read_remotes(app.git))["up"]
        assert await app.fetch(selected).wait() != 0
        await eventually(lambda: "credentialed remote" in log(app))
        assert "secret" not in log(app)
        assert not app._undo_stack


@pytest.mark.parametrize("change", ["none", "switch", "local", "tracking", "url"])
async def test_remote_row_sets_upstream_of_reviewed_current_branch(repo, eventually, change):
    repo.git("branch", "feature")
    repo.git("remote", "add", "mirror", "../mirror.git")
    repo.git("update-ref", "refs/remotes/mirror/feature", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.remote_branches)
        await pilot.press("2", "end", "u")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "'main' to 'mirror/feature'" in app.screen.prompt
        if change == "switch":
            repo.git("switch", "feature")
        elif change == "local":
            repo.git("commit", "--allow-empty", "-m", "new tip")
        elif change == "tracking":
            repo.git("update-ref", "-d", "refs/remotes/mirror/feature")
        elif change == "url":
            repo.git("remote", "set-url", "mirror", "../replacement.git")
        await pilot.press("y")
        if change == "none":
            await eventually(lambda: app.snapshot.upstream == "mirror/feature")
            assert repo.git("config", "branch.main.remote").strip() == "mirror"
            assert repo.git("config", "branch.main.merge").strip() == "refs/heads/feature"
        else:
            await eventually(lambda: "Review the upstream again." in log(app))
            assert not repo.git("config", "branch.main.remote", check=False)
        assert not repo.git("config", "branch.feature.remote", check=False)
        assert not app._undo_stack
