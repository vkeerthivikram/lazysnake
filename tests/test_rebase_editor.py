"""Drive the interactive rebase editor with real Git and terminal keys."""

from __future__ import annotations

import pytest
from textual.widgets import TextArea

from lazysnake.git.runner import Git, GitError
from lazysnake.rebase import TodoEntry, TodoPlan, load_todo, rewrite_todo
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import CommitScreen, RebaseTodoResult, RebaseTodoScreen


def test_todo_validates_final_order_and_releases_message() -> None:
    plan = TodoPlan([TodoEntry("a", "A"), TodoEntry("b", "B")], from_root=True)
    plan.set_verb(0, "drop")
    plan.set_verb(1, "fixup")
    with pytest.raises(ValueError, match="earlier commit"):
        plan.build()
    plan.set_verb(1, "drop")
    with pytest.raises(ValueError, match="at least one"):
        plan.build()

    plan.set_verb(0, "reword", message="new A")
    plan.set_verb(1, "squash")
    with pytest.raises(ValueError, match="separately"):
        plan.build()
    plan.set_verb(0, "pick")
    assert plan.reword_message is None and plan.reword_sha is None
    plan.set_verb(1, "reword", message="new B")
    assert plan.build() == ({"b": "reword"}, ["a", "b"])
    assert plan.reword_message == "new B"


async def _message_editor(app, eventually) -> TextArea:
    # The screen is on the stack before Textual mounts and focuses its editor.
    await eventually(
        lambda: (
            isinstance(app.screen, CommitScreen)
            and isinstance(app.focused, TextArea)
            and app.focused.is_mounted
        )
    )
    return app.screen.query_one(TextArea)


async def test_direct_reword_edits_the_full_message(repo, eventually) -> None:
    message = "Original\n\nFull body\n# Ticket 42\n\nReviewed-by: Test Snake"
    repo.write("note", "text\n")
    repo.commit_all(message)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "r")
        editor = await _message_editor(app, eventually)
        assert editor.text == message
        revised = message.replace("Original", "Revised")
        editor.load_text(revised)
        await pilot.press("f2")
        await eventually(lambda: app.commits[0].subject == "Revised")
        assert repo.git("log", "-1", "--format=%B").rstrip() == revised


async def test_todo_from_root_keeps_cursor_and_runs_on_enter(repo, eventually) -> None:
    message = "Middle\n\nTwo paragraphs\n\nWith a trailer"
    repo.write("middle", "middle\n")
    repo.commit_all(message)
    repo.write("last", "last\n")
    repo.commit_all("Last")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 3)
        await pilot.press("3", "end", "T")
        await eventually(lambda: isinstance(app.screen, RebaseTodoScreen))
        todo = app.screen
        assert [row.subject for row in todo.plan.entries] == ["initial commit", "Middle", "Last"]
        await pilot.press("down", "r")
        editor = await _message_editor(app, eventually)
        assert editor.text == message
        revised = message.replace("Middle", "Reworded")
        editor.load_text(revised)
        await pilot.press("ctrl+s")
        await eventually(lambda: app.screen is todo and todo.plan.reword_message == revised)
        assert todo.view.position == 1
        await pilot.press(">")
        await eventually(lambda: todo.view.position == 2)
        assert todo.plan.entries[2].verb == "reword"
        await pilot.press("enter")
        await eventually(lambda: app.commits[0].subject == "Reworded")
        assert repo.git("log", "-1", "--format=%B").rstrip() == revised
        assert [c.subject for c in app.commits] == ["Reworded", "Last", "initial commit"]


async def test_cancel_reword_and_prevent_invalid_folds_before_checkpoint(repo, eventually) -> None:
    repo.write("two", "two\n")
    repo.commit_all("Second")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "T")
        await eventually(lambda: isinstance(app.screen, RebaseTodoScreen))
        todo = app.screen
        await pilot.press("r")
        await _message_editor(app, eventually)
        await pilot.press("escape", "s", "enter")
        await eventually(lambda: app.screen is todo and todo.plan.entries[0].verb == "squash")
        assert todo.plan.reword_message is None
        await pilot.press("r")
        editor = await _message_editor(app, eventually)
        editor.load_text("discarded reword")
        await pilot.press("f2", "down", "r")
        await eventually(lambda: app.screen is todo and todo.view.position == 1)
        assert todo.plan.entries[1].verb == "pick"
        await pilot.press("s", "c")
        await eventually(lambda: app.screen is todo and todo.plan.entries[1].verb == "squash")
        assert not app._undo_stack
        await pilot.press("up", "p", "c")
        await eventually(lambda: len(app.commits) == 1)
        message = repo.git("log", "-1", "--format=%B")
        assert "initial commit" in message and "Second" in message
        assert "discarded reword" not in message


@pytest.fixture
def merge_tip(repo) -> str:
    repo.git("switch", "-c", "side")
    repo.write("README.md", "side\n")
    repo.commit_all("side")
    repo.git("switch", "main")
    repo.write("README.md", "main\n")
    repo.commit_all("main")
    repo.git("merge", "--no-edit", "side", check=False)
    assert repo.git("ls-files", "-u")
    repo.write("README.md", "hand-resolved\n")
    repo.commit_all("merge with resolution")
    return repo.git("rev-parse", "HEAD").strip()


async def test_merge_range_cannot_be_flattened_by_history_actions(repo, merge_tip) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        merge, oldest = app.commits[0], app.commits[-1]
        await app.reword_commit(merge, "rewrite merge").wait()
        await app.reword_commit(oldest, "rewrite before merge").wait()
        await app._do_rebase_op(merge, "drop").wait()
        await app._do_rebase_op(merge, "squash").wait()
        await app.move_commit(merge, "move-up").wait()
        assert not app._undo_stack
        assert repo.git("rev-parse", "HEAD").strip() == merge_tip
        assert (repo.root / "README.md").read_text() == "hand-resolved\n"
        with pytest.raises(GitError, match="merge"):
            await load_todo(app.git, "--root")


async def test_linear_range_above_merge_is_editable(repo, merge_tip) -> None:
    repo.write("later", "later\n")
    repo.commit_all("later")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.reword_commit(app.commits[0], "new subject").wait()
        assert repo.git("log", "-1", "--format=%s").strip() == "new subject"
        assert repo.git("rev-parse", "HEAD^").strip() == merge_tip
        assert (repo.root / "README.md").read_text() == "hand-resolved\n"


async def test_changed_todo_range_and_missing_target_block_before_checkpoint(repo) -> None:
    base = repo.git("rev-parse", "HEAD").strip()
    repo.write("first", "one\n")
    repo.commit_all("first")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        first = app.commits[0]
        plan = RebaseTodoResult(ops={first.sha: "drop"}, order=[first.sha])
        repo.write("second", "two\n")
        repo.commit_all("second")
        tip = repo.git("rev-parse", "HEAD")
        await app._run_todo_worker(base, plan)
        assert repo.git("rev-parse", "HEAD") == tip
        repo.git("switch", "-c", "other", base)
        repo.write("unrelated", "unrelated\n")
        repo.commit_all("different branch")
        await app.reword_commit(first, "stale edit").wait()
        assert not app._undo_stack
        assert repo.git("log", "-1", "--format=%s").strip() == "different branch"


def test_sequence_editor_rejects_missing_or_unexpected_entries() -> None:
    todo = "pick abc1234 first\npick def5678 second\n"
    with pytest.raises(ValueError):
        rewrite_todo(todo, {"aaa1111": "reword"})
    with pytest.raises(ValueError):
        rewrite_todo(todo, {}, order=["abc1234"])
    with pytest.raises(ValueError):
        rewrite_todo(todo, {}, order=["abc1234", "aaa1111"])


async def test_head_change_during_rebase_checkpoint_aborts_before_rewrite(repo, monkeypatch):
    repo.write("first", "one\n")
    repo.commit_all("first")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        capture = app._checkpoint

        async def capture_then_commit():
            snap = await capture()
            repo.write("second", "two\n")
            repo.commit_all("external")
            return snap

        monkeypatch.setattr(app, "_checkpoint", capture_then_commit)
        await app.reword_commit(app.commits[0], "stale edit").wait()
        assert repo.git("log", "-2", "--format=%s").splitlines() == ["external", "first"]
