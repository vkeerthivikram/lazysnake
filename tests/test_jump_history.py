"""Back and forward navigation should follow stable keys across refreshes."""

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp


async def test_history_keeps_each_cursor_move_within_one_input_batch(repo, eventually):
    for i in range(70):
        repo.write(f"doc-{i:02}", "test\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        files = app.files_panel
        await eventually(lambda: files.has_focus and app.commits_panel.selected_item)
        # No event-loop turn between the three keys.
        files.action_last_row()
        app.action_cursor_up()
        app.action_focus_panel("commits")
        assert [key for panel, key in app._locations if panel == "files"] == [
            ("doc-00", False),
            ("doc-69", False),
            ("doc-68", False),
        ]


async def test_back_forward_across_panels_and_after_reordering(repo, eventually):
    repo.write("a", "first\n")
    repo.write("b", "second\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        files = app.files_panel
        await eventually(lambda: files.selected_key() == ("a", False))
        await pilot.press("j", "3", "2")
        await eventually(lambda: app.branches_panel.has_focus)
        repo.write("0", "new first\n")
        await app._refreshed()
        await pilot.press("alt+left")
        await eventually(lambda: app.commits_panel.has_focus)
        await pilot.press("alt+left")
        await eventually(lambda: files.has_focus and files.selected_key() == ("b", False))
        await pilot.press("alt+left")
        await eventually(lambda: files.selected_key() == ("a", False))
        await pilot.press("alt+right")
        await eventually(lambda: files.selected_key() == ("b", False))
        await pilot.press("alt+right")
        await eventually(lambda: app.commits_panel.has_focus)
        # Jumping somewhere new clears the old forward history.
        await pilot.press("1", "alt+right")
        assert files.has_focus


async def test_back_skips_deleted_files_and_visits_offscreen_entries(repo, eventually):
    for i in range(70):
        repo.write(f"doc-{i:02}", "test\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        files = app.files_panel
        await eventually(lambda: files.selected_key() == ("doc-00", False))
        await pilot.press("end", "k", "3")
        await eventually(lambda: app.commits_panel.has_focus)
        (repo.root / "doc-68").unlink()
        await app._refreshed()
        await pilot.press("alt+left")
        await eventually(lambda: files.has_focus and files.selected_key() == ("doc-69", False))
        await pilot.press("alt+left")
        await eventually(lambda: files.selected_key() == ("doc-00", False))
        assert files.page_start == 0
