"""Global controls exercised through Textual, including focus after display changes."""

from __future__ import annotations

import asyncio

from textual.widgets import Input

from lazysnake import config
from lazysnake.git.runner import Git
from lazysnake.ui.actions.application import ApplicationMenu
from lazysnake.ui.app import LazysnakeApp
from lazysnake.ui.modals import ConfirmScreen, InputScreen


async def test_screen_modes_wrap_resize_and_preserve_hidden_log(repo, eventually):
    repo.write("README.md", "changed\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(120, 40)) as pilot:
        sidebar = app.query_one("#sidebar")
        await eventually(lambda: app.diff_view.current_fd and sidebar.size.width == 46)
        await pilot.press("@", "+")
        await eventually(lambda: sidebar.size.width == 60 and not app.command_log.display)
        await pilot.resize_terminal(80, 24)
        await eventually(lambda: sidebar.size.width == 40 and app.has_class("compact"))
        await pilot.press("+")
        await eventually(lambda: not sidebar.display and app.diff_view.has_focus)
        await pilot.press("_")
        await eventually(lambda: sidebar.display and sidebar.size.width == 40)
        await pilot.press("_")
        await eventually(lambda: sidebar.size.width == 36 and not app.command_log.display)
        await pilot.press("_", "3")
        await eventually(lambda: sidebar.display and app.commits_panel.has_focus)
        assert not app.command_log.display
        await pilot.press("6")
        await eventually(lambda: app.main_view.has_focus)
        await pilot.press("_")
        await eventually(lambda: not sidebar.display)
        await pilot.press("escape")
        await eventually(lambda: sidebar.display and app.commits_panel.has_focus)


async def test_fullscreen_tracks_a_disappearing_diff_and_returns_to_files(repo, eventually):
    repo.write("README.md", "two\n")
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test(size=(60, 18)) as pilot:
        await eventually(lambda: app.diff_view.current_fd is not None)
        await pilot.press("_")
        await eventually(lambda: app.diff_view.has_focus and not app.command_log.display)
        repo.write("README.md", "initial\n")
        await app._refreshed()
        await eventually(lambda: app.main_view.display and app.main_view.has_focus)
        repo.write("README.md", "three\n")
        await app._refreshed()
        await eventually(lambda: app.diff_view.display and app.diff_view.has_focus)
        await pilot.press("escape")
        await eventually(lambda: app.files_panel.has_focus and app.command_log.display)
        assert app.query_one("#sidebar").display


async def test_shell_review_copy_cancel_then_run_in_repo(repo, eventually, monkeypatch):
    app = LazysnakeApp(Git(repo.root))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    target = repo.root / "created.txt"
    command = "echo reviewed > created.txt"
    async with app.run_test() as pilot:
        await eventually(lambda: bool(app.snapshot.oid))

        async def review():
            await pilot.press(":")
            await eventually(lambda: isinstance(app.screen, InputScreen))
            app.screen.query_one(Input).value = command
            await pilot.press("enter")
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))
            assert command in app.screen.prompt and str(repo.root) in app.screen.prompt
            assert not target.exists()

        await review()
        await pilot.press("ctrl+o")
        await eventually(lambda: copied == [app.screen.prompt])
        await pilot.press("escape")
        await eventually(lambda: app.screen is app.default_screen)
        assert not target.exists()
        await review()
        await pilot.press("y")
        await eventually(lambda: any(f.path == "created.txt" for f in app.snapshot.files))
        assert target.read_text().strip() == "reviewed"
        assert not app._undo_stack


async def test_log_focus_toggle_and_copy_reviewed_shell_output(repo, monkeypatch, eventually):
    app = LazysnakeApp(Git(repo.root))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    async with app.run_test() as pilot:
        await eventually(lambda: bool(app.snapshot.oid))
        await app.run_custom(config.CustomCommand("", "echo output")).wait()
        log = app.command_log
        await eventually(lambda: len(log.lines) >= 2)
        await pilot.press("3", "@", "alt+l")
        await eventually(lambda: isinstance(app.screen, ApplicationMenu))
        await pilot.press("f")
        await eventually(lambda: log.display and log.has_focus)
        await pilot.press("?", "y")
        await eventually(lambda: copied and copied[0].splitlines()[0].strip() == "output")
        assert copied[0].count("$ echo output") == 1
        await pilot.press("escape")
        await eventually(lambda: app.commits_panel.has_focus)
        await pilot.press("alt+l", "c")
        await eventually(lambda: app.screen is app.default_screen and not log.lines)
        await pilot.press("alt+l", "f", "@")
        await eventually(lambda: not log.display and app.commits_panel.has_focus)


async def test_live_shell_output_is_bounded_and_index_writers_wait(repo, monkeypatch, eventually):
    release = asyncio.Event()

    class Process:
        returncode = None
        stdout = asyncio.StreamReader()
        stderr = asyncio.StreamReader()

        async def wait(self):
            await release.wait()
            self.returncode = 0
            return 0

    proc = Process()

    async def spawn(*args, **kwargs):
        assert kwargs["stdin"] is asyncio.subprocess.DEVNULL
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_shell", spawn)
    app = LazysnakeApp(Git(repo.root))
    async with app.run_test():
        await eventually(lambda: bool(app.snapshot.oid))
        worker = app.run_custom(config.CustomCommand("", "busy"))

        def log():
            return "\n".join(line.text for line in app.command_log.lines)

        proc.stdout.feed_data(b"progress\n")
        proc.stderr.feed_data(b"warning\n")
        await eventually(lambda: "progress" in log() and "warning" in log())
        assert "$ busy" not in log()
        assert app._git_lock.locked()
        proc.stdout.feed_data(b"x" * 120_000 + b"\n" + b"tiny\n" * 400)
        proc.stdout.feed_eof()
        proc.stderr.feed_eof()
        await eventually(lambda: "[output truncated]" in log())
        release.set()
        await worker.wait()
        assert log().count("$ busy") == 1
        assert "[line truncated]" in log()
        assert log().count("x") == 4096
        assert log().count("tiny") <= 200
        assert proc.stdout.at_eof() and proc.stderr.at_eof()


async def test_config_editor_uses_default_location_without_overwriting(
    repo, monkeypatch, eventually
):
    path = repo.root / "local config" / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setenv("EDITOR", "example")
    app = LazysnakeApp(Git(repo.root))
    opened = []
    monkeypatch.setattr(app, "open_in_editor", opened.append)
    async with app.run_test() as pilot:
        await pilot.press("alt+shift+c")
        await eventually(lambda: opened == [str(path)])
        assert path.parent.is_dir() and not path.exists()
        path.write_bytes(b"sidebar_width = 39\n")
        await pilot.press("alt+shift+c")
        await eventually(lambda: len(opened) == 2)
        assert path.read_bytes() == b"sidebar_width = 39\n"


async def test_suspend_binding_defers_to_existing_undo_override(repo, monkeypatch, eventually):
    calls = []
    app = LazysnakeApp(Git(repo.root))
    monkeypatch.setattr(app, "action_suspend_process", lambda: calls.append("suspend"))
    async with app.run_test() as pilot:
        await pilot.press("ctrl+z")
        await eventually(lambda: calls == ["suspend"])
    override = config.Config(key_overrides={"global": {"undo": "ctrl+z"}})
    app = LazysnakeApp(Git(repo.root), config=override)
    monkeypatch.setattr(app, "action_suspend_process", lambda: calls.append("suspend"))
    async with app.run_test() as pilot:
        await pilot.press("ctrl+z")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        assert calls == ["suspend"]
