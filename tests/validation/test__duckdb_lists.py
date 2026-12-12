"""The check of DuckDB's lists at a version bump (``validation._duckdb_lists``):
the sources, groups, definitions, architecture flags and extensions Bazel
builds DuckDB with, against DuckDB's own CMake files at the pin.

The targets are what Bazel builds: ``//engine/bazel/duckdb/tests:duckdb_lists``
writes them from the same lists and groups DuckDB's targets are made of
(engine/bazel/third_party/duckdb_targets.bzl), and this test's target declares
it and DuckDB's CMake files (``@duckdb_python//:cmake_lists``). The planted
cases copy those CMake files into a scratch folder, change one thing, and
look for the line that names it.
"""

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from validation import _duckdb_lists

REPO = Path(__file__).resolve().parents[2]
PYTHON_ROOT = REPO / "engine" / "duckdb-python"
DUCKDB_ROOT = PYTHON_ROOT / "external" / "duckdb"
LISTS = REPO / "engine" / "bazel" / "duckdb" / "tests" / "duckdb_lists.json"

FIX = (
    "Fix: make engine/bazel/third_party/duckdb_targets.bzl (or flags.bzl's "
    "SQ_DUCKDB_*) build what DuckDB's CMake builds at this pin, or teach "
    "validation/_duckdb_lists.py a condition it does not know"
)


def _targets() -> dict[str, list[str]]:
    """Return what Bazel builds DuckDB from, as its target writes it."""
    if not LISTS.is_file():
        pytest.fail(
            f"{LISTS} is missing.\nFix: run this test through Bazel, "
            "//tests/validation:test__duckdb_lists, which builds it"
        )
    targets = json.loads(LISTS.read_text())
    return {
        str(key): [str(value) for value in values] for key, values in targets.items()
    }


def _copy(scratch: Path) -> Path:
    """Copy duckdb-python's CMake files, DuckDB's among them, under ``scratch``.

    Returns
    -------
    Path
        DuckDB's root in the copy.
    """
    for source in PYTHON_ROOT.rglob("*"):
        if source.is_file() and (
            source.name == "CMakeLists.txt" or source.suffix == ".cmake"
        ):
            target = scratch / source.relative_to(PYTHON_ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    return scratch / "external" / "duckdb"


def _edit(root: Path, path: str, old: str, new: str) -> None:
    """Replace ``old`` by ``new`` once in ``root``'s file ``path``, which holds it."""
    file = root / path
    text = file.read_text()
    assert old in text, (
        f"{path} at this pin no longer holds {old!r}: plant the case elsewhere"
    )
    file.write_text(text.replace(old, new, 1))


def _prepend(root: Path, path: str, text: str) -> None:
    """Add ``text`` at the start of the file ``path`` under ``root``."""
    file = root / path
    file.write_text(text + "\n" + file.read_text())


def _remove(root: Path, path: str) -> None:
    """Remove the file ``path`` under ``root``, which must be there."""
    (root / path).unlink()


def _append(root: Path, path: str, text: str) -> None:
    """Add ``text`` at the end of the file ``path`` under ``root``."""
    file = root / path
    file.write_text(file.read_text() + "\n" + text + "\n")


def _planted(
    tmp_path: Path, plant: Callable[[Path], None]
) -> tuple[list[str], list[str]]:
    """Return the differences at the pin, and once ``plant`` changed a copy."""
    targets = _targets()
    before = _duckdb_lists.differences(DUCKDB_ROOT, targets)
    root = _copy(tmp_path)
    plant(root)
    return before, _duckdb_lists.differences(root, targets)


def test_the_pin_has_no_difference() -> None:
    """At the pin, Bazel builds what DuckDB's CMake builds: no line fails."""
    targets = _targets()
    found = _duckdb_lists.differences(DUCKDB_ROOT, targets)
    assert found == [], "\n".join([*found, FIX])
    told = _duckdb_lists.information(DUCKDB_ROOT, targets)
    # Kept beside the test's log: Bazel's undeclared outputs.
    outputs = os.environ.get("TEST_UNDECLARED_OUTPUTS_DIR")
    if outputs:
        written = _duckdb_lists.write_information(Path(outputs), told)
        assert written == Path(outputs) / "duckdb_lists.txt"
        assert written.read_text() == "".join(line + "\n" for line in told)
    # What differs and fails nothing (the order Bazel gives a group's
    # sources, its names) is told one line each.
    assert all(line and "\n" not in line for line in told)


# Each case: what it plants, then a piece of each line that must name it, one
# line each.
PLANTED = {
    "a source": (
        lambda root: _edit(
            root,
            "src/common/types/CMakeLists.txt",
            "  bit.cpp\n",
            "  bit.cpp\n  planted.cpp\n",
        ),
        "src/common/types/planted.cpp in CMake's group src/common/types",
    ),
    "a group compiled file by file": (
        lambda root: _edit(
            root,
            "src/common/vector_operations/CMakeLists.txt",
            "add_library(\n  duckdb_vector_operations",
            "add_library_unity(\n  duckdb_vector_operations",
        ),
        "src/common/vector_operations: CMake compiles it as one unity group",
    ),
    "a group compiled as one": (
        lambda root: _edit(
            root,
            "src/common/types/CMakeLists.txt",
            "add_library_unity(\n  duckdb_common_types",
            "add_library(\n  duckdb_common_types",
        ),
        "src/common/types: CMake compiles it file by file",
    ),
    "a define": (
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            'target_compile_definitions(duckdb_common_types PRIVATE "PLANTED=1")',
        ),
        "src/common/types: CMake defines PLANTED, Bazel does not",
    ),
    "a define removed": (
        lambda root: _edit(
            root,
            "src/main/extension/CMakeLists.txt",
            "target_compile_definitions(\n  duckdb_main_extension",
            "message(\n  duckdb_main_extension",
        ),
        "src/main/extension: Bazel defines DUCKDB_EXTENSION_DIRECTORIES, "
        "CMake does not",
    ),
    "an architecture flag": (
        lambda root: _edit(
            root,
            "scripts/architecture_flags.cmake",
            '"-march=haswell;-mtune=generic"',
            '"-march=znver4;-mtune=generic"',
        ),
        "sets -march=znver4 -mtune=generic, which flags.bzl gives no place",
    ),
    "a place's architecture flags": (
        lambda root: _edit(
            root,
            "scripts/architecture_flags.cmake",
            '"-march=armv8-a;-mtune=generic"',
            '"-march=armv8.2-a;-mtune=generic"',
        ),
        "flags.bzl gives linux_aarch64 -march=armv8-a -mtune=generic, which "
        "scripts/architecture_flags.cmake never sets",
        "sets -march=armv8.2-a -mtune=generic, which flags.bzl gives no place",
    ),
    "a third-party source": (
        lambda root: _edit(
            root,
            "third_party/zstd/CMakeLists.txt",
            "\tcompress/hist.cpp\n",
            "\tcompress/hist.cpp\n\tcompress/planted.cpp\n",
        ),
        "third_party/zstd/compress/planted.cpp in CMake's library duckdb_zstd",
    ),
    "a jemalloc source": (
        lambda root: _edit(
            root,
            "third_party/jemalloc/CMakeLists.txt",
            "  src/arena.c\n",
            "  src/arena.c\n  src/planted.c\n",
        ),
        "third_party/jemalloc/src/planted.c in CMake's library duckdb_jemalloc",
    ),
    "a parquet source": (
        lambda root: _edit(
            root,
            "extension/parquet/CMakeLists.txt",
            "../../third_party/lz4/lz4.cpp)",
            "../../third_party/lz4/lz4.cpp ../../third_party/lz4/planted.cpp)",
        ),
        "third_party/lz4/planted.cpp in CMake's extension parquet",
    ),
    "a json source": (
        lambda root: _edit(
            root,
            "extension/json/CMakeLists.txt",
            "    json_reader.cpp\n",
            "    json_reader.cpp\n    planted.cpp\n",
        ),
        "extension/json/planted.cpp in CMake's extension json's extension/json",
    ),
    "a runner source": (
        lambda root: _edit(
            root,
            "test/sqlite/CMakeLists.txt",
            "    result_helper.cpp\n",
            "    result_helper.cpp\n    planted.cpp\n",
        ),
        "test/sqlite/planted.cpp in CMake's runner's test/sqlite",
    ),
    "a duckdb-python source": (
        lambda root: _edit(
            root.parents[1],
            "src/numpy/CMakeLists.txt",
            "  type.cpp\n",
            "  type.cpp\n  planted.cpp\n",
        ),
        "src/numpy/planted.cpp in duckdb-python's objects of src/numpy",
    ),
    "a source by a variable's path": (
        lambda root: _edit(
            root,
            "src/common/types/CMakeLists.txt",
            "  bit.cpp\n",
            "  ${CMAKE_CURRENT_SOURCE_DIR}/bit.cpp\n",
        ),
        "src/common/types: CMake's duckdb_common_types names the source "
        "${CMAKE_CURRENT_SOURCE_DIR}/bit.cpp, which the check cannot follow",
        "src/common/types/bit.cpp in Bazel's group src/common/types, in no CMake list",
    ),
    "a source by target_sources": (
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            "target_sources(duckdb_common_types PRIVATE planted.cpp)",
        ),
        "src/common/types: target_sources(duckdb_common_types ...) adds planted.cpp, "
        "which the check cannot follow",
    ),
    "sources by a pattern": (
        lambda root: _append(
            root, "third_party/zstd/CMakeLists.txt", "file(GLOB PLANTED *.cpp)"
        ),
        "third_party/zstd: file(GLOB PLANTED ...) finds files by a pattern, "
        "which the check cannot follow",
    ),
    "a third-party library's define": (
        lambda root: _append(
            root, "third_party/zstd/CMakeLists.txt", "add_definitions(-DPLANTED)"
        ),
        "third_party/zstd: CMake defines PLANTED for duckdb_zstd, Bazel does not",
    ),
    "a source's properties": (
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            "set_source_files_properties(bit.cpp PROPERTIES COMPILE_OPTIONS -O0)",
        ),
        "src/common/types/CMakeLists.txt sets a source's properties "
        "(set_source_files_properties), which Bazel does not follow",
    ),
    "the else of a compound condition": (
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            "if(NOT CLANG_TIDY AND FORCE_QUERY_LOG)\nelse()\n"
            "  target_compile_definitions(duckdb_common_types PRIVATE PLANTED)\n"
            "endif()",
        ),
        "src/common/types: CMake defines PLANTED, Bazel does not",
    ),
    "an extension": (
        lambda root: _append(
            root, "extension/extension_config.cmake", "duckdb_extension_load(planted)"
        ),
        "extension planted: CMake builds it",
    ),
}


@pytest.mark.parametrize("case", sorted(PLANTED))
def test_a_planted_difference_is_named(tmp_path: Path, case: str) -> None:
    """A source, group kind, define, flag, library or extension is named."""
    plant, *lines = PLANTED[case]
    before, after = _planted(tmp_path, plant)
    new = [found for found in after if found not in before]
    assert len(new) == len(lines), "\n".join(new)
    for line in lines:
        assert any(line in found for found in new), "\n".join(new)


def test_a_folders_define_reaches_its_subfolders(tmp_path: Path) -> None:
    """add_definitions in src/main/ is named for src/main/ and each folder below."""
    before, after = _planted(
        tmp_path,
        lambda root: _prepend(
            root, "src/main/CMakeLists.txt", "add_definitions(-DPLANTED)"
        ),
    )
    new = [found for found in after if found not in before]
    assert new, "nothing named"
    assert all(
        found.endswith(": CMake defines PLANTED, Bazel does not") for found in new
    ), "\n".join(new)
    folders = {found.split(":", 1)[0] for found in new}
    assert {
        "src/main",
        "src/main/http",
        "src/main/extension",
        "src/main/capi/v1",
    } <= folders


@pytest.mark.parametrize(
    "path",
    ["src/common/types/CMakeLists.txt", "scripts/architecture_flags.cmake"],
)
def test_a_missing_file_is_named(tmp_path: Path, path: str) -> None:
    """A CMake file the check reads and cannot find is named, with a Fix: line."""
    _, after = _planted(tmp_path, lambda root: _remove(root, path))
    named = [found for found in after if path in found and "is missing" in found]
    assert len(named) == 1, "\n".join(after)
    assert "\nFix: " in named[0]


# Each case: what it plants in the allocator's folder, whose sources
# CMake chooses by place (jemalloc's on Linux), and the line that names it.
CHOSEN = {
    "a new source of one place": (
        lambda root: _edit(
            root,
            "src/common/allocator/CMakeLists.txt",
            "allocator_jemalloc.cpp)",
            "allocator_jemalloc.cpp\n                    allocator_planted.cpp)",
        ),
        "src/common/allocator/allocator_planted.cpp is chosen by place in CMake "
        "(if JEMALLOC_ENABLED), in no target",
    ),
    "a source of every place made one place's": (
        lambda root: _edit(
            root,
            "src/common/allocator/CMakeLists.txt",
            "OBJECT allocator.cpp\n                    allocator_standard.cpp)",
            "OBJECT allocator_standard.cpp)",
        ),
        "src/common/allocator/allocator.cpp is chosen by place in CMake "
        "(if JEMALLOC_ENABLED), and Bazel compiles it on every place",
    ),
}


@pytest.mark.parametrize("case", sorted(CHOSEN))
def test_a_platform_chosen_source_is_named(tmp_path: Path, case: str) -> None:
    """A source CMake chooses by place, and Bazel does not, is named."""
    plant, line = CHOSEN[case]
    before, after = _planted(tmp_path, plant)
    new = [found for found in after if found not in before]
    assert new == [line], "\n".join(new)


# Each case: a source a place chooses where Bazel's lists are every place's
# (a third-party library of src/, an extension's sources outside its folder,
# duckdb-python's objects), and the line that names it.
CHOSEN_EVERYWHERE = {
    "a third-party library's": (
        lambda root: _edit(
            root,
            "third_party/fmt/CMakeLists.txt",
            "add_library(duckdb_fmt STATIC format.cc)",
            "set(FMT_SOURCES format.cc)\n"
            "if(WIN32)\n"
            "  list(APPEND FMT_SOURCES planted.cc)\n"
            "endif()\n"
            "add_library(duckdb_fmt STATIC ${FMT_SOURCES})",
        ),
        "third_party/fmt/planted.cc is chosen by place in CMake (if WIN32); "
        "Bazel's lists here are every place's",
    ),
    "an extension's third-party source": (
        lambda root: _edit(
            root,
            "extension/parquet/CMakeLists.txt",
            "build_extension_library(parquet ${PARQUET_EXTENSION_FILES})",
            "if(JEMALLOC_ENABLED)\n"
            "  list(APPEND PARQUET_EXTENSION_FILES\n"
            "       ../../third_party/snappy/planted.cc)\n"
            "endif()\n"
            "build_extension_library(parquet ${PARQUET_EXTENSION_FILES})",
        ),
        "third_party/snappy/planted.cc is chosen by place in CMake "
        "(if JEMALLOC_ENABLED); Bazel's lists here are every place's",
    ),
    "a duckdb-python object": (
        lambda root: _edit(
            root,
            "../../src/CMakeLists.txt",
            "add_library(\n  python_src OBJECT\n  dataframe.cpp",
            "set(PLANTED_SOURCES)\n"
            "if(WIN32)\n"
            "  set(PLANTED_SOURCES planted.cpp)\n"
            "endif()\n"
            "add_library(\n  python_src OBJECT\n  ${PLANTED_SOURCES}\n  dataframe.cpp",
        ),
        "src/planted.cpp is chosen by place in CMake (if WIN32); "
        "Bazel's lists here are every place's",
    ),
}


@pytest.mark.parametrize("case", sorted(CHOSEN_EVERYWHERE))
def test_a_place_chosen_source_of_every_place_lists_is_named(
    tmp_path: Path, case: str
) -> None:
    """A source a place chooses, in a list Bazel builds on every place, is named."""
    plant, line = CHOSEN_EVERYWHERE[case]
    before, after = _planted(tmp_path, plant)
    new = [found for found in after if found not in before]
    assert new == [line], "\n".join(new)


def test_a_source_under_an_unknown_condition_is_named(tmp_path: Path) -> None:
    """A group under a condition the check does not know is named, once."""
    before, after = _planted(
        tmp_path,
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            "if(ZOS)\n"
            "  add_library_unity(duckdb_common_types_zos OBJECT planted.cpp)\n"
            "endif()",
        ),
    )
    new = [found for found in after if found not in before]
    assert len(new) == 1, "\n".join(new)
    assert "if(ZOS)" in new[0]
    assert "src/common/types" in new[0]
