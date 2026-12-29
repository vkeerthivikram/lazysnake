"""Keep the first render small without changing list layout or key handling."""

import asyncio
import subprocess
import sys

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.paged import PAGE_SIZE


async def test_first_preview_does_not_wait_for_history(repo, eventually, monkeypatch):
    repo.write("README.md", "available now\n")
    git = await Git.discover(repo.root)
    app = LazysnakeApp(git)
    release = asyncio.Event()
    calls = []
    run = git.run

    async def observe(*args, **kwargs):
        if args[0] == "log":
            await release.wait()
        if args[0] == "diff":
            calls.append(args)
        return await run(*args, **kwargs)

    monkeypatch.setattr(git, "run", observe)
    async with app.run_test() as pilot:
        try:
            await eventually(lambda: app.diff_view.current_fd and app._refresh_running)
            await app.wait_for_refresh()
            assert any(
                "available now" in row.text for row in app.screen._compositor.render_strips()
            )
        finally:
            release.set()
        # _refreshed() would explicitly request a second, forced refresh.
        await eventually(lambda: not app._refresh_running and app.commits_panel.selected_item)
        await pilot.pause()
        assert len(calls) == 1


async def test_slow_preview_releases_paint_and_cancels_on_next_key(repo, eventually, monkeypatch):
    from lazysnake.ui.actions import views

    for name in ("a", "b", "c"):
        repo.write(name, "base\n")
    repo.commit_all("three files")
    for name in ("a", "b", "c"):
        repo.write(name, f"current-{name}\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and not app.workers)
        started, cancelled = asyncio.Event(), asyncio.Event()
        calls = []
        original = views.read_file_diff

        async def observe(git, path, staged, context):
            calls.append(path)
            if path == "b":
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return await original(git, path, staged, context)

        monkeypatch.setattr(views, "read_file_diff", observe)
        await pilot.press("j")
        await eventually(started.is_set)
        await app.wait_for_refresh()
        assert app.files_panel.selected_key() == ("b", False)
        assert diff.current_fd is None
        assert any("Loading diff" in row.text for row in app.screen._compositor.render_strips())
        # An ordinary poll must not cancel and restart the same blocked read.
        await app._refreshed(force=False)
        assert not cancelled.is_set()
        await pilot.press("j")
        await eventually(cancelled.is_set)
        await eventually(lambda: diff.current_fd and diff.current_fd.path == "c")
        await app._refreshed(force=False)
        await eventually(lambda: not app.workers)
        await app.wait_for_refresh()
        assert calls == ["b", "c"]
        assert any("current-c" in row.text for row in app.screen._compositor.render_strips())

        # A second edit leaves the same porcelain status but needs a new diff.
        status = app._last_status_raw
        repo.write("c", "external edit of c\n")
        await app._refreshed(force=False)
        await eventually(
            lambda: diff.current_fd and "+external edit of c" in diff.current_fd.to_patch()
        )
        assert app._last_status_raw == status
        assert calls == ["b", "c", "c"]
        assert not repo.git("diff", "--cached")


async def test_scrolled_diff_click_stages_only_visible_line(repo, eventually):
    repo.write("README.md", "initial\n" + "".join(f"selected-{i:03}\n" for i in range(56)))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        view = app.diff_view
        await eventually(lambda: view.current_fd)
        await pilot.press("enter", "end")
        await eventually(lambda: view.scroll_y > 0)
        view.scroll_to(y=0, animate=False, immediate=True)
        await pilot.press("end")
        await eventually(lambda: view.scroll_y > 0)
        row = view.page_rows[view.scroll_offset.y + 2]
        expected = view.current_fd.hunks[row.hunk_index].lines[row.line_index].content
        await pilot.click(view, offset=(4, 3))
        await eventually(lambda: view.selected_row is row)
        await pilot.press("l")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("show", ":README.md") == f"initial\n{expected}\n"


async def test_long_confirmation_wraps_and_scrolls_without_accepting(repo, eventually):
    from lazysnake.ui.modals import ConfirmScreen

    app = LazysnakeApp(Git(repo.root))
    accepted = []
    async with app.run_test(size=(60, 18)) as pilot:
        await app._refreshed()
        app.confirm(
            "Review these changes\n" + "a path to review\n" * 12 + "Last path",
            lambda: accepted.append(True),
        )
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.pause()
        label = app.screen.query_one("#confirm-prompt")
        assert label.region.width <= label.parent.content_region.width
        scroll = app.screen.query_one("#confirmation-scroll")
        assert scroll.max_scroll_y > 1
        await pilot.press("down", "j")
        await eventually(lambda: scroll.scroll_y >= 2)
        await pilot.press("k", "up")
        await eventually(lambda: scroll.scroll_y == 0)
        await pilot.press(*["j"] * 10)
        await pilot.pause()
        assert any("Last path" in row.text for row in app.screen._compositor.render_strips())
        await pilot.press("escape")
        assert not accepted


async def test_short_diff_replaces_page_without_stale_staging_coordinates(repo, eventually):
    repo.write("a", "one\n")
    repo.write("b", "two\n")
    repo.commit_all("two files")
    repo.write("a", "one\n" + "wide\n" * (PAGE_SIZE + 7))
    repo.write("b", "two\nshort\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        view = app.diff_view
        await eventually(lambda: view.current_fd and view.current_fd.path == "a")
        assert len(view.page_rows) == PAGE_SIZE
        assert not view.children
        await pilot.press("enter", "end")
        assert view.page_start == PAGE_SIZE
        assert view.selected_row.render().plain.endswith("wide")
        await pilot.press("escape", "j")
        await eventually(lambda: view.current_fd and view.current_fd.path == "b")
        assert view.page_start == 0
        assert len(view.rows) < PAGE_SIZE
        assert len(view.page_rows) == len(view.rows) == view.virtual_size.height
        assert all("wide" not in row.text.plain for row in view.page_rows)
        await app.wait_for_refresh()
        assert "wide" not in "\n".join(row.text for row in app.screen._compositor.render_strips())
        await pilot.press("enter", "end", "down")
        view.index = PAGE_SIZE - 1
        assert view.position == len(view.rows) - 1
        assert view.selected_row.render().plain.endswith("short")
        await pilot.press("l")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("diff", "--cached", "--name-only") == "b\n"
        assert repo.git("show", ":b") == "two\nshort\n"
        assert repo.git("show", ":a") == "one\n"


def test_first_import_skips_optional_screens(tmp_path):
    # Other tests import these screens during collection. Start with a clean interpreter.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from pathlib import Path
from lazysnake.config import Config
from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp

app = LazysnakeApp(Git(Path.cwd()), config=Config())
screens = {"modals", "diff_tools", "patch_editor", "history", "comparison", "conflicts",
           "custom_patch"}
loaded = {name for name in screens if f"lazysnake.ui.{name}" in sys.modules}
assert not loaded, loaded
tools = {"bisect", "flow", "conflicts", "difftool", "grep",
         "comparison", "selection", "history_actions"}
loaded = {name for name in tools if f"lazysnake.git.{name}" in sys.modules}
assert not loaded, loaded
assert "lazysnake.rebase" not in sys.modules

patch = app.custom_patch
assert not patch.parts and app.custom_patch is patch
from lazysnake.ui.custom_patch import CustomPatch
other = LazysnakeApp(Git(Path.cwd()), config=Config())
replacement = CustomPatch()
other.custom_patch = replacement
assert other.custom_patch is replacement
assert app.custom_patch is patch
""",
        ],
        cwd=tmp_path,
        check=True,
    )


async def test_long_sidebar_labels_and_diff_at_80_columns(repo, eventually):
    path = "界" * 40 + ".txt"
    repo.write(path, "before\n")
    repo.commit_all("Long subject " * 10)
    repo.write(path, "changed " * 40 + "\n")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await eventually(
            lambda: app.files_panel.selected_item and app.files_panel.selected_item.region.height
        )
        row = app.files_panel.selected_item
        assert row.entry.path == path
        assert row.region.height == 1
        await pilot.press(*["L"] * 6)
        await eventually(lambda: app.files_panel.scroll_x == app.files_panel.max_scroll_x > 0)
        await app.wait_for_refresh()
        line = app.screen._compositor.render_strips()[row.region.y]
        assert ".txt" in line.crop(0, app.files_panel.region.width).text
        await pilot.press(*["H"] * 6)
        await eventually(lambda: app.files_panel.scroll_x == 0)
        await pilot.press("enter", "L")
        await eventually(lambda: app.diff_view.scroll_x > 0)
        await pilot.press("H")
        await eventually(lambda: app.diff_view.scroll_x == 0)
        await pilot.press("escape", "3")
        await eventually(
            lambda: (
                app.commits_panel.has_focus
                and app.commits_panel.selected_item
                and app.commits_panel.selected_item.region.height == 2
            )
        )
        await pilot.press("L")
        await eventually(lambda: app.commits_panel.scroll_x == 10)
        await pilot.press("H", "j")
        await eventually(lambda: app.commits_panel.selected_item.commit.subject == "initial commit")


async def test_last_cells_of_tabbed_wide_diff_are_visible(repo, eventually):
    original = "x\t" * 38 + "最終行"
    repo.write("README.md", original + "\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and not app.workers)
        await pilot.press("enter", "end")
        await eventually(lambda: diff.selected_line and diff.selected_line.content == original)
        assert diff.virtual_size.height == len(diff.page_rows)
        assert diff.virtual_size.width > 280
        diff.scroll_to(x=diff.max_scroll_x, animate=False)
        await eventually(lambda: diff.scroll_x == diff.max_scroll_x and diff.scroll_x > 220)
        await app.wait_for_refresh()
        # Inspect actual cells at the far right, including double-width characters.
        y = diff.scrollable_content_region.y + diff.index - diff.scroll_offset.y
        assert "最終行" in app.screen._compositor.render_strips()[y].text
        await pilot.press("l")
        await eventually(lambda: app.snapshot.staged_files)
        assert original in repo.git("show", ":README.md")


async def test_small_diff_resizes_and_repaints_after_navigation(repo, eventually):
    repo.write("a", "old\n")
    repo.write("b", "old\n")
    repo.commit_all("two paths")
    repo.write("a", "left\n")
    repo.write("b", "x" * 50 + "right-edge\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(150, 42)) as pilot:
        view = app.diff_view
        await eventually(lambda: view.current_fd and view.current_fd.path == "a")
        await pilot.press("j")
        await eventually(lambda: view.current_fd and view.current_fd.path == "b")
        await app.wait_for_refresh()
        assert view.max_scroll_x == 0
        assert any("right-edge" in row.text for row in app.screen._compositor.render_strips())
        await pilot.resize_terminal(76, 24)
        await eventually(lambda: view.max_scroll_x > 0)
        view.scroll_to(x=view.max_scroll_x, animate=False, immediate=True)
        await app.wait_for_refresh()
        assert any("right-edge" in row.text for row in app.screen._compositor.render_strips())
        await pilot.resize_terminal(150, 42)
        await eventually(lambda: view.max_scroll_x == 0)
        await pilot.press("k")
        await eventually(lambda: view.current_fd and view.current_fd.path == "a")
        await app.wait_for_refresh()
        assert not any("right-edge" in row.text for row in app.screen._compositor.render_strips())


async def test_in_place_staging_refresh_updates_selection_and_status(repo, eventually):
    for name in ("a", "b"):
        repo.write(name, "initial\n")
    repo.commit_all("tracked")
    for name in ("a", "b"):
        repo.write(name, "modified\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item)
        await pilot.press("j")
        await eventually(lambda: panel.selected_key() == ("b", False))
        row = panel.selected_item
        for staged in (True, False):
            await pilot.press("a")
            await eventually(lambda staged=staged: panel.selected_key() == ("b", staged))
            assert panel.selected_item is row
            assert row.key == ("b", staged)
            await eventually(
                lambda staged=staged: app.diff_view.current_fd and app.diff_view.reverse == staged
            )
            await app.wait_for_refresh()
            heading = "Staged changes" if staged else "Unstaged changes"
            assert any(heading in strip.text for strip in app.screen._compositor.render_strips())
        assert not repo.git("diff", "--cached")


async def test_recent_preview_reuses_only_current_worktree_index_and_context(repo, monkeypatch):
    from lazysnake.ui.actions import views

    git = Git(repo.root)
    repo.write("README.md", "first\n")
    previews = views.RecentDiffs()
    original = views.read_file_diff
    calls = []

    async def record(*args):
        calls.append(args[1])
        return await original(*args)

    monkeypatch.setattr(views, "read_file_diff", record)
    (fd,) = await previews.read(git, "README.md", False, 3)
    assert await previews.get(git, "README.md", 3) is fd
    assert await previews.get(git, "README.md", 5) is None
    assert calls == ["README.md"]
    repo.write("README.md", "second\n")
    assert await previews.get(git, "README.md", 3) is None
    await previews.read(git, "README.md", False, 3)
    repo.git("add", "README.md")
    assert await previews.get(git, "README.md", 3) is None
    repo.write("README.md", "third\n")
    await previews.read(git, "README.md", False, 3)
    repo.write(".gitattributes", "README.md -diff\n")
    assert await previews.get(git, "README.md", 3) is None


async def test_revisited_patch_never_bypasses_stage_validation(repo, eventually):
    from lazysnake.config import Config

    for name in ("a", "b"):
        repo.write(name, "base\n")
    repo.commit_all("base")
    repo.write("a", "base\nchosen\n")
    repo.write("b", "base\nsecond\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd)
        first = app.diff_view.current_fd
        await pilot.press("j")
        await eventually(lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == "b")
        await pilot.press("k")
        await eventually(lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == "a")
        assert app.diff_view.current_fd is first
        repo.write("a", "base\nreplacement\n")
        await app.stage_from_diff("hunk").wait()
        assert repo.git("show", ":a") == "base\n"
        assert not app._undo_stack


async def test_slow_refresh_releases_paint_and_cancels_child(repo, eventually):
    app = LazysnakeApp(Git(repo.root))
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def slow():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with app.run_test():
        await eventually(lambda: app.snapshot.oid and not app.workers)
        task = asyncio.create_task(app._paint_together(app.command_log, slow()))
        await eventually(started.is_set)
        await eventually(lambda: not app._batch_count)
        assert not task.done()
        task.cancel()
        result = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result[0], asyncio.CancelledError)
        assert stopped.is_set()
        assert not app._batch_count


async def test_preview_waits_for_cancelled_reader_and_skips_superseded_paths(
    repo, eventually, monkeypatch
):
    from lazysnake.config import Config
    from lazysnake.ui.actions import views

    for name in "abcd":
        repo.write(name, "base\n")
    repo.commit_all("four files")
    for name in "abcd":
        repo.write(name, f"changed-{name}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        view = app.diff_view
        await eventually(lambda: view.current_fd and not app.workers)
        started, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls = []
        original = views.read_file_diff

        async def observe(git, path, staged, context):
            calls.append(path)
            if path == "b":
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cleaning.set()
                    while not release.is_set():
                        try:
                            await release.wait()
                        except asyncio.CancelledError:
                            continue
            return await original(git, path, staged, context)

        monkeypatch.setattr(views, "read_file_diff", observe)
        try:
            await pilot.press("j")
            await eventually(started.is_set)
            await pilot.press("j")
            await eventually(cleaning.is_set)
            await pilot.press("j")
            await eventually(lambda: app.files_panel.selected_key() == ("d", False))
            assert calls == ["b"]
            assert view.current_fd is None
        finally:
            release.set()
        await eventually(lambda: view.current_fd and view.current_fd.path == "d")
        assert calls == ["b", "d"]
        await pilot.press("enter", "space")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("diff", "--cached", "--name-only").strip() == "d"


async def test_navigation_burst_crosses_page_and_returns(repo, eventually):
    from textual.events import Key

    from lazysnake.config import Config

    last = PAGE_SIZE + 6
    for index in range(last + 1):
        repo.write(f"file-{index:03}", "base\n")
    repo.commit_all("more files than one page")
    for index in range(last + 1):
        repo.write(f"file-{index:03}", f"changed-{index}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(80, 24)):
        view = app.diff_view
        await eventually(lambda: view.current_fd and not app.workers)
        panel = app.files_panel
        for key, target in (("j", last), ("k", 0)):
            path = f"file-{target:03}"
            for _ in range(last):
                app.post_message(Key(key, key))
            await eventually(lambda path=path: view.current_fd and view.current_fd.path == path)
            assert panel.selected_key() == (path, False)
            await eventually(
                lambda: (
                    [child for child in panel.children if child.has_class("-highlight")]
                    == [panel.selected_item]
                )
            )
            await app.wait_for_refresh()
            assert any(
                f"changed-{target}" in row.text for row in app.screen._compositor.render_strips()
            )
        assert not repo.git("diff", "--cached")


async def test_queued_stage_uses_model_selection_before_row_paint(repo, eventually):
    from textual.events import Key

    from lazysnake.config import Config

    for name in "abcdef":
        repo.write(name, "base\n")
    repo.commit_all("six files")
    for name in "abcdef":
        repo.write(name, f"edit-{name}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        for key in "jjjjk":
            app.post_message(Key(key, key))
        app.post_message(Key("space", " "))
        await eventually(lambda: app.snapshot.staged_files and not app.workers)
        assert repo.git("diff", "--cached", "--name-only").strip() == "d"
        panel = app.files_panel
        await eventually(lambda: panel.selected_key() == ("e", False))
        await eventually(
            lambda: (
                [child for child in panel.children if child.has_class("-highlight")]
                == [panel.selected_item]
            )
        )
        repo.write("d", "later edit\n")
        await app.undo().wait()
        assert not repo.git("diff", "--cached")
        assert (repo.root / "d").read_text() == "later edit\n"


async def test_keyboard_scroll_keeps_range_and_respects_direct_selection(repo, eventually):
    from lazysnake.config import Config

    for n in range(40):
        repo.write(f"row-{n:02}", "work\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(80, 24)):
        panel = app.files_panel
        await eventually(lambda: panel.selected_item and not app.workers)
        panel.action_mark_range()
        for _ in range(34):
            panel.action_cursor_down()
        assert panel.selected_key() == ("row-34", False)
        assert panel.marked == {(f"row-{n:02}", False) for n in range(35)}
        await eventually(lambda: panel.content_region.contains_region(panel.selected_item.region))
        assert panel.scroll_y > 0
        panel.action_clear_marks()
        for _ in range(15):
            panel.action_cursor_up()
        assert panel.select_file("row-03", staged=False)
        await eventually(
            lambda: "new file: row-03" in "\n".join(r.text for r in app.main_view.lines)
        )
        await eventually(lambda: panel.content_region.contains_region(panel.selected_item.region))
        assert [row for row in panel.children if row.has_class("-highlight")] == [
            panel.selected_item
        ]


async def test_command_log_scrollbar_tracks_growth_resize_and_clear(repo, eventually):
    from lazysnake.config import Config

    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        log = app.command_log
        await eventually(lambda: log.show_vertical_scrollbar and not app.workers)
        for i in range(32):
            log.write_command(f"git test {i}", ok=True)
        await eventually(lambda: log.scroll_y == log.max_scroll_y > 0)
        await app.wait_for_refresh()
        assert log.vertical_scrollbar.window_virtual_size == len(log.lines) == 32
        assert any("git test 31" in line.text for line in app.screen._compositor.render_strips())
        await pilot.resize_terminal(70, 30)
        log.write_output("output " * 80)
        await eventually(lambda: log.max_scroll_x > 0 and log.scroll_y == log.max_scroll_y)
        assert log.vertical_scrollbar.window_virtual_size == len(log.lines) > 32
        log.clear()
        await eventually(lambda: not log.max_scroll_x and not log.scroll_y)
        await pilot.resize_terminal(125, 42)
        log.write_output("after clear")
        await eventually(lambda: log.vertical_scrollbar.window_virtual_size == 1)
        await app.wait_for_refresh()
        assert any("after clear" in line.text for line in app.screen._compositor.render_strips())


async def test_status_count_repaint_and_wrapped_header(repo, eventually):
    from lazysnake.config import Config
    from lazysnake.git.models import FileEntry, RepoSnapshot

    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)):
        bar = app.status_bar
        await eventually(lambda: bar.content_size.height == 2 and not app.workers)
        initial = bar.region
        bar.update_snapshot(
            RepoSnapshot(branch="main", files=[FileEntry("file", index_status="A")])
        )
        await app.wait_for_refresh()
        assert bar.region == initial
        assert any(
            "1 staged · 0 unstaged" in line.text for line in app.screen._compositor.render_strips()
        )
        bar.update_snapshot(RepoSnapshot(branch="work/" + "wide" * 18, merging=True))
        await eventually(lambda: bar.region.height > initial.height)
        bar.update_snapshot(RepoSnapshot(branch="main"))
        await eventually(lambda: bar.region.height == initial.height)


async def test_diff_scroll_range_survives_short_tall_and_wide_files(repo, eventually):
    for path in ("a", "b", "c"):
        repo.write(path, "old\n")
    repo.commit_all("three tracked files")
    repo.write("a", "short line\n")
    repo.write("b", "tall line\n" * 52)
    repo.write("c", "wide line" + "x" * 200 + "\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        view = app.diff_view

        async def check(path, marker, tall=False, wide=False):
            await eventually(
                lambda: (
                    view.current_fd
                    and view.current_fd.path == path
                    and bool(view.max_scroll_y) == tall
                    and bool(view.max_scroll_x) == wide
                    and view.vertical_scrollbar.window_virtual_size == len(view.page_rows)
                )
            )
            await app.wait_for_refresh()
            assert view.scroll_offset == (0, 0)
            assert any(marker in line.text for line in app.screen._compositor.render_strips())

        await check("a", "short line")
        await pilot.press("j")
        await check("b", "tall line", tall=True)
        await pilot.press("k")
        await check("a", "short line")
        await pilot.press("j", "j")
        await check("c", "wide line", wide=True)
        await pilot.resize_terminal(80, 24)
        await pilot.press("k")
        await check("b", "tall line", tall=True)
        await pilot.press("enter", "end")
        await eventually(lambda: view.scroll_y > 0)
        await pilot.press("escape", "k")
        await check("a", "short line")
        assert not repo.git("diff", "--cached")


async def test_slow_first_status_does_not_hold_paint_or_keys(repo, eventually, monkeypatch):
    from lazysnake.ui import app as ui

    repo.write("README.md", "still loading\n")
    started, release = asyncio.Event(), asyncio.Event()
    original = ui.status_records

    async def delayed_status(*args, **kwargs):
        started.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(ui, "status_records", delayed_status)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        try:
            await eventually(started.is_set)
            await pilot.press("3")
            await eventually(lambda: app.commits_panel.has_focus and app.commits_panel.size.width)
            await app.wait_for_refresh()
            assert any("3 Commits" in row.text for row in app.screen._compositor.render_strips())
            assert app._refresh_running
            await pilot.press("1")
            await eventually(lambda: app.files_panel.has_focus)
        finally:
            release.set()
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        assert app.diff_view.current_fd.path == "README.md"
        assert not repo.git("diff", "--cached")
