"""Preview controls should never change the objects used for an apply."""

import pytest

from lazysnake.config import load_config
from lazysnake.git.comparison import resolve_commit
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.modals import RevisionsScreen


async def test_reverse_compare_and_repoint_symbolic_branch(repo, eventually):
    repo.git("branch", "base")
    original = repo.git("rev-parse", "HEAD").strip()
    repo.write("example", "delta\n")
    repo.commit_all("after")
    tip = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("alt+v")
        await eventually(lambda: isinstance(app.screen, RevisionsScreen))
        app.screen.base.value = "base"
        await pilot.press("enter", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
        screen = app.screen
        assert screen.direct and screen.comparison.base == original
        assert screen.changes[0].status == "A"
        await pilot.press("space")
        await eventually(lambda: screen.marked)
        repo.git("branch", "-f", "base", "HEAD")
        await pilot.press("R")
        await eventually(lambda: screen.changes and screen.changes[0].status == "D")
        assert not screen.marked
        assert (screen.comparison.base, screen.comparison.target) == (tip, original)
        await pilot.press("d")
        await eventually(lambda: not screen.direct and not screen.changes and screen.comparison)
        assert screen.comparison.base == original
        assert repo.git("status", "--porcelain") == ""


async def test_rename_change_applies_to_status_and_historical_diff(repo, eventually):
    repo.write("original", "same\nsame\nsame\none\n")
    repo.commit_all("old")
    repo.git("mv", "original", "renamed")
    repo.write("renamed", "same\nsame\nsame\ntwo\n")
    repo.git("add", "renamed")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        assert app.snapshot.files[0].orig_path == "original"
        app.rename_similarity = 95
        await pilot.press(")")
        await eventually(lambda: len(app.snapshot.files) == 2)
        assert app.rename_similarity == 100
        assert all(not row.orig_path for row in app.snapshot.files)
        repo.git("commit", "-m", "renamed")
        await app._refreshed()
        app.show_commit_files(app.commits[0])
        await eventually(
            lambda: isinstance(app.screen, ComparisonScreen) and len(app.screen.changes) == 2
        )
        app.rename_similarity = 55
        await pilot.press("(")
        await eventually(lambda: len(app.screen.changes) == 1)
        assert app.screen.changes[0].old_path == "original"
        assert app.screen.comparison.similarity == 50


async def test_ref_input_accepts_ancestry_and_rejects_options_and_objects(repo):
    git = Git(repo.root)
    assert await resolve_commit(git, "main~0") == repo.git("rev-parse", "HEAD").strip()
    for bad in ("-h", "--all", "unknown-name", "", "HEAD:README.md", "master\0name"):
        with pytest.raises(GitError):
            await resolve_commit(git, bad)


def test_similarity_config_clamps_and_tolerates_invalid_input(tmp_path):
    path = tmp_path / "config.toml"
    for value, expected in (("-20", 1), ("35", 35), ("500", 100), ('"wrong"', 50)):
        path.write_text(f"rename_similarity = {value}\n", newline="\n")
        assert load_config(path).rename_similarity == expected


async def test_renderer_changes_keep_selection_and_exact_patch(repo, eventually):
    repo.write("README.md", "initial\nspace \t test\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and diff.display)
        await pilot.press("enter", "end")
        await eventually(lambda: diff.has_focus and diff.selected_line is not None)
        diff.action_mark_lines()
        position = diff.position
        await pilot.press("|")
        await eventually(lambda: app.renderer == "compact")
        assert diff.selected_row.render().plain.startswith("+space")
        await pilot.press("|")
        await eventually(lambda: app.renderer == "whitespace")
        assert "space·→" in diff.selected_row.render().plain
        await pilot.press("\\")
        await eventually(lambda: app.renderer == "compact")
        assert diff.selection_anchor == position == diff.position
        await pilot.press("space")
        await eventually(lambda: app.snapshot.staged_files)
        assert repo.git("show", ":README.md") == "initial\nspace \t test\n"


async def test_same_hunks_reuse_widgets_without_accepting_stale_action(repo, eventually):
    repo.write("README.md", "different\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and not app.workers)
        row = diff.selected_row
        await pilot.press("space")
        await eventually(lambda: diff.current_fd and diff.reverse and not app.workers)
        assert diff.selected_row is row and row is not None
        diff.invalidate(keep_rows=True)
        await app.stage_from_diff("hunk").wait()
        assert repo.git("show", ":README.md") == "different\n"


async def test_line_mode_controls_space_and_discard(repo, eventually):
    path = repo.write("README.md", "initial\nfirst\nsecond\nthird\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and not app.workers)
        await pilot.press("enter", "a", "end", "space")
        await eventually(lambda: app.snapshot.staged_files and not app.workers)
        assert repo.git("show", ":README.md") == "initial\nthird\n"
        assert diff.line_mode
        assert app.files_panel.select_file("README.md", staged=False)
        app.action_focus_diff()
        await eventually(lambda: diff.current_fd and not diff.reverse and diff.has_focus)
        assert diff.select_line(2)
        await pilot.press("d", "y")
        await eventually(lambda: path.read_bytes() == b"initial\nsecond\nthird\n")
        assert repo.git("show", ":README.md") == "initial\nthird\n"
