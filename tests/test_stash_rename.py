"""A stash rename only changes a single reflog message."""

import pytest
from textual.widgets import Input

from lazysnake.git.runner import Git, GitError
from lazysnake.git.stash import StashRename, read_stashes
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import InputScreen


def prepare(repo):
    for label in ("old", "middle", "latest"):
        repo.write("README.md", f"staged {label}\n")
        repo.git("add", "README.md")
        repo.write("README.md", f"worktree {label}\n")
        repo.write("extra", f"untracked {label}\n")
        repo.git("stash", "push", "-u", "-m", label)


async def test_rename_preserves_positions_commits_and_unrelated_edits(repo, eventually):
    prepare(repo)
    git = Git(repo.root)
    before = await read_stashes(git)
    raw = (repo.root / ".git/logs/refs/stash").read_bytes()
    app = LazysnakeApp(git)
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("4", "j", "r")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        name = "résumé [1] 🐍"
        assert app.screen.query_one(Input).value == before[1][1]
        app.screen.query_one(Input).value = name
        await pilot.press("enter")
        await eventually(lambda: app.stash[1].subject == name)
        assert (repo.root / ".git/logs/refs/stash").read_bytes() == raw.replace(
            before[1][1].encode(), name.encode()
        )
        assert [sha for sha, _ in await read_stashes(git)] == [sha for sha, _ in before]
        repo.write("README.md", "later\n")
        repo.git("add", "README.md")
        repo.write("other", "later\n")
        await pilot.press("z", "y")
        await eventually(lambda: app.stash[1].subject == before[1][1])
        assert (repo.root / ".git/logs/refs/stash").read_bytes() == raw
        await app.redo().wait()
        assert (await read_stashes(git))[1][1] == name
        assert repo.git("show", ":README.md") == "later\n"
        assert repo.git("show", "stash@{1}^2:README.md") == "staged middle\n"
        assert repo.git("show", "stash@{1}:README.md") == "worktree middle\n"
        assert repo.git("show", "stash@{1}^3:extra") == "untracked middle\n"
        assert (repo.root / "other").read_bytes() == b"later\n"


async def test_rename_then_drop_middle_undo_redo(repo):
    prepare(repo)
    git = Git(repo.root)
    initial = await read_stashes(git)
    app = LazysnakeApp(git)
    async with app.run_test():
        await app._refreshed()
        await app.rename_stash(StashRename(initial, 1, "middle name")).wait()
        named = await read_stashes(git)
        await app.drop_stash(app.stash[1]).wait()
        assert await read_stashes(git) == (initial[0], initial[2])
        await app.undo().wait()
        assert await read_stashes(git) == named
        await app.undo().wait()
        assert await read_stashes(git) == initial
        await app.redo().wait()
        assert await read_stashes(git) == named
        await app.redo().wait()
        assert await read_stashes(git) == (initial[0], initial[2])


@pytest.mark.parametrize("lock", ["refs/stash.lock", "logs/refs/stash.lock"])
async def test_rename_never_steals_locks(repo, lock):
    prepare(repo)
    git = Git(repo.root)
    before = await read_stashes(git)
    path = repo.root / ".git" / lock
    path.write_bytes(b"another writer")
    with pytest.raises(GitError, match="lock"):
        await StashRename(before, 1, "new name").restore(git, redo=True)
    assert path.read_bytes() == b"another writer"
    assert await read_stashes(git) == before


async def test_duplicate_stash_in_linked_worktree_and_external_update(repo, tmp_path_factory):
    prepare(repo)
    git = Git(repo.root)
    oldest = (await read_stashes(git))[-1][0]
    repo.git("stash", "store", "-m", "duplicate", oldest)
    other = tmp_path_factory.mktemp("checkouts") / "second"
    repo.git("worktree", "add", "--detach", str(other))
    linked = Git(other)
    before = await read_stashes(linked)
    assert before[0][0] == before[-1][0]
    change = StashRename(before, 3, "renamed older")
    await change.restore(linked, redo=True)
    result = await read_stashes(git)
    assert result[:-1] == before[:-1]
    assert result[-1] == (oldest, "renamed older")
    repo.write("README.md", "external\n")
    repo.git("stash", "push", "-m", "external")
    current = await read_stashes(git)
    with pytest.raises(GitError, match="changed"):
        await change.restore(linked, redo=False)
    assert await read_stashes(git) == current


@pytest.mark.parametrize("bad", ["", " \t", "inject\nrecord", "x\0y", "a" * 4097, "a  b", "a "])
async def test_invalid_names_cannot_corrupt_a_log(repo, bad):
    repo.write("README.md", "changed\n")
    repo.git("stash", "push", "-m", "before")
    git = Git(repo.root)
    before = await read_stashes(git)
    with pytest.raises(GitError):
        await StashRename(before, 0, bad).restore(git, redo=True)
    assert await read_stashes(git) == before
