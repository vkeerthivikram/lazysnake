"""Keyboard tests for reviewing a patch and choosing visible files."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.diff_tools import ChangedPathScreen, LineOriginScreen, WhitespacePreview
from lazysnake.ui.modals import CommitScreen, InputScreen
from lazysnake.ui.paged import PAGE_SIZE
from lazysnake.ui.panels import MAX_DIFF_ROWS


async def test_range_across_pages_and_filtered_stage_all(repo, eventually):
    for index in range(PAGE_SIZE + 4):
        repo.write(f"src/{index:03}.py", "data\n")
    repo.write("not-included", "private\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item is not None)
        assert panel.select_file("src/061.py", staged=False)
        await pilot.press("shift+down", "shift+down", "shift+up")
        await eventually(lambda: panel.marked == {("src/061.py", False), ("src/062.py", False)})
        await pilot.press("escape", "v", "j", "j", "v", "space")
        await eventually(lambda: len(app.snapshot.staged_files) == 3)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == [
            "src/062.py",
            "src/063.py",
            "src/064.py",
        ]
        await pilot.press("alt+f", "s")
        await eventually(lambda: panel.status_filter.key == "s")
        assert all(row[1] for row in panel.rows if isinstance(row, tuple))
        await pilot.press("a")
        await eventually(lambda: not app.snapshot.staged_files)
        assert panel.rows == ["(no matches)"]
        await pilot.press("alt+f", "a", "/", *"src", "enter")
        await eventually(lambda: app.files_filter == "src")
        await pilot.press("a")
        await eventually(lambda: len(app.snapshot.staged_files) == PAGE_SIZE + 4)
        assert repo.git("status", "--short", "--", "not-included") == "?? not-included\n"


async def test_status_filter_removes_hidden_marks_and_jump_escapes_filter(repo, eventually):
    repo.write("src/alpha", "first\n")
    repo.commit_all("alpha")
    repo.write("src/alpha", "index\n")
    repo.git("add", "src/alpha")
    repo.write("src/alpha", "work\n")
    repo.write("new", "untouched\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item and panel.selected_item.staged_view)
        await pilot.press("x", "alt+f", "n")
        await eventually(lambda: panel.selected_item and panel.selected_item.entry.untracked)
        assert not panel.marked
        await pilot.press("ctrl+f")
        await eventually(lambda: isinstance(app.screen, ChangedPathScreen))
        await pilot.press(*"alpha", "down", "enter")
        diff = app.diff_view
        await eventually(lambda: diff.has_focus and diff.current_fd and not diff.reverse)
        assert "+work" in diff.current_fd.to_patch()
        assert panel.status_filter.key == "a"
        await pilot.press("ctrl+f", *"alpha", "enter")
        await eventually(lambda: diff.has_focus and diff.current_fd and diff.reverse)
        assert "+index" in diff.current_fd.to_patch()
        await pilot.press("c")
        await eventually(lambda: isinstance(app.screen, CommitScreen))
        await pilot.press("escape")
        assert repo.git("show", ":src/alpha") == "index\n"


async def test_jump_to_line_expands_context_then_restores_old_side(repo, eventually):
    base = "".join(f"line {n}\n" for n in range(120))
    repo.write("README.md", base)
    repo.commit_all("many rows")
    edited = base.replace("line 12\n", "changed\n")
    repo.write("README.md", edited)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter", "]")
        await eventually(lambda: diff.current_fd.hunks[0].new_start == 9)
        await pilot.press("g")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("9", "7", "enter")
        await eventually(lambda: diff.selected_line and diff.selected_line.new_no == 97)
        assert app.diff_context == MAX_DIFF_ROWS
        await pilot.press("g", "-", "1", "3", "enter")
        await eventually(lambda: diff.selected_line and diff.selected_line.old_no == 13)
        await pilot.press("=")
        await eventually(lambda: diff.current_fd.hunks[0].new_start == 9)
        assert diff.selected_line.content == "line 12"
        assert app.diff_context == 4
        await pilot.press("=", "y")
        await eventually(lambda: diff.selected_line and diff.selected_line.old_no == 13)
        await pilot.press("l")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("show", ":README.md") == edited


async def test_expanded_context_falls_back_for_oversized_hunk(repo, eventually):
    base = "first\n" + "body\n" * (MAX_DIFF_ROWS + 1)
    repo.write("README.md", base)
    repo.commit_all("long")
    repo.write("README.md", base.replace("first", "changed"))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd)
        await pilot.press("enter", "=")
        await app.workers.wait_for_complete()
        assert app.diff_context == 3 and not app.diff_view.current_fd.truncated
        assert app.diff_view.current_fd.hunks[0].new_count == 4
        assert repo.git("show", ":README.md") == base


@pytest.mark.parametrize("staged", [False, True])
async def test_ignore_space_is_read_only_and_preserves_selection(repo, eventually, staged):
    repo.write("README.md", "initial     \n")
    if staged:
        repo.git("add", "README.md")
        repo.write("README.md", "extra\n")
    before = repo.git("show", ":README.md"), repo.git("diff")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter")
        assert diff.select_line(1)
        await pilot.press("v", "w")
        await eventually(lambda: isinstance(app.screen, WhitespacePreview))
        assert not app.screen.files
        await pilot.press("space", "l", "d", "e", "escape")
        await eventually(lambda: diff.has_focus)
        assert diff.selection_anchor is not None
        assert (repo.git("show", ":README.md"), repo.git("diff")) == before
        assert not app._undo_stack


async def test_match_cycle_and_copy_multi_page_selection_without_markers(repo, eventually):
    repo.write("README.md", "foo = 1\nbar = 2\n")
    repo.commit_all("seed")
    inserted = ["bar = 300", "foo = 4"] + [f"other {n}" for n in range(PAGE_SIZE)]
    repo.write("README.md", "\n".join(inserted) + "\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter")
        assert diff.select_line(1)
        await pilot.press("M", "y")
        await eventually(lambda: app.clipboard == "bar = 2")
        await pilot.press("M", "y")
        await eventually(lambda: app.clipboard == "foo = 1")
        await pilot.press("M", "v", "end", "y")
        await eventually(lambda: app.clipboard == "\n".join(inserted))
        await pilot.press("Y")
        await eventually(lambda: app.clipboard == "README.md")
        assert not repo.git("diff", "--cached")


@pytest.mark.parametrize("staged", [False, True])
async def test_line_origin_uses_head_number_even_after_prefix_insertion(repo, eventually, staged):
    repo.write("README.md", "header\nold body\ntail\n")
    repo.commit_all("introduce body")
    commit = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "prefix\nheader\nold body\ntail\n")
    if not staged:
        repo.git("add", "README.md")
    repo.write("README.md", "prefix\nheader\nnew body\ntail\n")
    if staged:
        repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter")
        if not staged:
            await pilot.press("tab")
            await eventually(lambda: diff.current_fd and not diff.reverse)
        assert diff.select_line(2 if staged else 3, old=True)
        await pilot.press("B")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == commit and app.screen.entry.number == 2
        assert app.screen.entry.content == "old body"
        patch = app.screen.patch
        await eventually(lambda: patch.selected_row is not None)
        await app.wait_for_refresh()
        marked = patch.render_line(patch.selected_row - patch.scroll_offset.y)
        assert "old body" in marked.text
        assert any(segment.style and segment.style.reverse for segment in marked)
        await pilot.press("y")
        await eventually(lambda: app.clipboard == commit)
        await pilot.press("tab", "alt+left")
        await eventually(lambda: diff.has_focus)
        assert diff.reverse == staged
        assert diff.selected_line.old_no == (2 if staged else 3)
        assert diff.selected_line.content == "old body"
        await pilot.press("alt+right")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == commit and app.screen.entry.original_number == 2
        await pilot.press("alt+b")
        await eventually(lambda: diff.has_focus)
        await pilot.press("down")
        assert not diff.revisit_origin()


@pytest.mark.parametrize("staged", [False, True])
async def test_replacement_origin_and_newest_in_range(repo, eventually, staged):
    repo.write("README.md", "project title\n")
    repo.commit_all("title")
    title = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "project title\nsecond paragraph\n")
    repo.commit_all("body")
    body = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "project title amended\nXYZ\n")
    if staged:
        repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd)
        await pilot.press("enter")
        assert diff.select_line(1)
        await pilot.press("B")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == title
        await pilot.press("alt+left")
        await eventually(lambda: diff.has_focus)
        assert diff.selected_line.content == "project title amended"
        await pilot.press("down", "B")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == body
        await pilot.press("escape")
        await eventually(lambda: diff.has_focus)
        assert diff.select_line(2, old=True)
        await pilot.press("v", "up", "B")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == body
        await pilot.press("alt+left")
        await eventually(lambda: diff.has_focus)
        assert diff.selected_line.content == "project title"
        assert diff.selected_lines() == {0: {0, 1}}
        await pilot.press("alt+right")
        await eventually(lambda: isinstance(app.screen, LineOriginScreen))
        assert app.screen.entry.sha == body
        await pilot.press("alt+left", "v")
        await eventually(lambda: diff.has_focus and diff.selection_anchor is None)
        assert not diff.revisit_origin()


async def test_origin_across_disjoint_lines_requires_complete_blame(repo, monkeypatch):
    from lazysnake.git import history

    repo.write("README.md", "first\nmiddle\nlast\n")
    repo.commit_all("three lines")
    repo.write("README.md", "first\nmiddle\nlast revised\n")
    repo.commit_all("new ending")
    git = Git(repo.root)
    tip = repo.git("rev-parse", "HEAD").strip()
    lines = {1: "first", 3: "last revised"}
    entry = await history.recent_origin(git, "README.md", tip, lines)
    assert entry.sha == tip and entry.number == 3
    assert await history.recent_origin(git, "README.md", tip, {1: "changed"}) is None
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", 60)
    assert await history.recent_origin(git, "README.md", tip, lines) is None


async def test_jump_rendered_file_keeps_commit_focus_and_whitespace_toggles(repo, eventually):
    repo.write("a", "first\n" * 50)
    repo.write("b", "second\n" * 50)
    repo.commit_all("multi\n\nfile names in messages should not affect offsets")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(96, 28)) as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3")
        await eventually(lambda: "b" in app.main_view.locations)
        await pilot.press("alt+j")
        await eventually(lambda: isinstance(app.screen, ChangedPathScreen))
        await pilot.press("b", "enter")
        await eventually(lambda: app.commits_panel.has_focus and app.main_view.scroll_y > 0)
        row = int(app.main_view.scroll_y)
        assert app.main_view.lines[row].text.startswith("new file: b  (+")
        assert app.commits_panel.index == 0


async def test_whitespace_filter_never_exposes_filtered_hunks_to_stage(repo, eventually):
    from lazysnake.config import Config

    repo.write("README.md", "   initial\n")
    app = LazysnakeApp(Git(repo.root), Config(ignore_whitespace=True))
    async with app.run_test() as pilot:
        await eventually(
            lambda: any("No visible changes" in line.text for line in app.main_view.lines)
        )
        assert not app.diff_view.current_fd
        await pilot.press("enter")
        await eventually(lambda: app.main_view.has_focus)
        await pilot.press("alt+i")
        await eventually(lambda: app.diff_view.current_fd)
        await pilot.press("1", "enter")
        await eventually(lambda: app.diff_view.has_focus)
        await pilot.press("alt+i")
        await eventually(lambda: app.hide_whitespace and not app.diff_view.current_fd)
        assert not app._undo_stack
        assert repo.git("diff", "--cached") == ""
