"""Exercise the real index, staging transactions and the boundary with full undo."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from lazysnake.git.index_undo import IndexChange, is_index_command
from lazysnake.git.runner import Git
from lazysnake.git.snapshot import Snapshot
from lazysnake.ui.app import LazysnakeApp


async def test_staging_undo_keeps_later_worktree_edits_and_unrelated_refs(repo, eventually):
    path = repo.write("README.md", "staged version\n")
    repo.write("neighbour", "unchanged\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item is not None)
        await pilot.press("space")
        await eventually(lambda: bool(app.snapshot.staged_files))
        assert isinstance(app._undo_stack[-1], IndexChange)
        assert repo.git("show", ":README.md") == "staged version\n"
        repo.write("README.md", "typed later\n")
        other = repo.write("neighbour", "edited too\n")
        repo.git("tag", "independent")
        await pilot.press("z", "y")
        await eventually(lambda: bool(app._redo_stack))
        assert repo.git("show", ":README.md") == "initial\n"
        assert path.read_bytes() == b"typed later\n"
        await app.redo().wait()
        assert repo.git("show", ":README.md") == "staged version\n"
        assert path.read_bytes() == b"typed later\n"
        assert other.read_bytes() == b"edited too\n"
        assert repo.git("tag").strip() == "independent"


@pytest.mark.parametrize("reverse", [False, True])
async def test_patch_undo_preserves_edits_after_staging(repo, eventually, reverse):
    path = repo.write("README.md", "initial\nreviewed\n")
    if reverse:
        repo.git("add", "README.md")
    original = repo.git("show", ":README.md")
    expected = "initial\n" if reverse else "initial\nreviewed\n"
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        await pilot.press("enter", "space")
        await eventually(lambda: repo.git("show", ":README.md") == expected and not app.workers)
        repo.write("README.md", "typed after staging\n")
        other = repo.write("later", "untracked\n")
        await pilot.press("z", "y")
        await eventually(lambda: bool(app._redo_stack))
        assert repo.git("show", ":README.md") == original
        assert path.read_bytes() == b"typed after staging\n"
        assert other.read_bytes() == b"untracked\n"
        await app.redo().wait()
        assert repo.git("show", ":README.md") == expected
        assert path.read_bytes() == b"typed after staging\n"
        assert other.read_bytes() == b"untracked\n"


@pytest.mark.parametrize("event", ["stage", "checkout", "advance", "lock", "flag", "intent"])
@pytest.mark.parametrize("redo", [True, False])
async def test_stale_index_history_never_overwrites_an_external_change(repo, event, redo):
    repo.write("README.md", "change\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.toggle_stage_all().wait()
        if redo:
            await app.undo().wait()
        if event == "stage":
            repo.write("other", "external\n")
            repo.git("add", "other")
        elif event == "checkout":
            repo.git("switch", "-c", "elsewhere")
        elif event == "advance":
            repo.git("commit", "--allow-empty", "-m", "new")
        elif event == "flag":
            repo.git("update-index", "--assume-unchanged", "README.md")
        elif event == "intent":
            repo.write("extra", "content\n")
            repo.git("add", "-N", "extra")
        else:
            (repo.root / ".git/index.lock").write_bytes(b"other writer")
        before = (repo.root / ".git/index").read_bytes()
        await (app.redo() if redo else app.undo()).wait()
        assert (repo.root / ".git/index").read_bytes() == before
        assert len(app._redo_stack if redo else app._undo_stack) == 1
        if event == "lock":
            assert (repo.root / ".git/index.lock").read_bytes() == b"other writer"


def test_fast_checkpoint_accepts_only_known_staging_forms():
    patch = ("apply", "--cached", "--whitespace=nowarn")
    assert is_index_command(patch)
    assert is_index_command((*patch, "--reverse"))
    assert is_index_command(("reset", "-q", "a" * 40, "--", "file"))
    assert is_index_command(("reset", "-q", "--", ":/"))
    for command in (
        ("reset", "-q", "--hard", "--"),
        ("reset", "-q", "a" * 40, "--"),
        ("reset", "-q", "HEAD~1"),
        ("add", "--edit"),
        ("apply", "--cached"),
        ("apply", "--index", "--whitespace=nowarn"),
        (*patch, "--3way"),
        (*patch, "--reverse", "--", "other.patch"),
    ):
        assert not is_index_command(command)


async def test_staging_cancellation_after_git_writes_leaves_index_unchanged(repo, monkeypatch):
    repo.write("README.md", "change\n")
    git = Git(repo.root)
    app = LazysnakeApp(git)
    async with app.run_test():
        await app._refreshed()
        old = (repo.root / ".git/index").read_bytes()
        run = git.run
        ready = asyncio.Event()

        async def pause(*args, **kwargs):
            result = await run(*args, **kwargs)
            if args == ("add", "-A"):
                assert Path(kwargs["env_extra"]["GIT_INDEX_FILE"]).read_bytes() != old
                ready.set()
                await asyncio.Event().wait()
            return result

        monkeypatch.setattr(git, "run", pause)
        task = asyncio.create_task(app.run_git("add", "-A", index_only=True))
        await asyncio.wait_for(ready.wait(), timeout=10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (repo.root / ".git/index").read_bytes() == old
        assert not list((repo.root / ".git").glob("index.lock*"))
        assert not app._undo_stack


async def test_stage_commit_then_undo_and_redo_both_in_order(repo):
    repo.write("README.md", "changed\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await app.toggle_stage_all().wait()
        await app.commit("save").wait()
        assert isinstance(app._undo_stack[-2], IndexChange)
        assert isinstance(app._undo_stack[-1], Snapshot)
        tip = repo.git("rev-parse", "HEAD")
        await app.undo().wait()
        assert repo.git("show", ":README.md") == "changed\n"
        await app.undo().wait()
        assert repo.git("show", ":README.md") == "initial\n"
        await app.redo().wait()
        assert repo.git("show", ":README.md") == "changed\n"
        await app.redo().wait()
        assert repo.git("rev-parse", "HEAD") == tip


async def test_one_git_write_before_refresh_for_ordinary_tracked_files(
    repo, monkeypatch, eventually
):
    repo.write("README.md", "edit\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        run = app.git.run
        commands = []

        async def record(*args, **kwargs):
            commands.append(args[0])
            return await run(*args, **kwargs)

        monkeypatch.setattr(app.git, "run", record)
        for staged, command in [(False, "add"), (True, "reset")]:
            commands.clear()
            await app.toggle_stage(app.snapshot.files[0], staged_view=staged).wait()
            await eventually(lambda: not app.workers)
            assert commands[0] == command
            assert "write-tree" not in commands and "commit-tree" not in commands
            assert repo.git("show", ":README.md") == ("initial\n" if staged else "edit\n")


@pytest.mark.parametrize("fallback", [False, True])
async def test_same_tip_branch_switch_blocks_staging_even_during_action(
    repo, monkeypatch, eventually, fallback
):
    index = repo.root / ".git/index"
    if fallback:
        monkeypatch.setenv("GIT_INDEX_FILE", str(index))
    repo.git("branch", "other")
    repo.write("README.md", "reviewed on main\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        tip = app.snapshot.oid
        original = repo.git("ls-files", "--stage")
        run = app.git.run

        async def change_branch(*args, **kwargs):
            result = await run(*args, **kwargs)
            if not fallback and args == ("add", "-A"):
                private = Path(kwargs["env_extra"]["GIT_INDEX_FILE"])
                assert private.read_bytes() != index.read_bytes()
                repo.git("symbolic-ref", "HEAD", "refs/heads/other")
            return result

        monkeypatch.setattr(app.git, "run", change_branch)
        if fallback:
            repo.git("symbolic-ref", "HEAD", "refs/heads/other")
        await app.toggle_stage_all().wait()
        assert (app.snapshot.branch, app.snapshot.oid) == ("other", tip)
        assert repo.git("ls-files", "--stage") == original
        assert not list((repo.root / ".git").glob("index.lock*"))
        assert not app._undo_stack


@pytest.mark.parametrize("detached", [False, True])
async def test_staging_without_a_current_branch_tip(repo, eventually, detached):
    if detached:
        repo.git("switch", "--detach")
    else:
        repo.git("symbolic-ref", "HEAD", "refs/heads/empty")
    repo.write("README.md", "change\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        before = repo.git("show", ":README.md")
        await app.toggle_stage_all().wait()
        assert repo.git("show", ":README.md") == "change\n"
        await app.undo().wait()
        assert repo.git("show", ":README.md") == before


async def test_linked_worktree_with_a_file_named_head(repo, tmp_path_factory, eventually):
    linked = tmp_path_factory.mktemp("other") / "linked worktree"
    repo.git("worktree", "add", "-b", "topic/nested", str(linked))
    (linked / "HEAD").write_bytes(b"leave this alone\n")
    (linked / "README.md").write_bytes(b"linked edit\n")
    app = LazysnakeApp(await Git.discover(linked))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        assert app.snapshot.branch == "topic/nested"
        entry = next(f for f in app.snapshot.files if f.path == "README.md")
        assert await app.toggle_stage(entry, staged_view=False).wait()
        assert repo.git("-C", str(linked), "show", ":README.md") == "linked edit\n"
        assert repo.git("show", ":README.md") == "initial\n"
        await app.undo().wait()
        assert repo.git("-C", str(linked), "show", ":README.md") == "initial\n"
        assert (linked / "HEAD").read_bytes() == b"leave this alone\n"


async def test_external_index_replacement_during_head_check_is_preserved(
    repo, monkeypatch, eventually
):
    repo.write("other", "outside edit\n")
    repo.git("add", "other")
    index = repo.root / ".git/index"
    replacement = index.with_name("alternate-index")
    replacement.write_bytes(index.read_bytes())
    repo.git("reset", "-q", "--", "other")
    repo.write("README.md", "user edit\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        run = app.git.run

        async def replace_after_read(*args, **kwargs):
            result = await run(*args, **kwargs)
            if args == ("rev-parse", "HEAD", "--symbolic-full-name", "HEAD", "--"):
                assert index.with_name("index.lock").is_file()
                replacement.replace(index)
            return result

        monkeypatch.setattr(app.git, "run", replace_after_read)
        await app.toggle_stage_all().wait()
        assert not replacement.exists()
        assert repo.git("show", ":README.md") == "initial\n"
        assert repo.git("show", ":other") == "outside edit\n"
        assert not app._undo_stack
        assert not list(index.parent.glob("index.lock*"))


async def test_fallback_cancel_during_head_verification_preserves_redo(
    repo, monkeypatch, eventually
):
    from lazysnake.config import Config

    repo.write("README.md", "stage me\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=90))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        await app.toggle_stage_all().wait()
        await app.undo().wait()
        assert app._redo_stack and not app._undo_stack
        before = app._redo_stack.copy()
        verify = asyncio.Event()

        async def pause(*args, **kwargs):
            verify.set()
            await asyncio.Event().wait()

        with monkeypatch.context() as guard:
            guard.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
            guard.setattr("lazysnake.ui.app.verify_index_head", pause)
            task = asyncio.create_task(app.run_git("add", "-A", index_only=True))
            try:
                await asyncio.wait_for(verify.wait(), timeout=15)
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        assert not app._undo_stack
        assert app._redo_stack == before
        assert repo.git("show", ":README.md") == "initial\n"
        await app.redo().wait()
        assert repo.git("show", ":README.md") == "stage me\n"


async def test_staging_with_ambiguous_head_name(repo, eventually):
    from lazysnake.config import Config

    tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("update-ref", "refs/tags/HEAD", tip)
    repo.write("README.md", "edit\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=90))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        await app.toggle_stage_all().wait()
        assert repo.git("show", ":README.md") == "edit\n"
        await app.undo().wait()
        assert repo.git("show", ":README.md") == "initial\n"


async def test_fallback_index_undo_preserves_edit_during_seal(repo, monkeypatch, eventually):
    from lazysnake.config import Config

    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    repo.write("selected.txt", "target\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=90))
    async with app.run_test():
        await eventually(lambda: app.files_panel.selected_item and not app.workers)
        target = app.files_panel.selected_item.entry
        assert target.path == "selected.txt"
        original = app.git.run
        edited = False

        async def concurrent_save(*args, **kwargs):
            nonlocal edited
            result = await original(*args, **kwargs)
            if args == ("add", "--", ":(literal)selected.txt"):
                assert repo.git("show", ":selected.txt") == "target\n"
                repo.write("README.md", "user saved after index write\n")
                edited = True
            return result

        monkeypatch.setattr(app.git, "run", concurrent_save)
        assert await app.toggle_stage(target, staged_view=False).wait()
        assert edited
        assert repo.git("show", ":README.md") == "initial\n"
        await app.undo().wait()
        assert (repo.root / "README.md").read_bytes() == b"user saved after index write\n"


@pytest.mark.parametrize("concurrent_ref", [False, True])
async def test_fallback_index_seal_only_allows_index_changes(
    repo, monkeypatch, eventually, concurrent_ref
):
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    repo.write("README.md", "stage this\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.diff_view.current_fd and not app.workers)
        original = app.git.run

        async def stage_and_tag(*args, **kwargs):
            result = await original(*args, **kwargs)
            if concurrent_ref and args == ("add", "-A"):
                repo.git("tag", "created-after-staging")
            return result

        monkeypatch.setattr(app.git, "run", stage_and_tag)
        await app.toggle_stage_all().wait()
        assert repo.git("show", ":README.md") == "stage this\n"
        assert isinstance(app._undo_stack[-1], Snapshot)
        await app.undo().wait()
        assert (repo.root / "README.md").read_bytes() == b"stage this\n"
        if concurrent_ref:
            assert repo.git("tag").strip() == "created-after-staging"
            assert repo.git("show", ":README.md") == "stage this\n"
            assert not app._redo_stack
        else:
            assert repo.git("show", ":README.md") == "initial\n"
            await app.redo().wait()
            assert repo.git("show", ":README.md") == "stage this\n"


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("external", ["stage", "flag", "none"])
async def test_fallback_seal_preserves_unrelated_index_write(
    repo, monkeypatch, eventually, staged, external
):
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    repo.write("README.md", "already dirty\n")
    repo.write("selected.txt", "target\n")
    if staged:
        repo.git("add", "--", "selected.txt")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.files_panel.selected_item and not app.workers)
        selected = next(f for f in app.snapshot.files if f.path == "selected.txt")
        original = app.git.run
        ran = False
        limits = []

        async def external_writer(*args, **kwargs):
            nonlocal ran
            if args == ("ls-files", "-v", "--stage", "--resolve-undo", "-z"):
                limits.append(kwargs["max_output_bytes"])
            result = await original(*args, **kwargs)
            if args[0] in ("add", "reset") and args[-1] == ":(literal)selected.txt":
                ran = True
                if external == "stage":
                    repo.git("add", "--", "README.md")
                elif external == "flag":
                    repo.git("update-index", "--assume-unchanged", "README.md")
            return result

        monkeypatch.setattr(app.git, "run", external_writer)
        assert await app.toggle_stage(selected, staged_view=staged).wait()
        assert ran
        listing = repo.git("ls-files", "-v", "--stage", "-z")
        assert ("selected.txt" in listing) == (not staged)
        await app.undo().wait()
        current = repo.git("ls-files", "-v", "--stage", "-z")
        if external == "none":
            assert ("selected.txt" in current) == staged
            await app.redo().wait()
            assert repo.git("ls-files", "-v", "--stage", "-z") == listing
            # Seals and subsequent verification must switch from logical
            # entries to exact index bytes at the same listing size.
            assert len(limits) >= 4
            assert len(set(limits)) == 1
        else:
            assert current == listing
            assert not app._redo_stack
        assert (repo.root / "README.md").read_bytes() == b"already dirty\n"
        assert (repo.root / "selected.txt").read_bytes() == b"target\n"


@pytest.mark.parametrize("operation", ["marked", "all", "unstage-all", "hunk"])
async def test_fallback_index_scope_accepts_reviewed_paths(
    repo, monkeypatch, eventually, operation
):
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    for name in ("README.md", "a [literal]", "odd path"):
        repo.write(name, "edited\n")
    if operation == "unstage-all":
        repo.git("add", "-A")
    before = repo.git("ls-files", "-v", "--stage", "-z")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.files_panel.selected_item and not app.workers)
        if operation == "marked":
            await app.change_index(app.snapshot.unstaged_files, staged=False).wait()
        elif operation == "hunk":
            assert app.files_panel.selected_item.entry.path == "README.md"
            await pilot.press("enter", "space")
            await eventually(lambda: app.snapshot.staged_files and not app.workers)
        else:
            await app.toggle_stage_all().wait()
        after = repo.git("ls-files", "-v", "--stage", "-z")
        assert before != after
        await app.undo().wait()
        assert repo.git("ls-files", "-v", "--stage", "-z") == before
        await app.redo().wait()
        assert repo.git("ls-files", "-v", "--stage", "-z") == after


async def test_fallback_undo_accepts_both_names_of_a_staged_rename(repo, monkeypatch, eventually):
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    repo.git("mv", "README.md", "renamed file")
    before = repo.git("ls-files", "-v", "--stage", "-z")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.snapshot.staged_files and not app.workers)
        entry = app.snapshot.staged_files[0]
        assert entry.orig_path == "README.md"
        assert await app.toggle_stage(entry, staged_view=True).wait()
        assert not repo.git("diff", "--cached")
        await app.undo().wait()
        assert repo.git("ls-files", "-v", "--stage", "-z") == before


def test_fallback_index_scope_compares_whole_paths_and_conflict_stages():
    from lazysnake.git.runner import GitError
    from lazysnake.git.snapshot import IndexScope

    name = "a\tb\nc"
    scope = IndexScope(frozenset((name,)))
    other = "M 100644 " + "1" * 40 + " 3\t" + name + ".bak\0"
    scope.observe("H 100644 " + "2" * 40 + " 0\t" + name + "\0" + other)
    scope.observe(other)
    assert scope.unchanged
    scope.observe(other.replace(" 3\t", " 2\t"))
    assert not scope.unchanged
    for invalid in ("missing tab\0", "missing\tterminator", "file\t\0"):
        with pytest.raises(GitError, match="Incomplete index entry"):
            scope.observe(invalid)


@pytest.mark.parametrize("truncate_at", [1, 2])
async def test_truncated_fallback_scope_fails_closed(repo, eventually, monkeypatch, truncate_at):
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.root / ".git/index"))
    repo.write("README.md", "selected change\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.files_panel.selected_item and not app.workers)
        original = app.git.run
        checks = 0

        async def truncate(*args, **kwargs):
            nonlocal checks
            result = await original(*args, **kwargs)
            if args == ("ls-files", "-v", "--stage", "--resolve-undo", "-z"):
                checks += 1
                if checks == truncate_at:
                    return result[0], True
            return result

        monkeypatch.setattr(app.git, "run", truncate)
        await app.toggle_stage_all().wait()
        assert checks == truncate_at
        expected = "initial\n" if truncate_at == 1 else "selected change\n"
        assert repo.git("show", ":README.md") == expected
        if truncate_at == 1:
            assert not app._undo_stack
        else:
            assert app._undo_stack[-1].expected is None
            await app.undo().wait()
            assert repo.git("show", ":README.md") == expected
        assert (repo.root / "README.md").read_bytes() == b"selected change\n"
