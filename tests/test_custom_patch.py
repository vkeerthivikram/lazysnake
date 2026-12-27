"""Historical line selections are pinned, reviewed and applied only to clean paths."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.custom_patch import PatchLines, PatchReview
from lazysnake.ui.modals import ConfirmScreen


@pytest.mark.parametrize("stale", [True, False])
async def test_review_reverse_one_historical_line(repo, eventually, stale):
    path = repo.write("README.md", "initial\nnew\n")
    repo.commit_all("added one")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        screen = app.screen
        await pilot.press("enter", "l")
        await eventually(lambda: isinstance(app.screen, PatchLines))
        await pilot.press("space", "y")
        await eventually(lambda: "+new" in app.clipboard)
        await pilot.press("s")
        await eventually(lambda: app.screen is screen and app.custom_patch.parts)
        await pilot.press("escape", "ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press("r")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if stale:
            repo.write("README.md", "initial\nnew\nlater\n")
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert repo.git("show", ":README.md") == "initial\nnew\n"
        if stale:
            assert path.read_bytes() == b"initial\nnew\nlater\n"
            assert not app._undo_stack
        else:
            assert path.read_bytes() == b"initial\n"
            await app.undo().wait()
            assert path.read_bytes() == b"initial\nnew\n"


async def test_save_multiple_paths_reapply_only_selected_hunks(repo, eventually):
    data = "same\n" * 20
    for name in ["a", "b"]:
        repo.write(name, data)
    repo.commit_all("base")
    repo.git("switch", "-c", "patch")
    for name in ["a", "b"]:
        repo.write(name, "first\n" + data + "last\n")
    repo.commit_all("changes")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        screen = ComparisonScreen(app.git, tip, "review")
        app.push_screen(screen)
        await eventually(lambda: screen.selected)
        for i in range(2):
            if i:
                await pilot.press("down")
            await pilot.press("l")
            await eventually(lambda: isinstance(app.screen, PatchLines))
            await pilot.press("h", "s")
            await eventually(lambda: app.screen is screen)
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        assert app.screen.patch.paths == ("a", "b")
        assert "+last" not in app.screen.patch.text
        await pilot.press("a", "y")
        await app.workers.wait_for_complete()
        for name in ["a", "b"]:
            assert (repo.root / name).read_text() == "first\n" + data
            assert repo.git("show", ":" + name) == data


@pytest.mark.parametrize("mode", ["i", "b", "n", "d", "older", "newer", "stale"])
async def test_move_patch_preserves_unselected_lines_and_undo(repo, eventually, mode):
    repo.write("other", "before\n")
    repo.commit_all("before")
    path = repo.write("README.md", "initial\nselected\nremaining\n")
    repo.commit_all("source")
    source = repo.git("rev-parse", "HEAD").strip()
    repo.write("other", "after\n")
    repo.commit_all("after")
    old = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        await pilot.press("l")
        await eventually(lambda: isinstance(app.screen, PatchLines))
        await pilot.press("space", "s")
        await eventually(lambda: app.custom_patch.parts)
        await pilot.press("escape")
        if mode in ("older", "newer"):
            await pilot.press("down" if mode == "older" else "up")
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press({"older": "m", "newer": "m", "stale": "i"}.get(mode, mode))
        if mode in ("b", "n"):
            await pilot.press(*"custom", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert source[:12] in app.screen.prompt
        if mode == "stale":
            repo.write("README.md", "unreviewed\n")
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        if mode == "stale":
            assert repo.git("rev-parse", "HEAD") == old
            assert path.read_bytes() == b"unreviewed\n"
            return
        assert repo.git("rev-parse", "HEAD") != old
        assert repo.git("show", "HEAD:other") == "after\n"
        full = "initial\nselected\nremaining\n"
        rest = "initial\nremaining\n"
        assert repo.git("show", "HEAD:README.md") == (rest if mode in ("i", "d") else full)
        assert path.read_bytes() == (rest if mode == "d" else full).encode()
        assert repo.git("show", ":README.md") == (rest if mode == "d" else full)
        if mode in ("b", "older"):
            assert repo.git("show", "HEAD^^:README.md") == "initial\nselected\n"
        if mode in ("n", "newer"):
            previous = "HEAD^^" if mode == "n" else "HEAD^"
            assert repo.git("show", previous + ":README.md") == rest
        if mode in ("b", "n"):
            assert repo.git("log", "--format=%s").splitlines().index("custom") == (
                2 if mode == "b" else 1
            )
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD") == old
        assert not repo.git("status", "--porcelain")
