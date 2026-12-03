"""The groups' manifest the wheel's build writes at configure.

`sq_groups.json`, in the wheel's build directory, names each C++ group, its
directory, the groups it depends on and what it claims (Python tests,
validation runners, benchmarks), so the checks rerun only what a change to a
group affects.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from validation import _groups

REPO = Path(__file__).resolve().parents[2]
MANIFEST = _groups.installed_build(REPO) / "sq_groups.json"
"""The manifest of the build that made the sqlearn installed here: under
another Python it is the floor's build, which uv reuses (one stable-ABI
wheel), not a build of this Python's own."""


def _libcxx() -> bool:
    """Return whether that build's standard library is libc++.

    CMake's own answer, from its cache (``SQ_STDLIB_IS_LIBCXX``,
    ``engine/cmake/hardening.cmake``): MSVC's build never asks, so has none.
    """
    cache = (MANIFEST.parent / "CMakeCache.txt").read_text()
    return "SQ_STDLIB_IS_LIBCXX:INTERNAL=1" in cache.splitlines()


def _manifest() -> dict[str, Any]:
    """Return the manifest the wheel's build wrote."""
    return json.loads(MANIFEST.read_text())  # type: ignore[no-any-return]


def test_the_manifest_names_every_group() -> None:
    """Each group is listed in definition order, with its dependencies and claims."""
    groups = _manifest()["groups"]
    # The gram group is built where BLAS is, macOS and Linux, and not on
    # Windows until its port resumes (SQ_BLAS, engine/CMakeLists.txt;
    # _groups.BLAS_ONLY).
    gram = [] if sys.platform == "win32" else ["gram"]
    # The linalg group is built where LAPACK is, as gram where BLAS is: macOS
    # and Linux, not Windows until its port resumes (_groups.LAPACK_ONLY).
    linalg = [] if sys.platform == "win32" else ["linalg"]
    assert [g["name"] for g in groups] == ["core", "raw", "crash", *gram, *linalg]
    by_name = {g["name"]: g for g in groups}
    assert by_name["core"]["depends"] == []
    assert by_name["raw"]["depends"] == ["core"]
    assert by_name["crash"]["depends"] == ["core", "raw"]
    if gram:
        assert by_name["gram"]["depends"] == ["core", "raw"]
    if linalg:
        assert by_name["linalg"]["depends"] == ["core", "raw"]
    for group in groups:
        assert group["dir"] == f"engine/src/{group['name']}"
        assert group["python_tests"] == []
        # The gram and linalg groups claim their validation runners.
        runners = {"gram": ["validate_gram"], "linalg": ["validate_linalg"]}
        validation = runners.get(group["name"], [])
        assert group["validation"] == validation
        # The hardening modes are measured where the library is libc++ alone.
        raw_bench = ["buffer", "hardening"] if _libcxx() else ["buffer"]
        # The linalg group claims its variants' program (bench_linalg).
        benches = {"raw": raw_bench, "linalg": ["linalg"]}
        bench = benches.get(group["name"], [])
        assert group["bench"] == bench


def test_every_source_directory_is_a_group_or_shared() -> None:
    """A directory under engine/src is a group's or a shared one, or holds
    another platform's sources alone (the gram and linalg groups on
    Windows)."""
    manifest = _manifest()
    known = {g["dir"] for g in manifest["groups"]} | set(manifest["shared"])
    on_disk = {
        f"engine/src/{p.name}"
        for p in (REPO / "engine" / "src").iterdir()
        if p.is_dir() and not _groups.other_platform(f"engine/src/{p.name}/")
    }
    assert on_disk <= known
    assert manifest["shared"] == ["engine/src/bindings", "engine/extension"]


@pytest.mark.skipif(shutil.which("cmake") is None, reason="cmake is not installed")
def test_a_name_with_a_quote_or_backslash_writes_valid_json(tmp_path: Path) -> None:
    """The manifest's strings are escaped: a quote or a backslash in a name or
    a claimed path leaves it valid JSON, and today's names are unchanged."""
    script = tmp_path / "run.cmake"
    script.write_text(
        f'include("{(REPO / "engine/cmake/groups.cmake").as_posix()}")\n'
        'sq_json_list(plain "tests/src/a" "tests/src/b")\n'
        'sq_json_list(odd [[a\\b]] [[say "hi"]])\n'
        'sq_json_string(name [[x"y\\z]])\n'
        'message(STATUS "plain=${plain}")\n'
        'message(STATUS "odd=${odd}")\n'
        'message(STATUS "name=${name}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=True
    )
    found = dict(
        line.removeprefix("-- ").split("=", 1) for line in done.stdout.splitlines()
    )
    assert found["plain"] == '["tests/src/a", "tests/src/b"]'
    assert json.loads(found["odd"]) == ["a\\b", 'say "hi"']
    assert json.loads(found["name"]) == 'x"y\\z'
