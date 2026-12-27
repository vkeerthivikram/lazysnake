"""Real Git checks for Files menu choices."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen


async def test_copy_both_sides(repo, eventually, monkeypatch):
    repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    repo.write("README.md", "working\n")
    app = LazysnakeApp(Git(repo.root))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    async with app.run_test() as pilot:
        await app._refreshed()
        for key, expected in [("s", "+staged"), ("w", "+working"), ("P", str(repo.root))]:
            await pilot.press("ctrl+o", key)
            await eventually(lambda: bool(copied))
            assert expected in copied.pop()


async def test_exclude_literal(repo, eventually):
    path = "x [1]2"
    repo.write(path, "private")
    repo.write("x 12", "other")
    exclude = repo.root / ".git/info/exclude"
    exclude.write_bytes(b"# existing")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await app.exclude_file(next(f for f in app.snapshot.files if f.path == path)).wait()
        assert exclude.read_bytes().startswith(b"# existing\n/")
        assert repo.git("ls-files", "-o", "--exclude-standard").strip() == "x 12"
        await pilot.press("I", "e")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("add", "x 12")
        before = exclude.read_bytes()
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert exclude.read_bytes() == before


@pytest.mark.parametrize("key", ["u", "U", "a", "i", "s"])
async def test_stash_options(repo, eventually, key):
    base = repo.git("rev-parse", "HEAD")
    path = repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    if key != "s":
        repo.write("README.md", "working\n")
    extra = repo.write("local", "private")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("alt+s", key)
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("m", "s", "g", "enter")
        await eventually(lambda: app.stash and not app.workers)
        assert "msg" in repo.git("stash", "list")
        assert repo.git("rev-parse", "HEAD") == base
        assert extra.exists() == (key != "U")
        assert bool(repo.git("diff", "--cached")) == (key in ("i", "u"))
        assert not repo.git("diff")
        if key == "u":
            assert repo.git("show", "stash^1:README.md") == "staged\n"
            assert repo.git("show", "stash^2:README.md") == "staged\n"
            assert repo.git("show", "stash:README.md") == "working\n"
            assert path.read_text() == "staged\n"
            repo.git("stash", "apply", "--index")
            assert path.read_text() == "working\n"
            assert repo.git("show", ":README.md") == "staged\n"
