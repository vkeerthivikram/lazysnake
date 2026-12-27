"""Related views switch in both directions while modal prompts retain input."""

from textual.widgets import Input

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.history import ReflogScreen
from lazysnake.ui.modals import InputScreen, SubmodulesScreen, WorktreeScreen
from lazysnake.ui.remotes import RemotesScreen


async def test_files_worktrees_submodules_wrap_and_preserve_selection(repo, eventually):
    repo.write("a", "a\n")
    repo.write("b", "b\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 19)) as pilot:
        await eventually(lambda: app.files_panel.selected_key() == ("a", False))
        await pilot.press("j", "}")
        await eventually(lambda: isinstance(app.screen, WorktreeScreen))
        await pilot.press("}")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        assert len(app.screen_stack) == 2
        await pilot.press("}")
        await eventually(lambda: app.files_panel.has_focus)
        assert app.files_panel.selected_key() == ("b", False)
        await pilot.press("{")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        await pilot.press("{")
        await eventually(lambda: isinstance(app.screen, WorktreeScreen))
        await pilot.press("{")
        await eventually(lambda: app.files_panel.has_focus)
        assert app.files_panel.selected_key() == ("b", False)


async def test_ref_list_tabs_respect_remaps_and_leave_pickers_alone(repo, eventually):
    config = Config(key_overrides={"global": {"previous_tab": "F", "next_tab": "alt+n"}})
    app = LazysnakeApp(Git(repo.root), config=config)
    async with app.run_test() as pilot:
        await pilot.press("2", "}")
        assert app.branches_panel.has_focus
        await pilot.press("alt+n")
        await eventually(lambda: isinstance(app.screen, RemotesScreen))
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("F", "}", "{")
        assert app.screen.query_one(Input).value == "F}{"
        await pilot.press("escape", "alt+n")
        await eventually(lambda: app.tags_panel.has_focus)
        await pilot.press("alt+n")
        await eventually(lambda: app.branches_panel.has_focus)
        pick = RemotesScreen([], pick_for="Select remote")
        app.push_screen(pick)
        await pilot.pause()
        await pilot.press("alt+n", "F")
        assert app.screen is pick


async def test_reflog_and_diff_keep_tab_and_context_controls(repo, eventually):
    repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    repo.write("README.md", "newer\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd and app.diff_view.reverse)
        await pilot.press("]", "enter", "tab", "}")
        await eventually(lambda: app.diff_view.has_focus and not app.diff_view.reverse)
        assert app.diff_context == 4
        await pilot.press("3", "{")
        await eventually(lambda: isinstance(app.screen, ReflogScreen))
        await eventually(lambda: app.screen.table.has_focus)
        await pilot.press("tab")
        await eventually(lambda: app.screen.patch.has_focus)
        await pilot.press("}")
        await eventually(lambda: app.commits_panel.has_focus)
