"""Exercise zipimport with matching and incompatible bytecode."""

import importlib.util
import runpy
import subprocess
import sys
import zipfile
from pathlib import Path


def test_portable_archive_precompiles_without_packaging_existing_caches(tmp_path):
    build = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "build_zipapp.py"))
    site = tmp_path / "source with spaces"
    module = site / "lazysnake"
    (module / "__pycache__").mkdir(parents=True)
    (module / "__pycache__" / "old.pyc").write_bytes(b"old")
    (module / "orphan.pyc").write_bytes(b"orphan")
    (module / "__init__.pyc").write_bytes(b"stale")
    source = b"answer = 42\n"
    (module / "__init__.py").write_bytes(source)
    (site / "__main__.py").write_text(
        "import lazysnake\nprint(lazysnake.answer, lazysnake.__file__.rsplit('.', 1)[-1])\n",
        newline="\n",
    )
    archive = tmp_path / "native build.pyz"
    build["package"](site, archive)

    def launch(path):
        return subprocess.check_output(
            [sys.executable, "-IS", str(path)], cwd=tmp_path, text=True
        ).strip()

    assert launch(archive) == "42 pyc"
    foreign = tmp_path / "other interpreter.pyz"
    with zipfile.ZipFile(archive) as bundle, zipfile.ZipFile(foreign, "w") as other:
        assert all("__pycache__" not in name for name in bundle.namelist())
        assert "lazysnake/orphan.pyc" not in bundle.namelist()
        assert bundle.getinfo("lazysnake/__init__.pyc").compress_type == zipfile.ZIP_STORED
        assert bundle.getinfo("lazysnake/__init__.py").compress_type == zipfile.ZIP_DEFLATED
        code = bundle.read("lazysnake/__init__.pyc")
        assert code[:4] == importlib.util.MAGIC_NUMBER
        assert int.from_bytes(code[4:8], "little") == 3  # Hash checked against the source
        assert code[8:16] == importlib.util.source_hash(source)
        assert str(site).encode() not in code
        for name in bundle.namelist():
            data = bundle.read(name)
            if name.endswith(".pyc"):
                data = b"BAD!" + data[4:]
            other.writestr(name, data)
    assert launch(foreign) == "42 py"


def test_optional_archive_cache_imports_its_source_and_resources(tmp_path):
    build = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "build_zipapp.py"))
    package = build["package"]
    # Exercise the extra cache and launcher with the CI job's one compiler.
    tag = sys.implementation.cache_tag
    site = tmp_path / "portable app"
    module = site / "lazysnake"
    module.mkdir(parents=True)
    (site / "__main__.py").write_text(
        "import lazysnake, pkgutil\n"
        "print(lazysnake.__file__)\n"
        "print(pkgutil.get_data('lazysnake', 'theme.tcss').decode(), lazysnake.answer)\n",
        newline="\n",
    )
    source = b"from .example import answer\n"
    (module / "__init__.py").write_bytes(source)
    (module / "example.py").write_bytes(b"answer = 42\n")
    (module / "orphan.pyc").write_bytes(b"old")
    (module / "theme.tcss").write_bytes(b"resource")
    archive = tmp_path / "multiple caches.pyz"
    package(site, archive, compilers={tag: sys.executable})
    prefix = f"_cache/{tag}/lazysnake"
    output = subprocess.check_output([sys.executable, "-IS", str(archive)], text=True)
    assert output.splitlines() == [str(archive / prefix / "__init__.pyc"), "resource 42"]
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.read(f"{prefix}/__init__.py") == source
        assert bundle.read("lazysnake/__init__.py") == source
        code = bundle.read(f"{prefix}/__init__.pyc")
        assert code[:4] == importlib.util.MAGIC_NUMBER
        assert code[4:8] == bytes([3, 0, 0, 0])
        assert code[8:16] == importlib.util.source_hash(source)
        assert str(site).encode() not in code
        assert not any(name.endswith("orphan.pyc") for name in bundle.namelist())
