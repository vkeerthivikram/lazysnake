"""Launch only an explicitly configured Git diff tool after review."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from lazysnake.git.comparison import Comparison
from lazysnake.git.runner import Git, GitError


@dataclass(frozen=True)
class DiffTool:
    name: str
    settings: str

    @classmethod
    async def read(cls, git: Git) -> DiffTool:
        try:
            settings, truncated = await git.run(
                "config",
                "--null",
                "--get-regexp",
                r"^(diff\.tool|difftool\..*|mergetool\..*)$",
                max_output_bytes=65536,
            )
        except GitError as err:
            if err.returncode != 1:
                raise
            settings, truncated = "", False
        name = ""
        for field in settings.split("\0"):
            key, _, value = field.partition("\n")
            if key == "diff.tool":
                name = value
        if truncated or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.+-]*", name):
            raise GitError(["difftool"], 1, "", "Set diff.tool to a trusted graphical tool first.")
        return cls(name, settings)

    async def run(
        self, git: Git, paths: tuple[str, ...], staged: bool, comparison: Comparison | None
    ) -> None:
        if await self.read(git) != self:
            raise GitError(["difftool"], 1, "", "Diff tool settings changed. Review again.")
        sides: tuple[str, ...] = ("--cached",) if staged else ()
        if comparison:
            base = (
                comparison.base
                or (await git.run("hash-object", "-t", "tree", "--stdin", input="")).strip()
            )
            sides = base, comparison.target
        await git.run(
            "--literal-pathspecs",
            "difftool",
            "--no-prompt",
            "--trust-exit-code",
            f"--tool={self.name}",
            *sides,
            "--",
            *paths,
            input="",
            timeout=3600,
            # Git for Windows starts a shell helper with the literal path as
            # argv. Disable wildcard expansion at that boundary too, before
            # the configured diff command sees a different neighboring file.
            env_extra={
                "GIT_OPTIONAL_LOCKS": "0",
                "MSYS": (os.environ.get("MSYS", "") + " noglob").strip(),
            },
            max_output_bytes=65536,
        )
