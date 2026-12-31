"""Search the correct side of a partial change and edit only what was chosen."""

from __future__ import annotations

import pytest
from textual.widgets import Input

from lazysnake.git.grep import grep
from lazysnake.git.runner import Git
from lazysnake.ui.actions import views
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import GrepMatch, GrepScreen, InputScreen
from lazysnake.ui.preview import CONTEXT_LINES, GrepPreviewScreen


async def _search(app, pilot, eventually, key, term):
    await pilot.press(key)
    await eventually(lambda: isinstance(app.screen, InputScreen))
    app.screen.query_one(Input).value = term
    await pilot.press("enter")
    await eventually(lambda: isinstance(app.screen, GrepScreen))
    return app.screen


def _selected(app):
    dv = app.diff_view
    row = dv.selected_row
    if not row or row.line_index is None:
        return None
    return dv.current_fd.hunks[row.hunk_index].lines[row.line_index].content


async def test_search_both_sides_then_stage_and_unstage_one_match(repo, eventually):
    path = "feature [1].txt"
    repo.write(path, "start\nold\nlast\n")
    repo.commit_all("baseline")
    repo.write(path, "start\n--color[blue]\nother\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        results = await _search(app, pilot, eventually, "ctrl+g", "--color[blue]")
        assert not results.cached
        assert results.matches == [(path, 2, "--color[blue]")]
        await pilot.press("l")
        await eventually(lambda: app.diff_view.reverse and _selected(app) == "--color[blue]")
        assert repo.git("show", f":{path}") == "start\n--color[blue]\nlast\n"

        # Make the index-only text impossible to find in the working tree.
        repo.write(path, "start\nworking\nother\n")
        results = await _search(app, pilot, eventually, "ctrl+k", "--color[blue]")
        assert results.cached
        assert results.matches == [(path, 2, "--color[blue]")]
        await pilot.press("l")
        await eventually(lambda: not app.snapshot.staged_files)
        assert repo.git("show", f":{path}") == "start\nold\nlast\n"
        assert (repo.root / path).read_bytes() == b"start\nworking\nother\n"


async def test_enter_lands_on_correct_partial_side_and_page(repo, eventually):
    repo.write("f", "base\n")
    repo.commit_all("baseline")
    repo.write("f", "base\n" + "index\n" * 90)
    repo.git("add", "f")
    repo.write("f", "base\n" + "index\n" * 90 + "working\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await _search(app, pilot, eventually, "ctrl+g", "working")
        await pilot.press("enter")
        await eventually(lambda: not app.diff_view.reverse and _selected(app) == "working")
        results = await _search(app, pilot, eventually, "ctrl+k", "index")
        box = results.query_one("#grep-box")
        view = results.query_one("#grep-list")
        await eventually(
            lambda: view.region.height > 0 and view.region.bottom <= box.content_region.bottom
        )
        await pilot.press("end", "enter")
        await eventually(
            lambda: (
                app.diff_view.reverse
                and _selected(app) == "index"
                and app.diff_view.selected_row.line_index == 90
            )
        )
        assert not app._undo_stack


async def test_space_unstages_only_the_literal_search_path(repo, eventually):
    for path in ("f[1]", "f1"):
        repo.write(path, "base\n")
    repo.commit_all("baseline")
    repo.write("f[1]", "target\n")
    repo.write("f1", "preserve\n")
    repo.git("add", "-A")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await _search(app, pilot, eventually, "ctrl+k", "target")
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.staged_files) == 1)
        assert repo.git("show", ":f[1]") == "base\n"
        assert repo.git("show", ":f1") == "preserve\n"


@pytest.mark.parametrize("case", ["unchanged", "changed", "truncated", "stale file"])
async def test_unsafe_search_actions_do_not_write_the_index(repo, monkeypatch, case):
    repo.write("f", "same\nold\n")
    repo.commit_all("baseline")
    repo.write("f", "same\nnew\n")
    if case == "truncated":
        monkeypatch.setattr(views, "MAX_DIFF_OUTPUT_BYTES", 48)
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda message, **kw: notes.append(str(message)))
    async with app.run_test():
        await app._refreshed()
        if case == "unchanged":
            line, content = 1, "same"
        else:
            line, content = 2, "new"
        if case in ("changed", "stale file"):
            repo.write("f", "same\nnewer\n")
        notes.clear()
        await app._jump_worker(
            GrepMatch("f", line, content, stage=True, line_only=case != "stale file")
        )
        assert notes
        assert repo.git("diff", "--cached") == ""


async def test_multiline_path_not_confused_with_same_named_suffix(repo):
    path = "prefix\nfile.txt"
    try:
        repo.write(path, "needle\n")
    except OSError:
        pytest.skip("filesystem does not support newlines in paths")
    repo.write("file.txt", "needle\n")
    repo.commit_all("odd paths")
    repo.git("config", "grep.column", "true")
    repo.git("config", "color.grep", "always")
    matches, truncated = await grep(Git(repo.root), "needle", cached=True, limit=10)
    assert not truncated
    assert sorted(matches) == [("file.txt", 1, "needle"), (path, 1, "needle")]


@pytest.mark.parametrize("index_only", [False, True])
async def test_edit_during_checkpoint_blocks_staging_the_old_search_result(
    repo, monkeypatch, index_only
):
    repo.write("f", "old\n")
    repo.commit_all("baseline")
    repo.write("f", "selected\n")
    app = LazysnakeApp(Git(repo.root))
    checkpoint = app._checkpoint

    async def edit_after_snapshot(*, index_scope):
        assert index_scope.paths == {"f"}
        snapshot = await checkpoint(index_scope=index_scope)
        repo.write("f", "changed by editor\n")
        return snapshot

    if index_only:
        verify = app._verify_diff

        async def edit_after_index_copy(*args):
            index = repo.root / ".git" / "index"
            assert index.with_suffix(".lock").read_bytes() == index.read_bytes()
            repo.write("f", "changed by editor\n")
            await verify(*args)

        monkeypatch.setattr(app, "_verify_diff", edit_after_index_copy)
    else:
        # A non-default index environment selects the full checkpoint fallback.
        monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git" / "index"))
        monkeypatch.setattr(app, "_checkpoint", edit_after_snapshot)
    async with app.run_test():
        await app._refreshed()
        await app._jump_worker(GrepMatch("f", 1, "selected", stage=True, line_only=True))
        assert (repo.root / "f").read_bytes() == b"changed by editor\n"
        assert repo.git("show", ":f") == "old\n"
        assert not (repo.root / ".git" / "index.lock").exists()
        assert not app._undo_stack


async def test_cancel_keeps_the_filter_but_empty_submission_clears_it(repo, eventually):
    repo.write("first", "1\n")
    repo.write("second", "2\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        app.set_filter("files", "first")
        await pilot.press("/", "escape")
        await eventually(lambda: not isinstance(app.screen, InputScreen))
        assert app.files_filter == "first"
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        app.screen.query_one(Input).value = ""
        await pilot.press("enter")
        await eventually(lambda: app.files_filter is None)


async def test_enter_on_clean_result_centers_a_bounded_scrollable_preview(repo, eventually):
    path = "notes[1].txt"
    repo.write(path, "".join(f"find {n}\n" for n in range(1, 401)))
    repo.commit_all("long tracked file")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await app._refreshed()
        original = app.screen
        results = await _search(app, pilot, eventually, "ctrl+g", "find")
        target = results.matches[-1][1]
        await pilot.press("end", "enter")
        await eventually(lambda: isinstance(app.screen, GrepPreviewScreen))
        preview = app.screen
        view = preview.view
        await eventually(lambda: view.scroll_y > 0 and len(view.lines) == 2 * CONTEXT_LINES + 1)
        center = view.scroll_y
        assert center < preview.row < center + view.size.height
        assert view.lines[preview.row].text.endswith(f"find {target}")
        assert view.lines[0].text.endswith(f"find {target - CONTEXT_LINES}")
        assert view.lines[-1].text.endswith(f"find {target + CONTEXT_LINES}")
        assert path in str(preview.info.render())
        await pilot.press("j")
        await eventually(lambda: view.scroll_y == center + 1)
        await pilot.press("k")
        await eventually(lambda: view.scroll_y == center)
        await pilot.press("pagedown")
        await eventually(lambda: view.scroll_y > center)
        await pilot.press("m")
        await eventually(lambda: view.scroll_y == center)
        await pilot.press("escape")
        await eventually(lambda: app.screen is original)
        assert app.files_filter is None
        assert not app._undo_stack
        assert repo.git("status", "--porcelain") == ""


async def test_clean_index_preview_uses_index_and_escapes_context(repo, eventually):
    path = "note[1]"
    repo.write(path, "").write_bytes(
        b"\xff\x1b[31m[red]literal[/red]\n" + b"x" * 120 + b"needle" + b"!" * 100_000 + b"\n"
    )
    repo.write("note1", "wrong file\n")
    repo.commit_all("index")
    repo.write(path, "worktree text\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await app._refreshed()
        await _search(app, pilot, eventually, "ctrl+k", "needle")
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, GrepPreviewScreen))
        preview = app.screen
        await eventually(lambda: preview.view.scroll_x > 0)
        lines = preview.view.lines
        assert len(lines) == 2
        assert lines[0].text.endswith(r"\udcff\x1b[31m[red]literal[/red]")
        assert "needle" in lines[1].text
        assert lines[1].text.endswith("[line truncated]")
        assert len(lines[1].text) < 4200
        assert repo.git("diff", "--cached") == ""
        assert (repo.root / path).read_bytes() == b"worktree text\n"


async def test_unchanged_hit_outside_a_diff_hunk_gets_context(repo, eventually):
    unchanged = "needle\n" + "same\n" * 30
    repo.write("f", unchanged + "old\n")
    repo.commit_all("baseline")
    repo.write("f", unchanged + "new\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await _search(app, pilot, eventually, "ctrl+g", "needle")
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, GrepPreviewScreen))
        await eventually(lambda: app.screen.view.lines[0].text.endswith("needle"))
        assert app.screen.view.lines[-1].text.endswith("new")
        assert not app._undo_stack


@pytest.mark.parametrize("replacement", ["edited", "directory"])
async def test_clean_preview_rejects_a_changed_match_at_the_same_line(
    repo, eventually, replacement
):
    repo.write("f", "needle before\n")
    repo.commit_all("before")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await _search(app, pilot, eventually, "ctrl+g", "needle")
        if replacement == "directory":
            repo.git("mv", "f", "renamed")
            repo.write("f/child", "needle before\n")
        else:
            repo.write("f", "needle after\n")
        repo.commit_all("after")
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, GrepPreviewScreen))
        await eventually(lambda: "Match changed" in str(app.screen.info.render()))
        assert not app.screen.view.lines
        assert not app._undo_stack
