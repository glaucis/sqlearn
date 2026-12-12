"""Hold openblas_records_test's reading of paths to made-up records.

The step's records cannot be planted cheaply (each plant reruns OpenBLAS's
step), so the reader of paths is tested here on made-up cache lines: each
place outside what the step may read is refused, in every shape a value of
CMake's cache gives it (a whole argument, glued to a flag, a flag the reader
does not know with a path glued to it, after a flag, a definition's value, a
relative path that escapes, a list), the system's named tools are taken only
as whole paths, a path through the execution root only under the folders
the step declares, and the shapes of the real records are taken.

    records_cases_test.py
"""

import sys

from engine.bazel.blas.step_records import OPENBLAS_SYSTEM_TOOLS, path_failures

BASE = "/Users/x/sqlearn_cache/bazel/0123"
"""A made-up output base."""

BUILD = f"{BASE}/execroot/_main/bazel-out/cfg/_sq_openblas_step"
"""A made-up build folder of the step, under the execution root."""

PLACES = (f"{BASE}/",)
"""The made-up places the step may read."""

GOOD = (
    "-O2 -DNDEBUG -fPIC",
    f"-I{BASE}/execroot/_main/external/openblas/include",
    f"-isystem {BASE}/external/openblas/lapack-netlib",
    f"-I{BASE}/execroot/_main/bazel-out/cfg/bin/x",
    f"-include {BASE}/execroot/_main/engine/cmake/pins.cmake",
    "-o CMakeFiles/x.dir/x.c.o",
)
"""Shapes the real records hold, each one value of a cache's flags."""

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
    "a cache list": f"{BASE}/a;/usr/local/lib",
}
"""Each a place outside PLACES, in one shape of a cache's value."""


def cache(value: str) -> str:
    """Return a cache of its folder and one entry of flags, `value`."""
    return f"CMAKE_CACHEFILE_DIR:INTERNAL={BUILD}\nCMAKE_C_FLAGS:STRING={value}\n"


def refused(text: str) -> list[str]:
    """Return the failures path_failures gives the made-up cache `text`."""
    return path_failures({"CMakeCache.txt": text}, PLACES, {}, OPENBLAS_SYSTEM_TOOLS)


def main() -> int:
    """Return 0 when every case holds; print each that does not."""
    failures = []
    for value in GOOD:
        if found := refused(cache(value)):
            failures.append(f"refused a real shape {value!r}: {found}")
    for what, value in BAD.items():
        if not refused(cache(value)):
            failures.append(f"took {what}: {value!r}")
    good_cache = (
        f"CMAKE_CACHEFILE_DIR:INTERNAL={BUILD}\n"
        "CMAKE_BUILD_TYPE:STRING=Release\n"
        "GIT_EXECUTABLE:FILEPATH=/usr/bin/git\n"
        "CMAKE_INSTALL_OLDINCLUDEDIR:PATH=/usr/include\n"
        "ProcessorCount_cmd_nproc:FILEPATH=/usr/bin/nproc\n"
        "ProcessorCount_cmd_sysctl:FILEPATH=/usr/sbin/sysctl\n"
    )
    if found := refused(good_cache):
        failures.append(f"refused a real cache: {found}")
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: read every path of the cache's values "
            "(engine/bazel/blas/step_records.py)",
            file=sys.stderr,
        )
        return 1
    print(f"{len(GOOD)} real shapes taken, {len(BAD)} places refused")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
