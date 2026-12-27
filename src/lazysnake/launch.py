"""Relaunch the same installation for repository switches and Git editors."""

from __future__ import annotations

import sys
from pathlib import Path


def module_command(module: str, *args: str) -> list[str]:
    archive = getattr(globals().get("__loader__"), "archive", None)
    if archive:
        target = [str(Path(archive).resolve())]
        if module != "lazysnake":
            target.append(f"--{module.rsplit('.', 1)[1]}")
    else:
        target = ["-m", module]
    # Git launches helpers in the target repository. Don't import a
    # namesake Python module from that repo in place of our own editor.
    return [sys.executable, "-P", *target, *args]
