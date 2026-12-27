"""Line choices must apply exactly to Git's index, in either direction."""

from __future__ import annotations

import pytest

from lazysnake.git.diff import LineKind, parse_diff
from lazysnake.git.runner import Git
from lazysnake.staging import hunk_patch, line_patch, selection_patch


def _coordinates(hunk, *contents):
    return {
        i
        for i, line in enumerate(hunk.lines)
        if line.kind in {LineKind.ADDITION, LineKind.DELETION} and line.content in contents
    }


@pytest.mark.parametrize(
    ("old", "new", "selected", "expected"),
    [
        ("one\n", "one\ntwo\nthree\n", "two", "one\ntwo\n"),
        ("one\ntwo\nthree\n", "one\n", "two", "one\nthree\n"),
        ("one\ntwo\n", "A\nB\n", "A", "A\ntwo\n"),
        ("one\ntwo\n", "A\nB\n", "two", "one\nB\n"),
        ("one\ntwo\nthree\n", "A\ntwo\nC\n", "A", "A\ntwo\nthree\n"),
        ("one\ntwo", "A\nB", "B", "one\nB"),
        ("one\n", "one\nfirst\nlast", "last", "one\nlast"),
        ("one\r\ntwo\r\n", "one\r\nB\r\n", "B\r", "one\r\nB\r\n"),
    ],
)
async def test_one_line_does_not_take_neighbours_with_it(repo, old, new, selected, expected):
    git = Git(repo.root)
    repo.write("f", old)
    repo.commit_all("before")
    repo.write("f", new)
    fd = parse_diff(await git.run("diff", "--", "f"))[0]
    hunk = fd.hunks[0]
    patch = line_patch(fd, hunk, _coordinates(hunk, selected))
    await git.run("apply", "--cached", input=patch)
    assert await git.run("show", ":f") == expected
    assert (repo.root / "f").read_bytes() == new.encode()


@pytest.mark.parametrize(
    ("old", "new", "selected", "expected"),
    [
        ("one\n", "one\ntwo\nthree\n", "two", "one\nthree\n"),
        ("one\ntwo\nthree\n", "one\n", "two", "one\ntwo\n"),
        ("one\ntwo\n", "A\nB\n", "A", "one\nB\n"),
        ("one\ntwo\n", "A\nB\n", "two", "A\ntwo\n"),
        ("one\ntwo", "A\nB", "B", "A\ntwo"),
        (None, "one\ntwo\nthree\n", "two", "one\nthree\n"),
        (None, "first\nlast", "last", "first\n"),
    ],
)
async def test_unstage_partial_file(repo, old, new, selected, expected):
    git = Git(repo.root)
    path = "partial [one].txt"
    if old is not None:
        repo.write(path, old)
        repo.commit_all("before")
    repo.write(path, new)
    repo.git("add", "-A")
    fd = parse_diff(await git.run("diff", "--cached"))[0]
    assert fd.path == path
    hunk = fd.hunks[0]
    patch = line_patch(fd, hunk, _coordinates(hunk, selected), reverse=True)
    await git.run("apply", "--cached", "--reverse", input=patch)
    assert await git.run("show", f":{path}") == expected
    assert (repo.root / path).read_bytes() == new.encode()


@pytest.mark.parametrize("reverse", [True, False])
async def test_exact_range_omits_other_hunks_and_unselected_edits(repo, reverse):
    git = Git(repo.root)
    blocks = ["a\n" * 9, "b\n" * 9, "c\n" * 9]
    before = blocks[0] + blocks[1] + "old\n" + blocks[2]
    after = "omitted\n" + blocks[0] + "take\nskip\n" + blocks[1] + "new\n" + blocks[2]
    repo.write("f", before)
    repo.commit_all("before")
    repo.write("f", after)
    if reverse:
        repo.git("add", "f")
    fd = parse_diff(await git.run("diff", *(["--cached"] if reverse else [])))[0]
    assert len(fd.hunks) == 3
    selected = {1: _coordinates(fd.hunks[1], "take"), 2: _coordinates(fd.hunks[2], "new")}
    patch = selection_patch(fd, selected, reverse=reverse)
    await git.run("apply", "--cached", *(["--reverse"] if reverse else []), input=patch)
    if reverse:
        expected = "omitted\n" + blocks[0] + "skip\n" + blocks[1] + blocks[2]
    else:
        expected = blocks[0] + "take\n" + blocks[1] + "old\nnew\n" + blocks[2]
    assert await git.run("show", ":f") == expected


async def test_c_quoted_filename_and_non_ascii_content(repo):
    git = Git(repo.root)
    path = "snow-雪.txt"
    repo.write(path, "old\n")
    repo.commit_all("before")
    (repo.root / path).write_text("雪\n", encoding="utf-8", newline="\n")
    fd = parse_diff(await git.run("diff"))[0]
    assert fd.path == path
    hunk = fd.hunks[0]
    patch = line_patch(fd, hunk, _coordinates(hunk, "雪"))
    await git.run("apply", "--cached", input=patch)
    assert await git.run("show", f":{path}") == "雪\n"


@pytest.mark.parametrize("reverse", [True, False])
async def test_omitted_insert_does_not_move_selected_hunk_in_repeated_context(repo, reverse):
    git = Git(repo.root)
    wanted = "same\n" * 15 + "wanted\n" + "same\n" * 21
    unchanged = "same\n" * 36
    repo.write("f", "skip\n" + wanted if reverse else unchanged)
    repo.commit_all("baseline")
    repo.write("f", unchanged if reverse else "skip\n" + wanted)
    if reverse:
        repo.git("add", "f")
    fd = parse_diff(await git.run("diff", *(["--cached"] if reverse else [])))[0]
    patch = hunk_patch(fd, fd.hunks[1], reverse=reverse)
    await git.run("apply", "--cached", *(["--reverse"] if reverse else []), input=patch)
    assert await git.run("show", ":f") == wanted


async def test_splitting_an_unterminated_line_cannot_join_two_lines(repo):
    git = Git(repo.root)
    repo.write("f", "old")
    repo.commit_all("baseline")
    repo.write("f", "old\nline\n")
    fd = parse_diff(await git.run("diff", "--", "f"))[0]
    hunk = fd.hunks[0]
    with pytest.raises(ValueError, match="final newline"):
        line_patch(fd, hunk, _coordinates(hunk, "line"))
    await git.run("apply", "--cached", input=hunk_patch(fd, hunk))
    assert await git.run("show", ":f") == "old\nline\n"
