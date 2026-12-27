"""Review a real git bisect, record verdicts and recover with undo."""

from __future__ import annotations

import pytest

from lazysnake.git.bisect import bisect_state, verify_bisect_test
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.bisect import BisectScreen
from lazysnake.ui.modals import ConfirmScreen


@pytest.fixture
def revisions(repo) -> list[str]:
    for number in range(1, 9):
        repo.write("file", f"revision {number}\n")
        repo.commit_all(f"revision [{number}]")
    return repo.git("log", "--reverse", "--format=%H").splitlines()


@pytest.mark.parametrize("panel", ["3", "V"])
async def test_reset_refuses_a_different_session(repo, revisions, eventually, panel):
    repo.git("bisect", "start", revisions[-1], revisions[-2])
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.bisecting)
        await pilot.press(panel)
        if panel == "V":
            await eventually(lambda: isinstance(app.screen, BisectScreen))
            await pilot.press("r")
        else:
            await pilot.press("ctrl+b")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        repo.git("bisect", "reset")
        repo.git("bisect", "start", revisions[-1], revisions[0])
        new_session = await bisect_state(app.git)
        assert new_session.active and new_session.current
        await pilot.press("y")
        # A fresh status poll can supersede the preview worker. Wait for
        # the actual rejection and prove that it left no phantom undo.
        await eventually(lambda: any("Bisect changed" in row.text for row in app.command_log.lines))
        assert not app._undo_stack
        assert await bisect_state(app.git) == new_session


async def test_inactive_and_waiting_for_good(repo, revisions, eventually) -> None:
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.commits)
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        assert not app.screen.state.active
        await pilot.press("b", "escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack

        repo.git("bisect", "start", revisions[-1])
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        assert app.screen.state.active
        assert app.screen.state.current is None
        assert app.screen.state.marks[0].verdict == "bad"
        await pilot.press("g", "s", "r")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("n")
        await eventually(lambda: app.screen is app.default_screen)
        assert not app._undo_stack
        assert app.snapshot.bisecting


async def test_mark_bad_copy_culprit_and_reset(repo, revisions, eventually) -> None:
    repo.git("bisect", "start", revisions[8], revisions[6])
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: app.snapshot.bisecting)
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        assert app.screen.state.current.sha == revisions[7]
        assert {m.verdict for m in app.screen.state.marks} == {"good", "bad"}
        assert [c.sha for c in app.screen.state.candidates] == revisions[8:6:-1]
        await pilot.press("b")
        await eventually(lambda: app.screen.state.result.sha == revisions[7])
        assert app.screen.state.current is None
        await pilot.press("y")
        assert app.clipboard == revisions[7]
        await pilot.press("r")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert app.snapshot.bisecting
        await pilot.press("y")
        await eventually(lambda: not app.snapshot.bisecting)
        assert repo.git("branch", "--show-current").strip() == "main"


@pytest.mark.parametrize("mode", ["--first-parent", "--no-checkout"])
async def test_mark_good_undo_redo_restores_test(repo, revisions, mode, eventually) -> None:
    repo.git("bisect", "start", mode, revisions[8], revisions[0])
    app = LazysnakeApp(Git(repo.root))
    before = await bisect_state(app.git)
    assert before.current.sha == revisions[4]
    assert before.test_ref == ("BISECT_HEAD" if mode == "--no-checkout" else "HEAD")
    refs = repo.git("for-each-ref", "refs/bisect")
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.bisecting)
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        await pilot.press("g")
        await eventually(lambda: app.screen.state.current.sha == revisions[6])
        after = app.screen.state
        assert after.marks[-1].sha == revisions[4]
        assert after.marks[-1].verdict == "good"
        assert repo.git("for-each-ref", "refs/bisect") != refs
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        await app.undo().wait()
        assert repo.git("for-each-ref", "refs/bisect") == refs
        assert await bisect_state(app.git) == before
        await app.redo().wait()
        assert await bisect_state(app.git) == after


async def test_skip_last_does_not_invent_a_single_culprit(repo, revisions, eventually) -> None:
    repo.git("bisect", "start", revisions[8], revisions[6])
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.bisecting)
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        await pilot.press("s")
        await eventually(lambda: app.screen.state.ambiguous)
        state = app.screen.state
        assert {item.sha for item in state.ambiguous} == {revisions[7], revisions[8]}
        assert state.marks[-1].verdict == "skip"
        assert state.result is None and state.current is None
        await pilot.press("escape")


async def test_external_verdict_invalidates_review(repo, revisions, eventually) -> None:
    repo.git("bisect", "start", revisions[-1], revisions[0])
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.bisecting)
        await pilot.press("V")
        await eventually(lambda: isinstance(app.screen, BisectScreen))
        before = app.screen.state
        repo.git("bisect", "good")
        updated = await bisect_state(app.git)
        with pytest.raises(GitError, match="Test changed"):
            await verify_bisect_test(app.git, before)
        await pilot.press("b")
        await eventually(lambda: app.screen.state == updated)
        assert await bisect_state(app.git) == updated
        await pilot.press("escape")
