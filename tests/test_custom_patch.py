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
