"""Public provider links stay local until reviewing and confirming one URL."""

import webbrowser
from urllib.parse import parse_qs, urlsplit

import pytest
from textual.widgets import Input

from lazysnake.git.hosting import LinkTarget
from lazysnake.git.remote import Remote
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.host_links import HostLinksScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen

GITHUB = "git@github.com:owner/project.git"
GITLAB = "ssh://git@gitlab.com/team/group/project.git"


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    calls = []
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda url: calls.append(url) is None)
    return calls


def test_gitlab_links_keep_namespace_and_encode_user_values():
    sha = "f" * 64
    target = LinkTarget("topic/name#2", sha, "a b/#&%.py", 5)
    remote = Remote("up", (("url", GITLAB),))
    rows = target.links(remote, target="stable/v1", title="bug #32&draft=1", number="7")
    links = {row.kind: row.url for row in rows}
    root = "https://gitlab.com/team/group/project/-"
    assert links["commit"] == f"{root}/commit/{sha}"
    assert links["line"] == f"{root}/blob/{sha}/a%20b/%23%26%25.py#L5"
    assert links["number"] == f"{root}/merge_requests/7"
    assert parse_qs(urlsplit(links["search"]).query) == {"source_branch": ["topic/name#2"]}
    assert parse_qs(urlsplit(links["create"]).query) == {
        "merge_request[source_branch]": ["topic/name#2"],
        "merge_request[target_branch]": ["stable/v1"],
        "merge_request[title]": ["bug #32&draft=1"],
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com.evil.org/user/repo",
        "https://secret@github.com/user/repo.git",
        "https://github.com/user/repo?token=secret",
        "ssh://git:secret@gitlab.com/user/repo",
        "git@github.com:team/../redirect",
        "https://github.com/x/..",
        "file:///tmp/repo",
        "custom::example",
    ],
)
def test_provider_links_reject_unsafe_remotes(url):
    target = LinkTarget("main", "1" * 40)
    assert not target.links(Remote("up", (("url", url),)))
    assert not target.links(Remote("up", (("url", GITHUB), ("url", url))))


def test_unknown_revision_or_unsafe_inputs_do_not_generate_links():
    remote = Remote("up", (("url", GITHUB),))
    links = LinkTarget("../x", "HEAD", "file").links(remote, number="1?redirect")
    assert [link.kind for link in links] == ["project"]
    links = LinkTarget("main", "1" * 40, "../x", 1).links(remote, target="../../other")
    assert {link.kind for link in links} == {"search", "project", "commit"}


async def test_branch_request_options_copy_and_confirm(repo, eventually, browser):
    repo.git("remote", "add", "origin", GITLAB)
    repo.git("remote", "add", "up", GITHUB)
    repo.git("update-ref", "refs/remotes/up/topic/fix#2", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.remote_branches)
        await pilot.press("2", "end", "alt+o")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        screen = app.screen
        assert screen.selected.kind == "search"
        assert parse_qs(urlsplit(screen.selected.url).query) == {"q": ["is:pr head:topic/fix#2"]}
        for key, value in (("b", "stable/v1"), ("t", "fix & test")):
            await pilot.press(key)
            await eventually(lambda: isinstance(app.screen, InputScreen))
            app.screen.query_one(Input).value = value
            await pilot.press("enter")
            await eventually(lambda: app.screen is screen)
        expected = (
            "https://github.com/owner/project/compare/stable/v1...topic/fix%232"
            "?quick_pull=1&title=fix+%26+test"
        )
        await pilot.press("y")
        await eventually(lambda: app.clipboard == expected)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert expected in app.screen.prompt
        await pilot.press("escape")
        await eventually(lambda: app.screen is screen)
        assert not browser
        await pilot.press("n", "4", "2", "enter")
        await eventually(
            lambda: app.screen is screen and screen.selected and screen.selected.kind == "number"
        )
        await pilot.press("o")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert not browser
        await pilot.press("y")
        await eventually(lambda: browser == ["https://github.com/owner/project/pull/42"])
        await pilot.press("r", "y")
        await eventually(
            lambda: app.clipboard == "https://gitlab.com/team/group/project/-/merge_requests/42"
        )
        assert not app._undo_stack


async def test_commit_link_pins_selected_commit_and_refuses_changed_remote(
    repo, eventually, browser
):
    repo.git("remote", "add", "origin", GITHUB)
    before = repo.git("rev-parse", "HEAD").strip()
    repo.git("commit", "--allow-empty", "-m", "newer")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.graph) == 2)
        await pilot.press("3", "end", "alt+o")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        assert app.screen.selected.url == f"https://github.com/owner/project/commit/{before}"
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("remote", "set-url", "origin", GITLAB)
        await pilot.press("y")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        await app.screen.workers.wait_for_complete()
        assert not browser


async def test_line_permalinks_map_through_index_and_skip_additions(repo, eventually):
    repo.git("remote", "add", "origin", GITHUB)
    repo.write("README.md", "first\nsecond\nthird\n")
    repo.commit_all("more lines")
    before = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "prefix\nfirst\nsecond\nthird\n")
    repo.git("add", "README.md")
    repo.write("README.md", "prefix\nfirst\nchanged\nthird\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter", "tab")
        await eventually(lambda: diff.current_fd and not diff.reverse)
        assert diff.select_line(3, old=True)
        await pilot.press("alt+o")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        url = f"https://github.com/owner/project/blob/{before}/README.md"
        assert app.screen.selected.url == f"{url}#L2"
        await pilot.press("escape")
        await eventually(lambda: diff.has_focus)
        assert diff.select_line(3)
        await pilot.press("alt+o")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        assert app.screen.selected.url == url
        assert "line" not in {link.kind for link in app.screen.links}


async def test_review_lookup_requires_approval_and_pins_number(
    repo, eventually, browser, monkeypatch
):
    from lazysnake.git import runner

    calls = []

    async def lookup(*args):
        calls.append(args)
        return b"17\n24\n"

    monkeypatch.setattr(runner, "run_helper", lookup)
    repo.git("remote", "add", "origin", GITHUB)
    old = repo.git("rev-parse", "HEAD").strip()
    repo.git("commit", "--allow-empty", "-m", "newer")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "alt+o")
        await eventually(
            lambda: isinstance(app.screen, HostLinksScreen) and app.screen.selected is not None
        )
        links = app.screen
        await pilot.press("g")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert not calls and old in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: links.selected and links.selected.kind == "resolved")
        assert calls == [
            (
                "gh",
                "api",
                "--hostname",
                "github.com",
                f"repos/owner/project/commits/{old}/pulls",
                "--jq",
                ".[].number",
            )
        ]
        assert not browser
        await pilot.press("down", "enter", "y")
        await eventually(lambda: browser == ["https://github.com/owner/project/pull/24"])


async def test_review_line_requires_exact_head_and_safe_numbers(monkeypatch):
    from hashlib import sha256

    from lazysnake.git import runner
    from lazysnake.git.hosting import github_reviews

    sha = "a" * 40
    path = "sub/hello world.py"
    result = b"43\n"

    async def lookup(*args):
        assert args[4] == "repos/owner/project/pulls?state=open&head=owner%3Afix%2F%23x"
        assert f'.head.sha == "{sha}"' in args[6]
        return result

    monkeypatch.setattr(runner, "run_helper", lookup)
    target = LinkTarget("fix/#x", sha, path, 7)
    remote = Remote("up", (("url", GITHUB),))
    links = await github_reviews(remote, target)
    assert (
        links[0].url
        == f"https://github.com/owner/project/pull/43/changes/BASE..{sha}#diff-{sha256(path.encode()).hexdigest()}R7"
    )
    result = b"17/../../evil\n"
    with pytest.raises(ValueError):
        await github_reviews(remote, target)


async def test_create_draft_uses_tracking_branch(repo, eventually, browser):
    repo.git("remote", "add", "origin", GITHUB)
    repo.git("update-ref", "refs/remotes/origin/topic", "HEAD")
    repo.git("branch", "--set-upstream-to=origin/topic")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.upstream)
        await pilot.press("2", "alt+o", "c")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert not browser
        await pilot.press("y")
        await eventually(
            lambda: browser == ["https://github.com/owner/project/compare/topic?quick_pull=1"]
        )
