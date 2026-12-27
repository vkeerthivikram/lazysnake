"""Reflog actions pin displayed commits as HEAD and its reflog move."""

from __future__ import annotations

from lazysnake.git.history import reflog
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.branch import RefHistoryScreen
from lazysnake.ui.commit_tools import CommitDetailsScreen, PickListScreen
from lazysnake.ui.history import ReflogScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen
from lazysnake.ui.reset import ResetScreen


async def test_reflog_recovery_pins_commit_when_head_moves(repo, eventually) -> None:
    old = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "replacement\n")
    repo.git("add", "README.md")
    repo.git("commit", "--amend", "-m", "replaced initial")
    git = Git(repo.root)
    rows, more = await reflog(git, 1)
    assert more and len(rows) == 1 and rows[0].subject == "replaced initial"

    app = LazysnakeApp(git)
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.branch == "main")
        await pilot.press("ctrl+e")
        await eventually(
            lambda: isinstance(app.screen, ReflogScreen) and len(app.screen.entries) == 2
        )
        log = app.screen
        await pilot.press("down", "y")
        await eventually(lambda: app.clipboard == old and log.selected.sha == old)
        await eventually(lambda: any("+initial" in line.text for line in log.patch.lines))
        await pilot.press("n")
        await eventually(
            lambda: isinstance(app.screen, InputScreen) and old[:12] in app.screen.prompt
        )

        # Another process advances HEAD while the name prompt is open. Neither
        # HEAD nor HEAD@{1} now identifies our abandoned commit.
        repo.git("commit", "--allow-empty", "-m", "outside the UI")
        head = repo.git("rev-parse", "HEAD").strip()
        assert head != old and repo.git("rev-parse", "HEAD@{1}").strip() != old
        repo.write("README.md", "partly staged\n")
        repo.git("add", "README.md")
        path = repo.write("README.md", "plus worktree edits\n")
        tree = repo.git("write-tree")
        await pilot.press("r", "e", "s", "c", "u", "e", "enter")
        await eventually(lambda: any(b.name == "rescue" for b in app.branches))
        assert repo.git("rev-parse", "rescue").strip() == old
        assert repo.git("symbolic-ref", "HEAD").strip() == "refs/heads/main"
        assert repo.git("rev-parse", "HEAD").strip() == head
        assert repo.git("write-tree") == tree
        assert path.read_bytes() == b"plus worktree edits\n"
        assert app._undo_stack


async def test_recovery_refuses_existing_branch_and_missing_object(repo, eventually) -> None:
    original = repo.git("rev-parse", "HEAD").strip()
    repo.git("branch", "kept")
    repo.git("commit", "--allow-empty", "-m", "new tip")
    tip = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.snapshot.oid == tip)
        await app.create_recovery_branch("kept", tip).wait()
        await app.create_recovery_branch("missing", "f" * len(tip)).wait()
        assert repo.git("rev-parse", "kept").strip() == original
        assert repo.git("branch", "--list", "missing") == ""
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert repo.git("branch", "--show-current").strip() == "main"


async def test_reflog_search_history_and_copy_use_pinned_objects(repo, eventually) -> None:
    repo.write("sample", "historic\n")
    repo.git("add", "sample")
    repo.git("commit", "-m", "Past work", "-m", "Full message details")
    historic = repo.git("rev-parse", "HEAD").strip()
    repo.git("commit", "--allow-empty", "-m", "Newer commit")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.snapshot.oid is not None)
        await pilot.press("ctrl+e")
        await eventually(lambda: isinstance(app.screen, ReflogScreen) and app.screen.entries)
        log = app.screen
        repo.git("commit", "--allow-empty", "-m", "Outside change")
        await pilot.press("/", *"past", "enter")
        await eventually(lambda: len(log.entries) == 1 and log.selected.sha == historic)
        assert log.selected.selector == "HEAD@{1}"
        await pilot.press("s")
        await eventually(lambda: app.clipboard == historic[:8])
        await pilot.press("a")
        await eventually(lambda: app.clipboard == "commit: Past work")
        await pilot.press("h")
        await eventually(lambda: isinstance(app.screen, RefHistoryScreen) and app.screen.commits)
        assert app.screen.selected.sha == historic
        assert len(app.screen.commits) == 2
        await pilot.press("escape", "m")
        await eventually(lambda: isinstance(app.screen, CommitDetailsScreen))
        assert app.screen.details.sha == historic
        assert "Full message details" in app.screen.details.message
        await pilot.press("escape", "W")
        await eventually(
            lambda: isinstance(app.screen, InputScreen) and historic[:12] in app.screen.prompt
        )
        await pilot.press("escape")
        await eventually(lambda: app.screen is log)
        await pilot.press("/", "ctrl+u", *"absent", "enter")
        await eventually(lambda: log.selected is None and not log.patch.lines)
        await pilot.press("g", "space", "n")
        assert app.screen is log and not app._undo_stack
        await pilot.press("/", "ctrl+u", "enter")
        await eventually(lambda: len(log.entries) == 3)
        assert repo.git("branch", "--show-current").strip() == "main"


async def test_reflog_checkout_and_reset_to_reviewed_revision(repo, eventually) -> None:
    old = repo.git("rev-parse", "HEAD").strip()
    repo.write("sample", "new\n")
    repo.commit_all("second")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid is not None)
        await pilot.press("ctrl+e")
        await eventually(lambda: isinstance(app.screen, ReflogScreen) and app.screen.entries)
        await pilot.press("j", "g")
        await eventually(lambda: isinstance(app.screen, ResetScreen))
        assert old.startswith(app.screen.target)
        await pilot.press("escape", "ctrl+e")
        await eventually(lambda: isinstance(app.screen, ReflogScreen) and app.screen.entries)
        await pilot.press("j")
        await eventually(lambda: app.screen.selected.sha == old)
        repo.git("commit", "--allow-empty", "-m", "Outside")
        updated = repo.git("rev-parse", "HEAD").strip()
        await pilot.press("space")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid == old)
        assert not repo.git("branch", "--show-current").strip()
        assert repo.git("rev-parse", "main").strip() == updated
        await app.undo().wait()
        await eventually(lambda: app.snapshot.oid == updated)
        assert repo.git("branch", "--show-current").strip() == "main"


async def test_reflog_selection_survives_view_change_and_cherry_pick(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("one", "first\n")
    repo.commit_all("Add first")
    first = repo.git("rev-parse", "HEAD").strip()
    repo.write("two", "second\n")
    repo.commit_all("Add second")
    second = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    repo.git("branch", "-D", "topic")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid is not None)
        await pilot.press("ctrl+e")
        await eventually(lambda: isinstance(app.screen, ReflogScreen) and app.screen.entries)
        await pilot.press("j", "C", "j", "C")
        await eventually(lambda: {item.sha for item in app.patch_range} == {first, second})
        await pilot.press("x")
        await eventually(lambda: not app.patch_range)
        await pilot.press("C", "c")
        await eventually(lambda: isinstance(app.screen, PickListScreen))
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: (repo.root / "one").exists() and not app.patch_range)
        assert repo.git("show", "HEAD:one") == "first\n"
        assert not (repo.root / "two").exists()


async def test_reflog_jump_and_cancel_difftool(repo, eventually):
    repo.git("config", "diff.tool", "testtool")
    repo.git("commit", "--allow-empty", "-m", "middle")
    middle = repo.git("rev-parse", "HEAD").strip()
    repo.git("commit", "--allow-empty", "-m", "newest")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid is not None)
        await pilot.press("ctrl+e")
        await eventually(
            lambda: isinstance(app.screen, ReflogScreen) and len(app.screen.entries) == 3
        )
        log = app.screen
        await pilot.press("j", "j", "alt+left")
        await eventually(lambda: log.selected.sha == middle)
        await pilot.press("alt+right")
        await eventually(lambda: log.selected.selector == "HEAD@{2}")
        await pilot.press("D")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "testtool" in app.screen.prompt
        await pilot.press("n")
        await eventually(lambda: app.screen is log)
        assert not app._undo_stack


async def test_reflog_move_unpublished_range_to_branch(repo, eventually):
    base = repo.git("rev-parse", "HEAD").strip()
    repo.write("feature", "in progress\n")
    repo.commit_all("first unpublished")
    repo.write("feature", "ready\n")
    repo.commit_all("second unpublished")
    tip = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid == tip)
        await pilot.press("ctrl+e")
        await eventually(
            lambda: isinstance(app.screen, ReflogScreen) and len(app.screen.entries) == 3
        )
        await pilot.press("j", "M")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(*"featurebranch", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(
            lambda: (
                app.snapshot.branch == "featurebranch"
                and repo.git("rev-parse", "main").strip() == base
            )
        )
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert repo.git("rev-parse", "main").strip() == base
        assert repo.git("status", "--porcelain") == ""
