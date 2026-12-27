"""Build a portable Python 3.11+ app with the locked runtime dependencies."""

import py_compile
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist" / "lazysnake.pyz"

# These packages are imported on the way to the first frame. Compiling
# every optional Pygments lexer would add megabytes of unused bytecode.
STARTUP = {"lazysnake", "textual", "rich", "platformdirs", "typing_extensions.py"}


def package(site: Path, archive: Path) -> None:
    """Precompile only inside the build tree, retaining source for other Pythons."""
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
            for path in sorted(site.rglob("*")):
                member = path.relative_to(site)
                if include(member):
                    method = zipfile.ZIP_STORED if member in compiled else zipfile.ZIP_DEFLATED
                    bundle.write(path, member, compress_type=method)
    archive.chmod(archive.stat().st_mode | 0o100)


def build() -> None:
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
        package(site, archive)
        archive.replace(OUT)
    print(OUT)


if __name__ == "__main__":
    build()
