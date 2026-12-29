"""Installed CLI failure paths and normal keyboard flow."""

import os
import subprocess
import sys

import pytest
from textual.widgets import TextArea

from lazysnake import __version__
from lazysnake.cli import main
from lazysnake.git.runner import Git
from lazysnake.recent import record_recent
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import CommitScreen


@pytest.mark.parametrize("limit", [None, "30"])
def test_cli_frame_limit_does_not_leak_into_child_commands(repo, limit):
    env = os.environ.copy()
    env.pop("TEXTUAL_FPS", None)
    if limit:
        env["TEXTUAL_FPS"] = limit
    probe = """
import os, sys
from lazysnake import cli, recent
def inspect(_):
    from lazysnake.ui.app import LazysnakeApp
    from textual.constants import MAX_FPS
    LazysnakeApp.run = lambda self: print(MAX_FPS, os.environ.get("TEXTUAL_FPS"))
recent.record_recent = inspect
sys.exit(cli.main())
"""
    result = subprocess.check_output(
        [sys.executable, "-c", probe], cwd=repo.root, env=env, text=True
    )
    assert result.strip() == f"{limit or '180'} {limit}"


def test_module_version_outside_a_checkout(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "lazysnake", "--version"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert result.stdout.strip() == f"lazysnake {__version__}"


def test_non_repository_and_invalid_paths_have_no_tracebacks(tmp_path, capsys, monkeypatch):
    assert main(["-C", str(tmp_path)]) == 1
    assert "cannot open" in capsys.readouterr().err
    assert main([str(tmp_path / "missing")]) == 1
    assert "not a directory" in capsys.readouterr().err
    monkeypatch.setenv("PATH", "")
    assert main([str(tmp_path)]) == 1
    assert "git is on PATH" in capsys.readouterr().err


def test_launch_from_a_nested_directory_with_spaces(repo, monkeypatch):
    nested = repo.root / "dir with spaces"
    nested.mkdir()
    launched = []
    monkeypatch.setattr(LazysnakeApp, "run", lambda app: launched.append(app.git.repo_root))
    monkeypatch.setattr("lazysnake.recent.record_recent", lambda path: [])
    for args in [[str(nested)], ["-C", str(nested)], ["--path", str(nested)]]:
        assert main(args) == 0
    assert [path.resolve() for path in launched] == [repo.root.resolve()] * 3


def test_explicit_empty_arguments_use_current_directory(repo, monkeypatch):
    monkeypatch.chdir(repo.root)
    monkeypatch.setattr(sys, "argv", ["lazysnake", "--version"])
    launched = []
    monkeypatch.setattr(LazysnakeApp, "run", lambda app: launched.append(app.git.repo_root))
    monkeypatch.setattr("lazysnake.recent.record_recent", lambda path: [])
    assert main([]) == 0
    assert [path.resolve() for path in launched] == [repo.root.resolve()]


def test_unwritable_recent_store_does_not_block_launch(tmp_path):
    path = tmp_path / "file"
    path.write_text("do not replace\n", newline="\n")
    assert record_recent(tmp_path, path / "repos.json") == [str(tmp_path.resolve())]
    assert path.read_text() == "do not replace\n"


@pytest.mark.parametrize("key", ["ctrl+s", "f2"])
async def test_keyboard_commit_body_and_small_terminal(repo, eventually, key):
    repo.write("README.md", "initial\nmore\n")
    repo.git("add", "README.md")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(60, 18)) as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await pilot.press("c")
        await eventually(lambda: isinstance(app.screen, CommitScreen))
        editor = app.screen.query_one(TextArea)
        editor.text = "my summary\n\nkeep this message body"
        await pilot.press(key)
        await eventually(lambda: app.commits[0].subject == "my summary")
        assert repo.git("log", "-1", "--format=%B").strip() == editor.text
        await pilot.press("3")
        await eventually(lambda: app.commits_panel.has_focus)
        await eventually(lambda: any("keep this" in line.text for line in app.main_view.lines))
        assert app.commits_panel.region.height > 4
        await pilot.press("5")
        await eventually(lambda: app.tags_panel.region.height > 4 and app.tags_panel.has_focus)
        await pilot.resize_terminal(110, 36)
        await eventually(lambda: app.files_panel.display and app.files_panel.region.height > 3)
