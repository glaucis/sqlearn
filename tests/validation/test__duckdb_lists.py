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
    # What differs and fails nothing (the order Bazel gives a group's
    # sources, its names) is told one line each.
    told = _duckdb_lists.information(DUCKDB_ROOT, targets)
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


def test_a_source_under_an_unknown_condition_is_named(tmp_path: Path) -> None:
    """A group under a condition the check does not know is named, once."""
    before, after = _planted(
        tmp_path,
        lambda root: _append(
            root,
            "src/common/types/CMakeLists.txt",
            "if(WIN32)\n"
            "  add_library_unity(duckdb_common_types_windows OBJECT planted.cpp)\n"
            "endif()",
        ),
    )
    new = [found for found in after if found not in before]
    assert len(new) == 1, "\n".join(new)
    assert "if(WIN32)" in new[0]
    assert "src/common/types" in new[0]
