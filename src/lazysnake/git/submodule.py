"""Submodule listing and state via ``git submodule status``."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.runner import Git, GitError


@dataclass
class Submodule:
    path: str
    sha: str = ""
    flag: str = " "  # ' ' ok, '+' checked-out sha differs, '-' not initialized, 'U' merge conflicts
    name: str = ""

    @property
    def state(self) -> str:
        if self.flag == "-":
            return "not initialized"
        if self.flag == "+":
            return "checked-out sha differs"
        if self.flag == "U":
            return "merge conflicts"
        return "ok"


async def module_names(git: Git) -> dict[str, str]:
    """Read configured names without guessing from a checkout basename."""
    raw = await git.run(
        "config",
        "--null",
        "--file",
        ".gitmodules",
        "--get-regexp",
        r"^submodule\..*\.path$",
        check=False,
    )
    names = {}
    for record in raw.split("\0"):
        key, sep, path = record.partition("\n")
        if sep and path:
            names[path] = key.removeprefix("submodule.").removesuffix(".path")
    return names


async def submodules(git: Git) -> list[Submodule]:
    """List checkout states. A broken mapping must reach the manager as an error."""
    data = await git.run("submodule", "status")
    if not data:
        return []
    names = await module_names(git)
    out: list[Submodule] = []
    for line in data.splitlines():
        stripped = line.lstrip()
        if not stripped:
            continue
        flag = line[:1] if line[:1] in " +-U" else " "
        parts = stripped.lstrip(" +-U").split(" ", 1)
        if len(parts) != 2:
            continue
        sha, rest = parts
        # A literal " (" may belong to the path or to Git's describe suffix.
        path = rest if rest in names else rest.rpartition(" (")[0] or rest
        if path not in names:
            raise GitError(["submodule"], 1, "", "Check the paths in .gitmodules and retry.")
        out.append(Submodule(path=path, sha=sha, flag=flag, name=names[path]))
    return out


async def submodule_paths(git: Git) -> list[str]:
    """Avoid enumerating checkout states during ordinary status refreshes."""
    names = await module_names(git)
    if not names:
        return []
    links = await git.run("--literal-pathspecs", "ls-files", "-s", "-z", "--", *names)
    return [
        row.partition("\t")[2]
        for row in links.split("\0")
        if row.startswith("160000 ") and row.partition("\t")[2] in names
    ]


async def submodule_identity(git: Git, path: str) -> tuple[str, str]:
    """Bind a reviewed submodule to its exact index gitlink and local manifest."""
    data = await git.run("--literal-pathspecs", "ls-files", "-s", "-z", "--", path)
    metadata, _, name = data.partition("\t")
    if not metadata.startswith("160000 ") or not metadata.endswith(" 0") or name != path + "\0":
        raise GitError(["submodule"], 1, "", "No longer a resolved submodule. Review it again.")
    manifest = await git.run("hash-object", "--", ".gitmodules")
    return metadata.split()[1], manifest.strip()
