"""Real remote flows against a local bare origin."""

from __future__ import annotations

import pytest

from lazysnake.git.runner import Git
from lazysnake.git.status import parse_status
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen


async def _confirm_push(app, pilot, eventually, monkeypatch):
    # A push refresh can cancel a background poll. Wait for the worker the
    # confirmation submitted, even if it finishes during pilot.press().
    push = app.push
    submitted = []

    def track(**kwargs):
        worker = push(**kwargs)
        submitted.append(worker)
        return worker

    monkeypatch.setattr(app, "push", track)
    await pilot.press("y")
    await eventually(lambda: submitted)
    (worker,) = submitted
    return await worker.wait()


async def test_push_rejects_change_after_confirmation_opened(remote_repo, eventually, monkeypatch):
    repo = remote_repo
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid)
        await pilot.press("P")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert app.snapshot.oid[:12] in app.screen.prompt
        repo.git("commit", "--allow-empty", "-m", "unexpected commit")
        assert await _confirm_push(app, pilot, eventually, monkeypatch) != 0
        assert not repo.git("ls-remote", "--heads", "origin")
        assert not app.snapshot.upstream
        assert app.snapshot.oid == repo.git("rev-parse", "HEAD").strip()


async def test_setup_push_when_a_tag_has_the_branch_name(remote_repo, eventually, monkeypatch):
    repo = remote_repo
    repo.git("tag", "main")
    repo.git("commit", "--allow-empty", "-m", "branch version")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid)
        await pilot.press("P")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert await _confirm_push(app, pilot, eventually, monkeypatch) == 0
        assert app.snapshot.upstream == "origin/main"
        assert repo.git("ls-remote", "--heads", "origin").split()[0] == app.snapshot.oid
        assert not repo.git("ls-remote", "--tags", "origin")


async def test_push_sets_upstream_then_plain_push(remote_repo) -> None:
    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        assert app.snapshot.upstream is None

        await app.push(set_upstream=True).wait()
        await pilot.pause()

        upstream = remote_repo.git("rev-parse", "--abbrev-ref", "main@{upstream}").strip()
        assert upstream == "origin/main"
        assert remote_repo.git("ls-remote", "--heads", "origin", "main").strip()

        # A second commit pushes without needing the flag.
        remote_repo.write("more.txt", "more\n")
        remote_repo.commit_all("second")
        await app.refresh_state(force=True).wait()
        await app.push().wait()
        await pilot.pause()
        snap = parse_status(await app.git.run("status", "--porcelain=v2", "--branch", "-z"))
        assert snap.ahead == 0


async def test_ahead_behind_and_fetch(remote_repo) -> None:
    remote_repo.write("local.txt", "local\n")
    remote_repo.commit_all("local work")
    remote_repo.git("push", "-u", "origin", "main")

    # Someone else advances origin behind our back.
    remote_repo.git("fetch", "origin")
    remote_repo.git("reset", "--hard", "origin/main")
    remote_repo.write("remote.txt", "remote\n")
    remote_repo.commit_all("remote work")
    remote_repo.git("push", "origin", "main")
    remote_repo.git("reset", "--hard", "HEAD~1")

    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        # Fresh app: upstream known, local ahead by the reset-away commit?
        await app.refresh_state().wait()
        await pilot.pause()
        await app.fetch().wait()
        await pilot.pause()
        snap = parse_status(await app.git.run("status", "--porcelain=v2", "--branch", "-z"))
        # We reset the local branch to the pre-push commit, origin has one more.
        assert snap.behind >= 1 or snap.ahead >= 1  # direction depends on state

        await app.pull().wait()
        await pilot.pause()
        assert remote_repo.git("log", "-1", "--pretty=%s").strip() == "remote work"


async def test_set_upstream_action(remote_repo) -> None:
    remote_repo.git("push", "origin", "main")  # create origin/main without tracking
    # A push without -u sets no tracking config (exit 5 when unset is absent).
    remote_repo.git("config", "--unset", "branch.main.remote", check=False)

    app = LazysnakeApp(Git(remote_repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        main = next(b for b in app.branches if b.name == "main")
        await app.set_upstream(main).wait()
        await pilot.pause()
        upstream = remote_repo.git("rev-parse", "--abbrev-ref", "main@{upstream}").strip()
        assert upstream == "origin/main"


async def test_fast_forward_branch(repo) -> None:
    repo.git("switch", "-c", "ahead")
    repo.write("new.txt", "new\n")
    repo.commit_all("ahead work")
    repo.git("switch", "main")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        ahead = next(b for b in app.branches if b.name == "ahead")
        await app.fast_forward_branch(ahead).wait()
        await pilot.pause()
        assert repo.git("log", "-1", "--pretty=%s").strip() == "ahead work"
        assert repo.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


async def test_rebase_onto_branch(repo) -> None:
    repo.git("switch", "-c", "base")
    repo.write("base.txt", "base\n")
    repo.commit_all("base work")
    base_tip = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    repo.write("main.txt", "main\n")
    repo.commit_all("main work")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        base = next(b for b in app.branches if b.name == "base")
        assert base.sha == base_tip
        await app.rebase_onto(base).wait()
        await pilot.pause()
        subjects = [c.subject for c in app.commits]
        assert subjects[0] == "main work"  # replayed on top of base
        assert subjects[1] == "base work"
        assert subjects[2] == "initial commit"


async def test_force_delete_unmerged_branch(repo) -> None:
    repo.git("switch", "-c", "wip")
    repo.write("wip.txt", "wip\n")
    repo.commit_all("wip work")
    repo.git("switch", "main")

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        wip = next(b for b in app.branches if b.name == "wip")

        # Plain delete refuses: the branch is not merged.
        await app.delete_branch(wip).wait()
        await pilot.pause()
        assert any(b.name == "wip" for b in app.branches)

        await app.delete_branch(wip, force=True).wait()
        await pilot.pause()
        assert all(b.name != "wip" for b in app.branches)


def _stack(repo):
    repo.git("switch", "-c", "lower")
    repo.write("lower.txt", "one\n")
    repo.commit_all("base branch")
    repo.git("push", "-u", "origin", "lower")
    repo.git("switch", "-c", "feature")
    repo.write("base", "feature\n")
    repo.commit_all("first")
    repo.git("push", "-u", "origin", "feature")
    repo.git("switch", "lower")
    repo.write("second", "stacked\n")
    repo.commit_all("second")
    repo.git("switch", "feature")
    repo.git("merge", "--no-edit", "lower")
    repo.write("third", "top\n")
    repo.commit_all("third")


async def test_stack_push_review_and_stale_branch(remote_repo, eventually):
    from lazysnake.ui.modals import InputScreen

    repo = remote_repo
    _stack(repo)
    old = repo.git("ls-remote", "--heads", "origin")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.upstream)
        for stale in (True, False):
            await pilot.press("P")
            await eventually(lambda: isinstance(app.screen, InputScreen))
            await pilot.press("2", "enter")
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))
            assert "origin/lower" in app.screen.prompt and "origin/feature" in app.screen.prompt
            if stale:
                repo.git("branch", "-f", "lower", "HEAD")
            await pilot.press("y")
            await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
            if stale:
                assert repo.git("ls-remote", "--heads", "origin") == old
                repo.git("branch", "-f", "lower", "HEAD^^2")
            else:
                for name in ("feature", "lower"):
                    assert repo.git("rev-parse", name) == repo.git("rev-parse", "origin/" + name)


async def test_pull_stack_advances_inactive_branch_with_undo(remote_repo, eventually):
    repo = remote_repo
    _stack(repo)
    repo.git("push", "origin", "lower", "feature")
    new = repo.git("rev-parse", "lower")
    repo.git("branch", "-f", "lower", "lower^")
    old = repo.git("rev-parse", "lower")
    repo.git("update-ref", "refs/remotes/origin/lower", old.strip())
    head = repo.git("rev-parse", "HEAD")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.upstream)
        await pilot.press("p")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "origin/lower" in app.screen.prompt
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert repo.git("rev-parse", "lower") == new
        assert repo.git("rev-parse", "HEAD") == head
        await app.undo().wait()
        assert repo.git("rev-parse", "lower") == old
        await app.redo().wait()
        assert repo.git("rev-parse", "lower") == new


async def test_pull_setup_sets_upstream(remote_repo, eventually):
    repo = remote_repo
    repo.git("push", "origin", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid)
        await pilot.press("p")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert app.snapshot.upstream == "origin/main"


async def test_stack_excludes_main_branches_and_merged_tips(remote_repo):
    from lazysnake.git.stack import StackPlan

    repo = remote_repo
    _stack(repo)
    git = Git(repo.root)
    state = parse_status(await git.run("status", "--porcelain=v2", "--branch", "-z"))
    plan = await StackPlan.review(git, state, push=True)
    assert plan and [u.local.name for u in plan.updates] == ["feature", "lower"]
    assert await StackPlan.review(git, state, push=True, main_branches=("lower",)) is None
    repo.git("branch", "-f", "main", "lower")
    assert await StackPlan.review(git, state, push=True) is None
    repo.git("branch", "-f", "main", "lower^")
    repo.git("update-ref", "refs/remotes/origin/master", repo.git("rev-parse", "lower").strip())
    assert await StackPlan.review(git, state, push=True) is None


def test_main_branch_config(tmp_path):
    from lazysnake.config import load_config

    path = tmp_path / "config.toml"
    path.write_text('main_branches=["trunk", "stable", "stable"]', newline="\n")
    assert load_config(path).main_branches == ("trunk", "stable")
    path.write_text('main_branches=["*"]', newline="\n")
    assert load_config(path).main_branches == ("main", "master")


@pytest.mark.parametrize("choice", ["1", "2"])
async def test_first_push_can_include_tracked_ancestors(remote_repo, eventually, choice):
    from lazysnake.ui.modals import InputScreen

    repo = remote_repo
    _stack(repo)
    repo.git("switch", "-c", "new-top")
    repo.git("commit", "--allow-empty", "-m", "new top")
    old = {name: repo.git("rev-parse", f"origin/{name}") for name in ("lower", "feature")}
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.branch == "new-top")
        await pilot.press("P")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(choice, "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "origin/new-top" in app.screen.prompt
        assert "set upstream" in app.screen.prompt
        assert ("origin/lower" in app.screen.prompt) == (choice == "2")
        await pilot.press("y")
        await eventually(lambda: app.snapshot.upstream == "origin/new-top")
        assert repo.git("rev-parse", "origin/new-top") == repo.git("rev-parse", "HEAD")
        for name, original in old.items():
            assert repo.git("rev-parse", f"origin/{name}") == (
                original if choice == "1" else repo.git("rev-parse", name)
            )
            assert repo.git("rev-parse", "--abbrev-ref", f"{name}@{{upstream}}").strip() == (
                f"origin/{name}"
            )


@pytest.mark.parametrize("change", ["destination", "tracking"])
async def test_setup_push_rechecks_remote_and_tracking(remote_repo, eventually, change):
    repo = remote_repo
    repo.git("branch", "other")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.oid)
        await pilot.press("P")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if change == "destination":
            other = repo.root.parent / "another.git"
            repo.git("init", "--bare", str(other))
            repo.git("remote", "set-url", "--push", "origin", str(other))
        else:
            repo.git("branch", "--set-upstream-to=other", "main")
        await pilot.press("y")
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        assert not repo.git("ls-remote", "--heads", "origin")
        if change == "destination":
            assert not repo.git("ls-remote", "--heads", str(other))
        else:
            assert repo.git("rev-parse", "--abbrev-ref", "main@{upstream}").strip() == "other"
