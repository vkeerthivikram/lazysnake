"""Per-block conflict choices against Git's real unmerged index and worktree."""

from __future__ import annotations

import asyncio
import threading

import pytest
from textual.widgets import RichLog
from textual.worker import WorkerCancelled

import lazysnake.git.conflicts as conflicts
from lazysnake.git.conflicts import (
    MAX_CONFLICT_BYTES,
    load_conflicts,
    parse_conflicts,
    replace_conflicts,
)
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.conflicts import ConflictResult, ConflictScreen
from lazysnake.ui.modals import ConfirmScreen

PATH = "[a].txt"


def contents(first: str, second: str) -> str:
    return "header\n" + first + "\n" + "unchanged\n" * 10 + second + "\nno final newline"


@pytest.fixture
def conflicted(repo):
    repo.git("config", "merge.conflictStyle", "diff3")
    repo.write(PATH, contents("base 1", "base 2"))
    repo.write("a.txt", "other file\n")
    repo.commit_all("base")
    repo.git("switch", "-c", "other")
    repo.write(PATH, contents("their 1", "their 2"))
    repo.commit_all("theirs")
    repo.git("switch", "main")
    target = repo.write(PATH, contents("our 1", "our 2"))
    repo.commit_all("ours")
    repo.git("merge", "--no-edit", "other", check=False)
    assert repo.git("ls-files", "-u")
    return target


def test_merge_diff3_empty_side_and_mixed_newlines() -> None:
    data = (
        "before\u2028text\r\n<<<<<<< ours\r\none\r\n=======\r\n>>>>>>> theirs\r\n"
        "between\n<<<<<<< ours\nmine\n||||||| base\nold\n=======\nyours\n>>>>>>> theirs\nafter"
    ).encode()
    file = parse_conflicts(PATH, "", data)
    assert file.original == data
    assert file.blocks[0].theirs == ""
    assert file.blocks[0].base is None
    assert file.blocks[1].base == "old\n"
    assert file.resolve(("ours", "both")) == (
        "before\u2028text\r\none\r\nbetween\nmine\nyours\nafter".encode()
    )
    assert file.resolve(("theirs", "ours")) == "before\u2028text\r\nbetween\nmine\nafter".encode()
    for incomplete in [("ours",), ("ours", None), ("ours", "unknown")]:
        with pytest.raises(ValueError):
            file.resolve(incomplete)


@pytest.mark.parametrize(
    "data",
    [
        b"plain text",
        b"<<<<<<< ours\n\x1b[31m\n=======\n>>>>>>> theirs\n",
        b"\x00<<<<<<< ours\n=======\n>>>>>>> theirs\n",
        b"<<<<<<< ours\n\xff\n=======\n>>>>>>> theirs\n",
        b"<<<<<<< ours\n=======\n>>>>>>> theirs\n<<<<<<< second\n",
        b"<<<<<<< ours\n<<<<<<< nested\n=======\n>>>>>>> theirs\n",
        b"<<<<<<< ours\n=======\n=======\n>>>>>>> theirs\n",
        b"<<<<<<< ours\n=======\n||||||| base\n>>>>>>> theirs\n",
        b"<<<<<<< ours\n>>>>>>> theirs\n",
        b"<<<<<<<< ours\n========\n>>>>>>>> theirs\n",
    ],
)
def test_unsupported_data_rejected_in_full(data: bytes) -> None:
    with pytest.raises(ValueError):
        parse_conflicts(PATH, "", data)


async def test_refuse_oversized_conflict(repo, conflicted) -> None:
    original = conflicted.read_bytes()
    conflicted.write_bytes(original + b"x" * MAX_CONFLICT_BYTES)
    with pytest.raises(ValueError, match="2 MiB"):
        await load_conflicts(Git(repo.root), PATH)


async def test_refuse_symlink_conflict(repo, conflicted) -> None:
    other = repo.write("other", "unrelated\n")
    conflicted.unlink()
    try:
        conflicted.symlink_to(other)
    except OSError:
        pytest.skip("Creating symlinks is unavailable")
    with pytest.raises(ValueError, match="links"):
        await load_conflicts(Git(repo.root), PATH)
    assert other.read_bytes() == b"unrelated\n"


async def test_review_confirm_and_undo(repo, conflicted, eventually) -> None:
    before = conflicted.read_bytes()
    index = repo.git("ls-files", "-u", "-z")
    repo.write("a.txt", "must not be staged by bracket pathspec\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.files_panel.selected_item.entry.unmerged)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        editor = app.screen
        assert editor.file.blocks[0].base == "base 1\n"
        await pilot.press("o")
        await eventually(lambda: editor.current == 1)
        await pilot.press("enter")
        assert app.screen is editor
        await pilot.press("b", "k", "v")
        await eventually(lambda: editor.preview and editor.current == 0)
        await pilot.press("v", "j", "x", "t", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert editor.choices == ["ours", "theirs"]
        assert conflicted.read_bytes() == before
        assert repo.git("ls-files", "-u", "-z") == index
        assert not app._undo_stack
        await pilot.press("n")
        await eventually(lambda: app.screen is editor)
        await pilot.press("enter", "y")
        await eventually(lambda: not app.snapshot.in_conflict)
        expected = contents("our 1", "their 2")
        assert conflicted.read_bytes() == expected.encode()
        assert repo.git("show", f":{PATH}") == expected
        assert repo.git("show", ":a.txt") == "other file\n"
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        await eventually(lambda: app.snapshot.in_conflict)
        assert conflicted.read_bytes() == before
        assert repo.git("ls-files", "-u", "-z") == index


async def test_cancel_keeps_markers(repo, conflicted, eventually) -> None:
    before = conflicted.read_bytes()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item.entry.unmerged)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        await pilot.press("b", "t", "escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
        assert conflicted.read_bytes() == before
        assert repo.git("ls-files", "-u")


async def test_block_undo_redo_navigation_and_copy(repo, conflicted, eventually) -> None:
    before = conflicted.read_bytes()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        editor = app.screen
        await pilot.press("l", "y")
        await eventually(lambda: app.clipboard == "their 1\n")
        await pilot.press("j", "alt+left")
        await eventually(lambda: editor.current == 0)
        await pilot.press("alt+right")
        await eventually(lambda: editor.current == 1)
        await pilot.press("k")
        await pilot.press("space", "b", "v", "y")
        await eventually(lambda: app.clipboard == "our 2\ntheir 2\n")
        assert editor.choices == ["theirs", "both"]
        await pilot.press("z", "z")
        await eventually(lambda: editor.current == 0 and editor.choices == [None, None])
        await pilot.press("ctrl+y", "n")
        await eventually(lambda: editor.current == 1 and editor.choices == ["theirs", None])
        await pilot.press("ctrl+y", "k", "x", "N")
        await eventually(lambda: editor.current == 0 and editor.choices == [None, "both"])
        await pilot.press("z", "z", "o", "ctrl+y")
        await eventually(lambda: editor.choices == ["theirs", "ours"])
        assert not app._undo_stack
        assert conflicted.read_bytes() == before


async def test_focusing_a_side_scrolls_it_into_view(repo, conflicted, eventually) -> None:
    conflicted.write_bytes(conflicted.read_bytes().replace(b"our 1\n", b"our 1\n" * 25))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        body = app.screen.query_one(RichLog)
        await eventually(lambda: body.max_scroll_y > 0)
        await pilot.press("l", "y")
        await eventually(lambda: app.clipboard == "their 1\n")
        # Copy is synchronous. RichLog scrolls on the next layout pass.
        await eventually(lambda: body.scroll_y > 0)
        await eventually(
            lambda: any("their 1" in row.text for row in app.screen._compositor.render_strips())
        )
        await pilot.press("h")
        await eventually(lambda: body.scroll_y == 0)


async def test_block_origin_uses_verified_side_without_trusting_marker_labels(
    repo, conflicted, eventually
) -> None:
    ours = repo.git("rev-parse", "HEAD").strip()
    theirs = repo.git("rev-parse", "MERGE_HEAD").strip()
    before = conflicted.read_bytes().replace(b">>>>>>> other", b">>>>>>> main")
    conflicted.write_bytes(before)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter", "i")
        await eventually(lambda: isinstance(app.screen, ConflictScreen) and app.screen.origins)
        editor = app.screen
        assert ours[:10] in editor.origins[0] and "ours" in editor.origins[0]
        assert theirs[:10] in editor.origins[1] and "theirs" in editor.origins[1]
        await pilot.press("j")
        await eventually(lambda: editor.current == 1 and editor.origins is None)
        assert conflicted.read_bytes() == before
        # A marker block with content from another source has no known origin.
        conflicted.write_bytes(before.replace(b"their 1", b"not their text"))
        changed = await load_conflicts(app.git, PATH)
        assert "no unique match" in await conflicts.block_origin(app.git, changed, 0, ours=False)
        conflicted.write_bytes(before.replace(b"their 1", b"unchanged"))
        ambiguous = await load_conflicts(app.git, PATH)
        assert "no unique match" in await conflicts.block_origin(app.git, ambiguous, 0, ours=False)


async def test_conflict_file_navigation_confirms_unsaved_choices(repo, eventually) -> None:
    for branch, name in [("main", "base"), ("other", "theirs"), ("main", "ours")]:
        if name != "base":
            repo.git("switch", *(["-c"] if branch == "other" else []), branch)
        for path in ("first", "second"):
            repo.write(path, name + "\n")
        repo.commit_all(name)
    repo.git("merge", "--no-edit", "other", check=False)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.snapshot.conflict_files) == 2)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        editor = app.screen
        assert editor.file.path == "first"
        await pilot.press("o", "alt+down")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("n")
        await eventually(lambda: app.screen is editor)
        assert editor.file.path == "first" and editor.choices == ["ours"]
        await pilot.press("alt+down", "y")
        await eventually(lambda: editor.file.path == "second")
        assert editor.choices == [None] and not editor._undo
        await pilot.press("alt+up")
        await eventually(lambda: editor.file.path == "first")
        assert editor.choices == [None]
        await pilot.press("alt+down")
        await eventually(lambda: editor.file.path == "second")
        await pilot.press("t", "enter", "y")
        await eventually(lambda: len(app.snapshot.conflict_files) == 1)
        assert repo.git("show", ":second") == "theirs\n"
        assert repo.git("ls-files", "-u", "--", "first")
        await app.undo().wait()
        await eventually(lambda: len(app.snapshot.conflict_files) == 2)


async def test_external_edit_refuses_replaced_markers(repo, conflicted, eventually, monkeypatch):
    opened = []
    app = LazysnakeApp(Git(repo.root))
    monkeypatch.setattr(app, "open_in_editor", opened.append)
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        editor = app.screen
        before = conflicted.read_bytes()
        conflicted.write_bytes(b"changed elsewhere")
        await editor._leave(None).wait()
        assert not opened and app.screen is editor
        conflicted.write_bytes(before)
        await pilot.press("e")
        await eventually(lambda: app.screen is app.default_screen and opened == [PATH])
        assert not app._undo_stack


@pytest.mark.parametrize("change", ["worktree", "index"])
async def test_stale_review_never_overwrites_edits(repo, conflicted, change) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        file = await load_conflicts(app.git, PATH)
        if change == "worktree":
            conflicted.write_bytes(file.original + b"external edit")
        else:
            repo.git("--literal-pathspecs", "add", "--", PATH)
        now = conflicted.read_bytes()
        index = repo.git("ls-files", "-s", "-z")
        await app._save_review(ConflictResult(file, ("both", "theirs"))).wait()
        assert not app._undo_stack
        with pytest.raises(GitError, match="changed"):
            await replace_conflicts(app.git, file, file.original, b"resolved")
        assert conflicted.read_bytes() == now
        assert repo.git("ls-files", "-s", "-z") == index


async def test_failed_stage_restores_markers(repo, conflicted, monkeypatch) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        file = await load_conflicts(app.git, PATH)
        index = repo.git("ls-files", "-u", "-z")
        run = app.git.run
        choices = ("both", "ours")

        async def fail_stage(*args, **kwargs):
            if args == ("add", "--", f":(literal){PATH}"):
                assert conflicted.read_bytes() == file.resolve(choices)
                assert app._git_lock.locked()
                raise GitError(list(args), 128, "", "add failed")
            return await run(*args, **kwargs)

        monkeypatch.setattr(app.git, "run", fail_stage)
        await app._save_review(ConflictResult(file, choices)).wait()
        assert app._undo_stack
        assert conflicted.read_bytes() == file.original
        assert repo.git("ls-files", "-u", "-z") == index


@pytest.mark.parametrize("change", ["file", "stages", "error"])
async def test_snapshot_failure_or_concurrent_edit_blocks_write(
    repo, conflicted, change, monkeypatch
) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        file = await load_conflicts(app.git, PATH)
        checkpoint = app._checkpoint

        async def checkpoint_then_external_edit():
            if change == "error":
                raise GitError(["snapshot"], 128, "", "snapshot failed")
            snap = await checkpoint()
            if change == "file":
                conflicted.write_bytes(file.original + b"external")
            else:
                repo.git("--literal-pathspecs", "add", "--", PATH)
            return snap

        monkeypatch.setattr(app, "_checkpoint", checkpoint_then_external_edit)
        await app._save_review(ConflictResult(file, ("ours", "theirs"))).wait()
        expected = file.original + b"external" if change == "file" else file.original
        assert conflicted.read_bytes() == expected
        if change == "stages":
            assert repo.git("show", f":{PATH}") == file.original.decode()
        else:
            assert repo.git("ls-files", "-u", "-z") == file.stages


@pytest.mark.parametrize("when", ["write", "add", "quick-add", "edited", "staged"])
async def test_cancel_resolution_restores_only_unchanged_unmerged_file(
    repo, conflicted, monkeypatch, eventually, when
) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.snapshot.in_conflict)
        file = await load_conflicts(app.git, PATH)
        choices = ("both", "both")
        started = threading.Event()
        release = threading.Event()
        write = conflicts._replace
        run = app.git.run

        def pause_write(root, path, expected, replacement):
            if when == "write" and expected == file.original:
                started.set()
                assert release.wait(10)
            write(root, path, expected, replacement)

        async def pause_add(*args, **kwargs):
            if when != "write" and args == ("add", "--", f":(literal){PATH}"):
                started.set()
                await asyncio.Event().wait()
            return await run(*args, **kwargs)

        monkeypatch.setattr(conflicts, "_replace", pause_write)
        monkeypatch.setattr(app.git, "run", pause_add)
        if when == "quick-add":
            worker = app.resolve_conflict_union(app.snapshot.conflict_files[0])
        else:
            worker = app._save_review(ConflictResult(file, choices))
        assert await asyncio.to_thread(started.wait, 10)
        if when == "edited":
            conflicted.write_bytes(b"external edit")
        elif when == "staged":
            repo.git("--literal-pathspecs", "add", "--", PATH)
        index = repo.git("ls-files", "-s", "-z")
        worker.cancel()
        release.set()
        with pytest.raises(WorkerCancelled):
            await worker.wait()
        assert repo.git("ls-files", "-s", "-z") == index
        if when == "edited":
            assert conflicted.read_bytes() == b"external edit"
        elif when == "staged":
            assert conflicted.read_bytes() == file.resolve(choices)
        else:
            assert conflicted.read_bytes() == file.original


async def test_open_conflict_document_preserves_markers(repo, conflicted, eventually, monkeypatch):
    from lazysnake.ui import file_options

    opened = []

    async def capture(path):
        opened.append(path)

    monkeypatch.setattr(file_options, "open_document", capture)
    before = conflicted.read_bytes()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item.entry.unmerged)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        await pilot.press("O")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: opened == [conflicted.resolve()])
        assert conflicted.read_bytes() == before


@pytest.mark.parametrize("style", ["merge", "diff3"])
@pytest.mark.parametrize("empty", [True, False])
async def test_conflict_jump_selects_verified_origin_lines(repo, eventually, style, empty):
    from lazysnake.ui.diff_tools import LineOriginScreen

    repo.git("config", "merge.conflictStyle", style)
    repo.write("example", "header\nbase\ntail\n")
    repo.commit_all("base")
    repo.git("switch", "-c", "topic")
    repo.write("example", "header\nother\ntail\n")
    repo.commit_all("theirs")
    repo.git("switch", "main")
    repo.write("example", "header\n" + ("" if empty else "new1\nnew2\n") + "tail\n")
    repo.commit_all("ours")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("merge", "topic", check=False)
    before = repo.git("ls-files", "-u")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        editor = app.screen
        await pilot.press("I")
        await eventually(
            lambda: (
                isinstance(app.screen, LineOriginScreen)
                and app.screen.patch.selected_row is not None
            )
        )
        view = app.screen
        assert view.entry.sha == tip
        assert view.entry.deleted is empty
        expected = ["-base"] if empty else ["+new1", "+new2"]
        assert len(view.patch.related) == len(expected)
        for pos, marker in zip(view.patch.related, expected, strict=True):
            assert marker in view.patch.lines[pos].text
        await pilot.press("escape")
        await eventually(lambda: app.screen is editor)
        assert repo.git("ls-files", "-u") == before


@pytest.mark.parametrize("style", ["merge", "diff3"])
@pytest.mark.parametrize("ours", [True, False])
async def test_repeated_conflict_lines_require_verified_side(repo, style, ours):
    repo.git("config", "merge.conflictStyle", style)
    repo.write(PATH, contents("base 1", "base 2"))
    repo.commit_all("base")
    repo.git("switch", "-c", "other")
    repo.write(PATH, contents("theirs", "theirs"))
    repo.commit_all("topic changes")
    repo.git("switch", "main")
    path = repo.write(PATH, contents("ours", "ours"))
    repo.commit_all("main changes")
    repo.git("merge", "--no-edit", "other", check=False)
    git = Git(repo.root)
    file = await load_conflicts(git, PATH)
    assert len(file.blocks) == 2
    before = path.read_bytes()
    for i, line in enumerate((2, 13)):
        _, rows = await conflicts.block_lines(git, file, i, ours=ours)
        assert [row.original_number for row in rows] == [line]
        assert rows[0].sha == repo.git("rev-parse", "HEAD" if ours else "MERGE_HEAD").strip()
    assert path.read_bytes() == before
    path.write_bytes(before.replace(b"header", b"external edit"))
    changed = await load_conflicts(git, PATH)
    with pytest.raises(ValueError, match="no unique match"):
        await conflicts.block_lines(git, changed, 1, ours=ours)


@pytest.mark.parametrize("style", ["merge", "diff3"])
@pytest.mark.parametrize("final_lf", [True, False])
async def test_empty_origin_handles_crlf_markers_and_missing_final_lf(repo, style, final_lf):
    repo.git("config", "merge.conflictStyle", style)
    tail = "\ntail\n" if final_lf else ""
    repo.write(PATH, "header\nbase" + tail)
    repo.commit_all("base")
    repo.git("switch", "-c", "other")
    repo.write(PATH, "header\nother" + tail)
    repo.commit_all("topic")
    repo.git("switch", "main")
    path = repo.write(PATH, "header\n" + ("tail\n" if final_lf else ""))
    repo.commit_all("delete original")
    repo.git("merge", "--no-edit", "other", check=False)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    git = Git(repo.root)
    file = await load_conflicts(git, PATH)
    assert file.blocks[0].ours == ""
    _, rows = await conflicts.block_lines(git, file, 0, ours=True)
    assert [row.content for row in rows] == ["base"]
    assert rows[0].deleted and rows[0].original_number == 2
    assert "delete original" in await conflicts.block_origin(git, file, 0, ours=True)
    assert path.read_bytes() == file.original


async def test_origin_jump_breaks_equal_commit_times_in_favor_of_tip(repo, monkeypatch, eventually):
    from lazysnake.ui.diff_tools import LineOriginScreen

    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z")
    repo.write(PATH, "old1\nold2\n")
    repo.commit_all("base")
    repo.git("switch", "-c", "other")
    repo.write(PATH, "their version\n")
    repo.commit_all("topic")
    repo.git("switch", "main")
    repo.write(PATH, "first\nold2\n")
    repo.commit_all("first change")
    repo.write(PATH, "first\nsecond\n")
    repo.commit_all("second change")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("merge", "--no-edit", "other", check=False)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.in_conflict)
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConflictScreen))
        await pilot.press("I")
        await eventually(
            lambda: isinstance(app.screen, LineOriginScreen) and app.screen.patch.related
        )
        assert app.screen.entry.sha == tip
        assert app.screen.entry.related == (2,)
