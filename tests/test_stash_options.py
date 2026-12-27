"""Exercise the Stash shortcuts against real Git index and worktree states."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.keymap import Keymap
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen


def _overlap(repo):
    repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    return repo.write("README.md", "working\n")


@pytest.mark.parametrize("extras", [False, True])
async def test_stash_as_single_commit_and_undo(repo, eventually, extras):
    base = repo.git("rev-parse", "HEAD").strip()
    _overlap(repo)
    name = "folder/-strange [1]"
    if extras:
        repo.write(name, "untracked\n")
    repo.git("stash", "push", *(["-u"] if extras else []), "-m", "save me")
    stash = repo.git("rev-parse", "stash")
    repo.write("another", "later\n")
    repo.commit_all("unrelated")
    tip = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("4", "N")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(*"wip", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert f"including {int(extras)} untracked" in app.screen.prompt
        await pilot.pause()
        painted = " ".join(row.text.strip(" │") for row in app.screen._compositor.render_strips())
        assert "ignored files." in painted
        assert base[:12] in painted
        assert repo.git("rev-parse", "HEAD").strip() == tip
        await pilot.press("y")
        await eventually(lambda: app.snapshot.branch == "wip" and not app.workers)
        assert repo.git("show", "-s", "--format=%P").strip() == base
        assert repo.git("show", "HEAD:README.md") == "working\n"
        assert repo.git("show", "stash^2:README.md") == "staged\n"
        assert repo.git("rev-parse", "stash") == stash
        assert not repo.git("status", "--short")
        if extras:
            assert repo.git("show", "HEAD:" + name) == "untracked\n"
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert repo.git("branch", "--show-current").strip() == "main"
        assert repo.git("rev-parse", "stash") == stash
        assert not repo.git("status", "--short")
        assert not (repo.root / name).exists()


@pytest.mark.parametrize("race", ["ignored", "shift", "branch"])
async def test_stash_commit_rechecks_before_checkout(repo, eventually, race):
    repo.write("private", "stashed\n")
    repo.git("stash", "push", "-u")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("4", "N", *"test", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if race == "ignored":
            (repo.root / ".git/info/exclude").write_text("private\n")
            repo.write("private", "ignored\n")
        elif race == "shift":
            repo.write("README.md", "later\n")
            repo.git("stash", "push")
        else:
            repo.git("switch", "-c", "elsewhere")
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert not repo.git("branch", "--list", "test")
        if race == "ignored":
            assert (repo.root / "private").read_bytes() == b"ignored\n"
        assert not app._undo_stack


async def test_stash_staged_disjoint_edits_in_one_file(repo, eventually):
    original = "".join(f"line {i}\n" for i in range(20))
    repo.write("README.md", original)
    repo.commit_all("base")
    staged = original.replace("line 0", "staged")
    repo.write("README.md", staged)
    repo.git("add", "README.md")
    working = staged.replace("line 19", "working")
    file = repo.write("README.md", working)
    untracked = repo.write("notes", "keep\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app._last_status_raw)
        await pilot.press("4", "S")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: len(app.stash) == 1)
        assert repo.git("show", "stash:README.md") == staged
        assert repo.git("show", ":README.md") == original
        assert file.read_text() == original.replace("line 19", "working")
        assert untracked.read_bytes() == b"keep\n"
        await app.undo().wait()
        assert not repo.git("stash", "list")
        assert repo.git("show", ":README.md") == staged
        assert file.read_text() == working


async def test_stash_keep_index_includes_untracked_and_cancel_is_inert(repo, eventually):
    file = _overlap(repo)
    untracked = repo.write("notes", "keep\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw)
        await pilot.press("4", "s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack and not repo.git("stash", "list")
        await pilot.press("s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: len(app.stash) == 1)
        assert file.read_text() == repo.git("show", ":README.md") == "staged\n"
        assert not untracked.exists()
        assert repo.git("show", "stash:README.md") == "working\n"
        assert repo.git("show", "stash^3:notes") == "keep\n"
        await app.undo().wait()
        assert file.read_text() == "working\n"
        assert repo.git("show", ":README.md") == "staged\n"
        assert untracked.read_bytes() == b"keep\n"
        assert not repo.git("stash", "list")


@pytest.mark.parametrize("branch", [False, True])
async def test_restore_stash_keeps_index_split_and_stash(repo, eventually, branch):
    base = repo.git("rev-parse", "HEAD")
    file = _overlap(repo)
    repo.git("stash", "push")
    selected = repo.git("rev-parse", "stash")
    repo.write("other", "next\n")
    repo.commit_all("later")
    later = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw and app.stash)
        await pilot.press("4", "n" if branch else "A")
        if branch:
            await eventually(lambda: isinstance(app.screen, InputScreen))
            await pilot.press("w", "i", "p", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert selected[:12] in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: app.snapshot.files[0].display == "MM")
        assert repo.git("branch", "--show-current").strip() == ("wip" if branch else "main")
        assert repo.git("rev-parse", "HEAD") == (base if branch else later)
        assert repo.git("show", ":README.md") == "staged\n"
        assert file.read_text() == "working\n"
        assert repo.git("rev-parse", "stash") == selected
        await app.undo().wait()
        assert not repo.git("status", "--porcelain")
        assert repo.git("rev-parse", "HEAD") == later
        assert repo.git("branch", "--show-current").strip() == "main"
        assert repo.git("rev-parse", "stash") == selected


@pytest.mark.parametrize("kind", ["overlap", "replaced", "renamed"])
async def test_staged_overlap_rejected_before_git_creates_stash(repo, eventually, kind):
    if kind == "overlap":
        file = _overlap(repo)
    else:
        if kind == "replaced":
            repo.git("rm", "README.md")
        else:
            repo.git("mv", "README.md", "other")
        file = repo.write("README.md", "working\n")
    index = repo.git("ls-files", "--stage")
    keys = Keymap.with_overrides({"stash": {"stash_staged": "X"}})
    app = LazysnakeApp(Git(repo.root), keymap=keys)
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw)
        await pilot.press("4", "X")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: app.command_log.lines)
        assert not app._undo_stack
        assert not repo.git("stash", "list")
        assert repo.git("ls-files", "--stage") == index
        assert file.read_text() == "working\n"


async def test_restore_stash_rejects_concurrent_push(repo, eventually):
    repo.write("README.md", "first\n")
    repo.git("stash", "push")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw and app.stash)
        await pilot.press("4", "A")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.write("README.md", "replacement\n")
        repo.git("stash", "push")
        await pilot.press("y")
        await eventually(lambda: len(app.stash) == 2)
        assert not app._undo_stack
        assert not repo.git("status", "--porcelain")


async def test_stash_rejects_replaced_index_after_confirmation(repo, eventually):
    repo.write("README.md", "first\n")
    repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw)
        await pilot.press("4", "S")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.write("README.md", "replacement\n")
        repo.git("add", "README.md")
        await pilot.press("y")
        await eventually(lambda: app.command_log.lines)
        assert not app._undo_stack
        assert not repo.git("stash", "list")
        assert repo.git("show", ":README.md") == "replacement\n"


async def test_apply_with_index_rejects_conflict_while_confirming(repo, eventually):
    repo.git("switch", "-c", "other")
    repo.write("README.md", "other\n")
    repo.commit_all("other")
    repo.git("switch", "main")
    repo.write("README.md", "main\n")
    repo.commit_all("main")
    repo.write("README.md", "stash\n")
    repo.git("stash", "push")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app._last_status_raw and app.stash)
        await pilot.press("4", "A")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("merge", "other", check=False)
        stages = repo.git("ls-files", "-u")
        assert stages
        await pilot.press("y")
        await eventually(lambda: app.snapshot.in_conflict)
        assert not app._undo_stack
        assert repo.git("ls-files", "-u") == stages
        assert repo.git("show", "stash:README.md") == "stash\n"
