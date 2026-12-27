"""Check that navigating folders cannot silently widen a file action."""

from textual.widgets import Input

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.file_tree import STAGED, UNSTAGED, Directory
from lazysnake.ui.modals import InputScreen
from lazysnake.ui.paged import PAGE_SIZE


async def test_file_tree_independent_sides_and_navigation(repo, eventually):
    path = "src/lib/feature.py"
    repo.write(path, "base\n")
    repo.commit_all("base")
    repo.write(path, "index\n")
    repo.git("add", path)
    repo.write(path, "working\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item.key == (path, True))
        assert not panel.tree_mode
        await pilot.press("`", "left")
        await eventually(lambda: panel.selected_directory == Directory(STAGED, "src/lib", False))
        await pilot.press("enter")
        await eventually(lambda: panel.selected_directory.collapsed and not app.diff_view.display)
        assert panel.selected_item is None
        await pilot.press("space", "x", "w", "d")
        await app.workers.wait_for_complete()
        assert app.screen is app.default_screen
        assert not panel.marked and not app._undo_stack
        assert repo.git("show", f":{path}") == "index\n"
        assert (repo.root / path).read_text() == "working\n"
        await pilot.press("end")
        await eventually(lambda: panel.selected_item.key == (path, False))
        await app._refreshed()
        assert Directory(STAGED, "src/lib", True) in panel.rows
        assert Directory(UNSTAGED, "src/lib", False) in panel.rows
        await pilot.press("enter")
        await eventually(lambda: app.focused is app.diff_view and not app.diff_view.reverse)
        await pilot.press("escape", "home", "right", "right", "right")
        await eventually(lambda: panel.selected_item.key == (path, True))
        await pilot.press("enter")
        await eventually(lambda: app.focused is app.diff_view and app.diff_view.reverse)


async def test_folded_marks_filtering_and_remapping(repo, eventually):
    paths = ["a/one", "a/two", "b/other"]
    for path in paths:
        repo.write(path, "new\n")
    cfg = Config(key_overrides={"files": {"toggle_tree": "T"}})
    app = LazysnakeApp(Git(repo.root), config=cfg)
    async with app.run_test() as pilot:
        panel = app.files_panel
        await eventually(lambda: len(app.snapshot.files) == 3)
        await pilot.press("`", "x")
        await eventually(lambda: panel.marked == {("a/one", False)})
        assert not panel.tree_mode
        await pilot.press("T", "end", "x", "home", "enter")
        await eventually(lambda: panel.selected_directory == Directory(UNSTAGED, "a", True))
        assert panel.marked == {("b/other", False)}
        await pilot.press("space")
        await app.workers.wait_for_complete()
        assert not repo.git("diff", "--cached")
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("t", "w", "o", "enter")
        await eventually(lambda: panel.selected_item.key == ("a/two", False))
        assert not panel.marked
        await pilot.press("/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        app.screen.query_one(Input).value = ""
        await pilot.press("enter")
        await eventually(lambda: panel.selected_directory == Directory(UNSTAGED, "a", True))
        await pilot.press("end", "space")
        await eventually(lambda: len(app.snapshot.staged_files) == 1)
        assert repo.git("diff", "--cached", "--name-only") == "b/other\n"


async def test_tree_paging_jump_and_batch(repo, eventually):
    paths = [f"src/{n:03}/target" for n in range(PAGE_SIZE + 2)]
    for path in paths:
        repo.write(path, "new\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.files_panel
        await eventually(lambda: panel.selected_item is not None)
        await pilot.press("`", "end")
        await eventually(lambda: panel.page_start == 2 * PAGE_SIZE)
        assert panel.selected_item.key == (paths[-1], False)
        await pilot.press("-")
        await eventually(lambda: panel.selected_directory == Directory(UNSTAGED, "src", True))
        assert len(panel.rows) == 2
        assert panel.select_file(paths[-1], staged=False)
        await eventually(lambda: panel.selected_item.key == (paths[-1], False))
        assert Directory(UNSTAGED, "src/000", True) in panel.rows
        await pilot.press("x", "=")
        await eventually(lambda: panel.page_start == 2 * PAGE_SIZE)
        assert panel.marked == {(paths[-1], False)}
        assert len(panel.children) <= PAGE_SIZE
        assert panel.select_file(paths[0], staged=False)
        await pilot.press("x", "`")
        await eventually(lambda: not panel.tree_mode)
        assert panel.marked == {(paths[0], False), (paths[-1], False)}
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.staged_files) == 2)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == [paths[0], paths[-1]]


async def test_replaced_file_and_folder_can_share_a_path(repo, eventually):
    (repo.root / "README.md").unlink()
    child = repo.write("README.md/nested/child", "safe\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        panel = app.files_panel
        await eventually(lambda: len(app.snapshot.files) == 2)
        await pilot.press("`", "home")
        await eventually(lambda: panel.selected_item.key == ("README.md", False))
        await pilot.press("j", "enter", "-", "enter", "right")
        await eventually(
            lambda: panel.selected_directory == Directory(UNSTAGED, "README.md/nested", True)
        )
        await pilot.press("left", "space", "d")
        await app.workers.wait_for_complete()
        assert panel.selected_directory.path == "README.md"
        assert app.screen is app.default_screen
        assert child.read_bytes() == b"safe\n"
        assert not repo.git("diff", "--cached")
