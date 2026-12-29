"""Visible staging feedback on a live Textual screen."""

import pytest

from lazysnake.config import Config
from lazysnake.git.runner import Git
from lazysnake.ui.app import LazysnakeApp


async def test_index_refresh_repaints_changed_rows_and_keeps_marks(repo, eventually, monkeypatch):
    repo.write("README.md", "changed\n")
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        files, commits = app.files_panel, app.commits_panel
        await eventually(lambda: app.diff_view.current_fd and app.commits and not app.workers)
        app.patch_mark(app.commits[0])
        await app.wait_for_refresh()

        def unexpected_refresh(*args, **kwargs):
            pytest.fail("Repeating an unchanged title repainted an entire list")

        with monkeypatch.context() as patch:
            patch.setattr(files, "refresh", unexpected_refresh)
            patch.setattr(commits, "refresh", unexpected_refresh)
            files._update_marks()
            app._sync_commits_title()

        for staged in (True, False):
            await pilot.press("space")
            await eventually(
                lambda staged=staged: files.selected_item.staged_view == staged and not app.workers
            )
            await app.wait_for_refresh()
            rendered = "\n".join(row.text for row in app.screen._compositor.render_strips())
            assert ("Staged changes" in rendered) == staged
            assert ("Unstaged changes" in rendered) != staged
            assert "patch(1)" in rendered
            assert repo.git("show", ":README.md") == ("changed\n" if staged else "initial\n")

        files.action_mark_file()
        assert "stage 1 marked" in files.border_title
        files.action_clear_marks()
        app.patch_clear()
        assert "marked" not in files.border_title
        assert "patch" not in commits.border_title


async def test_command_log_style_tracks_theme_after_repaint(repo, eventually):
    app = LazysnakeApp(Git(repo.root), Config(poll_seconds=60))
    async with app.run_test(size=(125, 42)) as pilot:
        log = app.command_log
        await eventually(lambda: log.show_vertical_scrollbar and not app.workers)
        log.write_output("visible command")
        await app.wait_for_refresh()
        original = log.rich_style
        app.theme = "textual-light" if app.theme != "textual-light" else "textual-dark"
        log.focus()
        await eventually(lambda: log.has_focus and log.rich_style != original)
        await pilot.resize_terminal(88, 34)
        log.write_output("after resize")
        await app.wait_for_refresh()
        line = log.render_line(1)
        assert "after resize" in line.text
        assert next(iter(line)).style.color == log.rich_style.color
