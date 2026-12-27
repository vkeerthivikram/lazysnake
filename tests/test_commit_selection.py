"""Selected files apply as a unit. Splitting publishes only a complete replacement."""

import pytest

from lazysnake.git import comparison
from lazysnake.git.comparison import compare
from lazysnake.git.runner import Git, GitError
from lazysnake.git.selection import check_worktree_patch, split_tip
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.modals import CommitScreen, ConfirmScreen


async def test_selected_patch_rename_binary_and_undo(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.git("mv", "README.md", "a [1]")
    (repo.root / "b").write_bytes(b"\x00\xff\n")
    repo.write("c", "unselected\n")
    repo.commit_all("topic")
    repo.git("switch", "main")
    repo.write("unrelated", "staged\n")
    repo.git("add", "unrelated")
    repo.write("unrelated", "unstaged\n")
    start = repo.git("status", "--porcelain")
    index = repo.git("write-tree")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.branches) == 2)
        await pilot.press("2", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
        browser = app.screen
        assert [row.path for row in browser.changes] == ["a [1]", "b", "c"]
        await pilot.press("a")
        await eventually(lambda: len(browser.marked) == 3)
        await pilot.press("a")
        await eventually(lambda: not browser.marked)
        await pilot.press("space", "down", "space", "w")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "2 selected" in app.screen.prompt
        await pilot.press("n")
        await eventually(lambda: app.screen is browser)
        assert not app._undo_stack
        await pilot.press("w", "y")
        await eventually(lambda: "b" in [f.path for f in app.snapshot.files])
        assert (repo.root / "a [1]").read_bytes() == b"initial\n"
        assert (repo.root / "b").read_bytes() == b"\x00\xff\n"
        assert not (repo.root / "c").exists()
        assert not (repo.root / "README.md").exists()
        assert len(app._undo_stack) == 1
        assert repo.git("write-tree") == index
        await app.undo().wait()
        assert repo.git("status", "--porcelain") == start
        assert (repo.root / "unrelated").read_bytes() == b"unstaged\n"
        assert repo.git("write-tree") == index
        await app.redo().wait()
        assert (repo.root / "b").read_bytes() == b"\x00\xff\n"
        assert not (repo.root / "README.md").exists()
        await app.undo().wait()
        assert repo.git("status", "--porcelain") == start


async def test_inapplicable_patch_leaves_every_file_alone(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("a", "new file\n")
    repo.write("README.md", "changed\n")
    repo.commit_all("topic")
    git = Git(repo.root)
    source = await compare(git, repo.git("rev-parse", "HEAD").strip())
    rows, _ = await source.files(git)
    repo.git("switch", "main")
    repo.write("README.md", "incompatible edit\n")
    app = LazysnakeApp(git)
    async with app.run_test():
        await eventually(lambda: app.snapshot.branch == "main")
        await app.apply_selected_files(source, tuple(rows), app.snapshot).wait()
        assert not (repo.root / "a").exists()
        assert (repo.root / "README.md").read_bytes() == b"incompatible edit\n"
        assert not app._undo_stack
        repo.write("README.md", "initial\n")
        repo.write("a", "belongs to someone else\n")
        await app.apply_selected_files(source, tuple(rows), app.snapshot).wait()
        assert (repo.root / "a").read_bytes() == b"belongs to someone else\n"
        assert (repo.root / "README.md").read_bytes() == b"initial\n"
        assert not app._undo_stack


async def test_literal_paths_and_patch_limits(repo, monkeypatch):
    repo.write("x", "unselected\n")
    repo.write("[x]", "marked\n")
    repo.commit_all("both")
    git = Git(repo.root)
    source = await compare(git, repo.git("rev-parse", "HEAD").strip())
    rows, _ = await source.files(git)
    marked = tuple(row for row in rows if row.path == "[x]")
    patch = await source.selected_patch(git, marked)
    assert patch.additions == ("[x]",)
    assert "+marked" in patch.text and "+unselected" not in patch.text
    monkeypatch.setattr(comparison, "MAX_PATCH_BYTES", 80)
    with pytest.raises(GitError, match="exceeds"):
        await source.selected_patch(git, marked)


async def test_selected_path_cannot_expand_into_directory(repo):
    repo.git("rm", "README.md")
    repo.write("README.md/other", "unselected\n")
    repo.commit_all("file becomes a directory")
    git = Git(repo.root)
    source = await compare(git, repo.git("rev-parse", "HEAD").strip())
    rows, _ = await source.files(git)
    deleted = next(row for row in rows if row.status == "D")
    with pytest.raises(GitError, match="paths differ"):
        await source.selected_patch(git, (deleted,))


async def test_ignored_destination_and_broken_symlink_are_not_owned_by_undo(repo):
    repo.write("new", "added\n")
    repo.commit_all("add")
    git = Git(repo.root)
    source = await compare(git, repo.git("rev-parse", "HEAD").strip())
    rows, _ = await source.files(git)
    patch = await source.selected_patch(git, tuple(rows))
    repo.git("switch", "--detach", "HEAD^")
    repo.write(".gitignore", "new\n")
    with pytest.raises(GitError, match="ignored files"):
        await check_worktree_patch(git, patch)
    link = repo.root / "new"
    try:
        link.symlink_to("missing")
    except OSError:
        pytest.skip("Symlink creation unavailable")
    with pytest.raises(GitError, match="already occupied"):
        await check_worktree_patch(git, patch)
    assert link.is_symlink()


async def test_split_rejects_merge(repo):
    repo.git("switch", "-c", "topic")
    repo.write("a", "marked\n")
    repo.write("b", "other\n")
    repo.commit_all("topic")
    repo.git("switch", "main")
    repo.git("merge", "--no-ff", "--no-edit", "topic")
    before = repo.git("rev-parse", "HEAD").strip()
    git = Git(repo.root)
    source = await compare(git, before)
    rows, _ = await source.files(git)
    patch = await source.selected_patch(git, (rows[0],))
    with pytest.raises(GitError, match="one parent"):
        await split_tip(git, source, patch, "first")
    assert repo.git("rev-parse", "HEAD").strip() == before


async def test_split_head_publishes_both_commits_and_undo(repo, eventually):
    repo.write("a", "selected\n")
    repo.write("b", "remainder\n")
    repo.git("add", "-A")
    repo.git("commit", "--author", "Other <other@example.com>", "-m", "Original\n\n# Body")
    before = repo.git("rev-parse", "HEAD").strip()
    tree = repo.git("write-tree")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.changes)
        await pilot.press("space", "s")
        await eventually(lambda: isinstance(app.screen, CommitScreen))
        await pilot.press("f", "i", "r", "s", "t", "ctrl+s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert repo.git("rev-parse", "HEAD").strip() == before
        await pilot.press("y")
        await eventually(lambda: len(app.commits) == 3)
        assert repo.git("log", "-2", "--format=%an") == "Other\nOther\n"
        assert repo.git("log", "-1", "--format=%B").strip() == "Original\n\n# Body"
        assert repo.git("log", "-1", "--format=%s", "HEAD^").strip() == "first"
        assert repo.git("diff", "--name-only", "HEAD~2", "HEAD~1") == "a\n"
        assert repo.git("diff", "--name-only", "HEAD~1", "HEAD") == "b\n"
        assert repo.git("rev-parse", "HEAD^{tree}") == tree
        assert not repo.git("status", "--porcelain")
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == before
        assert not repo.git("status", "--porcelain")


async def test_split_rejects_changed_branch_and_dirty_tree(repo, eventually):
    repo.write("a", "one\n")
    repo.write("b", "two\n")
    repo.commit_all("both")
    git = Git(repo.root)
    before = repo.git("rev-parse", "HEAD").strip()
    source = await compare(git, before)
    rows, _ = await source.files(git)
    app = LazysnakeApp(git)
    async with app.run_test():
        await eventually(lambda: app.snapshot.oid == before)
        destination = app.snapshot
        repo.git("switch", "-c", "other")
        await app.split_selected_files(source, (rows[0],), destination, "first").wait()
        assert repo.git("rev-parse", "other").strip() == before
        repo.git("switch", "main")
        repo.write("a", "unstaged\n")
        await app.split_selected_files(source, (rows[0],), destination, "first").wait()
        assert not app._undo_stack
        assert repo.git("rev-parse", "main").strip() == before
        assert (repo.root / "a").read_bytes() == b"unstaged\n"


async def test_branch_changed_during_split_checkpoint(repo, eventually, monkeypatch):
    repo.write("a", "one\n")
    repo.write("b", "two\n")
    repo.commit_all("both")
    before = repo.git("rev-parse", "HEAD").strip()
    git = Git(repo.root)
    source = await compare(git, before)
    rows, _ = await source.files(git)
    app = LazysnakeApp(git)
    checkpoint = app._checkpoint

    async def change_branch():
        snapshot = await checkpoint()
        repo.git("switch", "-c", "other")
        return snapshot

    monkeypatch.setattr(app, "_checkpoint", change_branch)
    async with app.run_test():
        await eventually(lambda: app.snapshot.oid == before)
        await app.split_selected_files(source, (rows[0],), app.snapshot, "first").wait()
        assert not app._undo_stack
        assert repo.git("branch", "--show-current").strip() == "other"
        assert repo.git("rev-parse", "main").strip() == before
        assert repo.git("rev-parse", "other").strip() == before
