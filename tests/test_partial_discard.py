"""Discard the reviewed part of a real diff without consuming nearby edits."""

import pytest

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen


async def _focus(app, pilot, eventually, path="README.md", *, staged=False):
    await eventually(lambda: app.files_panel.selected_item is not None)
    assert app.files_panel.select_file(path, staged=staged)
    await pilot.press("enter")
    diff = app.diff_view
    await eventually(
        lambda: (
            diff.has_focus
            and diff.current_fd.path == path
            and diff.reverse == staged
            and diff.selected_row is not None
        )
    )
    return diff


async def _review(app, pilot, eventually, key="d"):
    await pilot.press(key)
    await eventually(lambda: isinstance(app.screen, ConfirmScreen))
    return app.screen.prompt


async def test_discard_range_preserves_index_neighbors_and_untracked_through_undo(repo, eventually):
    path = "file [1].txt"
    base = "first\n" + "unchanged\n" * 12 + "last\n"
    target = repo.write(path, base)
    repo.commit_all("base")
    index = base.replace("first", "staged")
    repo.write(path, index)
    repo.git("add", "-A")
    work = index + "keep before\nremove a\nremove b\nkeep after\n"
    repo.write(path, work)
    other = repo.write("unrelated.txt", "private\n")
    expected = index + "keep before\nkeep after\n"

    def state():
        return (
            target.read_bytes(),
            other.read_bytes(),
            repo.git("diff", "--cached"),
            repo.git("status", "--porcelain=v1", "-z"),
            repo.git("diff"),
        )

    before = state()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        diff = await _focus(app, pilot, eventually, path)
        assert diff.select_line(16)
        await pilot.press("v", "j")
        prompt = await _review(app, pilot, eventually)
        assert path in prompt and "2 selected changes" in prompt and "Keeps staged" in prompt
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen and diff.has_focus)
        assert state() == before and not app._undo_stack
        assert sum(map(len, diff.selected_lines().values())) == 2
        await _review(app, pilot, eventually)
        await pilot.press("y")
        await eventually(lambda: target.read_bytes() == expected.encode())
        await eventually(lambda: diff.selection_anchor is None)
        after = state()
        assert after[1:4] == before[1:4]
        assert "remove" not in after[4] and "+keep after" in after[4]
        assert repo.git("show", f":{path}") == index
        assert len(app._undo_stack) == 1

        await _review(app, pilot, eventually, "z")
        await pilot.press("y")
        await eventually(lambda: app._redo_stack and state() == before)
        await _review(app, pilot, eventually, "ctrl+y")
        await pilot.press("y")
        await eventually(lambda: not app._redo_stack and state() == after)


@pytest.mark.parametrize("staged", [False, True])
async def test_discard_only_the_second_hunk_on_each_side(repo, eventually, staged):
    base = "first\n" + "middle\n" * 12 + "last"
    work = "added\n" + base.replace("last", "changed")
    repo.write("README.md", base)
    repo.commit_all("two hunks")
    path = repo.write("README.md", work)
    if staged:
        repo.git("add", "-A")
    config = Config(key_overrides={"diff": {"discard": "D"}})
    app = LazysnakeApp(Git(repo.root), config=config)
    async with app.run_test() as pilot:
        diff = await _focus(app, pilot, eventually, staged=staged)
        await pilot.press("d", "n")
        await eventually(lambda: diff.selected_row.hunk_index == 1)
        prompt = await _review(app, pilot, eventually, "D")
        assert "hunk 2" in prompt
        assert ("both index and working file" in prompt) == staged
        await pilot.press("y")
        expected = "added\n" + base
        await eventually(lambda: path.read_bytes() == expected.encode())
        # Git can write the file before publishing the index in apply --index.
        # Wait for the discard to finish before checking both final contents.
        await eventually(lambda: not any(worker.group == "action" for worker in app.workers))
        assert path.read_bytes() == expected.encode()
        assert repo.git("show", ":README.md") == (expected if staged else base)


async def test_staged_new_file_discard_warns_before_removing_the_file(repo, eventually):
    path = repo.write("added.txt", "keep\nremove\n")
    repo.git("add", "-A")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        diff = await _focus(app, pilot, eventually, "added.txt", staged=True)
        assert diff.select_line(2)
        await pilot.press("v")
        assert "Deletes" not in await _review(app, pilot, eventually)
        await pilot.press("y")
        await eventually(lambda: diff.current_fd.additions == 1 and diff.selection_anchor is None)
        assert repo.git("show", ":added.txt") == "keep\n"
        assert path.read_bytes() == b"keep\n"
        assert "Deletes the new file" in await _review(app, pilot, eventually)
        await pilot.press("y")
        await eventually(lambda: not app.snapshot.files)
        assert not path.exists()
        assert not repo.git("ls-files", "added.txt")


@pytest.mark.parametrize(("staged", "deleted"), [(False, False), (True, False), (True, True)])
async def test_changed_file_during_discard_confirmation_preserves_new_edit(
    repo, eventually, monkeypatch, staged, deleted
):
    path = repo.write("README.md", "reviewed\n")
    if staged:
        repo.git("add", "-A")
    app = LazysnakeApp(Git(repo.root))
    errors = []
    monkeypatch.setattr(app, "_notify_error", lambda action, err: errors.append((action, err)))
    async with app.run_test() as pilot:
        await _focus(app, pilot, eventually, staged=staged)
        await _review(app, pilot, eventually)
        if deleted:
            path.unlink()
        else:
            repo.write("README.md", "changed outside\n")
        await pilot.press("y")
        await eventually(lambda: errors)
        assert errors[0][0] == "partial discard"
        assert not app._undo_stack
        if deleted:
            assert not path.exists()
        else:
            assert path.read_bytes() == b"changed outside\n"
        assert repo.git("show", ":README.md") == ("reviewed\n" if staged else "initial\n")


async def test_discard_deleted_file_does_not_replace_a_directory(repo, eventually, monkeypatch):
    (repo.root / "README.md").unlink()
    app = LazysnakeApp(Git(repo.root))
    errors = []
    monkeypatch.setattr(app, "_notify_error", lambda action, err: errors.append(str(err)))
    async with app.run_test() as pilot:
        await _focus(app, pilot, eventually)
        await _review(app, pilot, eventually)
        child = repo.write("README.md/new", "leave alone\n")
        await pilot.press("y")
        await eventually(lambda: errors)
        assert child.read_bytes() == b"leave alone\n"
        assert not app._undo_stack


@pytest.mark.parametrize("case", ["truncated", "mixed", "context"])
async def test_refuse_unsafe_or_empty_partial_discard(repo, eventually, monkeypatch, case):
    repo.write("README.md", "initial\n" + "same\n" * 15)
    repo.commit_all("base")
    work = "initial\ninsert\n" + "same\n" * 15
    if case == "truncated":
        work += "more\n" * 2100
    if case == "mixed":
        repo.write("README.md", "staged\n")
        repo.git("add", "-A")
    path = repo.write("README.md", work)
    before = repo.git("diff", "--cached")
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda text, **kw: notes.append(str(text)))
    async with app.run_test() as pilot:
        diff = await _focus(app, pilot, eventually, staged=case == "mixed")
        if case == "context":
            assert diff.select_line(1)
            await pilot.press("v")
        await pilot.press("d")
        reason = {"truncated": "truncated", "mixed": "Unstage", "context": "no valid lines"}[case]
        await eventually(lambda: any(reason in note for note in notes))
        assert app.screen is app.default_screen
        assert not app._undo_stack
        assert path.read_bytes() == work.encode()
        assert repo.git("diff", "--cached") == before
