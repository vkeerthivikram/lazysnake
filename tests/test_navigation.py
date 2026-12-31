"""Exercise keyboard routes and inspect the resulting real index."""

from textual.widgets import Input

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.actions.views import read_file_diff
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.commands import CommandScreen
from lazysnake.ui.modals import InputScreen
from lazysnake.ui.paged import PAGE_SIZE


async def test_in_place_save_during_diff_retries_incomplete_preview(repo, monkeypatch):
    original = "".join(f"line {i}\n" for i in range(2500))
    repo.write("demo.txt", original)
    repo.commit_all("large file")
    complete = original.replace("line 125\n", "edit 0027 in progress\n")
    repo.write("demo.txt", complete[:-12])
    git = Git(repo.root)
    run = git.run
    reads = 0

    async def finish_write(*args, **kwargs):
        nonlocal reads
        result = await run(*args, **kwargs)
        if args[0] == "diff":
            reads += 1
            if reads == 1:
                assert "-line 2499" in result[0]
                repo.write("demo.txt", complete)
        return result

    monkeypatch.setattr(git, "run", finish_write)
    (fd,) = await read_file_diff(git, "demo.txt", False, 3)
    assert reads == 2
    assert len(fd.hunks) == 1
    assert "+edit 0027 in progress" in fd.to_patch()
    assert "-line 2499" not in fd.to_patch()


async def test_diff_identity_is_independent_of_hash_abbreviation(repo, eventually):
    repo.write("README.md", "edited\n")
    repo.git("config", "core.abbrev", "5")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await pilot.press("enter")
        assert app.diff_view.select_line(1)
        # Abbreviations can lengthen when new objects enter the repository.
        repo.git("config", "core.abbrev", "10")
        await pilot.press("l")
        await app.workers.wait_for_complete()
        assert repo.git("show", ":README.md") == "edited\n"


async def test_idle_refresh_picks_up_external_refs_without_resetting_cursor(repo, eventually):
    repo.write("README.md", "initial\n" + "edit\n" * 100)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await pilot.press("enter", "end", "v")
        last = app.diff_view.position
        assert last > 90
        item = app.files_panel.selected_item
        repo.git("tag", "review")
        repo.git("branch", "external")
        app._refs_due = 0
        await app.refresh_state(force=False).wait()
        assert app.tags[0].name == "review"
        assert "external" in {b.name for b in app.branches}
        assert "tag: review" in app.commits[0].refs
        assert app.files_panel.selected_item is item
        assert app.diff_view.position == app.diff_view.selection_anchor == last
        assert app._refs_due > 0


async def test_untracked_preview_scroll_and_escape(repo, eventually):
    repo.write("new", "hello\n" * 120)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.main_view.max_scroll_y > 10)
        await pilot.press("enter")
        await eventually(lambda: app.focused is app.main_view)
        assert "back to list" in str(app.shortcuts.content)
        await pilot.press("j")
        await eventually(lambda: app.main_view.scroll_y > 0)
        await pilot.press("k")
        await eventually(lambda: app.main_view.scroll_y == 0)
        await pilot.press("escape")
        await eventually(lambda: app.focused is app.files_panel)
        assert "commit" in str(app.shortcuts.content)


async def test_paged_file_navigation_and_filter_restore(repo, eventually):
    for n in range(PAGE_SIZE * 2):
        repo.write(f"src/{n:03}.py", "hello\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item is not None)
        assert len(panel.children) == PAGE_SIZE
        await eventually(lambda: panel.max_scroll_y > 0)
        width = panel.scrollable_content_region.width
        panel.index = PAGE_SIZE - 1
        await pilot.press("j")
        await eventually(lambda: panel.position == PAGE_SIZE)
        assert panel.selected_item.entry.path == f"src/{PAGE_SIZE - 1:03}.py"
        await pilot.press("k")
        await eventually(lambda: panel.position == PAGE_SIZE - 1)
        await pilot.press("end")
        await eventually(lambda: panel.position == PAGE_SIZE * 2)
        await eventually(lambda: panel.max_scroll_y == 0)
        assert panel.scrollable_content_region.width == width
        last = panel.selected_item
        await app._refreshed()
        assert panel.selected_item is last
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("0", "0", "3", "enter")
        await eventually(lambda: panel.selected_item.entry.path == "src/003.py")
        await eventually(lambda: panel.scrollable_content_region.width > width)
        await pilot.press("/", "escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert app.files_filter == "003"
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        app.screen.query_one(Input).value = ""
        await pilot.press("enter")
        await eventually(lambda: app.files_filter is None and len(panel.children) == PAGE_SIZE)
        await eventually(lambda: panel.scrollable_content_region.width == width)


async def test_mark_range_across_page_and_reverse(repo, eventually):
    added = [f"added {i}\n" for i in range(100)]
    repo.write("README.md", "initial\n" + "".join(added))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd is not None)
        await pilot.press("enter")
        await eventually(lambda: app.focused is diff)
        # Row 0 is the hunk header, row 1 is the original context line.
        start = PAGE_SIZE - 1
        assert diff.select_line(start)
        assert diff.position == PAGE_SIZE - 1
        await pilot.press("v", "j", "j")
        await eventually(lambda: sum(map(len, diff.selected_lines().values())) == 3)
        assert diff.page_start == PAGE_SIZE
        await pilot.press("space")
        await eventually(lambda: app.snapshot.files[0].display == "MM")
        assert diff.selection_anchor is None
        assert repo.git("show", ":README.md") == "initial\n" + "".join(added[start - 2 : start + 1])
        assert app.files_panel.selected_item.key == ("README.md", False)
        await pilot.press("escape", "home")
        await eventually(lambda: diff.reverse and diff.current_fd is not None)
        await pilot.press("6")
        assert diff.select_line(2)
        await pilot.press("v", "j", "space")
        await eventually(lambda: repo.git("show", ":README.md") == "initial\n" + added[start])
        assert (repo.root / "README.md").read_text() == "initial\n" + "".join(added)


async def test_searchable_actions_respect_remaps_and_confirmation(repo, eventually):
    repo.write("README.md", "new content\n")
    cfg = Config(key_overrides={"files": {"toggle_stage": "u"}, "global": {"commands": "F"}})
    app = LazysnakeApp(Git(repo.root), config=cfg)
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await pilot.press("space", "?")
        await app.workers.wait_for_complete()
        assert app.screen is app.default_screen
        assert not repo.git("diff", "--cached")
        await pilot.press("F")
        await eventually(lambda: isinstance(app.screen, CommandScreen))
        await pilot.press(*"toggle stage")
        await eventually(lambda: app.screen.matches[0].key == "u")
        await pilot.press("enter")
        await eventually(lambda: app.snapshot.files[0].display == "M ")
        await pilot.press("F", *"discard", "enter")
        await eventually(lambda: app.screen.query("#confirm-prompt"))
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert repo.git("show", ":README.md") == "new content\n"


async def test_polls_refresh_a_modified_file_even_if_xy_is_unchanged(repo, eventually):
    repo.write("README.md", "one\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd is not None)
        await app._refreshed()
        before = app.commits_panel.selected_item
        old = app.diff_view.current_fd
        repo.write("README.md", "second edit\n")
        await app._refreshed(force=False)
        await eventually(lambda: "second edit" in app.diff_view.current_fd.to_patch())
        assert app.commits_panel.selected_item is before
        assert not await app.stage_patch(old, old.to_patch(), reverse=False, context=3)
        assert not repo.git("diff", "--cached")


async def test_stage_literal_paths_and_both_halves_of_a_rename(repo, eventually):
    repo.write("data[1].txt", "brackets\n")
    repo.write("data1.txt", "plain\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.files) == 2)
        assert app.files_panel.select_file("data[1].txt", staged=False)
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.staged_files) == 1)
        assert repo.git("diff", "--cached", "--name-only").strip() == "data[1].txt"
        repo.git("mv", "README.md", "renamed.md")
        await app._refreshed()
        assert app.files_panel.select_file("renamed.md", staged=True)
        await pilot.press("space")
        await eventually(lambda: repo.git("diff", "--cached", "--name-only") == "data[1].txt\n")
        assert (repo.root / "renamed.md").read_text() == "initial\n"


async def test_unborn_repository_without_identity(tmp_path, monkeypatch, eventually):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "missing-gitconfig"))
    git = Git(tmp_path)
    await git.run("init", "-b", "main")
    (tmp_path / "new.txt").write_text("untouched\n", newline="\n")
    app = LazysnakeApp(git)
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.files) == 1)
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.staged_files) == 1)
        assert await git.run("show", ":new.txt") == "untouched\n"
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.untracked_files) == 1)
        assert await git.run("ls-files") == ""
        assert (tmp_path / "new.txt").read_text() == "untouched\n"


async def test_ranges_cross_pages_shrink_and_reset_on_filter(repo, eventually):
    repo.git("branch", "alpha")
    repo.git("branch", "beta")
    repo.git("commit", "--allow-empty", "-m", "middle")
    repo.git("commit", "--allow-empty", "-m", "latest")
    app = LazysnakeApp(Git(repo.root))
    app.commits_panel.page_size = 2
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 3)
        await pilot.press("3", "alt+z", "down", "down", "Y")
        await eventually(lambda: app.clipboard == "\n".join(c.sha for c in app.commits))
        assert app.commits_panel.page_start == 2
        await pilot.press("shift+up", "Y")
        await eventually(lambda: app.clipboard == "\n".join(c.sha for c in app.commits[:2]))
        await pilot.press("/", *"latest", "enter")
        await eventually(lambda: len(app.commits_panel.rows) == 1)
        assert app.commits_panel.range_anchor is None
        await pilot.press("2", "shift+down", "y")
        await eventually(lambda: len(app.clipboard.splitlines()) == 2 and "alpha" in app.clipboard)
        assert len(app.branches_panel.query(".range-row")) == 2
        await pilot.press("alt+z", "y")
        await eventually(lambda: app.clipboard == app.branches_panel.selected_item.branch.name)
        assert not app._undo_stack


async def test_enter_during_untracked_read_leaves_actionable_diff(repo, eventually, monkeypatch):
    from threading import Event

    from lazysnake.ui.actions import views

    repo.write("README.md", "tracked change\n")
    repo.write("untracked", "destination\n" * 120)
    started, release = Event(), Event()
    original = views._read_untracked_preview

    def slow_read(root, path, stop):
        started.set()
        if not release.wait(20):
            raise TimeoutError("preview not released")
        return original(root, path, stop)

    monkeypatch.setattr(views, "_read_untracked_preview", slow_read)
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        try:
            await eventually(lambda: app.diff_view.current_fd is not None and not app.workers)
            await pilot.press("j")
            await eventually(started.is_set)
            await pilot.press("enter")
            await eventually(lambda: app.main_view.display and app.focused is app.main_view)
            assert app.diff_view.current_fd is None and not app.diff_view.display
        finally:
            release.set()
        await eventually(lambda: app.main_view.max_scroll_y > 10)
        await pilot.press("j")
        await eventually(lambda: app.main_view.scroll_y > 0)
        await pilot.press("escape")
        await eventually(lambda: app.focused is app.files_panel)
        assert not repo.git("diff", "--cached")


async def test_enter_on_binary_change_keeps_readonly_preview(repo, eventually, monkeypatch):
    file = repo.write("binary", "old\n")
    repo.commit_all("add file")
    file.write_bytes(b"\x00new\x00")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        await eventually(lambda: app.main_view.display and app.main_view.lines and not app.workers)
        calls = []
        original = app.refresh_main

        def observe(**options):
            calls.append(options)
            return original(**options)

        monkeypatch.setattr(app, "refresh_main", observe)
        await pilot.press("enter")
        await eventually(lambda: not app.workers)
        assert not calls
        assert app.focused is app.main_view and app.main_view.display
        assert not app.diff_view.display and app.diff_view.current_fd is None
        await pilot.press("escape")
        await eventually(lambda: app.focused is app.files_panel)
        assert not repo.git("diff", "--cached")


async def test_enter_before_binary_detection_transfers_focus_to_preview(
    repo, eventually, monkeypatch
):
    import asyncio

    from lazysnake.ui.actions import views

    binary = repo.write("second", "old\n")
    repo.commit_all("add second file")
    repo.write("README.md", "edited\n")
    binary.write_bytes(b"\x00new")
    started, release = asyncio.Event(), asyncio.Event()
    original = views.read_file_diff

    async def wait_for_file(git, path, staged, context):
        if path == "second":
            started.set()
            await release.wait()
        return await original(git, path, staged, context)

    monkeypatch.setattr(views, "read_file_diff", wait_for_file)
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test() as pilot:
        try:
            await eventually(lambda: app.diff_view.current_fd and not app.workers)
            await pilot.press("j")
            await eventually(started.is_set)
            await pilot.press("enter")
            await eventually(lambda: app.focused is app.diff_view)
            assert app.diff_view.current_fd is None
        finally:
            release.set()
        await eventually(lambda: app.main_view.display and app.focused is app.main_view)
        assert not app.diff_view.display and not repo.git("diff", "--cached")
        await pilot.press("escape")
        await eventually(lambda: app.focused is app.files_panel)


async def test_enter_keeps_failed_filtered_preview_visible(repo, eventually, monkeypatch):
    from lazysnake.git.runner import GitError
    from lazysnake.ui.actions import views

    async def fail(*args, **kwargs):
        raise GitError(["diff"], 1, "", "test read failed")

    monkeypatch.setattr(views, "_read_patch", fail)
    repo.write("README.md", "change\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60, ignore_whitespace=True))
    async with app.run_test() as pilot:
        await eventually(lambda: app.main_view.lines and not app.workers)
        await pilot.press("enter")
        await eventually(lambda: app.focused is app.main_view)
        assert "diff failed" in "\n".join(line.text for line in app.main_view.lines)
        await pilot.press("escape")
        await eventually(lambda: app.focused is app.files_panel)


async def test_preview_changes_height_without_stale_scrollbars(repo, eventually):
    repo.write("a", "short preview\n")
    repo.write("b", "tall preview\n" * 160)
    repo.write("c", "wide preview " * 24 + "\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        view = app.main_view

        async def check(name, horizontal, vertical):
            await eventually(
                lambda: (
                    view.file_key == (name, False, False)
                    and view.show_horizontal_scrollbar == horizontal
                    and bool(view.max_scroll_y) == vertical
                    and view.vertical_scrollbar.window_virtual_size == len(view.lines)
                )
            )
            await app.wait_for_refresh()
            assert view.scroll_offset == (0, 0)
            assert view._paint is None
            assert any(
                f"new file: {name}" in row.text for row in app.screen._compositor.render_strips()
            )

        await check("a", False, False)
        await pilot.press("j")
        await check("b", False, True)
        await pilot.press("k")
        await check("a", False, False)
        await pilot.press("j", "j")
        await check("c", True, False)
        await pilot.resize_terminal(80, 24)
        await pilot.press("k")
        await check("b", False, True)
        await pilot.press("enter", "end")
        await eventually(lambda: view.scroll_y > 0)
        await pilot.press("escape", "k")
        await check("a", False, False)


async def test_rapid_navigation_replaces_preview_with_terminal_task_factory(repo, eventually):
    import asyncio

    for name in "abc":
        repo.write(name, "base\n")
    repo.commit_all("three files")
    for name in "abc":
        repo.write(name, f"changed-{name}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test():
        panel = app.files_panel
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        loop = asyncio.get_running_loop()
        previous = loop.get_task_factory()
        try:
            # App.run uses eager tasks where available, unlike run_test.
            eager = getattr(asyncio, "eager_task_factory", None)
            loop.set_task_factory(eager or previous)
            panel.action_cursor_down()
            if eager is not None:
                # The first read already acquired the free lock and sampled
                # b. A move to c must supersede it, never reuse that worker.
                assert app._queued_navigation is None
            panel.action_cursor_down()
            await eventually(
                lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == "c"
            )
            panel.action_cursor_up()
            await eventually(
                lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == "b"
            )
            async with app._preview_lock:
                panel.action_cursor_up()
                waiting = app._queued_navigation
                assert waiting is not None
                panel.action_cursor_down()
                panel.action_cursor_down()
                assert app._queued_navigation is waiting
            await eventually(
                lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == "c"
            )
        finally:
            loop.set_task_factory(previous)


async def test_waiting_preview_follows_every_move_and_yields_to_refresh(repo, eventually):
    for name in "abcdef":
        repo.write(name, "base\n")
    repo.commit_all("six files")
    for name in "abcdef":
        repo.write(name, f"changed-{name}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test():
        panel = app.files_panel
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        async with app._preview_lock:
            # No event-loop turn between these keys. Cancellation alone would
            # leave a queue of workers until their tasks have been reaped.
            for _ in range(3):
                panel.action_cursor_down()
            (pending,) = [worker for worker in app.workers if worker.group == "diff"]
            assert panel.selected_key() == ("d", False)
            refresh = app.refresh_main()
            assert pending.is_cancelled
            panel.action_cursor_down()
            assert refresh.is_cancelled
            panel.action_cursor_down()
            assert panel.selected_key() == ("f", False)
            assert [key for source, key in app._locations if source == "files"] == [
                (name, False) for name in "abcdef"
            ]
        await eventually(
            lambda: (
                app.diff_view.current_fd
                and app.diff_view.current_fd.path == "f"
                and not app.workers
            )
        )
        assert not repo.git("diff", "--cached")


async def test_recycled_page_keeps_cursor_visible_after_burst_and_mouse(repo, eventually):
    from textual.events import Key

    paths = [f"file-{i:03}" for i in range(PAGE_SIZE + 7)]
    for path in paths:
        repo.write(path, f"preview {path}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item and not app.workers)
        mounted = set(panel.children)

        async def visible(path):
            await eventually(
                lambda: (
                    app.main_view.file_key == (path, False, False)
                    and panel.selected_key() == (path, False)
                    and not app.workers
                )
            )
            await app.wait_for_refresh()
            await eventually(
                lambda: panel.content_region.contains_region(panel.selected_item.region)
            )
            assert [item for item in panel.children if item.has_class("-highlight")] == [
                panel.selected_item
            ]
            assert path in app.screen._compositor.render_strips()[panel.selected_item.region.y].text

        for _ in paths[1:]:
            app.post_message(Key("j", "j"))
        await visible(paths[-1])
        assert set(panel.children) == mounted
        assert sum(child.display for child in panel.children) == 8
        await pilot.resize_terminal(80, 24)
        await visible(paths[-1])
        await pilot.press("up")
        await visible(paths[-2])
        await pilot.click(panel.children[7])
        await visible(paths[-1])
        for _ in paths[1:]:
            app.post_message(Key("k", "k"))
        await visible(paths[0])
        assert set(panel.children) == mounted
        assert all(child.display for child in panel.children)
        assert panel.has_focus
        assert not repo.git("diff", "--cached")


async def test_recycled_pages_respect_headings_range_and_immediate_commands(repo, eventually):
    from textual.events import Key

    paths = [f"file-{i:03}" for i in range(12)]
    for path in paths:
        repo.write(path, "base\n")
    repo.commit_all("multiple groups")
    for path in paths:
        repo.write(path, f"changed {path}\n")
    repo.git("add", "--", *paths[:5])
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    panel = app.files_panel
    panel.page_size = 4
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        assert panel.selected_key() == (paths[0], True)
        panel.action_mark_range()
        for _ in range(5):
            panel.action_cursor_down()
        assert panel.selected_key() == (paths[5], False)
        assert panel.marked == {(path, True) for path in paths[:5]}
        assert panel.children[2].disabled
        assert panel.children[2].render().plain == "Unstaged changes"
        panel.action_cursor_up()
        assert panel.selected_key() == (paths[4], True)
        panel.action_clear_marks()
        await eventually(
            lambda: app.diff_view.current_fd and app.diff_view.current_fd.path == paths[4]
        )
        for key in "jjjjj":
            app.post_message(Key(key, key))
        app.post_message(Key("enter", "\r"))
        await eventually(
            lambda: (
                app.diff_view.has_focus
                and app.diff_view.current_fd
                and app.diff_view.current_fd.path == paths[9]
            )
        )
        await pilot.press("escape")
        for key in "jjk":
            app.post_message(Key(key, key))
        app.post_message(Key("space", " "))
        await eventually(lambda: len(app.snapshot.staged_files) == 6 and not app.workers)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == [*paths[:5], paths[10]]
        repo.write(paths[10], "unreviewed later save\n")
        await app.undo().wait()
        assert repo.git("diff", "--cached", "--name-only").splitlines() == paths[:5]
        assert (repo.root / paths[10]).read_text() == "unreviewed later save\n"


async def test_reused_row_never_retargets_exclude_confirmation(repo, eventually):
    from lazysnake.ui.modals import ConfirmScreen

    paths = [f"file-{i}" for i in range(6)]
    for path in paths:
        repo.write(path, "new\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    panel = app.files_panel
    panel.page_size = 4
    async with app.run_test() as pilot:
        await eventually(lambda: panel.selected_key() == (paths[0], False) and not app.workers)
        original = panel.selected_item
        await pilot.press("I", "e")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert panel.select_file(paths[3], staged=False)
        assert panel.selected_item is original
        await pilot.press("y")
        await eventually(lambda: len(app.snapshot.files) == 5 and not app.workers)
        assert repo.git("ls-files", "-o", "--exclude-standard").splitlines() == paths[1:]


async def test_readonly_result_after_screen_teardown_leaves_preview_alone(repo, eventually):
    import asyncio

    from rich.text import Text
    from textual.worker import Worker, WorkerState

    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    ready, release = asyncio.Event(), asyncio.Event()

    async def final_refresh():
        # A final poll may have queued a clean-tree message when shutdown
        # removes the screen. Release it only once the screen stack is gone.
        ready.set()
        await release.wait()
        await app._main_files()

    async with app.run_test():
        await eventually(lambda: app.main_view.lines and not app.workers)
        app.action_screen_mode(-1)
        worker = app.refresh_main()
        await worker.wait()
        assert worker.state is WorkerState.SUCCESS
        app.main_view.show(Text("last visible preview"))
        reader = asyncio.create_task(final_refresh())
        await asyncio.wait_for(ready.wait(), timeout=5)
    assert not app.screen_stack
    rows = [row.text for row in app.main_view.lines]
    release.set()
    await asyncio.wait_for(reader, timeout=5)
    # Fullscreen focus also follows the diff worker's queued completion.
    app.on_worker_state_changed(Worker.StateChanged(worker, worker.state))
    assert [row.text for row in app.main_view.lines] == rows
    assert not repo.git("status", "--porcelain")


async def test_status_refresh_preserves_only_unchanged_file_widgets(repo, eventually):
    from lazysnake.ui.panels import FileItem

    paths = [f"file-{i:03}" for i in range(11)]
    for path in paths:
        repo.write(path, "base\n")
    repo.commit_all("many changes")
    for path in paths:
        repo.write(path, f"edited {path}\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    panel = app.files_panel
    panel.page_size = 8
    async with app.run_test(size=(125, 42)) as pilot:

        async def ready(path):
            await eventually(
                lambda: (
                    panel.selected_key() == (path, False)
                    and app.diff_view.current_fd
                    and app.diff_view.current_fd.path == path
                    and not app.workers
                )
            )
            await app.wait_for_refresh()
            assert [c for c in panel.children if c.highlighted] == [panel.selected_item]
            assert panel.content_region.contains_region(panel.selected_item.region)

        await ready(paths[0])
        before = {c.key: c for c in panel.children if isinstance(c, FileItem)}
        await pilot.press("space")
        await ready(paths[1])
        assert panel.selected_item is before[paths[1], False]
        assert before[paths[0], False] not in panel.children
        assert repo.git("diff", "--cached", "--name-only").splitlines() == paths[:1]
        await pilot.click(before[paths[2], False])
        await ready(paths[2])
        await pilot.press("space")
        await ready(paths[3])
        assert repo.git("diff", "--cached", "--name-only").splitlines() == paths[:1] + paths[2:3]
        repo.write(paths[2], "later unreviewed edit\n")
        await app.undo().wait()
        await ready(paths[3])
        assert repo.git("diff", "--cached", "--name-only").splitlines() == paths[:1]
        assert (repo.root / paths[2]).read_text() == "later unreviewed edit\n"


async def test_shrinking_last_page_then_immediate_home_keeps_every_row(repo, eventually):
    from lazysnake.git.models import FileEntry

    paths = [f"file-{i:03}" for i in range(15)]
    for path in paths:
        repo.write(path, "untracked\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    panel = app.files_panel
    panel.page_size = 8
    async with app.run_test() as pilot:
        await eventually(lambda: panel.selected_item and not app.workers)
        await pilot.press("end", "up")
        assert panel.selected_key() == (paths[-2], False)
        # Drop one file and return to the first page before Textual has
        # finished removing the old tail widget.
        (repo.root / paths[-1]).unlink()
        panel.set_files(
            [FileEntry(path=p, index_status="?", worktree_status="?") for p in paths[:-1]]
        )
        assert panel.selected_key() == (paths[-2], False)
        panel.action_first_row()
        assert panel.selected_item.key == (paths[0], False)
        await app.wait_for_refresh()
        await app.wait_for_refresh()
        assert len(panel.children) == panel.page_size
        assert [c.key for c in panel.children[1:]] == [(p, False) for p in paths[:7]]
        assert not repo.git("diff", "--cached")


async def test_refresh_drops_a_queued_click_on_a_removed_file(repo, eventually):
    from textual.events import Click
    from textual.widgets import ListView

    from lazysnake.git.status import parse_status, status_records

    paths = [f"name{i}" for i in range(7)]
    for path in paths:
        repo.write(path, "original\n")
    repo.commit_all("tracked files")
    for path in paths:
        repo.write(path, "modified\n")

    git = Git(repo.root)
    app = LazysnakeApp(git, Config(poll_seconds=60))
    panel = app.files_panel
    async with app.run_test(size=(125, 42)) as pilot:
        await eventually(lambda: panel.selected_item and not app.workers)
        target = panel.children[2]
        assert target.key == (paths[1], False)
        repo.write(paths[1], "original\n")
        # A click can already be queued on the old row when a status
        # refresh removes it. Deliver both before returning to Textual.
        async with app._git_lock:
            files = parse_status(await status_records(git, app.rename_similarity)).files
            target.post_message(Click(target, 1, 0, 0, 0, 1, False, False, False))
            with panel.prevent(ListView.Highlighted):
                panel.set_files(files)

        await eventually(
            lambda: (
                target not in panel.children
                and not app.workers
                and panel.children[2].region.y == panel.content_region.y + 2
            )
        )
        assert panel.selected_key() == panel.selected_item.key == (paths[0], False)
        assert await pilot.click(panel.children[2])
        await eventually(lambda: panel.selected_key() == (paths[2], False) and not app.workers)
        assert panel.selected_item.key == (paths[2], False)
        assert not repo.git("diff", "--cached")


async def test_click_queued_before_end_cannot_retarget_a_recycled_file(repo, eventually):
    from textual.events import Click

    paths = [f"name{i}" for i in range(7)]
    for path in paths:
        repo.write(path, "original\n")
    repo.commit_all("tracked files")
    for path in paths:
        repo.write(path, "modified\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    panel = app.files_panel
    panel.page_size = 4
    async with app.run_test(size=(125, 42)) as pilot:
        await eventually(lambda: panel.selected_item and not app.workers)
        target = panel.children[2]
        assert target.key == (paths[1], False)
        target.post_message(Click(target, 1, 0, 0, 0, 1, False, False, False))
        panel.action_last_row()
        assert target.key == (paths[4], False)
        assert panel.selected_key() == (paths[-1], False)
        # Wait for End to finish moving the widgets. The same child now
        # occupies a different screen row after the heading disappears.
        await eventually(
            lambda: (
                not app.workers
                and app.diff_view.current_fd
                and app.diff_view.current_fd.path == paths[-1]
                and target.region.y == panel.content_region.y + 1
            )
        )
        assert panel.selected_key() == panel.selected_item.key == (paths[-1], False)
        assert await pilot.click(target)
        await eventually(lambda: panel.selected_key() == (paths[4], False) and not app.workers)
        await pilot.press("space")
        await eventually(lambda: app.snapshot.staged_files and not app.workers)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == [paths[4]]
