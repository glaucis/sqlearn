"""Hold DuckDB's step to the flags the wheel's CMake build gives each part.

The step's flags test (//engine/bazel/duckdb:step_flags_test), on the step's
own records: DuckDB, duckdb-python and nanobind get CMake's Release defaults
and their own flags, none of ours (docs/specs/bazel.md §6.5), and every
compile goes through the locked ccache with engine/cmake/ccache.cmake's
compiler check, so an object of one compiler never serves another.

    step_flags_test.py <compile_commands.json> <CMakeCache.txt>
"""

import json
import os
import shlex
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import cache

DUCKDB_NEEDS = (
    "-O3",
    "-DNDEBUG",
    "-mmacosx-version-min=27.0",
    "-mcpu=apple-m1",
)
"""What every compile of DuckDB's carries: Release's level, the deployment
target (ADR 0062) and DuckDB's own architecture profile."""

DUCKDB_CXX_NEEDS = ("-std=c++17",)
"""What every C++ compile of DuckDB's carries besides: duckdb-python's standard."""

DUCKDB_PYTHON_NEEDS = (
    *DUCKDB_NEEDS,
    *DUCKDB_CXX_NEEDS,
    "-fPIC",
    "-DDUCKDB_STATIC_BUILD",
    "-DNB_DOMAIN=duckdb",
    "-DPy_LIMITED_API=0x030C0000",
)
"""What every compile of duckdb-python's carries, as the wheel's build gives
each of its 41 (build/cpython-312/compile_commands.json, 2026-12-04): DuckDB's
flags, and its interface's definitions (_duckdb_dependencies)."""

NANOBIND_NEEDS = (
    *DUCKDB_NEEDS,
    *DUCKDB_CXX_NEEDS,
    "-fPIC",
    "-fvisibility=hidden",
    "-fno-strict-aliasing",
    "-fno-stack-protector",
    "-DNB_BUILD",
    "-DNB_COMPACT_ASSERTIONS",
    "-DPy_LIMITED_API=0x030C0000",
)
"""What every compile of nanobind's carries, as the wheel's build gives each
of its 11 (the same file): DuckDB's flags and nanobind's own
(nanobind_build_library)."""

NEVER_EXACT = ("-Wconversion", "-std=c++23", "-ffast-math", "-fstack-protector-strong")
"""Flags of ours (or never anyone's) that no compile of the step may carry."""

NEVER_PREFIX = ("-fsanitize", "-Werror", "-D_FORTIFY_SOURCE")
"""The same, for flags that take a value."""

CXX_SUFFIXES = (".cpp", ".cc", ".cxx")
"""A C++ source; the rest the step compiles is C (the describe files)."""

DUCKDB_OUTPUT = "duckdb-python/duckdb/"
"""Where the step's build writes DuckDB's objects: a unity source, written
into the build folder, is DuckDB's by its object's place."""

LOCKED_CCACHE = "tools/.pixi/envs/default/bin/ccache"
"""The locked ccache, as its real path ends (ADR 0084)."""

COMPILER_CHECK = "CCACHE_COMPILERCHECK=%compiler% --version"
"""engine/cmake/ccache.cmake's check for Xcode's clang: its --version names
the real compiler's build, so another Xcode's objects never serve this one."""

PARTS = {
    "DuckDB's unity sources": lambda f, o: (
        o.startswith(DUCKDB_OUTPUT + "src/") and "/ub_" in f
    ),
    "core_functions": lambda f, o: o.startswith(
        DUCKDB_OUTPUT + "extension/core_functions/"
    ),
    "json": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/json/"),
    "parquet": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/parquet/"),
    "icu": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/icu/"),
    "nanobind": lambda f, o: "/nanobind/src/" in f,
    "duckdb-python's objects": lambda f, o: "/CMakeFiles/python_" in o,
}
"""What the compile database must hold, each by its compiles' file and object:
CMake leaves the submodules' targets out of it when
CMAKE_EXPORT_COMPILE_COMMANDS is set too late (CMakeLists.txt), and a check
of what is absent passes on nothing."""


def output(entry: dict) -> str:
    """Return a compile's object, relative to its build folder."""
    return os.path.relpath(entry.get("output", ""), entry["directory"])


def arguments(entry: dict) -> list[str]:
    """Return a compile's arguments, the compiler first."""
    if "arguments" in entry:
        return list(entry["arguments"])
    return shlex.split(entry["command"])


def is_duckdb(entry: dict) -> bool:
    """Return whether a compile is of DuckDB's tree."""
    return "/external/duckdb/" in entry["file"] or output(entry).startswith(
        DUCKDB_OUTPUT
    )


def needs(entry: dict) -> tuple[str, ...] | None:
    """Return the flags a compile must carry, or None for one of no part held."""
    name = entry["file"]
    if PARTS["nanobind"](name, output(entry)):
        return NANOBIND_NEEDS
    if PARTS["duckdb-python's objects"](name, output(entry)):
        return DUCKDB_PYTHON_NEEDS
    if is_duckdb(entry):
        if name.endswith(CXX_SUFFIXES):
            return DUCKDB_NEEDS + DUCKDB_CXX_NEEDS
        return DUCKDB_NEEDS
    return None


def flag_failures(entries: list[dict]) -> list[str]:
    """Return what the compiles carry that they must not, or lack."""
    failures = []
    duckdb = 0
    for entry in entries:
        args = arguments(entry)
        name = entry["file"]
        for flag in args:
            if flag in NEVER_EXACT or flag.startswith(NEVER_PREFIX):
                failures.append(f"{name} is compiled with {flag}")
        for word in ("/engine/extension/", "/engine/src/"):
            if word in name or any(word in a for a in args):
                failures.append(
                    f"{name}: the step compiles nothing of sqlearn's ({word})"
                )
        if is_duckdb(entry):
            duckdb += 1
        wanted = needs(entry)
        if wanted is None:
            continue
        failures.extend(
            f"{name} is compiled without {flag}" for flag in wanted if flag not in args
        )
    for part, belongs in PARTS.items():
        if not any(belongs(e["file"], output(e)) for e in entries):
            failures.append(f"the compile database holds no compile of {part}")
    if duckdb == 0:
        failures.append("no compile of DuckDB's is in the compile database")
    return failures


def launcher_failures(entries: list[dict], values: dict[str, str]) -> list[str]:
    """Return how a compile could miss the locked ccache or its compiler check."""
    failures = []
    ccache = values.get("SQ_CCACHE", "")
    if not Path(ccache).resolve().as_posix().endswith(LOCKED_CCACHE):
        failures.append(f"the step's ccache is {ccache or 'none'}, not the locked one")
    compilers = {}
    for language in ("C", "CXX"):
        launcher = values.get(f"CMAKE_{language}_COMPILER_LAUNCHER", "").split(";")
        if COMPILER_CHECK not in launcher:
            failures.append(
                f"{language}'s launcher does not set {COMPILER_CHECK}: {launcher}"
            )
        if not launcher or launcher[-1] != ccache:
            failures.append(
                f"{language}'s launcher does not end with the locked ccache: {launcher}"
            )
        compilers[language] = values.get(f"CMAKE_{language}_COMPILER", "")
    for entry in entries:
        first = arguments(entry)[0]
        if first not in compilers.values():
            failures.append(
                f"{entry['file']} is compiled by {first}, "
                "not a compiler the launcher runs"
            )
    return failures


def main(argv: list[str]) -> int:
    """Return 0 when every property holds; print each that does not."""
    entries = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    values = cache(Path(argv[2]))
    failures = flag_failures(entries) + launcher_failures(entries, values)
    for failure in failures[:40]:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            f"{len(failures)} failures in all.\n"
            "Fix: give DuckDB's step no flag of ours (engine/bazel/duckdb/"
            "CMakeLists.txt, step.sh), and its compiles the locked ccache "
            "(sq_ccache, engine/cmake/ccache.cmake)",
            file=sys.stderr,
        )
        return 1
    count = sum(1 for e in entries if is_duckdb(e))
    print(  # noqa: T201
        f"{len(entries)} compiles, {count} of DuckDB's, "
        "each as the wheel's build gives it"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
