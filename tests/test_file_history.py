"""Exercise the file explorer against Git, including historical path resolution."""

from __future__ import annotations

from lazysnake.git import history
from lazysnake.git.history import blame_lines, file_history, revision_patch, tracked_files
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.history import FileHistoryScreen, TrackedFilesScreen


async def test_follow_rename_uses_literal_historical_paths(repo) -> None:
    old, new = "-note [12] file", "notes today"
    repo.write(old, "one\ntwo\nthree\n")
    repo.write("-note 1 file", "unrelated\n")
    repo.commit_all("original")
    repo.git("mv", "--", old, new)
    repo.write(new, "one\ntwo\nfour\n")
    repo.commit_all("renamed")
    repo.write(new, "one\ntwo\nfour\nlocal")
    git = Git(repo.root)

    rows, truncated = await file_history(git, new, 50)
    assert not truncated
    assert [(r.subject, r.path) for r in rows] == [("renamed", new), ("original", old)]
    assert await file_history(git, new, 1) == (rows[:1], True)
    patch, _ = await revision_patch(git, rows[1])
    assert "+three" in patch and "unrelated" not in patch
    rename_patch, _ = await revision_patch(git, rows[0])
    assert "rename from " + old in rename_patch
    assert "-three" in rename_patch and "+four" in rename_patch

    lines, more = await blame_lines(git, new)
    assert not more
    assert [(line.number, line.content, line.sha, line.path) for line in lines] == [
        (1, "one", rows[1].sha, old),
        (2, "two", rows[1].sha, old),
        (3, "four", rows[0].sha, new),
        (4, "local", None, new),
    ]
    assert await revision_patch(git, lines[0]) == (patch, False)
    assert "+local" in (await revision_patch(git, lines[-1]))[0]


async def test_blame_pages_and_c_quoted_filename(repo, monkeypatch) -> None:
    path = "smörgås.txt"
    repo.git("config", "core.quotePath", "true")
    repo.write(path, "a\nb\nc\nd\n")
    repo.commit_all("add file")
    git = Git(repo.root)
    monkeypatch.setattr(history, "BLAME_PAGE", 2)
    first, more = await blame_lines(git, path)
    assert more and [line.number for line in first] == [1, 2]
    assert all(line.path == path for line in first)
    second, more = await blame_lines(git, path, start=3)
    assert not more and [line.number for line in second] == [3, 4]


async def test_truncation_never_selects_partial_paths_or_lines(repo, monkeypatch) -> None:
    repo.write("one", "1\n")
    repo.write("two", "2\n")
    repo.commit_all("subject")
    git = Git(repo.root)
    monkeypatch.setattr(history, "MAX_TRACKED", 1)
    assert await tracked_files(git) == (["README.md"], True)
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", 55)
    assert await file_history(git, "one", 50) == ([], True)
    assert await blame_lines(git, "one") == ([], True)


def _preview(screen: FileHistoryScreen) -> str:
    return "\n".join(line.text for line in screen.patch.lines)


async def test_clean_file_finder_history_blame_and_copy(repo, eventually) -> None:
    first = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "initial\nedited\n")
    repo.write("extra [green].txt", "not relevant\n")
    repo.commit_all("second [message]")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.snapshot.branch == "main")
        await pilot.press("ctrl+t")
        await eventually(lambda: isinstance(app.screen, TrackedFilesScreen) and app.screen.paths)
        finder = app.screen
        await pilot.press("down")
        await eventually(lambda: finder.options.highlighted == 1)
        await pilot.press("r", "e", "a")
        await eventually(lambda: finder.matches == ["README.md"])
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, FileHistoryScreen) and app.screen.entries)
        log = app.screen
        await eventually(lambda: "+edited" in _preview(log))
        await pilot.press("down", "y")
        await eventually(lambda: app.clipboard == first and "+initial" in _preview(log))
        assert "+edited" not in _preview(log)
        await pilot.press("b")
        await eventually(lambda: app.screen.blame and app.screen.entries)
        assert app.screen.revision == first
        assert [row.content for row in app.screen.entries] == ["initial"]
        await pilot.press("escape", "escape")
        await eventually(lambda: app.screen is finder)
        await pilot.press("ctrl+b")
        await eventually(lambda: app.screen.blame and len(app.screen.entries) == 2)
        await pilot.press("enter")
        await eventually(lambda: app.focused is app.screen.patch)
        await pilot.press("escape", "escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
    assert repo.git("status", "--porcelain") == ""


async def test_staged_rename_and_uncommitted_blame(repo, eventually, monkeypatch) -> None:
    repo.git("mv", "README.md", "new.md")
    repo.write("new.md", "initial\nsecond\n")
    before = repo.git("status", "--porcelain")
    monkeypatch.setattr(history, "BLAME_PAGE", 1)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item is not None)
        await pilot.press("h")
        await eventually(lambda: app.screen.entries[0].path == "README.md")
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        await pilot.press("B")
        await eventually(lambda: app.screen.selected.content == "initial")
        await pilot.press("y")
        await eventually(lambda: app.clipboard == app.screen.selected.sha)
        committed = app.clipboard
        await pilot.press("]")
        await eventually(lambda: app.screen.selected.content == "second")
        await pilot.press("y")
        assert app.clipboard == committed
        await pilot.press("[")
        await eventually(lambda: app.screen.selected.content == "initial")
    assert repo.git("status", "--porcelain") == before


async def test_history_page_search_and_range_copy(repo, eventually):
    repo.write("README.md", "second\n")
    repo.commit_all("unique subject")
    repo.write("README.md", "third\n")
    repo.commit_all("last")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 3)
        screen = FileHistoryScreen(app.git, "README.md")
        app.push_screen(screen)
        await eventually(lambda: len(screen.entries) == 3)
        await pilot.press("/", *"unique", "enter")
        await eventually(lambda: screen.table.cursor_row == 1)
        await pilot.press("alt+z", "up", "y")
        await eventually(lambda: app.clipboard == "\n".join(c.sha for c in app.commits[:2]))
        assert screen.range_label.display
        await pilot.press("alt+z")
        await eventually(lambda: not screen.range_label.display)
