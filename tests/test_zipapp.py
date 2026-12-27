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
