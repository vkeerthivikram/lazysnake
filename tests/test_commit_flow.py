"""Reviewed commit actions exercised against a disposable Git index."""

import shlex
import sys
from pathlib import Path

import pytest

from lazysnake.git.commit_review import CommitReview, editor_command, fixup_targets
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.commit_flow import FixupScreen
from lazysnake.ui.modals import CommitScreen, ConfirmScreen


def stage_readme(repo, body="staged\n"):
    repo.write("README.md", body)
    repo.git("add", "README.md")
    return repo.git("rev-parse", "HEAD").strip()


async def test_diff_commit_in_configured_editor_requires_both_approvals(
    repo, eventually, tmp_path_factory
):
    tip = stage_readme(repo)
    script = tmp_path_factory.mktemp("editor") / "my editor.py"
    marker = script.with_suffix(".record")
    script.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "Path(__file__).with_suffix('.record').write_text(sys.argv[-1])\n"
        "Path(sys.argv[-1]).write_text('subject\\n\\nbody\\n', encoding='utf-8')\n"
    )
    repo.git("config", "core.editor", shlex.join([sys.executable, str(script)]))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.diff_view.current_fd and app.diff_view.reverse)
        await pilot.press("enter", "C")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert str(script) in app.screen.prompt
        assert not marker.exists()
        await pilot.press("y")
        await eventually(
            lambda: isinstance(app.screen, ConfirmScreen) and "subject" in app.screen.prompt
        )
        assert not Path(marker.read_text()).exists()
        assert repo.git("rev-parse", "HEAD").strip() == tip
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid != tip)
        assert repo.git("log", "-1", "--format=%B").strip() == "subject\n\nbody"
        await app.undo().wait()
        assert repo.git("rev-parse", "HEAD").strip() == tip
        assert repo.git("show", ":README.md") == "staged\n"


@pytest.mark.parametrize("switch", [False, True])
async def test_reword_in_editor_reviews_message_and_pins_branch(
    repo, eventually, tmp_path_factory, switch
):
    repo.write("msg", "message\n")
    repo.commit_all("former title\n\nformer body")
    tip = repo.git("rev-parse", "HEAD").strip()
    script = tmp_path_factory.mktemp("external") / "editor script.py"
    script.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "path = Path(sys.argv[-1])\n"
        "assert path.read_text().strip() == 'former title\\n\\nformer body'\n"
        "path.write_text('new title\\n\\nnew body\\n', encoding='utf-8')\n",
        newline="\n",
    )
    repo.git("config", "core.editor", shlex.join([sys.executable, str(script)]))
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app._refreshed()
        await pilot.press("3", "alt+e")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert str(script) in app.screen.prompt
        await pilot.press("y")
        await eventually(lambda: isinstance(app.screen, CommitScreen))
        assert app.screen.prefill == "new title\n\nnew body"
        assert repo.git("rev-parse", "HEAD").strip() == tip
        if switch:
            repo.git("switch", "-c", "other")
        await pilot.press("ctrl+s")
        if switch:
            await eventually(lambda: app.snapshot.branch == "other" and not app.workers)
            assert repo.git("rev-parse", "HEAD").strip() == tip
            assert not app._undo_stack
        else:
            await eventually(lambda: app.snapshot.oid != tip)
            assert repo.git("log", "-1", "--format=%B").strip() == "new title\n\nnew body"
            await app.undo().wait()
            assert repo.git("rev-parse", "HEAD").strip() == tip


async def test_editor_precedence_and_invalid_settings(repo, monkeypatch):
    git = Git(repo.root)
    repo.git("config", "core.editor", "repo-editor --wait")
    monkeypatch.setenv("GIT_EDITOR", "user-editor --wait")
    assert await editor_command(git) == ["user-editor", "--wait"]
    monkeypatch.setenv("GIT_EDITOR", "true")
    with pytest.raises(GitError, match="Configure an editor"):
        await editor_command(git)
    monkeypatch.setenv("GIT_EDITOR", "'missing quote")
    with pytest.raises(GitError, match="Malformed"):
        await editor_command(git)


@pytest.mark.parametrize("restage", [True, False])
async def test_bypass_two_hooks_is_confirmed_and_bound_to_reviewed_index(repo, eventually, restage):
    tip = stage_readme(repo)
    hook = repo.write(".git/hooks/commit-msg", "#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    repo.git("commit", "-m", "refused", check=False)
    assert repo.git("rev-parse", "HEAD").strip() == tip
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.staged_files)
        for decision in ("escape", "y"):
            await pilot.press("alt+h")
            await eventually(lambda: isinstance(app.screen, CommitScreen))
            await pilot.press(*"reviewed", "f2")
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))
            assert "pre-commit and commit-msg" in app.screen.prompt
            assert repo.git("rev-parse", "HEAD").strip() == tip
            if restage and decision == "y":
                stage_readme(repo, "replacement\n")
            await pilot.press(decision)
            await eventually(lambda: app.files_panel.has_focus)
        await app.workers.wait_for_complete(w for w in app.workers if w.group == "action")
        if restage:
            assert repo.git("rev-parse", "HEAD").strip() == tip
            assert repo.git("show", ":README.md") == "replacement\n"
            assert not app._undo_stack
        else:
            assert repo.git("log", "-1", "--format=%s").strip() == "reviewed"
            assert not repo.git("diff", "--cached")


async def test_fixup_targets_original_changed_line_not_latest_file_commit(repo, eventually):
    repo.write("README.md", "header\noriginal body\n")
    repo.commit_all("original body")
    source = repo.git("rev-parse", "HEAD").strip()
    repo.write("README.md", "updated header\noriginal body\n")
    repo.commit_all("later header")
    tip = stage_readme(repo, "updated header\ncorrected body\n")
    repo.write("README.md", "unstaged\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await eventually(lambda: app.snapshot.staged_files)
        await pilot.press("alt+x")
        await eventually(lambda: isinstance(app.screen, FixupScreen))
        assert [(t.commit.sha, t.lines) for t in app.screen.targets] == [(source, 1)]
        await pilot.press("enter")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert "original body" in app.screen.prompt
        assert repo.git("rev-parse", "HEAD").strip() == tip
        await pilot.press("y")
        await eventually(lambda: app.snapshot.oid != tip)
        assert repo.git("log", "-1", "--format=%s").strip() == "fixup! original body"
        assert repo.git("show", "HEAD:README.md") == "updated header\ncorrected body\n"
        assert "+unstaged" in repo.git("diff")


async def test_fixup_uses_recent_file_history_for_insertions(repo, eventually):
    tip = stage_readme(repo, "initial\naddition\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: app.snapshot.staged_files)
        review = await CommitReview.read(app.git, app.snapshot)
        targets = await fixup_targets(app.git, review)
        assert [(t.commit.sha, t.lines) for t in targets] == [(tip, 0)]
