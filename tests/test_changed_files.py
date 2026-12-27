"""Changed path selection, restoring exact revisions and external tools."""

import pytest

from lazysnake.git.comparison import Comparison
from lazysnake.git.difftool import DiffTool
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.commit_tools import CommitDetailsScreen
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen


async def _browser(app, pilot, eventually):
    await eventually(lambda: app.commits)
    await pilot.press("3", "enter")
    await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
    return app.screen


async def test_filter_and_folders_clear_hidden_marks(repo, eventually):
    repo.write("one/alpha", "a\n")
    repo.write("one/nested/beta", "b\n")
    repo.write("two/delta", "d\n")
    repo.commit_all("three files")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        files = await _browser(app, pilot, eventually)
        await pilot.press("`", "a")
        await eventually(lambda: files.table.row_count == 6 and len(files.marked) == 3)
        assert files.selected.path == "one/alpha"
        await pilot.press("up", "enter")
        await eventually(lambda: files.table.row_count == 3 and files.table.has_focus)
        assert files.selected is None
        assert [change.path for change in files.marked] == ["two/delta"]
        assert not files.patch.lines
        await pilot.press("enter")
        await eventually(lambda: files.table.row_count == 6)
        await pilot.press("a", "/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(*"BETA", "enter")
        await eventually(lambda: files.table.row_count == 3 and files.selected)
        assert files.selected.path == "one/nested/beta"
        assert files.marked == {files.selected}
        await pilot.press("-")
        await eventually(lambda: files.table.row_count == 1 and not files.marked)
        await pilot.press("a", "r", "w")
        assert app.screen is files and not files.marked
        await pilot.press("=", "`")
        await eventually(lambda: not files.tree_mode and files.selected)
        assert files.table.row_count == 1 and files.selected.path == "one/nested/beta"
        await pilot.press("/", "ctrl+u", *"absent", "enter")
        await eventually(lambda: files.table.row_count == 0)
        assert not files.patch.lines and not app._undo_stack


async def test_find_rename_by_old_path_and_copy_revision_or_patch(repo, eventually):
    repo.git("mv", "README.md", "[new]")
    repo.write("other", "elsewhere\n")
    repo.commit_all("rename")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        files = await _browser(app, pilot, eventually)
        await pilot.press("/", *"readme", "enter", "Y")
        await eventually(lambda: app.clipboard == f"{files.target}:[new]")
        await pilot.press("P")
        await eventually(lambda: "diff --git" in app.clipboard)
        assert "README.md" in app.clipboard and "[new]" in app.clipboard
        assert "elsewhere" not in app.clipboard
        await pilot.press("m")
        await eventually(lambda: isinstance(app.screen, CommitDetailsScreen))
        assert not app._undo_stack


async def test_restore_deleted_file_uses_parent_version_and_undo(repo, eventually):
    repo.git("rm", "README.md")
    repo.commit_all("remove readme")
    repo.write("unrelated", "staged\n")
    repo.git("add", "unrelated")
    repo.write("unrelated", "keep this\n")
    old = repo.git("status", "--porcelain"), repo.git("write-tree")
    path = repo.root / "README.md"
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        files = await _browser(app, pilot, eventually)
        await pilot.press("o")
        await eventually(lambda: any("initial" in line.text for line in files.patch.lines))
        assert "Read only" in str(files.patch.border_title)
        assert not path.exists()
        await pilot.press("o")
        await eventually(lambda: any("-initial" in line.text for line in files.patch.lines))
        await pilot.press("Y")
        await eventually(lambda: app.clipboard == f"{files.comparison.base}:README.md")
        await pilot.press("r")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert files.comparison.base[:12] in app.screen.prompt
        await pilot.press("n")
        await eventually(lambda: app.screen is files)
        assert not path.exists() and not app._undo_stack
        await pilot.press("r", "y")
        await eventually(lambda: path.is_file() and app.snapshot.untracked_files)
        assert path.read_bytes() == b"initial\n"
        assert repo.git("write-tree") == old[1]
        await app.undo().wait()
        assert not path.exists()
        assert (repo.root / "unrelated").read_bytes() == b"keep this\n"
        assert (repo.git("status", "--porcelain"), repo.git("write-tree")) == old
        await app.redo().wait()
        assert path.read_bytes() == b"initial\n"


async def test_edit_from_history_targets_only_current_tracked_file(repo, eventually, monkeypatch):
    app = LazysnakeApp(Git(repo.root))
    opened = []
    monkeypatch.setattr(app, "open_in_editor", opened.append)
    async with app.run_test() as pilot:
        files = await _browser(app, pilot, eventually)
        await pilot.press("e")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "current working copy" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: opened == ["README.md"])
        repo.git("rm", "--cached", "README.md")
        await files._edit_file("README.md").wait()
        assert opened == ["README.md"]


async def test_restore_exact_clean_path_keeps_index_and_other_edits(repo):
    path = repo.write("[x]", "old\n")
    other = repo.write("x", "untouched\n")
    repo.commit_all("old")
    revision = repo.git("rev-parse", "HEAD").strip()
    repo.write("[x]", "new\n")
    repo.commit_all("new")
    repo.write("x", "also changed\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.restore_historical_file(revision, "[x]", app.snapshot).wait()
        assert path.read_bytes() == b"old\n"
        assert other.read_bytes() == b"also changed\n"
        assert repo.git("show", ":[x]") == "new\n"
        await app.undo().wait()
        assert path.read_bytes() == b"new\n"
        assert other.read_bytes() == b"also changed\n"


@pytest.mark.parametrize("change", ["staged", "unstaged", "skip-worktree", "assume-unchanged"])
async def test_restore_rechecks_target_after_confirmation(repo, change):
    revision = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "latest\n")
    repo.commit_all("latest")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        if change in {"assume-unchanged", "skip-worktree"}:
            repo.git("update-index", "--" + change, "README.md")
        path = repo.write("README.md", "latest\n" + "kept\n" * 12)
        if change == "staged":
            repo.git("add", "README.md")
        before = path.read_bytes(), repo.git("write-tree")
        await app.restore_historical_file(revision, "README.md", app.snapshot).wait()
        assert before == (path.read_bytes(), repo.git("write-tree"))
        assert not app._undo_stack


async def test_restore_blocks_ignored_new_file_and_symlink_parent(repo, tmp_path_factory):
    source = repo.write("src/file", "historical\n")
    repo.commit_all("add")
    revision = repo.git("rev-parse", "HEAD").strip()
    repo.git("rm", "src/file")
    repo.commit_all("delete")
    ignore = repo.write(".gitignore", "/src/file\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.restore_historical_file(revision, "src/file", app.snapshot).wait()
        assert not source.exists() and not app._undo_stack
        ignore.unlink()
        external = tmp_path_factory.mktemp("elsewhere")
        try:
            source.parent.symlink_to(external, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlinks unavailable")
        await app.restore_historical_file(revision, "src/file", app.snapshot).wait()
        assert not (external / "file").exists() and not app._undo_stack


async def test_difftool_rechecks_settings_and_runs_only_on_reviewed_path(repo, eventually):
    git = Git(repo.root)
    app = LazysnakeApp(git)
    repo.git("config", "diff.tool", "localtest")
    key = "difftool.localtest.cmd"
    repo.git("config", key, 'cat "$REMOTE" > tool-output')
    before = await DiffTool.read(git)
    repo.git("config", key, 'cat "$REMOTE" >> tool-output')
    marker = repo.root / "tool-output"
    root = repo.git("rev-parse", "HEAD").strip()
    with pytest.raises(GitError, match="settings changed"):
        await before.run(git, ("README.md",), False, Comparison(None, root))
    assert not marker.exists()
    async with app.run_test() as pilot:
        await _browser(app, pilot, eventually)
        await pilot.press("D")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "localtest" in app.screen.prompt and not marker.exists()
        await pilot.press("y")
        await eventually(lambda: marker.exists() and marker.read_bytes() == b"initial\n")
        assert not app._undo_stack


async def test_difftool_scopes_staged_and_unstaged_literal_paths(repo):
    repo.write("[x]", "original\n")
    repo.write("x", "neighbor\n")
    repo.commit_all("tracked")
    repo.write("[x]", "staged\n")
    repo.write("x", "other\n")
    repo.git("add", "-A")
    repo.write("[x]", "worktree\n")
    repo.write("x", "also changed\n")
    git = Git(repo.root)
    with pytest.raises(GitError, match=r"diff\.tool"):
        await DiffTool.read(git)
    repo.git("config", "diff.tool", "localtest")
    # Redirect through the shell so MSYS cat cannot expand [x] as a wildcard.
    repo.git(
        "config", "difftool.localtest.cmd", 'cat < "$LOCAL" >> output && cat < "$REMOTE" >> output'
    )
    tool = await DiffTool.read(git)
    await tool.run(git, ("[x]",), True, None)
    await tool.run(git, ("[x]",), False, None)
    assert (repo.root / "output").read_bytes() == b"original\nstaged\nstaged\nworktree\n"


@pytest.mark.parametrize("history", [True, False])
async def test_open_confirmed_document_and_reject_late_replacement(
    repo, eventually, monkeypatch, history
):
    from lazysnake.ui import file_options

    opened = []

    async def capture(path):
        opened.append(path)

    monkeypatch.setattr(file_options, "open_document", capture)
    repo.write("README.md", "changed\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item)
        screen = await _browser(app, pilot, eventually) if history else app.screen
        await pilot.press("O")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert not opened
        await pilot.press("y")
        await eventually(lambda: opened == [repo.root.resolve() / "README.md"])
        await pilot.press("O")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.write("README.md", "changed after review\n")
        await pilot.press("y")
        await eventually(lambda: app.screen is screen)
        await app.workers.wait_for_complete()
        assert len(opened) == 1


async def test_file_range_marks_visible_rows_and_resets_on_filter(repo, eventually):
    for name in ("aaa", "bbb", "ccc"):
        repo.write(name, name + "\n")
    repo.commit_all("files")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        screen = await _browser(app, pilot, eventually)
        await pilot.press("shift+down", "shift+down", "shift+up", "y")
        await eventually(lambda: app.clipboard == "aaa\nbbb")
        await pilot.press("space")
        await eventually(lambda: len(screen.marked) == 2)
        await pilot.press("/", "b", "enter")
        await eventually(lambda: screen.table.row_count == 1)
        assert screen.range_start is None
        assert [row.path for row in screen.marked] == ["bbb"]


@pytest.mark.parametrize("stale", [True, False])
async def test_checkout_historical_path_updates_both_copies_or_neither(repo, eventually, stale):
    path = repo.write("README.md", "new\n")
    repo.commit_all("new")
    repo.write("other", "unrelated\n")
    repo.git("add", "other")
    before = repo.git("write-tree")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        await pilot.press("c")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "index and working file" in app.screen.prompt
        if stale:
            repo.write("README.md", "late\n")
        await pilot.press("y")
        await app.workers.wait_for_complete()
        if stale:
            assert path.read_bytes() == b"late\n"
            assert not app._undo_stack
        else:
            assert path.read_bytes() == b"initial\n"
            assert repo.git("show", ":README.md") == "initial\n"
            await app.undo().wait()
            assert path.read_bytes() == b"new\n"
        assert repo.git("write-tree") == before


@pytest.mark.parametrize("name", ["[sample].py", "Makefile"])
async def test_open_other_associations_requires_explicit_trust(repo, eventually, monkeypatch, name):
    from lazysnake.ui import file_options

    opened = []

    async def capture(path):
        opened.append(path)

    monkeypatch.setattr(file_options, "open_document", capture)
    repo.write(name, "sample\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item)
        original = app.screen
        await pilot.press("O")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        assert "execute" in app.screen.prompt
        await pilot.press("y", "enter")
        await eventually(lambda: app.screen is original)
        assert not opened
        await pilot.press("O")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press("O", "P", "E", "N", "enter")
        await eventually(lambda: opened == [repo.root.resolve() / name])
