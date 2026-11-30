"""The tidy task's compile database: each source from the build that compiles
it, with commands the tools can run outside that build."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from validation import _stores, _tidy


def test_each_source_comes_from_the_build_that_compiles_it():
    """The bindings and extension from the wheel's build, the benchmarks from
    release, the groups and their tests from llvm-dev."""
    assert _tidy._build("engine/src/bindings/module.cpp") == "wheel"
    assert _tidy._build("engine/extension/src/sqlearn_extension.cpp") == "wheel"
    assert _tidy._build("engine/bench/bench_buffer.cpp") == "release"
    assert _tidy._build("engine/src/core/error.cpp") == "llvm-dev"
    assert _tidy._build("engine/tests/raw/test_buffer.cpp") == "llvm-dev"


def test_a_command_runs_outside_its_build(monkeypatch, tmp_path):
    """A nanobind include from a build environment that is gone becomes this
    one's, a module map is dropped, and the SDK is named when missing."""
    monkeypatch.setattr(_tidy, "_nanobind_include", lambda: "/here/nanobind/include")
    gone = str(tmp_path / "gone" / "nanobind" / "include")
    kept = str(tmp_path)
    command = ["c++", "-isystem", gone, "-isystem", kept, "@x.o.modmap", "-c", "a.cpp"]
    assert _tidy._fixed(command, ["-isysroot", "/sdk"]) == [
        "c++",
        "-isysroot",
        "/sdk",
        "-isystem",
        "/here/nanobind/include",
        "-isystem",
        kept,
        "-c",
        "a.cpp",
    ]
    named = ["c++", "-isysroot", "/other", "-c", "a.cpp"]
    assert _tidy._fixed(named, ["-isysroot", "/sdk"]) == named


def test_configuring_a_preset_marks_its_folder(monkeypatch, tmp_path):
    """Each preset tidy configures is in use, so ``clean-stale`` leaves it."""
    build = tmp_path / "engine" / "build" / "release"

    def cmake(argv, **kwargs):
        build.mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(_tidy.subprocess, "run", cmake)
    _tidy._configure(tmp_path, "release")
    assert (build / _stores.MARKER).exists()


def test_the_database_marks_tidys_own_folder(monkeypatch, tmp_path):
    """``engine/build/tidy``, where the database is written, is in use too."""
    source = "engine/src/core/error.cpp"
    (tmp_path / source).parent.mkdir(parents=True)
    (tmp_path / source).write_text("")

    def configure(root, preset):
        build = root / "engine" / "build" / preset
        build.mkdir(parents=True, exist_ok=True)
        entry = {
            "directory": str(build),
            "file": str((root / source).resolve()),
            "arguments": ["c++", "-c", source],
        }
        (build / "compile_commands.json").write_text(json.dumps([entry]))

    monkeypatch.setattr(_tidy, "sources", lambda root: [source])
    monkeypatch.setattr(_tidy, "_configure", configure)
    monkeypatch.setattr(_tidy, "_sdk", list)
    out = _tidy.database(tmp_path)
    assert out == tmp_path / "engine" / "build" / "tidy"
    assert (out / _stores.MARKER).exists()


def test_the_sources_are_ours_alone():
    """Never a must-not-compile or must-not-pass-tidy case, never a canary (each
    holds a fault on purpose), never a header."""
    root = Path(__file__).resolve().parents[2]
    names = _tidy.sources(root)
    assert "engine/src/core/error.cpp" in names
    assert "engine/bench/bench_buffer.cpp" in names
    assert not [n for n in names if "/must_not_" in n or not n.endswith(".cpp")]
    assert not [n for n in names if n.startswith("engine/tests/canary/")]
    assert not [
        n
        for n in names
        if n.startswith(("engine/duckdb-python/", "engine/third_party/"))
    ]


def test_the_sources_leave_out_what_only_the_tysan_flavour_compiles():
    """TypeSanitizer's hook and its test program are compiled by the tysan
    flavour alone, so the builds clang-tidy reads have no command for them."""
    root = Path(__file__).resolve().parents[2]
    assert (root / "engine/tests/tysan/aligned_alloc_hook.cpp").is_file()
    names = _tidy.sources(root)
    assert not [n for n in names if n.startswith("engine/tests/tysan/")]


def test_the_sources_leave_out_windows_alone_off_windows():
    """A source only Windows' build compiles (``*_windows.cpp``,
    ``engine/tests/msvc/``) has no command in the Mac's or Linux's builds,
    and clang-tidy there could not read windows.h: it is left out off
    Windows (docs/specs/windows.md)."""
    if sys.platform == "win32":
        pytest.skip("on Windows these are its own sources")
    root = Path(__file__).resolve().parents[2]
    assert (root / "engine/src/crash/handler_windows.cpp").is_file()
    names = _tidy.sources(root)
    assert not [n for n in names if n.endswith("_windows.cpp") or "/tests/msvc/" in n]
    assert "engine/src/crash/handler.cpp" in names
