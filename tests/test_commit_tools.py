"""Exercise the commit picker, metadata inspector and Git-side log filters."""

import pytest

from lazysnake.config import Config
from lazysnake.git.commit_tools import LogOptions, branch_commits
from lazysnake.git.move_commits import MoveCommits
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.commit_tools import CommitDetailsScreen, LogScreen, PickListScreen
from lazysnake.ui.modals import ConfirmScreen, InputScreen


async def test_commit_patch_roundtrip_and_review_difftool(repo, eventually, monkeypatch):
    from lazysnake.git import comparison

    repo.git("config", "diff.tool", "review-only")
    repo.write("README.md", "text\n")
    (repo.root / "blob").write_bytes(b"\x00\x01\xff")
    repo.commit_all("binary commit")
    app = LazysnakeApp(Git(repo.root))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "alt+d")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "review-only" in app.screen.prompt
        await pilot.press("escape", "i")
        await eventually(lambda: isinstance(app.screen, CommitDetailsScreen))
        await pilot.press("p", "c", "P")
        await eventually(lambda: len(copied) == 3)
        assert copied[:2] == [app.commits[1].sha, "Test Snake <test@example.com>"]
        assert "GIT binary patch" in copied[-1]
        (repo.root / "check.patch").write_bytes(copied[-1].encode())
        repo.git("apply", "--check", "--reverse", "check.patch")
        monkeypatch.setattr(comparison, "MAX_PATCH_BYTES", 5)
        await app.screen.action_copy_patch().wait()
        assert len(copied) == 3


def _feature(repo):
    repo.git("switch", "-c", "topic")
    for subject in ("first", "omit", "last"):
        repo.write(subject, subject + "\n")
        repo.commit_all(subject)


async def _on_main(app):
    await app.checkout_branch(next(b for b in app.branches if b.name == "main")).wait()
    assert app.snapshot.branch == "main"


async def test_cherry_pick_individual_rows_across_branches_and_undo(repo, eventually):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(80, 24)) as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "y", "j", "j", "y")
        await eventually(lambda: len(app.commits_panel.marked) == 2)
        assert app.commits_panel.selected_item.has_class("marked")
        assert [c.subject for c in app.patch_range] == ["last", "first"]
        await _on_main(app)
        await pilot.press("3", "c")
        await eventually(lambda: isinstance(app.screen, PickListScreen))
        assert [c.subject for c in app.screen.commits] == ["first", "last"]
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "2 commit(s) onto main" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: not app.patch_range)
        assert repo.git("log", "--pretty=%s").splitlines() == ["last", "first", "initial commit"]
        assert not (repo.root / "omit").exists()
        await app.undo().wait()
        assert repo.git("log", "--pretty=%s").splitlines() == ["initial commit"]
        assert not (repo.root / "last").exists()
        assert not (repo.root / "first").exists()


async def test_select_branch_even_when_filtered_reorder_and_cancel(repo, eventually):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        app.set_filter("commits", "first")
        await pilot.press("3", "alt+y")
        await eventually(lambda: len(app.patch_range) == 3)
        await _on_main(app)
        await pilot.press("3", "c")
        await eventually(lambda: isinstance(app.screen, PickListScreen))
        await pilot.press("j", "x", "<")
        await eventually(lambda: [c.subject for c in app.screen.commits] == ["last", "first"])
        await pilot.press("escape")
        assert [c.subject for c in app.patch_range] == ["last", "omit", "first"]
        await pilot.press("c", "j", "x", "<", "enter", "y")
        await eventually(lambda: not app.patch_range)
        assert repo.git("log", "--pretty=%s").splitlines() == ["first", "last", "initial commit"]


@pytest.mark.parametrize("changed", ["branch", "tip", "ignored"])
async def test_picks_recheck_destination_before_first_commit(repo, eventually, changed):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await app.select_branch_commits().wait()
        await _on_main(app)
        await pilot.press("3", "c", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        if changed == "branch":
            repo.git("switch", "-c", "same-tip")
        elif changed == "tip":
            repo.git("commit", "--allow-empty", "-m", "moved")
        else:
            repo.write(".gitignore", "/last\n")
            repo.write("last", "private\n")
        before = repo.git("rev-parse", "HEAD")
        count = len(app._undo_stack)
        await pilot.press("y")
        await eventually(lambda: any("cherry-pick" in x.text for x in app.command_log.lines))
        assert repo.git("rev-parse", "HEAD") == before
        assert len(app._undo_stack) == count
        assert len(app.patch_range) == 3
        if changed == "ignored":
            assert (repo.root / "last").read_bytes() == b"private\n"


async def test_select_branch_limit_rejects_partial_history(repo):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root), config=Config(log_limit=2))
    async with app.run_test():
        await app._refreshed()
        with pytest.raises(GitError, match="log limit"):
            await branch_commits(app.git, app.snapshot, 2)
        assert len(await branch_commits(app.git, app.snapshot, 3)) == 3


async def test_commit_inspector_copies_complete_message_and_author(repo, eventually, monkeypatch):
    repo.git("commit", "--allow-empty", "-m", "[b]title[/b]", "-m", "body\n\nmore")
    app = LazysnakeApp(Git(repo.root))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 2)
        await pilot.press("3", "alt+s", "i")
        await eventually(lambda: isinstance(app.screen, CommitDetailsScreen))
        await pilot.press("a", "m", "y", "u")
        await eventually(lambda: app.screen is app.default_screen)
        assert copied == [
            app.commits[0].short_sha,
            "Test Snake <test@example.com>",
            "[b]title[/b]\n\nbody\n\nmore\n",
            repo.git("rev-parse", "HEAD").strip(),
        ]


async def test_log_options_keep_snapshots_private_and_use_literal_path(repo, eventually):
    repo.git("switch", "-c", "topic")
    repo.write("docs/[a]", "first\n")
    repo.git("add", ".")
    repo.git("commit", "--author", "Bob <bob@example.org>", "-m", "bracket")
    repo.write("docs/a", "second\n")
    repo.commit_all("plain")
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        async with app._git_lock:
            await app._checkpoint()
        await pilot.press("3", "l")
        await eventually(lambda: isinstance(app.screen, LogScreen))
        await pilot.press("b")
        await eventually(lambda: len(app.commits) == 3)
        assert "all branches" in app.commits_panel.border_title
        assert not any(c.subject == "lazysnake snapshot" for c in app.commits)
        await pilot.press("l", "p")
        await eventually(lambda: isinstance(app.screen, InputScreen))
        await pilot.press(*"docs/[a]", "enter")
        await eventually(lambda: [c.subject for c in app.commits] == ["bracket"])
        await pilot.press("l", "a", *"snake", "enter")
        await eventually(lambda: not app.commits)
        assert app.log_options.author == "snake"
        await pilot.press("l", "x")
        await eventually(lambda: [c.subject for c in app.commits] == ["initial commit"])
        assert app.log_options == LogOptions()


async def test_reset_to_divergent_history_has_second_review(repo, eventually):
    _feature(repo)
    target = repo.git("rev-parse", "HEAD").strip()
    repo.git("switch", "main")
    repo.write("local", "local\n")
    repo.commit_all("local")
    old = repo.git("rev-parse", "HEAD").strip()
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        app._set_log_options(LogOptions(branches=True))
        await eventually(lambda: len(app.commits) == 5)
        commit = next(c for c in app.commits if c.sha == target)
        app.request_reset(commit)
        await pilot.press("h")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "1 commit(s) leave" in app.screen.prompt and "3 enter" in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: "Discard all" in app.screen.prompt)
        assert repo.git("rev-parse", "HEAD").strip() == old
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid == target)
        assert not (repo.root / "local").exists()
        await app.undo().wait()
        assert (repo.root / "local").read_bytes() == b"local\n"


async def test_fixup_into_parent_keeps_parent_message(repo, eventually):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        before = repo.git("rev-parse", "HEAD^{tree}")
        await pilot.press("3", "alt+f", "y")
        await eventually(lambda: len(app.commits) == 3)
        assert repo.git("rev-parse", "HEAD^{tree}") == before
        assert repo.git("log", "-1", "--pretty=%s") == "omit\n"


async def test_toggle_named_refs_excludes_hidden_siblings_and_survives_deletion(repo, eventually):
    _feature(repo)
    repo.git("tag", "-a", "topic", "-m", "release", "HEAD~1")
    repo.git("update-ref", "refs/remotes/mirror/topic", "HEAD~2")
    repo.git("switch", "main")
    repo.git("switch", "-c", "unrelated")
    repo.write("side", "other\n")
    repo.commit_all("other")
    repo.git("switch", "main")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        for ref, count in [
            ("refs/remotes/mirror/topic", 2),
            ("refs/tags/topic", 3),
            ("refs/heads/topic", 4),
            ("refs/heads/topic", 3),
        ]:
            app.toggle_log_ref(ref)
            await eventually(lambda count=count: len(app.commits) == count)
            assert "other" not in {c.subject for c in app.commits}
        repo.git("tag", "-d", "topic")
        await app._refreshed()
        assert len(app.commits) == 2
        app._set_log_options(LogOptions(branches=True))
        await eventually(lambda: len(app.commits) == 5)
        app.toggle_log_ref("refs/heads/unrelated")
        await eventually(lambda: len(app.commits) == 4)
        assert "other" not in {c.subject for c in app.commits}


async def test_move_to_new_branch_and_undo_retains_recovery_tip(repo, eventually):
    _feature(repo)
    original = repo.git("rev-parse", "HEAD").strip()
    base = repo.git("rev-parse", "HEAD~2").strip()
    repo.write("untouched", "private\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "j", "alt+m", *"save", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Move 2 commit(s)" in app.screen.prompt
        await pilot.press("y")
        await eventually(
            lambda: (
                app.snapshot.branch == "save"
                and any(b.name == "topic" and b.sha == base for b in app.branches)
            )
        )
        assert repo.git("rev-parse", "HEAD").strip() == original
        assert len(app._undo_stack) == 1
        await app.undo().wait()
        assert repo.git("branch", "--show-current").strip() == "topic"
        for branch in ("topic", "save"):
            assert repo.git("rev-parse", branch).strip() == original
        assert (repo.root / "untouched").read_bytes() == b"private\n"
        await app.redo().wait()
        assert app.snapshot.branch == "save"
        assert repo.git("rev-parse", "topic").strip() == base
        assert repo.git("rev-parse", "save").strip() == original
        assert (repo.root / "untouched").read_bytes() == b"private\n"


@pytest.mark.parametrize("change", ["upstream", "publication", "target", "branch", "dirty"])
async def test_move_refuses_stale_plan_before_switch(repo, eventually, change):
    _feature(repo)
    repo.git("branch", "--set-upstream-to=main")
    original = repo.git("rev-parse", "topic")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        app.request_move_to_branch()
        await pilot.press(*"save", "enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "Move 3 commit(s)" in app.screen.prompt
        if change == "upstream":
            repo.git("branch", "--unset-upstream")
        elif change == "publication":
            repo.git("update-ref", "refs/remotes/mirror/elsewhere", "HEAD~2")
        elif change == "target":
            repo.git("branch", "save", "HEAD~1")
        elif change == "branch":
            repo.git("switch", "-c", "elsewhere")
        else:
            repo.write("README.md", "edit\n")
        before = repo.git("branch", "-vv")
        await pilot.press("y")
        await eventually(lambda: any("git switch" in line.text for line in app.command_log.lines))
        assert repo.git("rev-parse", "topic") == original
        assert repo.git("branch", "-vv") == before
        assert not app._undo_stack


async def test_move_rejects_publication_before_review(repo):
    _feature(repo)
    repo.git("update-ref", "refs/remotes/origin/topic", "HEAD~1")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await app._refreshed()
        async with app._git_lock:
            with pytest.raises(GitError, match="published"):
                await MoveCommits.review(app.git, app.snapshot, "save", app.commits[1].sha, 30)
            plan = await MoveCommits.review(app.git, app.snapshot, "save", None, 30)
            assert plan.count == 1


async def test_hover_message_preserves_source_selection(repo, eventually):
    _feature(repo)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.commits) == 4)
        await pilot.press("3", "i")
        await eventually(lambda: isinstance(app.screen, CommitDetailsScreen))
        inspector = app.screen
        await pilot.hover(inspector.listing, offset=(2, 1))
        await eventually(lambda: inspector.details.subject == "omit")
        await pilot.press("m")
        assert app.clipboard == "omit\n"
        await pilot.hover(inspector.listing, offset=(2, 2))
        await eventually(lambda: inspector.details.subject == "first")
        await pilot.press("u")
        await eventually(lambda: app.screen is app.default_screen)
        assert app.commits_panel.index == 0


async def test_log_order_and_graph_follow_git(repo, eventually):
    _feature(repo)
    repo.git("switch", "main")
    repo.write("local", "local\n")
    repo.commit_all("local")
    repo.git("merge", "--no-ff", "topic", "-m", "merge topic")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: len(app.graph) == 6)
        assert any(row.lanes for row in app.graph)
        await pilot.press("3", "l", "g")
        await eventually(lambda: app.graph and all(not row.lanes for row in app.graph))
        await pilot.press("l", "o")
        await eventually(lambda: "date order" in app.commits_panel.border_title)
        assert [c.sha for c in app.commits] == repo.git(
            "log", "--date-order", "--format=%H"
        ).splitlines()
        await pilot.press("l", "g")
        await eventually(lambda: any(row.lanes for row in app.graph))
        assert app.log_options.date_order
        await pilot.press("l", "x")
        await eventually(lambda: app.log_options == LogOptions())
