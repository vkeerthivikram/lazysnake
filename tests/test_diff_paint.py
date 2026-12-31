"""Check that partial repaints give the same pixels and styles as a full redraw."""

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp


def rendered(view):
    return [list(strip) for strip in view.render_lines(view.outer_size.region)]


def compare_full_redraw(view):
    partial = rendered(view)
    view.refresh()
    assert rendered(view) == partial


async def test_short_diff_repaints_title_and_old_rows_only(repo, eventually, monkeypatch):
    repo.write("a", "base\n")
    repo.write("b", "base\n")
    repo.commit_all("two files")
    repo.write("a", "first\nold row\nanother stale row\n")
    repo.write("b", "second\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        view = app.diff_view
        await eventually(
            lambda: view.current_fd and view.current_fd.path == "a" and not app.workers
        )
        await app.wait_for_refresh()
        rendered(view)
        height = len(view.page_rows)
        called = set()
        original = view.render_line

        def observe(y):
            called.add(y)
            return original(y)

        with monkeypatch.context() as patch:
            patch.setattr(view, "render_line", observe)
            await pilot.press("j")
            await eventually(
                lambda: view.current_fd and view.current_fd.path == "b" and not app.workers
            )
            await app.wait_for_refresh()
            lines = [s.text for s in view.render_lines(view.outer_size.region)]
            assert "+second" in "".join(lines)
            assert "b  (" in lines[0]
            assert all("stale row" not in line for line in lines)
            assert called and max(called) < height
        compare_full_redraw(view)
        await pilot.press("k")
        await eventually(lambda: view.current_fd and view.current_fd.path == "a")
        await app.wait_for_refresh()
        compare_full_redraw(view)
        assert any("another stale row" in s.text for s in view.render_lines(view.outer_size.region))


async def test_loading_and_same_hunks_clear_marks_and_repaint_borders(repo, eventually):
    repo.write("README.md", "initial\nnew line\nsecond line\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)):
        view = app.diff_view
        await eventually(lambda: view.current_fd and not app.workers)
        await app.wait_for_refresh()
        fd = view.current_fd
        view.select_position(2)
        view.action_mark_lines()
        view.select_position(3)
        assert view.selection_anchor is not None
        rendered(view)
        view.invalidate(keep_rows=True)
        assert view.selected_row is None
        assert view.selection_anchor is None
        assert "Loading diff" in view.render_lines(view.outer_size.region)[0].text
        compare_full_redraw(view)
        view.set_diff(fd, reverse=True)
        assert view.position == 0 and view.selected_row
        assert "Space unstages" in view.render_lines(view.outer_size.region)[0].text
        compare_full_redraw(view)
        view.set_diff(fd, reverse=False)
        assert "Space unstages" not in view.render_lines(view.outer_size.region)[0].text
        compare_full_redraw(view)
        assert not repo.git("diff", "--cached")


async def test_fixed_track_stays_current_across_shrink_scroll_and_resize(repo, eventually):
    for name in ("a", "b", "c"):
        repo.write(name, "base\n")
    repo.commit_all("three files")
    repo.write("a", "first\n")
    repo.write("b", "".join(f"item-{i:02d}\n" for i in range(19)))
    repo.write("c", "".join(f"more-{i:02d}\n" for i in range(49)))
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        view = app.diff_view

        async def check(path, *, overflow):
            await eventually(
                lambda: view.current_fd and view.current_fd.path == path and not app.workers
            )
            await app.wait_for_refresh()
            await eventually(lambda: (view.max_scroll_y > 0) == overflow)
            track = view.vertical_scrollbar
            assert track.window_virtual_size == len(view.page_rows)
            assert (track.window_virtual_size > track.window_size) == overflow
            compare_full_redraw(view)

        await check("a", overflow=False)
        await pilot.press("j")
        await check("b", overflow=False)
        await pilot.resize_terminal(92, 24)
        await check("b", overflow=True)
        await pilot.press("enter", "end")
        await eventually(lambda: view.scroll_offset.y > 0)
        assert any("item-18" in strip.text for strip in view.render_lines(view.outer_size.region))
        await pilot.press("escape", "k")
        await check("a", overflow=False)
        await eventually(lambda: view.scroll_offset.y == 0)
        await pilot.resize_terminal(125, 42)
        await pilot.press("j", "j")
        await check("c", overflow=True)
        await pilot.press("k")
        await check("b", overflow=False)
        assert not repo.git("diff", "--cached")
