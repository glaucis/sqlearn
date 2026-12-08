"""Bazel's module placed where `.venv` imports it (`just build local module`)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _justfile
from validation import _module

REPO = Path(__file__).resolve().parents[2]
BINARY = "_duckdb.abi3.so"


def _site(root: Path) -> tuple[Path, Path]:
    """A stand-in of Bazel's site and of the module's map."""
    site = root / "site"
    for path, text in {
        BINARY: "the module",
        "duckdb/__init__.py": "duckdb",
        "duckdb/_version.py": "2.0.1",
        "adbc_driver_duckdb/__init__.py": "adbc",
        "_duckdb-stubs/__init__.pyi": "stubs",
        "sqlearn/__init__.py": "Bazel's copy of the sources",
        "sqlearn-0+unknown.dist-info/METADATA": "a second sqlearn",
    }.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    map_file = root / "_duckdb.map"
    map_file.write_text("the map")
    return site, map_file


def _files(folder: Path) -> dict[str, str]:
    """Every file under `folder`, by its path there, with its text."""
    return {
        p.relative_to(folder).as_posix(): p.read_text()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_the_binary_the_packages_and_the_map_are_placed(tmp_path):
    """Never the site's sqlearn/ or its dist-info: `import sqlearn` is the
    source tree's, and two distributions of one name would be found."""
    site, map_file = _site(tmp_path)
    dest = tmp_path / "build" / "module"
    copied = _module.place(site, map_file, dest)
    expected = {
        BINARY: "the module",
        "_duckdb.map": "the map",
        "_duckdb-stubs/__init__.pyi": "stubs",
        "adbc_driver_duckdb/__init__.py": "adbc",
        "duckdb/__init__.py": "duckdb",
        "duckdb/_version.py": "2.0.1",
    }
    assert _files(dest) == expected
    assert sorted(p.relative_to(dest).as_posix() for p in copied) == sorted(expected)


def test_nothing_is_copied_when_nothing_changed(tmp_path):
    """A second placing of the same site copies nothing and keeps each file."""
    site, map_file = _site(tmp_path)
    dest = tmp_path / "module"
    _module.place(site, map_file, dest)
    before = {p: p.stat().st_mtime_ns for p in dest.rglob("*") if p.is_file()}
    os.utime(dest / BINARY, ns=(1, 1))
    before[dest / BINARY] = 1
    assert _module.place(site, map_file, dest) == []
    assert {p: p.stat().st_mtime_ns for p in dest.rglob("*") if p.is_file()} == before


def test_a_changed_file_is_replaced_and_a_gone_one_removed(tmp_path):
    """The binary rebuilt is copied again; a file the site no longer has goes,
    so `build/module/` is the site's, never older pieces beside it."""
    site, map_file = _site(tmp_path)
    dest = tmp_path / "module"
    _module.place(site, map_file, dest)
    (site / BINARY).write_text("rebuilt")
    (site / "duckdb" / "_version.py").unlink()
    (dest / "stale.py").write_text("left by an older module")
    assert _module.place(site, map_file, dest) == [dest / BINARY]
    assert (dest / BINARY).read_text() == "rebuilt"
    assert not (dest / "duckdb" / "_version.py").exists()
    assert not (dest / "stale.py").exists()


def test_the_command_places_the_site(tmp_path):
    """`python -m validation._module <site> <map> <dest>`, as _build-module
    runs it, says what it copied."""
    site, map_file = _site(tmp_path)
    dest = tmp_path / "module"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "validation._module",
            str(site),
            str(map_file),
            str(dest),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert (dest / BINARY).read_text() == "the module"
    assert "6 files copied" in done.stdout


BAZEL = """#!/bin/sh
case "$1" in
  cquery) printf '%s\\n' {files} ;;
  info) echo /execroot ;;
esac
"""


@pytest.mark.parametrize(
    ("files", "missing"),
    [
        ("bazel-out/x/bin/engine/module/_duckdb.map", "site"),
        ("bazel-out/x/bin/engine/module/site", "_duckdb.map"),
    ],
)
def test_the_recipe_says_which_output_bazel_did_not_name(tmp_path, files, missing):
    """``_build-module``: a cquery that names no site, or no map, is refused
    with what is missing and a ``Fix:`` line, not a silent exit."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "bazel").write_text(BAZEL.format(files=files))
    (tools / "uv").write_text("#!/bin/sh\nexit 0\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    _justfile.copy(work)
    done = subprocess.run(
        ["just", "_build-module", "fast"],
        cwd=work,
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "SQ_BAZEL": str(tools / "bazel"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert missing in done.stderr
    assert "Fix:" in done.stderr
