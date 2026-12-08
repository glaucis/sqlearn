"""Hold OpenBLAS's step to its arguments.

The step's records test (//engine/bazel/blas:openblas_records_test), on the
CMake cache the step hands over: each argument of ARGUMENTS, step.sh's
list, is there with its value, the TARGET of this place among them (its
common code for the oldest processor of the architecture, never the
runner's), the pin as SQ_OPENBLAS_COMMIT, and no compiler launcher: no test
of the library reads which processor OpenBLAS was built for, so this one
does.

The step runs outside Bazel's sandbox, as DuckDB's does, so the same reads
hold it (engine/bazel/duckdb/step_records.py, as step_paths_test uses them):
every path its cache names is under a place it may read, or a system tool
of its own list (OPENBLAS_SYSTEM_TOOLS: DuckDB's and ProcessorCount's two,
which its configure alone reads), and its compiler,
archiver, index and linker are the toolchain's and the lock's under Bazel's
output base, never the system's.

    openblas_records_test.py <CMakeCache.txt> <pins.cmake> <cc> <TARGET>

`cc` is the toolchain's C compiler, as Bazel names it ($(CC)); `pins.cmake`
is engine/cmake's, whose real path names the checkout.
"""

import os
import re
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import (
    OPENBLAS_SYSTEM_TOOLS,
    allowed,
    cache,
    compiler_failures,
    forbidden,
    output_base,
    path_failures,
    tool_failures,
)

ARGUMENTS = {
    "CMAKE_BUILD_TYPE": "Release",
    "CMAKE_POSITION_INDEPENDENT_CODE": "ON",
    "BUILD_STATIC_LIBS": "ON",
    "BUILD_SHARED_LIBS": "OFF",
    "DYNAMIC_ARCH": "ON",
    "USE_THREAD": "0",
    "USE_LOCKING": "ON",
    "NUM_THREADS": "256",
    "USE_OPENMP": "0",
    "NOFORTRAN": "1",
    "C_LAPACK": "ON",
    "BUILD_WITHOUT_LAPACKE": "ON",
    "BUILD_LAPACK_DEPRECATED": "OFF",
    "BUILD_TESTING": "OFF",
    "BUILD_BENCHMARKS": "OFF",
    "BUILD_DOUBLE": "ON",
}
"""step.sh's arguments with their values, as CMake's ExternalProject gave
them before Bazel, but TARGET, the pin and the tools, which are this
place's."""

NO_LAUNCHER = ("CMAKE_C_COMPILER_LAUNCHER", "CMAKE_ASM_COMPILER_LAUNCHER")
"""No ccache: Bazel caches the step's outputs whole."""

PIN = re.compile(r'^set\(SQ_OPENBLAS_COMMIT "([0-9a-f]{40})"\)$', re.MULTILINE)
"""OpenBLAS's pin in engine/cmake/pins.cmake."""


def failures(values: dict[str, str], pin: str, target: str) -> list[str]:
    """Return each argument of ARGUMENTS the cache does not hold as given."""
    wanted = {**ARGUMENTS, "TARGET": target, "SQ_OPENBLAS_COMMIT": pin}
    found = [
        f"{name} is {values.get(name, 'not set')}, not {value}"
        for name, value in wanted.items()
        if values.get(name) != value
    ]
    found += [
        f"{name} is {values[name]}: OpenBLAS's step compiles with no launcher"
        for name in NO_LAUNCHER
        if values.get(name)
    ]
    return found


def place_failures(record: Path, pins: Path, compiler: str) -> list[str]:
    """Return each path or tool of the cache outside what the step may use."""
    base = output_base(record)
    checkout = Path(os.path.realpath(pins)).parents[2]
    values = cache(record)
    texts = {"CMakeCache.txt": record.read_text(encoding="utf-8")}
    return (
        path_failures(
            texts,
            allowed(base, checkout, None),
            forbidden(checkout),
            OPENBLAS_SYSTEM_TOOLS,
        )
        + compiler_failures(values, base, compiler, ("C",))
        + tool_failures(values, base, None)
    )


def main(argv: list[str]) -> int:
    """Return 0 when the cache holds the step's arguments; print each that differs."""
    record, pins = Path(argv[1]), Path(argv[2])
    values = cache(record)
    pinned = PIN.search(pins.read_text(encoding="utf-8"))
    if pinned is None:
        print(f"{pins} names no SQ_OPENBLAS_COMMIT", file=sys.stderr)  # noqa: T201
        return 1
    if len(argv) < 5:
        print(  # noqa: T201
            "No compiler or no TARGET was given for this place.\n"
            "Fix: name both in the test's args (engine/bazel/blas/BUILD.bazel)",
            file=sys.stderr,
        )
        return 1
    found = failures(values, pinned[1], argv[4]) + place_failures(record, pins, argv[3])
    for failure in found:
        print(failure, file=sys.stderr)  # noqa: T201
    if found:
        print(  # noqa: T201
            f"{len(found)} failures in all.\n"
            "Fix: give OpenBLAS's step these arguments (engine/bazel/blas/step.sh), "
            "and each tool and path from Bazel (engine/bazel/blas/step.bzl, "
            "step.sh)",
            file=sys.stderr,
        )
        return 1
    print(  # noqa: T201
        f"OpenBLAS was built with its arguments, TARGET {argv[4]}, "
        "by Bazel's tools alone"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
