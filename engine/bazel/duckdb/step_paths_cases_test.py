"""Hold step_paths_test's reading of paths to made-up records.

The step's records cannot be planted cheaply (each plant reruns DuckDB's
step), so the reader of paths is tested here on made-up compile entries and
cache lines: each place outside what the step may read is refused, in every
shape a compile line gives it (a whole argument, glued to a flag, a flag the
reader does not know with a path glued to it, after a flag, a definition's
value, a relative path that escapes), the system's named tools are taken
only as whole paths and only in the records of the step whose list names
them, a path through the execution root only under the
folders the step declares, and the shapes of the real records are taken.

    step_paths_cases_test.py
"""

import json
import sys

from engine.bazel.duckdb.step_records import (
    DUCKDB_SYSTEM_TOOLS,
    OPENBLAS_SYSTEM_TOOLS,
    path_failures,
)

BASE = "/Users/x/.cache/sqlearn/bazel/0123"
"""A made-up output base."""

BUILD = f"{BASE}/execroot/_main/bazel-out/cfg/_sq_duckdb_step/engine/bazel/duckdb/step"
"""A made-up build folder of the step, under the execution root."""

XCODE = "/Applications/Xcode.app/Contents/Developer"
"""A made-up developer folder of the toolchain."""

PLACES = (f"{BASE}/", f"{XCODE}/")
"""The made-up places the step may read."""

GOOD = (
    "-O3 -DNDEBUG -std=c++17 -arch arm64",
    f"-I{BASE}/execroot/_main/external/duckdb_python/external/duckdb/src/include",
    f"-isystem {BASE}/external/nanobind/include",
    f"-isysroot {XCODE}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk",
    '-DDUCKDB_BUILD_DIRECTORY=\\"' + BUILD + '\\"',
    "-DDUCKDB_MAJOR_VERSION=2 -mmacosx-version-min=27.0",
    "-o duckdb-python/src/CMakeFiles/python_src.dir/x.cpp.o",
    f"-I{BASE}/execroot/_main/external/duckdb_python/src/include",
    f"-include {BASE}/execroot/_main/engine/bazel/duckdb/x.h",
    f"-I{BASE}/execroot/_main/bazel-out/cfg/bin/x",
)
"""Shapes the real records hold, each one compile's extra arguments."""

BAD = {
    "a glued include": "-I/usr/local/include",
    "a glued library folder": "-L/opt/homebrew/lib",
    "a place no list names": "-I/some/new/place",
    "a flag and its path apart": "-isystem /Users/x/.venv/include",
    "a definition's value": (
        "-DPython_INCLUDE_DIR=/Users/x/.local/share/uv/python/include"
    ),
    "a relative path that escapes": "-I../../../../../../../../../../../Users/x/y",
    "a framework folder": "-F/Library/Frameworks",
    "a forced include": "-include/tmp/x.h",
    "a response file": "@/some/new/place/args.rsp",
    "a glued -B": "-B/some/new/place",
    "a glued -working-directory": "-working-directory/some/new/place",
    "a glued -cxx-isystem": "-cxx-isystem/some/new/place",
    "a response file given the linker": "-Wl,@/some/new/place/args",
    "a variable's value": "NAME=/some/new/place",
    "the system's headers, glued": "-I/usr/include",
    "a named tool as a folder": "-I/usr/bin/git",
    "the checkout through the execution root": (
        f"-include {BASE}/execroot/_main/engine/build/x.h"
    ),
    "an undeclared engine/ folder through the execution root": (
        f"-I{BASE}/execroot/_main/engine/src"
    ),
}
"""Each a place outside PLACES, in one shape of a compile's arguments."""


def database(extra: str, file: str = f"{BUILD}/ub_x.cpp") -> str:
    """Return a compile database of one entry, with `extra` arguments."""
    return json.dumps(
        [
            {
                "directory": BUILD,
                "command": f"{XCODE}/clang++ {extra} -c {file}",
                "file": file,
                "output": f"{BUILD}/x.o",
            }
        ]
    )


def refused(
    texts: dict[str, str], system_tools: dict[str, str] = DUCKDB_SYSTEM_TOOLS
) -> list[str]:
    """Return the failures path_failures gives the made-up records of a step.

    DuckDB's step's by default; `system_tools` names another step's list.
    """
    return path_failures(texts, PLACES, {}, system_tools)


def main() -> int:
    """Return 0 when every case holds; print each that does not."""
    failures = []
    for extra in GOOD:
        if found := refused({"compile_commands.json": database(extra)}):
            failures.append(f"refused a real shape {extra!r}: {found}")
    for what, extra in BAD.items():
        if not refused({"compile_commands.json": database(extra)}):
            failures.append(f"took {what}: {extra!r}")
    if not refused({"compile_commands.json": database("", file="/Users/x/y.cpp")}):
        failures.append("took a file outside the places")
    cache_bad = {
        "a cache list": "SOME_DIRS:STRING=" + BASE + "/a;/usr/local/lib",
        "a cache path": "Python_NumPy_INCLUDE_DIR:PATH=/Users/x/elsewhere/include",
    }
    for what, line in cache_bad.items():
        if not refused({"CMakeCache.txt": line + "\n"}):
            failures.append(f"took {what}: {line!r}")
    good_cache = (
        f"CMAKE_AR:FILEPATH={XCODE}/Toolchains/usr/bin/ar\n"
        "CMAKE_BUILD_TYPE:STRING=Release\n"
        "GIT_EXECUTABLE:FILEPATH=/usr/bin/git\n"
        "CMAKE_INSTALL_OLDINCLUDEDIR:PATH=/usr/include\n"
    )
    if found := refused({"CMakeCache.txt": good_cache}):
        failures.append(f"refused a real cache: {found}")
    # ProcessorCount's tools: OpenBLAS's configure reads them, DuckDB's
    # step never does, so its records may not name them.
    for tool in ("/usr/bin/nproc", "/usr/sbin/sysctl"):
        line = f"ProcessorCount_cmd_x:FILEPATH={tool}\n"
        if not refused({"CMakeCache.txt": line}):
            failures.append(f"took {tool} in DuckDB's step's records")
        if found := refused({"CMakeCache.txt": line}, OPENBLAS_SYSTEM_TOOLS):
            failures.append(f"refused {tool} in OpenBLAS's step's records: {found}")
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: read every path of a compile's arguments and the cache's values "
            "(engine/bazel/duckdb/step_records.py)",
            file=sys.stderr,
        )
        return 1
    print(f"{len(GOOD)} real shapes taken, {len(BAD) + 5} places refused")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
