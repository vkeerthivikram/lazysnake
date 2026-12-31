"""Bulk and side-specific actions must stay within the selected paths."""

import asyncio

import pytest

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.actions import views
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, GrepMatch


async def test_space_follows_unstaged_files_in_order(repo, eventually):
    paths = ["a", "b", "c"]
    for path in paths:
        repo.write(path, "new\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.files) == 3)
        for count, path in enumerate(paths, 1):
            await eventually(lambda path=path: app.files_panel.selected_item.key == (path, False))
            await pilot.press("space")
            await eventually(lambda count=count: len(app.snapshot.staged_files) == count)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == paths


async def test_ignore_quotes_literal_globs(repo, eventually):
    repo.write("file[1].log", "ignore\n")
    repo.write("file1.log", "keep visible\n")
    repo.write("other/file[1].log", "also keep visible\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.files) == 3)
        assert app.files_panel.select_file("file[1].log", staged=False)
        await pilot.press("i")
        await eventually(lambda: (repo.root / ".gitignore").is_file())
        assert (
            repo.git("check-ignore", "file[1].log", "file1.log", "other/file[1].log")
            == "file[1].log\n"
        )


@pytest.mark.parametrize("action", ["stage", "batch", "stash", "discard"])
async def test_replaced_file_does_not_capture_directory_contents(repo, action):
    (repo.root / "README.md").unlink()
    child = repo.write("README.md/secret", "leave alone\n")
    repo.write("another", "separate\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entries = {entry.path: entry for entry in app.snapshot.files}
        removed = entries["README.md"]
        before = repo.git("status", "--porcelain", "-uall")
        if action == "stage":
            await app.toggle_stage(removed, staged_view=False).wait()
        elif action == "batch":
            await app.change_index([removed, entries["another"]], staged=False).wait()
        elif action == "stash":
            await app.stash_files([removed, entries["another"]]).wait()
        else:
            await app.discard(removed, worktree_only=True).wait()
        assert child.read_bytes() == b"leave alone\n"
        assert repo.git("status", "--porcelain", "-uall") == before
        assert not repo.git("stash", "list")
        assert not app._undo_stack


@pytest.mark.parametrize("batch", [True, False])
async def test_unstage_does_not_expand_into_index_only_children(repo, batch):
    (repo.root / "README.md").unlink()
    child = repo.write("README.md/child", "different\n")
    repo.git("add", "-A")
    child.unlink()
    child.parent.rmdir()
    before = repo.git("ls-files", "--stage")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        removed = next(f for f in app.snapshot.staged_files if f.path == "README.md")
        if batch:
            await app.change_index([removed], staged=True).wait()
        else:
            await app.toggle_stage(removed, staged_view=True).wait()
        assert repo.git("ls-files", "--stage") == before


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("move", ["branch", "tip"])
@pytest.mark.parametrize("batch", [False, True])
async def test_selected_paths_recheck_descendants_after_head_change(
    repo, eventually, staged, move, batch
):
    repo.git("switch", "-c", "folder-tip")
    (repo.root / "README.md").unlink()
    repo.write("README.md/child", "outside the selection\n")
    repo.commit_all("directory instead of file")
    folder_tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    repo.write("README.md", "edited\n")
    if staged:
        repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        entries = app.snapshot.staged_files if staged else app.snapshot.unstaged_files
        assert len(entries) == 1 and entries[0].display == ("M " if staged else " M")
        # Externally moving HEAD can introduce paths under a reviewed file
        # even though neither its contents nor the index have changed.
        index = repo.root / ".git/index"
        before = index.read_bytes()
        if move == "branch":
            repo.git("symbolic-ref", "HEAD", "refs/heads/folder-tip")
        else:
            repo.git("update-ref", "refs/heads/main", folder_tip)
        assert index.read_bytes() == before
        if batch:
            await app.change_index(entries, staged=staged).wait()
        else:
            assert not await app.toggle_stage(entries[0], staged_view=staged).wait()
        assert index.read_bytes() == before
        assert not app._undo_stack
        assert app.snapshot.oid == folder_tip


async def test_discard_rechecks_file_type_after_confirmation(repo, eventually):
    original = repo.write("untracked", "old\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item is not None)
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        original.unlink()
        child = repo.write("untracked/secret", "new\n")
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert child.read_bytes() == b"new\n"
        assert not app._undo_stack


@pytest.mark.parametrize("staged", [False, True])
async def test_directory_replaced_by_file_keeps_child_index_state(repo, staged):
    child = repo.write("folder/child", "tracked descendant\n")
    repo.commit_all("seed directory")
    child.unlink()
    child.parent.rmdir()
    repo.write("folder", "replacement\n")
    if staged:
        repo.git("add", "-A")
    before = repo.git("ls-files", "--stage")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entry = next(f for f in app.snapshot.files if f.path == "folder")
        await app.toggle_stage(entry, staged_view=staged).wait()
        assert repo.git("ls-files", "--stage") == before


async def test_tracked_gitlink_can_still_be_staged(repo):
    repo.git("-c", "protocol.file.allow=always", "submodule", "add", str(repo.root), "vendor/lib")
    repo.commit_all("add submodule")
    repo.git(
        "-C",
        "vendor/lib",
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--allow-empty",
        "-m",
        "advance gitlink",
    )
    new_tip = repo.git("-C", "vendor/lib", "rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entry = next(f for f in app.snapshot.files if f.path == "vendor/lib")
        await app.toggle_stage(entry, staged_view=False).wait()
        assert repo.git("rev-parse", ":vendor/lib") == new_tip


async def test_directory_symlink_stages_only_the_link(repo):
    repo.write("target/child", "leave alone\n")
    try:
        (repo.root / "link").symlink_to("target", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    repo.git("config", "core.symlinks", "true")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entry = next(f for f in app.snapshot.files if f.path == "link")
        await app.change_index([entry], staged=False).wait()
        assert repo.git("diff", "--cached", "--name-only") == "link\n"
        assert repo.git("ls-files", "--stage", "--", "link").startswith("120000 ")


async def test_large_batch_preserves_unmarked_paths_and_one_checkpoint(repo):
    wanted = [f"dir-{index:03}/data[1]" for index in range(100)]
    for path in wanted:
        repo.write(path, "selected\n")
    repo.write("dir-095/data1", "keep untracked\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entries = [entry for entry in app.snapshot.files if entry.path in wanted]
        await app.change_index(entries, staged=False).wait()
        assert repo.git("diff", "--cached", "--name-only").splitlines() == wanted
        assert len(app._undo_stack) == 1


async def test_marked_stage_and_unstage_as_one_action(repo, eventually):
    for name in ("a.txt", "b.txt", "c[1].txt", "c1.txt"):
        repo.write(name, name + "\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        panel = app.files_panel
        await eventually(lambda: len(app.snapshot.files) == 4)
        wanted = ["a.txt", "c[1].txt"]
        for path in wanted:
            assert panel.select_file(path, staged=False)
            await pilot.press("x")
        await eventually(lambda: len(panel.marked) == 2)
        await pilot.press("space")
        await eventually(lambda: len(app.snapshot.staged_files) == 2 and not panel.marked)
        assert repo.git("diff", "--cached", "--name-only").splitlines() == wanted
        assert len(app._undo_stack) == 1
        for path in wanted:
            assert panel.select_file(path, staged=True)
            await pilot.press("x")
        await pilot.press("space")
        await eventually(lambda: not app.snapshot.staged_files)
        assert not repo.git("ls-files", "--", "*.txt")
        await app.undo().wait()
        assert repo.git("diff", "--cached", "--name-only").splitlines() == wanted


async def test_discarding_unstaged_only_retains_index(repo, eventually):
    repo.write("README.md", "index\n")
    repo.git("add", "README.md")
    file = repo.write("README.md", "worktree\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        assert app.files_panel.select_file("README.md", staged=False)
        await pilot.press("d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "unstaged" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: app.snapshot.files[0].display == "M ")
        assert file.read_text() == repo.git("show", ":README.md") == "index\n"
        await app.undo().wait()
        assert file.read_text() == "worktree\n"


async def test_selected_stash_includes_only_marked_files(repo, eventually):
    repo.write("README.md", "modified\n")
    repo.write("other", "left behind\n")
    repo.write("new file", "stored\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.files) == 3)
        for path in ("README.md", "new file"):
            assert app.files_panel.select_file(path, staged=False)
            await pilot.press("x")
        await pilot.press("w")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: len(app.stash) == 1)
        assert repo.git("status", "--porcelain").strip() == "?? other"
        assert repo.git("show", "stash@{0}^3:new file") == "stored\n"
        assert repo.git("show", "stash@{0}:README.md") == "modified\n"


async def test_changed_stash_selector_does_not_drop_someone_elses_stash(repo, eventually):
    repo.write("README.md", "first\n")
    repo.git("stash", "push", "-m", "one")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.stash) == 1)
        await pilot.press("4", "d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.write("README.md", "second\n")
        repo.git("stash", "push", "-m", "two")
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert len(repo.git("stash", "list").splitlines()) == 2
        assert repo.git("show", "stash@{0}:README.md") == "second\n"


async def test_fast_enter_and_paging_never_offer_a_stale_file(repo, eventually, monkeypatch):
    repo.write("second", "base\n")
    repo.commit_all("base")
    repo.write("README.md", "old page\n" * 130)
    repo.write("second", "the intended file\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd.path == "README.md")
        entered, release = asyncio.Event(), asyncio.Event()
        original = views.read_file_diff

        async def slow(*args):
            if args[1] == "second":
                entered.set()
                await release.wait()
            return await original(*args)

        monkeypatch.setattr(views, "read_file_diff", slow)
        app.files_panel.action_cursor_down()
        app.files_panel.action_enter_entry()
        await eventually(entered.is_set)
        assert diff.current_fd is None
        await pilot.press("end", "ctrl+d", "space")
        assert not repo.git("diff", "--cached")
        release.set()
        await eventually(lambda: diff.current_fd.path == "second")
        await pilot.press("space")
        await eventually(lambda: repo.git("diff", "--cached", "--name-only") == "second\n")
        assert repo.git("show", ":README.md") == "initial\n"


async def test_another_action_can_supersede_a_grep_stage(repo, eventually, monkeypatch):
    repo.write("README.md", "changed\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        entered = asyncio.Event()
        original = app.mutate

        async def slow(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                await asyncio.Event().wait()
            return await original(*args, **kwargs)

        monkeypatch.setattr(app, "mutate", slow)
        await eventually(lambda: app.diff_view.current_fd is not None)
        app._jump_to_match(GrepMatch("README.md", 1, "changed", stage=True, term="changed"))
        await eventually(entered.is_set)
        app.files_panel.action_toggle_stage()
        await eventually(lambda: app.snapshot.files[0].staged)
        assert app.files_filter is None
