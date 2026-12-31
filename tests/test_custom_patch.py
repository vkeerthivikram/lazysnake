"""Historical line selections are pinned, reviewed and applied only to clean paths."""

import pytest

from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.comparison import ComparisonScreen
from lazysnake.ui.custom_patch import PatchLines, PatchReview
from lazysnake.ui.modals import ConfirmScreen


async def _confirm_patch(app, pilot, eventually, monkeypatch):
    # An action's forced refresh may supersede an unrelated poll. Wait for
    # the submitted action itself, even if it finishes during pilot.press().
    apply_patch = app.apply_custom_patch
    submitted = []

    def track(*args, **kwargs):
        worker = apply_patch(*args, **kwargs)
        submitted.append(worker)
        return worker

    monkeypatch.setattr(app, "apply_custom_patch", track)
    await pilot.press("y")
    await eventually(lambda: submitted)
    (worker,) = submitted
    await worker.wait()


@pytest.mark.parametrize("stale", [True, False])
async def test_review_reverse_one_historical_line(repo, eventually, monkeypatch, stale):
    path = repo.write("README.md", "initial\nnew\n")
    repo.commit_all("added one")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        screen = app.screen
        await pilot.press("enter", "l")
        await eventually(lambda: isinstance(app.screen, PatchLines))
        await pilot.press("space", "y")
        await eventually(lambda: "+new" in app.clipboard)
        await pilot.press("s")
        await eventually(lambda: app.screen is screen and app.custom_patch.parts)
        await pilot.press("escape", "ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press("r")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if stale:
            repo.write("README.md", "initial\nnew\nlater\n")
        await _confirm_patch(app, pilot, eventually, monkeypatch)
        assert repo.git("show", ":README.md") == "initial\nnew\n"
        if stale:
            assert path.read_bytes() == b"initial\nnew\nlater\n"
            assert not app._undo_stack
        else:
            assert path.read_bytes() == b"initial\n"
            await app.undo().wait()
            assert path.read_bytes() == b"initial\nnew\n"


async def test_save_multiple_paths_reapply_only_selected_hunks(repo, eventually, monkeypatch):
    data = "same\n" * 20
    for name in ["a", "b"]:
        repo.write(name, data)
    repo.commit_all("base")
    repo.git("switch", "-c", "patch")
    for name in ["a", "b"]:
        repo.write(name, "first\n" + data + "last\n")
    repo.commit_all("changes")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        screen = ComparisonScreen(app.git, tip, "review")
        app.push_screen(screen)
        await eventually(lambda: screen.selected)
        for i in range(2):
            if i:
                await pilot.press("down")
            await pilot.press("l")
            await eventually(lambda: isinstance(app.screen, PatchLines))
            await pilot.press("h", "s")
            await eventually(lambda: app.screen is screen)
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        assert app.screen.patch.paths == ("a", "b")
        assert "+last" not in app.screen.patch.text
        await pilot.press("a")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await _confirm_patch(app, pilot, eventually, monkeypatch)
        for name in ["a", "b"]:
            assert (repo.root / name).read_text() == "first\n" + data
            assert repo.git("show", ":" + name) == data


@pytest.mark.parametrize("mode", ["i", "b", "n", "d", "older", "newer", "stale"])
async def test_move_patch_preserves_unselected_lines_and_undo(repo, eventually, mode):
    repo.write("other", "before\n")
    repo.commit_all("before")
    path = repo.write("README.md", "initial\nselected\nremaining\n")
    repo.commit_all("source")
    source = repo.git("rev-parse", "HEAD").strip()
    repo.write("other", "after\n")
    repo.commit_all("after")
    old = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "down", "enter")
        await eventually(lambda: isinstance(app.screen, ComparisonScreen) and app.screen.selected)
        await pilot.press("l")
        await eventually(lambda: isinstance(app.screen, PatchLines))
        await pilot.press("space", "s")
        await eventually(lambda: app.custom_patch.parts)
        await pilot.press("escape")
        if mode in ("older", "newer"):
            await pilot.press("down" if mode == "older" else "up")
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press({"older": "m", "newer": "m", "stale": "i"}.get(mode, mode))
        if mode in ("b", "n"):
            await pilot.press(*"custom", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert source[:12] in app.screen.prompt
        if mode == "stale":
            repo.write("README.md", "unreviewed\n")
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        if mode == "stale":
            assert repo.git("rev-parse", "HEAD") == old
            assert path.read_bytes() == b"unreviewed\n"
            return
        assert repo.git("rev-parse", "HEAD") != old
        assert repo.git("show", "HEAD:other") == "after\n"
        full = "initial\nselected\nremaining\n"
        rest = "initial\nremaining\n"
        assert repo.git("show", "HEAD:README.md") == (rest if mode in ("i", "d") else full)
        assert path.read_bytes() == (rest if mode == "d" else full).encode()
        assert repo.git("show", ":README.md") == (rest if mode == "d" else full)
        if mode in ("b", "older"):
            assert repo.git("show", "HEAD^^:README.md") == "initial\nselected\n"
        if mode in ("n", "newer"):
            previous = "HEAD^^" if mode == "n" else "HEAD^"
            assert repo.git("show", previous + ":README.md") == rest
        if mode in ("b", "n"):
            assert repo.git("log", "--format=%s").splitlines().index("custom") == (
                2 if mode == "b" else 1
            )
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD") == old
        assert not repo.git("status", "--porcelain")


@pytest.mark.parametrize("overlap", [True, False])
async def test_move_to_index_does_not_follow_identical_context(repo, overlap):
    from lazysnake.git.comparison import Comparison
    from lazysnake.git.patch_move import PatchMove
    from lazysnake.git.runner import GitError
    from lazysnake.git.status import parse_status, status_records

    block = "a\nb\nc\nselected\nd\ne\nf\n"
    first = "head\n" + block
    second = "middle\n" + block
    path = "repeated.txt"
    repo.write(path, first.replace("selected\n", "") + second + "end\n")
    repo.commit_all("base")
    base = repo.git("rev-parse", "HEAD").strip()
    repo.write(path, first + second + "end\n")
    repo.commit_all("source")
    source = repo.git("rev-parse", "HEAD").strip()
    later = (first.replace("selected", "other") if overlap else first) + second + "after\n"
    repo.write(path, later)
    repo.commit_all("later")
    git = Git(repo.root)
    snapshot = parse_status(await status_records(git, 50))
    comparison = Comparison(base, source)
    changes, truncated = await comparison.files(git)
    assert not truncated
    patch = await comparison.selected_patch(git, tuple(changes))
    edit = await PatchMove.review(git, snapshot, comparison, patch, patch, "index")
    if overlap:
        with pytest.raises(GitError, match="context"):
            await edit.build(git)
    else:
        tip = await edit.build(git)
        assert repo.git("show", f"{tip}:{path}") == later.replace("selected\n", "", 1)
    assert repo.git("rev-parse", "HEAD").strip() == snapshot.oid
    assert not repo.git("status", "--porcelain")


@pytest.mark.parametrize("deleted", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("whole", [False, True])
async def test_custom_patch_added_deleted_roundtrip(repo, eventually, deleted, reverse, whole):
    name = "dir/a [1].txt"
    path = repo.root / name
    content = b"first\nsecond\nthird"
    if deleted:
        repo.write(name, "").write_bytes(content)
        repo.commit_all("base")
    base = repo.git("rev-parse", "HEAD").strip()
    if deleted:
        repo.git("--literal-pathspecs", "rm", "--", name)
    else:
        repo.write(name, "").write_bytes(content)
    repo.commit_all("source")
    tip = repo.git("rev-parse", "HEAD").strip()
    if not reverse:
        repo.git("switch", "--detach", base)
    creating = deleted == reverse
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        screen = ComparisonScreen(app.git, tip, "source")
        app.push_screen(screen)
        await eventually(lambda: screen.selected)
        await pilot.press("l")
        await eventually(lambda: isinstance(app.screen, PatchLines) and app.screen.table.has_focus)
        await pilot.press("j", "h" if whole else "space", "s")
        await eventually(lambda: app.screen is screen and app.custom_patch.parts)
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press("r" if reverse else "a")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert ("Create 1" in app.screen.prompt) == creating
        assert ("Delete 1" in app.screen.prompt) == (whole and not creating)
        await pilot.press("y")
        await eventually(lambda: app._undo_stack and not app.workers)
        expected = (
            (content if whole else b"second\n")
            if creating
            else (None if whole else b"first\nthird")
        )

        def check(data):
            assert (path.read_bytes() if path.exists() else None) == data
            assert not repo.git("diff", "--cached")

        check(expected)
        await app.undo().wait()
        check(None if creating else content)
        await app.redo().wait()
        check(expected)
        repo.write(name, "later\n")
        await app.undo().wait()
        check(b"later\n")


@pytest.mark.parametrize("collision", ["occupied", "ignored", "parent"])
async def test_custom_patch_creation_rechecks_destination(repo, eventually, collision):
    name = "dir/new"
    repo.git("switch", "-c", "source")
    repo.write(name, "select\nrest\n")
    repo.commit_all("source")
    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        screen = ComparisonScreen(app.git, tip, "source")
        app.push_screen(screen)
        await eventually(lambda: screen.selected)
        await pilot.press("l")
        await eventually(lambda: isinstance(app.screen, PatchLines) and app.screen.table.has_focus)
        await pilot.press("space", "s")
        await eventually(lambda: app.screen is screen and app.custom_patch.parts)
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press("a")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        victim = {"occupied": name, "ignored": ".gitignore", "parent": "dir"}[collision]
        written = repo.write(victim, "dir/\n")
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert written.read_bytes() == b"dir/\n"
        if collision != "occupied":
            assert not (repo.root / name).exists()
        assert not app._undo_stack
        assert not repo.git("diff", "--cached")


@pytest.mark.parametrize("deleted", [False, True])
@pytest.mark.parametrize("mode", ["i", "n", "b", "d"])
async def test_move_partial_add_or_delete_preserves_other_lines(repo, eventually, mode, deleted):
    name = "sample"
    if deleted:
        repo.write(name, "one\ntwo\nthree\n")
        repo.commit_all("base")
        repo.git("rm", "--", name)
    else:
        repo.write(name, "one\ntwo\nthree\n")
    repo.commit_all("change")
    tip = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        screen = ComparisonScreen(app.git, tip.strip(), "source")
        app.push_screen(screen)
        await eventually(lambda: screen.selected)
        await pilot.press("l")
        await eventually(lambda: isinstance(app.screen, PatchLines) and app.screen.table.has_focus)
        await pilot.press("j", "space", "s")
        await eventually(lambda: app.screen is screen and app.custom_patch.parts)
        await pilot.press("ctrl+x")
        await eventually(lambda: isinstance(app.screen, PatchReview))
        await pilot.press(mode)
        if mode in ("n", "b"):
            from lazysnake.ui.modals import InputScreen

            await eventually(lambda: isinstance(app.screen, InputScreen))
            await pilot.press(*"split", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert repo.git("rev-parse", "HEAD") != tip
        other = "one\nthree\n"
        selected = "two\n"
        expected = (
            (other if deleted else selected) if mode == "b" else (selected if deleted else other)
        )
        ref = "HEAD^" if mode in ("n", "b") else "HEAD"
        assert repo.git("show", f"{ref}:{name}") == expected
        if mode == "d":
            assert (repo.root / name).read_bytes() == expected.encode()
        elif deleted:
            assert not (repo.root / name).exists()
        else:
            assert (repo.root / name).read_bytes() == b"one\ntwo\nthree\n"
        assert bool(repo.git("diff", "--cached")) == (mode == "i")
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD") == tip
        assert not repo.git("status", "--porcelain")
