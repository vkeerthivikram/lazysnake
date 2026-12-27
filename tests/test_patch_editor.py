"""An edited hunk must be an index-only change to exactly one file."""

from __future__ import annotations

import pytest
from textual import events

from lazysnake.git.diff import parse_diff
from lazysnake.git.runner import Git
from lazysnake.staging import editable_hunk_body, edited_hunk_patch
from lazysnake.ui.actions.views import read_file_diff
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen
from lazysnake.ui.patch_editor import PatchEditorScreen


async def _focus_diff(app, pilot, eventually):
    await app._refreshed()
    await eventually(lambda: app.diff_view.current_fd is not None)
    await pilot.press("enter")
    await eventually(lambda: app.diff_view.has_focus and app.diff_view.selected_row is not None)


async def _open(app, pilot, eventually):
    await pilot.press("e")
    await eventually(lambda: isinstance(app.screen, PatchEditorScreen))
    await eventually(lambda: app.screen.editor.has_focus)
    return app.screen


async def test_keyboard_edit_stages_only_after_confirmation(repo, eventually):
    path = repo.write("README.md", "work\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await _focus_diff(app, pilot, eventually)
        await pilot.press("down", "down")
        screen = await _open(app, pilot, eventually)
        assert screen.editor.text == "-initial\n+work"
        assert screen.editor.cursor_location == (1, 1)
        await pilot.press("end", "x", "f2")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "README.md" in app.screen.prompt and "+1 -1" in app.screen.prompt
        assert not app._undo_stack
        assert repo.git("diff", "--cached") == ""
        await pilot.press("y")
        await eventually(lambda: app.snapshot.staged_files)
        assert len(app._undo_stack) == 1
        assert repo.git("show", ":README.md") == "workx\n"
        assert path.read_bytes() == b"work\n"


async def test_invalid_or_empty_edits_stay_open_and_cancel_writes_nothing(repo, eventually):
    path = repo.write("README.md", "work\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await _focus_diff(app, pilot, eventually)
        screen = await _open(app, pilot, eventually)
        screen.editor.load_text("-wrong\n+edited")
        await pilot.press("f2")
        await eventually(lambda: "original source" in str(screen.error.render()))
        screen.editor.load_text(" initial")
        await pilot.press("ctrl+s")
        await eventually(lambda: "No changes" in str(screen.error.render()))
        assert app.screen is screen
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        screen = await _open(app, pilot, eventually)
        assert screen.editor.text == "-initial\n+work"
        screen.editor.load_text("-initial\n+edited")
        await pilot.press("ctrl+s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("n")
        await eventually(lambda: app.screen is screen and screen.editor.has_focus)
        assert screen.editor.text == "-initial\n+edited"
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
        assert repo.git("diff", "--cached") == ""
        assert path.read_bytes() == b"work\n"


async def test_file_changed_while_reviewing_is_not_staged(repo, eventually, monkeypatch):
    path = repo.write("README.md", "work\n")
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda text, **kw: notes.append(str(text)))
    async with app.run_test() as pilot:
        await _focus_diff(app, pilot, eventually)
        screen = await _open(app, pilot, eventually)
        screen.editor.load_text("-initial\n+edited")
        await pilot.press("ctrl+s")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.write("README.md", "newer\n")
        await pilot.press("y")
        await eventually(lambda: any("Diff changed" in note for note in notes))
        assert repo.git("diff", "--cached") == ""
        assert path.read_bytes() == b"newer\n"


async def test_oversized_terminal_and_multiline_clipboard_paste(repo, eventually, monkeypatch):
    repo.write("README.md", "work\n")
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda text, **kw: notes.append(str(text)))
    async with app.run_test() as pilot:
        await _focus_diff(app, pilot, eventually)
        editor = (await _open(app, pilot, eventually)).editor
        editor.post_message(events.Paste("+" * 65537))
        await eventually(lambda: any("64 KiB" in note for note in notes))
        app.copy_to_clipboard("+one\r\n+two")
        await pilot.press("ctrl+v")
        await eventually(lambda: any("LF line endings" in note for note in notes))
        assert editor.text == "-initial\n+work"
        await pilot.press("escape")


@pytest.mark.parametrize("case", ["range", "staged", "missing newline", "CRLF"])
async def test_keyboard_rejects_unsupported_selections(repo, eventually, monkeypatch, case):
    body = {"missing newline": "work", "CRLF": "work\r\n"}.get(case, "work\n")
    repo.write("README.md", body)
    if case == "staged":
        repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda text, **kw: notes.append(str(text)))
    async with app.run_test() as pilot:
        await _focus_diff(app, pilot, eventually)
        if case == "range":
            await pilot.press("v")
        notes.clear()
        await pilot.press("e")
        await eventually(lambda: notes)
        assert app.screen is app.default_screen
        assert not app._undo_stack
        assert repo.git("show", ":README.md") == ("work\n" if case == "staged" else "initial\n")


async def test_edit_recounts_at_the_index_position_and_preserves_other_changes(repo):
    path = "notes [1].txt"
    block = "above\nold-a\nold-b\nbelow\n"
    prefix = "base\n" * 6
    repo.write(path, prefix + block * 2)
    repo.commit_all("Repeated context")
    prefix = "already staged\n" + prefix
    repo.write(path, prefix + block * 2)
    repo.git("add", path)
    work = "omitted\n" * 4 + prefix + "above\nwork\nbelow\n" + block
    tree = repo.write(path, work)
    git = Git(repo.root)
    (fd,) = await read_file_diff(git, path, False, 1)
    first, selected = fd.hunks
    assert selected.old_start + first.additions == selected.new_start
    assert editable_hunk_body(fd, selected) == " above\n-old-a\n-old-b\n+work\n below"
    body = " above\n old-a\n-old-b\n+edited\n+second\n+\tindented\n below\n"
    patch = edited_hunk_patch(fd, selected, body)
    (parsed,) = parse_diff(patch)
    assert parsed.path == path
    (edited,) = parsed.hunks
    assert edited.old_start == edited.new_start == selected.old_start
    assert (edited.old_count, edited.new_count) == (4, 6)
    await git.run("apply", "--cached", input=patch)
    expected = prefix + "above\nold-a\nedited\nsecond\n\tindented\nbelow\n" + block
    assert repo.git("show", f":{path}") == expected
    assert tree.read_bytes() == work.encode()


@pytest.mark.parametrize(
    ("old", "work", "body", "index"),
    [
        ("", "work\n", "+edit\n+second", "edit\nsecond\n"),
        ("base\n", "work\n", "-base", ""),
        ("base\n", "", " base\n+new", "base\nnew\n"),
        ("base\n", "work\n", "-base\n+@@ literal\n+\n+tail ", "@@ literal\n\ntail \n"),
    ],
)
async def test_edit_at_file_boundaries(repo, old, work, body, index):
    repo.write("f", old)
    repo.commit_all("Original")
    tree = repo.write("f", work)
    git = Git(repo.root)
    (fd,) = await read_file_diff(git, "f", False, 3)
    patch = edited_hunk_patch(fd, fd.hunks[0], body)
    await git.run("apply", "--cached", input=patch)
    assert repo.git("show", ":f") == index
    assert tree.read_bytes() == work.encode()


async def test_editor_rejects_injected_headers_and_source_changes(repo):
    repo.write("f", "top\nold\nbottom\n" * 2)
    repo.commit_all("Original")
    repo.write("f", "top\nnew\nbottom\ntop\nold\nbottom\n")
    (fd,) = await read_file_diff(Git(repo.root), "f", False, 1)
    hunk = fd.hunks[0]
    body = editable_hunk_body(fd, hunk)
    assert body == " top\n-old\n+new\n bottom"
    for invalid in [
        body.replace(" top", "-top"),
        body.replace("-old", "-different"),
        body.replace("-old\n", ""),
        body.replace(" top\n-old", "-old\n top"),
        body.replace("-old", "-old\n-old"),
        body.replace("+new", "+old"),
        body.replace("\n bottom", ""),
        body + "\n+could relocate to EOF",
        *(
            body.replace("+new", payload)
            for payload in (
                "diff --git a/f b/g",
                "index aaaaaaa..bbbbbbb 100644",
                "new file mode 100644",
                "--- a/victim\n+++ b/victim\n@@ -1 +1 @@\n-x\n+y",
                "+++ b/victim",
                "@@ -1 +1 @@",
                r"\ No newline at end of file",
                "",
                "+zero\0byte",
                "+windows\r\n+line",
                "+split\u2028+line",
                "+bad byte \udcff",
                "+\n" * 500,
                "+" * 4097,
                ("+" + "é" * 1024 + "\n") * 33,
            )
        ),
    ]:
        with pytest.raises(ValueError):
            edited_hunk_patch(fd, hunk, invalid)
    assert editable_hunk_body(fd, hunk) == body


async def test_editor_rejects_oversized_truncated_and_new_file_diffs(repo):
    repo.write("large", "old\n")
    repo.write("truncated", "old\n" + "same\n" * 20 + "end\n")
    repo.commit_all("Original")
    repo.write("large", "new\n" * 500)
    repo.write("truncated", "new\n" + "same\n" * 20 + "huge\n" * 2100)
    repo.write("added", "new\n")
    repo.git("add", "--intent-to-add", "added")
    for path in ("large", "truncated", "added"):
        (fd,) = await read_file_diff(Git(repo.root), path, False, 3)
        assert fd.hunks
        if path == "truncated":
            assert fd.truncated
        with pytest.raises(ValueError):
            editable_hunk_body(fd, fd.hunks[0])
        with pytest.raises(ValueError):
            edited_hunk_patch(fd, fd.hunks[0], "+new")


async def test_unanchored_insert_is_rejected_instead_of_moving_to_eof(repo):
    repo.write("f", "first\nlast\n")
    repo.commit_all("Original")
    repo.write("f", "first\nnew\nlast\n")
    (fd,) = await read_file_diff(Git(repo.root), "f", False, 0)
    with pytest.raises(ValueError, match="context"):
        edited_hunk_patch(fd, fd.hunks[0], "+edited")


async def test_editor_rejects_combined_file_mode_and_content_change(repo):
    repo.git("config", "core.filemode", "true")
    repo.git("update-index", "--chmod=+x", "README.md")
    repo.write("README.md", "work\n")
    (fd,) = await read_file_diff(Git(repo.root), "README.md", False, 3)
    if "old mode 100755" not in fd.header_lines:
        pytest.skip("filesystem does not report executable-bit changes")
    with pytest.raises(ValueError, match="regular file"):
        editable_hunk_body(fd, fd.hunks[0])


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("stale", [False, True])
async def test_external_hunk_edits_only_reviewed_index(
    repo, eventually, tmp_path_factory, staged, stale, monkeypatch
):
    import shlex
    import sys

    path = repo.write("README.md", "work\n")
    if staged:
        repo.git("add", "README.md")
    script = tmp_path_factory.mktemp("editor") / "hunk editor.py"
    script.write_text(
        "import sys\nfrom pathlib import Path\n"
        "p=Path(sys.argv[1])\n"
        "assert p.name == 'hunk.patch'\n"
        "p.write_text(p.read_text().replace('+work', '+reviewed  ')"
        ".replace('+initial', '+reviewed  '))\n",
        newline="\n",
    )
    repo.git("config", "core.editor", shlex.join([sys.executable, str(script)]))
    app = LazysnakeApp(Git(repo.root))
    notes = []
    monkeypatch.setattr(app, "notify", lambda text, **kw: notes.append(str(text)))
    async with app.run_test() as pilot:
        await _focus_diff(app, pilot, eventually)
        await pilot.press("alt+e")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert str(script) in app.screen.prompt
        await pilot.press("y")
        await eventually(
            lambda: (
                isinstance(app.screen, PatchEditorScreen)
                and "+reviewed  " in app.screen.editor.text
            )
        )
        assert repo.git("show", ":README.md") == ("work\n" if staged else "initial\n")
        await pilot.press("f2")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if stale:
            repo.write("README.md", "later\n")
            repo.git("add", "README.md")
        await pilot.press("y")
        if stale:
            await eventually(lambda: any("Diff changed" in note for note in notes))
            assert repo.git("show", ":README.md") == "later\n"
            assert path.read_bytes() == b"later\n"
        else:
            await eventually(lambda: repo.git("show", ":README.md") == "reviewed  \n")
            assert path.read_bytes() == b"work\n"
            await app.undo().wait()
            assert repo.git("show", ":README.md") == ("work\n" if staged else "initial\n")
