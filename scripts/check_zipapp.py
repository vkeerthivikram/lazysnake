"""Check the isolated archive, its TUI assets and both Git editor helpers."""

import asyncio
import importlib.util
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path


async def check(directory: Path) -> None:
    archive = directory / "lazy snake.pyz"
    shutil.copyfile(Path(__file__).resolve().parents[1] / "dist" / "lazysnake.pyz", archive)
    sys.path.insert(0, str(archive))

    prefix = "_cache/" + sys.implementation.cache_tag + "/"
    with zipfile.ZipFile(archive) as bundle:
        if prefix + "lazysnake/ui/app.pyc" in bundle.namelist():
            sys.path.insert(0, str(archive / prefix))
        else:
            prefix = ""

    from lazysnake.git.runner import Git
    from lazysnake.rebase import rebase_with_ops
    from lazysnake.ui.app import LazysnakeApp
    from lazysnake.ui.modals import ConfirmScreen

    with zipfile.ZipFile(archive) as bundle:
        name = prefix + "lazysnake/ui/app.py"
        assert name in bundle.namelist()
        code = bundle.read(name + "c")
        native = code[:4] == importlib.util.MAGIC_NUMBER
        if native:
            assert code[8:16] == importlib.util.source_hash(bundle.read(name))
        module = sys.modules[LazysnakeApp.__module__]
        assert module.__file__ == str(archive / (name + "c" if native else name))
        theme = bundle.read(prefix + "lazysnake/ui/theme.tcss").decode("utf-8")
        assert theme and LazysnakeApp.CSS.splitlines() == theme.splitlines()
        print("Loaded matching bytecode." if native else "Loaded portable source.")

    repo = directory / "test repo"
    repo.mkdir()
    git = Git(repo)
    await git.run("init", "-b", "main")
    await git.run("config", "user.name", "Zipapp Test")
    await git.run("config", "user.email", "test@example.org")
    await git.run("config", "commit.gpgsign", "false")
    await git.run("commit", "--allow-empty", "-m", "Initial")
    tip = (await git.run("rev-parse", "HEAD")).strip()
    message = "Résumé\n\n# Keep this line\nこんにちは"
    await rebase_with_ops(git, ["--root"], {tip: "reword"}, message=message)
    assert (await git.run("log", "-1", "--format=%B")).strip() == message

    (repo / "demo.txt").write_text("hello\n", encoding="utf-8", newline="\n")
    app = LazysnakeApp(git)
    async with app.run_test(size=(80, 24)) as pilot:
        await app.workers.wait_for_complete()
        assert app.commits[0].subject == "Résumé"
        await pilot.press("space")
        await app.workers.wait_for_complete()
        assert await git.run("show", ":demo.txt") == "hello\n"
        await pilot.press("z")
        assert isinstance(app.screen, ConfirmScreen)
        assert await git.run("show", ":demo.txt") == "hello\n"
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert not await git.run("ls-files")
        assert (repo / "demo.txt").read_text(encoding="utf-8") == "hello\n"


if __name__ == "__main__":
    # This check runs in isolated mode with no local modules on sys.path.
    for key in list(os.environ):
        if key.startswith("GIT_"):
            del os.environ[key]
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    with tempfile.TemporaryDirectory(prefix="lazysnake-") as temp:
        asyncio.run(check(Path(temp)))
    print("Archive passed rebase, launch, stage and undo checks.")
