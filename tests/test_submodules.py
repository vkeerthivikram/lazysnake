"""Submodule manager: status parse, update, add, deinit, enter."""

from __future__ import annotations

import subprocess
from pathlib import Path

from lazysnake.git.runner import Git
from lazysnake.git.submodule import submodules
from lazysnake.ui.app import LazysnakeApp


def _sg(sub: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(sub), *args], check=True, capture_output=True, text=True)


def _make_sub(sub: Path) -> None:
    sub.mkdir(parents=True)
    _sg(sub, "init", "-q", "-b", "main")
    _sg(sub, "config", "user.email", "t@e")
    _sg(sub, "config", "user.name", "T")
    (sub / "lib.txt").write_text("lib\n")
    _sg(sub, "add", "-A")
    _sg(sub, "commit", "-qm", "lib init")


def _add_submodule(repo, sub: Path) -> None:
    repo.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "vendor/lib")
    repo.git("commit", "-qm", "add submodule")


async def test_submodule_state_parse(repo, tmp_path: Path) -> None:
    sub = tmp_path / "sublib"
    _make_sub(sub)
    _add_submodule(repo, sub)
    git = Git(repo.root)

    subs = await submodules(git)
    assert len(subs) == 1
    info = subs[0]
    assert info.path == "vendor/lib"
    assert info.state == "ok"

    # Deinitialized shows the '-' flag.
    repo.git("submodule", "deinit", "-f", "vendor/lib")
    subs = await submodules(git)
    assert subs[0].state == "not initialized"
    repo.git("submodule", "update", "--init", "vendor/lib")


async def test_broken_mapping_reports_error_in_manager(repo, eventually):
    head = repo.git("rev-parse", "HEAD").strip()
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},unmapped")
    app = LazysnakeApp(Git(repo.root))
    errors = []
    app._notify_error = lambda action, err: errors.append((action, err))
    async with app.run_test() as pilot:
        await pilot.press("U")
        await eventually(lambda: errors)
        assert errors[0][0] == "list submodules"
        assert app.screen is app.default_screen


async def test_bulk_and_selected_registration(repo, tmp_path_factory, eventually):
    from lazysnake.ui.modals import BulkSubmodulesScreen, ConfirmScreen, SubmodulesScreen

    source = tmp_path_factory.mktemp("origin") / "library"
    _make_sub(source)
    for name, path in [("alpha.lib", "vendor/one (local)"), ("beta", "vendor/two")]:
        repo.git(
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            "--name",
            name,
            str(source),
            path,
        )
    repo.commit_all("two libraries")
    repo.git("submodule", "deinit", "--all")
    app = LazysnakeApp(Git(repo.root))
    checkout = repo.root / "vendor/two/lib.txt"

    def registered(name):
        return repo.git("config", "--local", "--get", f"submodule.{name}.url", check=False).strip()

    async with app.run_test() as pilot:

        async def choose(key):
            await pilot.press("U")
            await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
            await pilot.press("b")
            await eventually(lambda: isinstance(app.screen, BulkSubmodulesScreen))
            await pilot.press(key)
            await eventually(lambda: isinstance(app.screen, ConfirmScreen))

        await pilot.press("U")
        await eventually(lambda: isinstance(app.screen, SubmodulesScreen))
        assert [sub.name for sub in app.screen.subs] == ["alpha.lib", "beta"]
        await pilot.press("/", *"alpha", "enter")
        await eventually(
            lambda: isinstance(app.screen, SubmodulesScreen) and app.screen.view.has_focus
        )
        assert app.screen.view.selected.name == "alpha.lib"
        await pilot.press("ctrl+o")
        await eventually(lambda: app.clipboard == "alpha.lib")
        await pilot.press("y")
        await eventually(lambda: app.clipboard == "vendor/one (local)")
        await pilot.press("I")
        await eventually(lambda: isinstance(app.screen, ConfirmScreen))
        await pilot.press("y")
        # A config or checkout change is visible before the action seals
        # its post-action snapshot. Never start the next review mid-capture.
        await eventually(lambda: not app.workers and registered("alpha.lib"))
        assert not registered("beta")
        assert not (repo.root / "vendor/one (local)/lib.txt").exists()
        await choose("i")
        repo.git("config", "-f", ".gitmodules", "submodule.beta.url", "../different")
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert not registered("beta")
        repo.git("restore", ".gitmodules")
        await choose("i")
        await pilot.press("y")
        await eventually(lambda: not app.workers and registered("beta"))
        assert not checkout.exists()
        await choose("u")
        await pilot.press("y")
        await eventually(lambda: not app.workers and checkout.exists())
        await choose("d")
        dirty = repo.write("vendor/two/lib.txt", "late edit\n")
        await pilot.press("y")
        await eventually(lambda: not app.workers)
        assert dirty.read_text() == "late edit\n"
        assert (repo.root / "vendor/one (local)/lib.txt").exists()
        repo.git("-C", "vendor/two", "restore", "lib.txt")
        await choose("d")
        await pilot.press("y")
        await eventually(lambda: not app.workers and not checkout.exists())
        await choose("r")
        await pilot.press("y")
        await eventually(lambda: not app.workers and checkout.exists())
        assert app._undo_stack[-1].expected is not None
        assert not repo.git("status", "--porcelain")


async def test_submodule_update_via_app(repo, tmp_path: Path) -> None:
    sub = tmp_path / "sublib"
    _make_sub(sub)
    _add_submodule(repo, sub)
    repo.git("submodule", "deinit", "-f", "vendor/lib")
    assert not (repo.root / "vendor" / "lib" / "lib.txt").exists()

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        await app.submodule_update().wait()
        await pilot.pause()
        assert (repo.root / "vendor" / "lib" / "lib.txt").read_text() == "lib\n"


async def test_submodule_add_via_app(repo, tmp_path: Path, eventually) -> None:
    sub = tmp_path / "fresh"
    _make_sub(sub)

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        await app.submodule_add(str(sub), "libs/fresh").wait()
        await eventually(lambda: (repo.root / "libs" / "fresh" / "lib.txt").exists())
        # The add commits itself.
        assert repo.git("log", "-1", "--pretty=%s").strip() == "Add submodule libs/fresh"
        await eventually(lambda: "libs/fresh" in app.submodules)


async def test_submodule_deinit_via_app(repo, tmp_path: Path) -> None:
    sub = tmp_path / "sublib"
    _make_sub(sub)
    _add_submodule(repo, sub)

    app = LazysnakeApp(Git(repo.root))
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        await app.submodule_deinit("vendor/lib").wait()
        # Worktree copy gone, .gitmodules still references it. Bounded
        # inline wait; on failure dump the real git state for diagnosis.
        import asyncio as _asyncio

        target = repo.root / "vendor" / "lib" / "lib.txt"
        for _ in range(300):
            if not target.exists():
                break
            await _asyncio.sleep(0.05)
        else:
            log = "\n".join(line.text for line in app.command_log.lines)
            status = subprocess.run(
                ["git", "-C", str(repo.root), "submodule", "status"],
                capture_output=True,
                text=True,
            )
            raise AssertionError(
                "deinit did not remove the worktree;\n"
                f"submodule status: {status.stdout}\ncommand log:\n{log}"
            )
        assert (repo.root / ".gitmodules").exists()


async def test_enter_submodule_uses_switch(repo, tmp_path: Path) -> None:
    sub = tmp_path / "sublib"
    _make_sub(sub)
    _add_submodule(repo, sub)

    app = LazysnakeApp(Git(repo.root))
    switched: list[str] = []
    async with app.run_test() as pilot:
        await app.refresh_state().wait()
        await pilot.pause()
        assert "vendor/lib" in app.submodules
        app.switch_repo = lambda p: switched.append(p)  # type: ignore[method-assign]
        from lazysnake.git.models import FileEntry

        app.enter_if_submodule(FileEntry(path="vendor/lib/"))
        assert switched == [str(repo.root / "vendor/lib")]
