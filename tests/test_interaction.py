"""Fast keyboard transitions and the boundary between index and ref refreshes."""

from __future__ import annotations

import asyncio

import pytest
from textual import events

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import InputScreen
from lazysnake.ui.paged import PAGE_SIZE


async def test_enter_motion_and_line_stage_in_one_terminal_read(repo, eventually):
    base = "".join(f"line {n}\n" for n in range(30))
    repo.write("batch", base)
    repo.commit_all("batch")
    edited = base.replace("line 15\n", "changed\n")
    repo.write("batch", edited.replace("line 29\n", "leave alone\n"))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)):
        await eventually(lambda: app.diff_view.current_fd is not None)
        # No pauses between keys. This used to send 'l' to the Files panel.
        for key in ["enter", *"jjjjjl"]:
            app.post_message(events.Key(key, key if len(key) == 1 else "\r"))
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("show", ":batch") == edited
        assert "leave alone" in repo.git("diff")


async def test_switch_diff_side_then_move_files_and_stage(repo, eventually):
    repo.write("second", "base\n")
    repo.commit_all("second")
    repo.write("README.md", "in index\n")
    repo.git("add", "README.md")
    repo.write("README.md", "in worktree\n")
    repo.write("second", "other edit\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd and diff.reverse)
        await pilot.press("enter", "tab")
        await eventually(lambda: diff.has_focus and diff.current_fd and not diff.reverse)
        assert "+in worktree" in diff.current_fd.to_patch()
        await pilot.press("alt+down")
        await eventually(lambda: diff.current_fd and diff.current_fd.path == "second")
        await pilot.press("alt+up")
        await eventually(lambda: diff.current_fd and diff.current_fd.path == "README.md")
        await pilot.press("tab")
        await eventually(lambda: diff.reverse and diff.current_fd)
        assert "unstage hunk" in str(app.shortcuts.content)
        assert "d discard" in str(app.shortcuts.content)
        assert "esc back" in str(app.shortcuts.content)
        await pilot.resize_terminal(60, 18)
        await eventually(lambda: len(str(app.shortcuts.content)) <= 58)
        assert not str(app.shortcuts.content).endswith(" d")
        await pilot.resize_terminal(140, 40)
        await eventually(lambda: "tab switch side" in str(app.shortcuts.content))
        await pilot.press("space")
        await eventually(lambda: not app.snapshot.staged_files)
        assert repo.git("show", ":README.md") == "initial\n"
        assert (repo.root / "README.md").read_text() == "in worktree\n"


async def test_find_diff_wraps_across_pages_without_changing_staging(repo, eventually):
    changes = "first Needle\n" + "other\n" * (PAGE_SIZE + 4) + "last needle\n"
    repo.write("README.md", "initial\n" + changes)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = app.diff_view
        await eventually(lambda: diff.current_fd is not None)
        await pilot.press("enter", "/")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(*"needle", "enter")
        await eventually(lambda: diff.has_focus and diff.position == 2)
        await pilot.press("alt+n")
        await eventually(lambda: diff.page_start == PAGE_SIZE)
        await pilot.press("alt+n")
        await eventually(lambda: diff.position == 2)
        await pilot.press("alt+p")
        await eventually(lambda: diff.page_start == PAGE_SIZE and diff.has_focus)
        await pilot.press("l")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert repo.git("show", ":README.md") == "initial\nlast needle\n"


async def test_index_refresh_skips_log_until_refs_due_or_head_changes(repo, monkeypatch):
    repo.write("README.md", "modified\n")
    app = LazysnakeApp(Git(repo.root), config=Config(poll_seconds=60))
    async with app.run_test():
        await app._refreshed()
        deadline = app._refs_due
        run = app.git.run
        calls = []

        async def record(*args, **kwargs):
            calls.append(args)
            return await run(*args, **kwargs)

        monkeypatch.setattr(app.git, "run", record)
        await app.toggle_stage(app.snapshot.files[0], staged_view=False).wait()
        assert app.snapshot.staged_files
        assert not any(args[0] == "log" for args in calls)
        assert app._refs_due == deadline
        repo.git("tag", "review")
        app._refs_due = 0
        await app.toggle_stage(app.snapshot.files[0], staged_view=True).wait()
        assert app.tags[0].name == "review"
        assert "tag: review" in app.commits[0].refs
        assert sum(args[0] == "log" for args in calls) == 1
        repo.commit_all("external")
        await app._refreshed(force=False)
        assert app.commits[0].subject == "external"


async def test_history_pages_retain_the_selected_sha_when_head_moves(repo, eventually):
    for i in range(32):
        repo.git("commit", "--allow-empty", "-m", f"revision {i}")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        panel = app.commits_panel
        await eventually(lambda: len(panel.rows) == 33)
        assert len(panel.children) == panel.page_size < PAGE_SIZE
        await pilot.press("3")
        panel.select_position(panel.page_size - 1)
        await pilot.press("j")
        await eventually(lambda: panel.position == panel.page_size)
        assert panel.selected_item.commit == app.commits[panel.page_size]
        selected = panel.selected_item.commit.sha
        repo.git("commit", "--allow-empty", "-m", "new head")
        await app._refreshed()
        assert panel.position == panel.page_size + 1
        assert panel.selected_item.commit.sha == selected
        await pilot.press("k", "k")
        await eventually(lambda: panel.page_start == 0)
        assert panel.selected_item.commit == app.commits[panel.page_size - 1]


async def test_redo_wont_clobber_a_new_file_at_a_created_path(repo):
    repo.write("generated.log", "example\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.ignore_file(app.snapshot.files[0]).wait()
        await app.undo().wait()
        path = repo.write(".gitignore", "new work\n")
        await app.redo().wait()
        assert path.read_bytes() == b"new work\n"
        assert len(app._redo_stack) == 1
        path.unlink()
        await app.redo().wait()
        assert path.read_bytes() == b"/generated.log\n"
        await app.undo().wait()
        assert not path.exists()


async def test_cancelled_patch_validation_never_claims_new_paths(repo):
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        entered = asyncio.Event()

        async def validate():
            entered.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(
            app.run_git("apply", prepare=validate, remove_paths=("not-created",))
        )
        await asyncio.wait_for(entered.wait(), timeout=10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not app._undo_stack


async def test_ignore_undo_rejects_later_hidden_edit(repo):
    path = repo.write("generated.log", "unchanged\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.ignore_file(app.snapshot.files[0]).wait()
        repo.write("generated.log", "later\n")
        await app.undo().wait()
        assert path.read_bytes() == b"later\n"
        assert (repo.root / ".gitignore").read_bytes() == b"/generated.log\n"
        assert not app._redo_stack
