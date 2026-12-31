"""Build a portable Python 3.11+ app with the locked runtime dependencies."""

import argparse
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist" / "lazysnake.pyz"

# These packages are imported on the way to the first frame. Compiling
# every optional Pygments lexer would add megabytes of unused bytecode.
STARTUP = {"lazysnake", "textual", "rich", "platformdirs", "typing_extensions.py"}


def _cache_interpreters() -> dict[str, str]:
    """Find the additional CPython compilers locally, without downloading anything."""
    versions = {}
    for minor in ("3.11", "3.12", "3.13", "3.14"):
        tag = "cpython-" + minor.replace(".", "")
        if tag != sys.implementation.cache_tag:
            versions[tag] = subprocess.check_output(
                [
                    "uv",
                    "python",
                    "find",
                    "--no-project",
                    "--no-python-downloads",
                    "cpython@" + minor,
                ],
                encoding="utf-8",
            ).strip()
    return versions


def _bootstrap(tags: tuple[str, ...]) -> bytes:
    return (
        "import os, sys\n"
        f"if sys.implementation.cache_tag in {tags!r}:\n"
        "    sys.path.insert(0, os.path.join(__loader__.archive, "
        "'_cache', sys.implementation.cache_tag))\n"
    ).encode()


def _write_caches(
    bundle: zipfile.ZipFile, site: Path, startup: list[Path], compilers: dict[str, str]
) -> None:
    """Recompile only in the disposable build tree after writing its native cache."""
    # zipimport looks for an adjacent .pyc. Each extra package prefix
    # includes matching source, submodules and resources.
    packages = sorted(p for p in STARTUP if (site / p).exists())
    for tag, python in compilers.items():
        subprocess.run(
            [
                python,
                "-IS",
                "-m",
                "compileall",
                "-q",
                "-f",
                "-b",
                "--invalidation-mode",
                "checked-hash",
                *packages,
            ],
            cwd=site,
            check=True,
        )
        for member in startup:
            bundle.write(site / member, Path("_cache") / tag / member)


def package(site: Path, archive: Path, *, compilers: dict[str, str] | None = None) -> None:
    """Precompile only inside the build tree, retaining source for other Pythons."""
    compilers = compilers or {}
    compiled = set()
    for source in site.rglob("*.py"):
        member = source.relative_to(site)
        if member.parts[0] not in STARTUP or "__pycache__" in member.parts:
            continue
        # zipimport looks for .pyc next to .py and falls back to source on
        # a different interpreter. Keep host paths out of code objects.
        bytecode = member.with_suffix(".pyc")
        py_compile.compile(
            str(source),
            cfile=str(site / bytecode),
            dfile=member.as_posix(),
            doraise=True,
            optimize=0,
            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
        )
        compiled.add(bytecode)

    def include(member: Path) -> bool:
        if member.parts[0] in {"bin", "Scripts"} or "__pycache__" in member.parts:
            return False
        return member.suffix not in {".pyc", ".pyo"} or member in compiled

    # Keep fallback source compressed. Matching interpreters can load the
    # startup bytecode directly without inflating hundreds of small files.
    with archive.open("wb") as stream:
        stream.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            members = [
                path.relative_to(site)
                for path in sorted(site.rglob("*"))
                if include(path.relative_to(site))
            ]
            for member in members:
                if compilers and member == Path("__main__.py"):
                    bundle.writestr(
                        "__main__.py", _bootstrap(tuple(compilers)) + (site / member).read_bytes()
                    )
                else:
                    method = zipfile.ZIP_STORED if member in compiled else zipfile.ZIP_DEFLATED
                    bundle.write(site / member, member, compress_type=method)
            if compilers:
                startup = [m for m in members if m.parts[0] in STARTUP or m in compiled]
                _write_caches(bundle, site, startup, compilers)
    archive.chmod(archive.stat().st_mode | 0o100)


def build(*, all_pythons: bool = False) -> None:
    OUT.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT.parent) as directory:
        temp = Path(directory)
        site = temp / "app"
        requirements = temp / "runtime.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--output-file",
                str(requirements),
                "--quiet",
            ],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--target",
                str(site),
                "--require-hashes",
                "--only-binary",
                ":all:",
                "-r",
                str(requirements),
            ],
            cwd=ROOT,
            check=True,
        )
        # zipimport cannot load native extensions. Fail the build if the
        # locked runtime ever stops being pure Python.
        if any(file.suffix in {".so", ".pyd", ".dll"} for file in site.rglob("*")):
            raise RuntimeError("The runtime includes native extensions.")
        source = ROOT / "src" / "lazysnake"
        shutil.copytree(
            source, site / "lazysnake", ignore=shutil.ignore_patterns("__pycache__", "*.py[co]")
        )
        shutil.copyfile(source / "__main__.py", site / "__main__.py")
        shutil.copyfile(ROOT / "LICENSE", site / "LICENSE")
        archive = temp / OUT.name
        package(site, archive, compilers=_cache_interpreters() if all_pythons else None)
        archive.replace(OUT)
    print(OUT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all-pythons",
        action="store_true",
        help="include caches for local CPython 3.11, 3.12, 3.13 and 3.14",
    )
    build(all_pythons=parser.parse_args().all_pythons)
