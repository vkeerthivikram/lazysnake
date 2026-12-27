"""Read-only commit and branch file exploration using real trees."""

from __future__ import annotations

from lazysnake.git import comparison
from lazysnake.git.comparison import Change, compare
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.history import FileHistoryScreen


async def test_root_and_rename_patches_are_path_scoped_and_bounded(repo, monkeypatch) -> None:
    git = Git(repo.root)
    root = await compare(git, repo.git("rev-parse", "HEAD").strip())
    assert root.base is None
    rows, more = await root.files(git)
    assert not more and rows == [Change("A", "README.md")]
    assert "+initial" in (await root.patch(git, rows[0]))[0]

    old, new = "-notes [12]", "-notes [34]"
    repo.write(old, "a\nb\nc\n")
    repo.commit_all("before")
    repo.git("mv", "--", old, new)
    repo.write(new, "a\nb\nd\n")
    repo.write("-notes 3", "unrelated\n")
    repo.commit_all("move")
    diff = await compare(git, repo.git("rev-parse", "HEAD").strip())
    rows, more = await diff.files(git)
    assert not more and len(rows) == 2
    rename = next(row for row in rows if row.status.startswith("R"))
    assert (rename.path, rename.old_path) == (new, old)
    raw, _ = await diff.patch(git, rename)
    assert "rename from " + old in raw and "+d" in raw and "unrelated" not in raw
    monkeypatch.setattr(comparison, "MAX_FILES", 1)
    assert await diff.files(git) == (rows[:1], True)
    monkeypatch.setattr(comparison, "MAX_HISTORY_BYTES", 5)
    assert await diff.files(git) == ([], True)


async def test_merge_commit_against_first_parent(repo) -> None:
    repo.git("switch", "-c", "topic")
    repo.write("other", "topic\n")
    repo.commit_all("topic change")
    repo.git("switch", "main")
    repo.write("ours", "main\n")
    repo.commit_all("main change")
    first_parent = repo.git("rev-parse", "HEAD").strip()
    repo.git("merge", "--no-edit", "topic")
    git = Git(repo.root)
    merged = await compare(git, repo.git("rev-parse", "HEAD").strip())
    assert merged.base == first_parent
    assert await merged.files(git) == ([Change("A", "other")], False)


async def test_commit_files_open_history_at_selected_revision(repo, eventually) -> None:
    root = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "later\n")
    repo.commit_all("rewrite readme")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
        files = app.screen
        assert files.target == root
        await eventually(lambda: any("+initial" in line.text for line in files.patch.lines))
        await pilot.press("y", "h")
        await eventually(lambda: isinstance(app.screen, FileHistoryScreen) and app.screen.entries)
        assert app.clipboard == "README.md"
        assert [entry.sha for entry in app.screen.entries] == [root]
        await pilot.press("escape", "enter")
        await eventually(lambda: app.focused is files.patch)
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack


async def test_compare_branch_toggle_and_blame_deleted_file(repo, eventually) -> None:
    common = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "-c", "topic")
    repo.write("topic", "their side\n")
    repo.commit_all("topic")
    repo.git("tag", "-a", "saved", "-m", "annotated")
    repo.git("switch", "main")
    repo.write("ours", "our side\n")
    repo.commit_all("ours")
    head = repo.git("rev-parse", "HEAD").strip()
    repo.write("ours", "worktree only\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
        files = app.screen
        assert files.comparison.base == common
        assert files.changes == [Change("A", "topic")]
        await pilot.press("d")
        await eventually(lambda: files.comparison.base == head and len(files.changes) == 2)
        assert files.selected.path == "topic"
        await pilot.press("up")
        await eventually(lambda: any("-our side" in line.text for line in files.patch.lines))
        await pilot.press("b")
        await eventually(lambda: app.screen.blame and app.screen.entries)
        assert app.screen.revision == head
        assert app.screen.entries[0].content == "our side"
        await pilot.press("escape", "d")
        await eventually(lambda: files.comparison.base == common and len(files.changes) == 1)
        await pilot.press("escape", "5", "enter")
        await eventually(lambda: app.screen is not files and app.screen.changes == files.changes)
        assert app.screen.target == files.target
        assert not app._undo_stack
    assert repo.git("rev-parse", "HEAD").strip() == head
    assert (repo.root / "ours").read_bytes() == b"worktree only\n"
