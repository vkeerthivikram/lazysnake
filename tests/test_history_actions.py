"""Review and undo selected commit operations against real history."""

from __future__ import annotations

import pytest

from lazysnake.git.history_actions import HistoryAction
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen
from lazysnake.ui.reset import ResetScreen


def _state(repo) -> tuple[str, ...]:
    return (
        repo.git("rev-parse", "HEAD"),
        repo.git("ls-files", "--stage", "-z"),
        repo.git("diff", "--binary"),
        repo.git("status", "--porcelain", "-z"),
    )


async def test_amend_duplicate_subject_at_selected_sha_and_undo(repo, eventually):
    repo.git("config", "rebase.updateRefs", "true")
    repo.write("first", "one\n")
    repo.commit_all("same")
    repo.write("second", "two\n")
    repo.commit_all("same")
    selected = repo.git("rev-parse", "HEAD").strip()
    repo.git("branch", "other")
    repo.write("later", "later\n")
    repo.commit_all("later")
    repo.write("extra", "new\n")
    repo.git("add", "extra")
    unrelated = repo.write("mine", "keep\n")
    before = _state(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "down", "A")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert selected.startswith(app.commits[1].short_sha)
        assert app.commits[1].short_sha in app.screen.prompt
        await pilot.press("y")
        await eventually(
            lambda: (
                len(app.commits) == 4
                and app.commits[1].sha != selected
                and not app.snapshot.staged_files
            )
        )
        assert repo.git("show", "HEAD^:extra") == "new\n"
        assert "extra" not in repo.git("ls-tree", "--name-only", "HEAD^^")
        assert repo.git("rev-parse", "other").strip() == selected
        assert repo.git("show", "HEAD:later") == "later\n"
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        assert _state(repo) == before
        assert unrelated.read_bytes() == b"keep\n"


async def test_autosquash_from_root_and_undo(repo, eventually):
    repo.write("extra", "after\n")
    repo.commit_all("later")
    repo.write("README.md", "amended\n")
    repo.git("add", "README.md")
    repo.git("commit", "--fixup", "HEAD^")
    before = _state(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 3)
        await pilot.press("3", "end", "F")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("n")
        await eventually(lambda: app.screen is app.default_screen)
        assert _state(repo) == before
        assert not app._undo_stack
        await pilot.press("F")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: len(app.commits) == 2)
        assert repo.git("show", "HEAD^:README.md") == "amended\n"
        assert repo.git("log", "--format=%s").splitlines() == ["later", "initial commit"]
        await app.undo().wait()
        assert _state(repo) == before


@pytest.mark.parametrize("mode", ["soft", "mixed", "hard"])
async def test_reset_review_preserves_the_right_layers_and_undo(repo, eventually, mode):
    target = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "committed\n")
    repo.commit_all("second")
    repo.write("README.md", "index\n")
    repo.git("add", "README.md")
    file = repo.write("README.md", "working\n")
    other = repo.write("untracked", "mine\n")
    before = _state(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "g")
        await eventually(lambda: isinstance(app.screen, ResetScreen))
        await pilot.press(mode[0])
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert mode in app.screen.prompt
        assert _state(repo) == before
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid == target)
        assert repo.git("show", ":README.md") == ("index\n" if mode == "soft" else "initial\n")
        assert file.read_bytes() == (b"initial\n" if mode == "hard" else b"working\n")
        assert other.read_bytes() == b"mine\n"
        await app.undo().wait()
        assert _state(repo) == before
        assert other.read_bytes() == b"mine\n"


@pytest.mark.parametrize("change", ["branch", "commit", "index", "worktree", "obstruction"])
async def test_changed_reset_plan_rejected_without_undo(repo, eventually, change):
    repo.git("rm", "README.md")
    repo.write("keep", "initial\n")
    repo.commit_all("remove readme")
    repo.write("keep", "unstaged\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "g", "h")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if change == "branch":
            repo.git("switch", "-c", "other")
        elif change == "commit":
            repo.git("commit", "--allow-empty", "-m", "new")
        elif change == "index":
            repo.git("add", "keep")
        elif change == "worktree":
            repo.write("keep", "newer\n")
        else:
            repo.write(".gitignore", "README.md\n")
            repo.write("README.md/ignored", "private\n")
        before = _state(repo)
        await pilot.press("y")
        await eventually(
            lambda: any(
                "changed" in line.text or "ignored" in line.text for line in app.command_log.lines
            )
        )
        assert _state(repo) == before
        assert not app._undo_stack
        if change == "obstruction":
            assert (repo.root / "README.md/ignored").read_bytes() == b"private\n"


async def test_amend_refuses_hidden_merge_and_unstaged_changes(repo, eventually):
    repo.git("switch", "-c", "other")
    repo.write("other", "other\n")
    repo.commit_all("other")
    repo.git("switch", "main")
    repo.git("merge", "--no-ff", "--no-edit", "other")
    repo.write("later", "later\n")
    repo.commit_all("later")
    repo.write("later", "edited\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.commits) == 4)
        async with app._git_lock:
            with pytest.raises(GitError, match="merge"):
                await HistoryAction.review(app.git, app.snapshot, app.commits[-1], "amend")
            with pytest.raises(GitError, match="unstaged"):
                await HistoryAction.review(app.git, app.snapshot, app.commits[0], "amend")
        assert not app._undo_stack


async def test_amend_conflict_retains_one_undo_and_restores_index(repo, eventually):
    repo.write("README.md", "later\n")
    repo.commit_all("later")
    repo.write("README.md", "staged\n")
    repo.git("add", "README.md")
    before = _state(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "down", "A")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await eventually(lambda: app.snapshot.rebasing and app.snapshot.in_conflict)
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        assert _state(repo) == before
        assert not app.snapshot.rebasing


async def test_amend_protects_ignored_file_removed_by_selected_commit(repo, eventually):
    repo.git("rm", "README.md")
    repo.write(".gitignore", "README.md\n")
    repo.commit_all("remove readme")
    ignored = repo.write("README.md", "mine\n")
    repo.write("amendment", "fix\n")
    repo.git("add", "amendment")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: len(app.commits) == 2)
        async with app._git_lock:
            with pytest.raises(GitError, match="ignored"):
                await HistoryAction.review(app.git, app.snapshot, app.commits[0], "amend")
        assert ignored.read_bytes() == b"mine\n"
