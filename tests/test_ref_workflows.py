"""Real tags, stash trees, linked worktrees, submodules and local bare destinations."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Input

from lazysnake.git.remote import fork_url
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen, SubmodulesScreen, WorktreeScreen
from lazysnake.ui.remotes import RemotesScreen
from lazysnake.ui.stash_files import StashFilesScreen


def log(app):
    return "\n".join(row.text for row in app.command_log.lines)


async def fill(app, pilot, eventually, value):
    await eventually(lambda: isinstance(app.screen, InputScreen))
    app.screen.query_one(Input).value = value
    await pilot.press("enter")


@pytest.mark.parametrize(
    ("panel", "key"), [("3", "t"), ("2", "t"), ("3", "alt+w"), ("2", "alt+w"), ("5", "alt+w")]
)
async def test_from_selected_tip(repo, eventually, panel, key):
    first = repo.git("rev-parse", "HEAD").strip()
    repo.git("tag", "-a", "old", "-m", "original")
    repo.git("branch", "old")
    repo.write("later", "later\n")
    repo.commit_all("later")
    current = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.tags and len(app.commits) == 2 and len(app.branches) == 2)
        await pilot.press(panel)
        if panel != "5":
            await pilot.press("j")
        await pilot.press(key)
        await eventually(lambda: isinstance(app.screen, InputScreen))
        assert first[:12] in app.screen.prompt
        await fill(app, pilot, eventually, "test/topic")
        if key == "t":
            await eventually(lambda: len(app.tags) == 2)
            assert repo.git("rev-parse", "refs/tags/test/topic").strip() == first
        else:
            dest = repo.root.parent / f"{repo.root.name}-test-topic"
            await eventually(lambda: "worktree add" in log(app))
            assert repo.git("-C", str(dest), "rev-parse", "HEAD").strip() == first
            assert not (dest / "later").exists()
        assert repo.git("rev-parse", "HEAD") == current


async def test_push_tag_only_to_chosen_remote(remote_repo, eventually):
    repo = remote_repo
    repo.git("tag", "-a", "release", "-m", "original")
    repo.git("tag", "-a", "unrelated", "-m", "another")
    repo.git("config", "push.followTags", "true")
    repo.git("remote", "add", "backup", "../does-not-exist")
    oid = repo.git("rev-parse", "refs/tags/release").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.tags) == 2)
        await pilot.press("5", "P")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("/")
        await fill(app, pilot, eventually, "orig")
        await pilot.press("y")
        await eventually(lambda: app.clipboard == "origin")
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert oid[:12] in app.screen.prompt and "origin" in app.screen.prompt
        assert not repo.git("ls-remote", "origin")
        await pilot.press("y")
        await eventually(lambda: "git push" in log(app))
        assert repo.git("ls-remote", "--refs", "origin") == f"{oid}\trefs/tags/release\n"
        assert not app._undo_stack


@pytest.mark.parametrize("change", ["tag", "remote"])
async def test_push_tag_stale_review(remote_repo, eventually, change):
    repo = remote_repo
    repo.git("tag", "-a", "release", "-m", "original")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.tags)
        await pilot.press("5", "P")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if change == "tag":
            repo.git("tag", "-fa", "release", "-m", "same commit, new tag")
        else:
            repo.git("remote", "set-url", "--push", "origin", "../changed")
        await pilot.press("y")
        await eventually(lambda: "changed. Review it again" in log(app))
        assert not repo.git("ls-remote", "origin")


async def test_remote_picker_shows_only_selected_remote(remote_repo, eventually):
    repo = remote_repo
    repo.git("push", "origin", "main")
    repo.git("remote", "add", "backup", repo.git("remote", "get-url", "origin").strip())
    repo.git("fetch", "backup")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.remote_branches) == 2)
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("/")
        await fill(app, pilot, eventually, "ori")
        await pilot.press("enter")
        await eventually(lambda: app.screen is app.default_screen)
        await eventually(lambda: app.branches_panel.selected_item.branch.name == "origin/main")
        assert [r.name for r in app.branches_panel.rows if not isinstance(r, str)] == [
            "origin/main"
        ]


async def test_stash_files_keep_original_tree_on_reorder(repo, eventually):
    repo.write("README.md", "in stash\n")
    repo.write("extra file", "untracked in stash\n")
    repo.git("stash", "push", "-u")
    saved = repo.git("rev-parse", "stash^3").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.stash)
        await pilot.press("4", "y")
        await eventually(lambda: app.clipboard == "stash@{0}")
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, StashFilesScreen) and app.screen.selected)
        browser = app.screen
        assert browser.selected.path == "README.md"
        repo.write("different", "next\n")
        repo.git("stash", "push", "-u")
        await pilot.press("u")
        await eventually(lambda: browser.selected and browser.selected.path == "extra file")
        assert browser.comparison.target == saved
        await pilot.press("y")
        await eventually(lambda: app.clipboard == "extra file")
        await pilot.press("u")
        await eventually(lambda: browser.selected and browser.selected.path == "README.md")
        assert not repo.git("status", "--porcelain")


async def test_stash_worktree_keeps_original_checkout_and_stash(repo, eventually):
    first = repo.git("rev-parse", "HEAD")
    repo.write("README.md", "staged\n")
    repo.git("add", "-A")
    repo.write("README.md", "unstaged\n")
    repo.write("note", "new\n")
    repo.git("stash", "push", "-u")
    saved = repo.git("rev-parse", "stash")
    repo.write("README.md", "later\n")
    repo.commit_all("later")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.stash)
        await pilot.press("4", "alt+w")
        await fill(app, pilot, eventually, "wip")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: "stash apply --index" in log(app))
        dest = repo.root.parent / f"{repo.root.name}-wip"
        assert repo.git("-C", str(dest), "rev-parse", "HEAD") == first
        assert repo.git("-C", str(dest), "show", ":README.md") == "staged\n"
        assert (dest / "README.md").read_bytes() == b"unstaged\n"
        assert (dest / "note").read_bytes() == b"new\n"
        assert repo.git("rev-parse", "stash") == saved
        assert not repo.git("status", "--porcelain")
        assert (repo.root / "README.md").read_bytes() == b"later\n"


async def test_worktree_filter_copy_edit_and_guard_removal(repo, eventually):
    folder = repo.root.parent / f"{repo.root.name}-other tree"
    repo.git("worktree", "add", "-b", "topic", str(folder))
    opened = []
    app = LazysnakeApp(Git(repo.root))
    app.open_in_editor = opened.append
    async with app.run_test() as pilot:
        for key in ["e", "d"]:
            await pilot.press("W")
            await eventually(lambda: isinstance(app.screen, WorktreeScreen))
            await pilot.press("/")
            await fill(app, pilot, eventually, "topic")
            await pilot.press("ctrl+o")
            await eventually(lambda: app.clipboard == folder.name)
            await pilot.press("y")
            await eventually(lambda: app.clipboard and Path(app.clipboard) == folder)
            await pilot.press(key)
            if key == "e":
                await eventually(lambda: opened and Path(opened[0]) == folder)
            else:
                await eventually(lambda: isinstance(app.screen, ConfirmScreen))
                repo.git("-C", str(folder), "commit", "--allow-empty", "-m", "new work")
                await pilot.press("y")
                await eventually(lambda: "Worktree changed" in log(app))
                assert (folder / ".git").exists()


def setup_module_repo(repo, tmp_path_factory):
    # The clone source must be outside the superproject. Otherwise git add -A
    # creates a second gitlink with no matching section in .gitmodules.
    child = tmp_path_factory.mktemp("module source")
    repo.git("init", "-b", "main", str(child))
    repo.git("-C", str(child), "config", "user.name", "Child")
    repo.git("-C", str(child), "config", "user.email", "child@example.org")
    (child / "readme").write_text("child\n", newline="\n")
    repo.git("-C", str(child), "add", ".")
    repo.git("-C", str(child), "commit", "-m", "first")
    return child


async def test_submodule_filter_init_url_and_removal(repo, tmp_path_factory, eventually):
    source = setup_module_repo(repo, tmp_path_factory)
    path = "vendor/lib"
    app = LazysnakeApp(Git(repo.root))
    repo.write("other", "pending\n")
    repo.git("add", "other")
    async with app.run_test() as pilot:
        head = repo.git("rev-parse", "HEAD")
        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("a")
        await fill(app, pilot, eventually, str(source))
        await fill(app, pilot, eventually, path)
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: "vendor/lib" in app.submodules)
        assert repo.git("rev-parse", "HEAD") == head
        assert set(repo.git("diff", "--cached", "--name-only").splitlines()) == {
            ".gitmodules",
            path,
            "other",
        }
        repo.git("commit", "-m", "fixture")
        repo.git("submodule", "deinit", "--", path)
        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("/")
        await fill(app, pilot, eventually, "lib")
        await pilot.press("y")
        await eventually(lambda: app.clipboard == path)
        await pilot.press("i")
        await eventually(lambda: (repo.root / path / "readme").exists())
        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("e")
        await fill(app, pilot, eventually, "../fork.git")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: "set-url" in log(app))
        assert (
            repo.git("config", "-f", ".gitmodules", "submodule.vendor/lib.url").strip()
            == "../fork.git"
        )
        repo.git("add", ".gitmodules")
        repo.git("commit", "-m", "change URL")
        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("D")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: "rm -- vendor/lib" in log(app))
        assert not repo.git("ls-files", "--", path)


@pytest.mark.parametrize("change", ["manifest", "gitlink", "dirty"])
async def test_submodule_refuses_late_change(repo, tmp_path_factory, eventually, change):
    child = setup_module_repo(repo, tmp_path_factory)
    path = "lib"
    repo.git("-c", "protocol.file.allow=always", "submodule", "add", str(child), path)
    repo.commit_all("submodule")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: path in app.submodules)
        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("d" if change == "dirty" else "D")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if change == "manifest":
            repo.git("config", "-f", ".gitmodules", "submodule.lib.url", "changed")
        elif change == "gitlink":
            alternate = repo.git("rev-parse", "HEAD").strip()
            repo.git("update-index", "--cacheinfo", f"160000,{alternate},{path}")
        else:
            repo.write("lib/readme", "precious\n")
        await pilot.press("y")
        await eventually(
            lambda: "deinit" in log(app) if change == "dirty" else "Submodule changed" in log(app)
        )
        expected = "precious\n" if change == "dirty" else "child\n"
        assert (repo.root / "lib/readme").read_text() == expected
        assert repo.git("ls-files", "--", path)


def test_derive_fork_remotes_rejects_unsupported_urls_and_owners():
    ssh = "git@github.com:org/demo.git"
    assert fork_url(ssh, "alice") == "git@github.com:alice/demo.git"
    assert fork_url("ssh://git@gitlab.com/group/sub/team.git", "owner") == (
        "ssh://git@gitlab.com/owner/team.git"
    )
    for owner in ("../alice", "-injected", "a@b", "alice/else"):
        assert fork_url(ssh, owner) is None
    for url in (
        "https://alice@github.com/org/demo",
        "https://github.com.example.com/team/demo.git",
        "https://github.com/org/proj/demo.git",
        "https://gitlab.com/org/../demo.git",
        "/home/example",
    ):
        assert fork_url(url, "alice") is None


@pytest.mark.parametrize("stale", [False, True])
async def test_add_fork_remote_without_fetch(repo, eventually, stale):
    repo.git("remote", "add", "origin", "https://github.com/acme/demo.git")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.branches)
        await pilot.press("2", "m")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("F")
        await fill(app, pilot, eventually, "alice")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "https://github.com/alice/demo.git" in app.screen.prompt
        if stale:
            repo.git("remote", "set-url", "origin", "https://github.com/acme/other.git")
        await pilot.press("y")
        if stale:
            await eventually(lambda: "Remote changed" in log(app))
            assert repo.git("remote").strip() == "origin"
        else:
            await eventually(lambda: "alice" in repo.git("remote"))
            assert (
                repo.git("remote", "get-url", "alice").strip()
                == "https://github.com/alice/demo.git"
            )
            assert "fetch" not in log(app)
        assert not app._undo_stack
