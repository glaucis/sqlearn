"""Hold OpenBLAS's step to engine/cmake/blas.cmake's arguments.

The step's records test (//engine/bazel/blas:openblas_records_test), on the
CMake cache the step hands over: each argument blas.cmake gives OpenBLAS's
CMake is there with its value, the TARGET of this place among them (its
common code for the oldest processor of the architecture, never the
runner's), the pin as SQ_OPENBLAS_COMMIT, and no compiler launcher: no test
of the library reads which processor OpenBLAS was built for, so this one
does.

    openblas_records_test.py <CMakeCache.txt> <pins.cmake> <TARGET>
"""

import re
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import cache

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
"""blas.cmake's arguments with their values, but TARGET, the pin and the
tools, which are this place's."""

NO_LAUNCHER = ("CMAKE_C_COMPILER_LAUNCHER", "CMAKE_ASM_COMPILER_LAUNCHER")
"""No ccache: Bazel caches the step's outputs whole."""

PIN = re.compile(r'^set\(SQ_OPENBLAS_COMMIT "([0-9a-f]{40})"\)$', re.MULTILINE)
"""OpenBLAS's pin in engine/cmake/pins.cmake."""


def failures(values: dict[str, str], pin: str, target: str) -> list[str]:
    """Return each argument of blas.cmake the cache does not hold as given."""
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


def main(argv: list[str]) -> int:
    """Return 0 when the cache holds blas.cmake's arguments; print each that differs."""
    values = cache(Path(argv[1]))
    pinned = PIN.search(Path(argv[2]).read_text(encoding="utf-8"))
    if pinned is None:
        print(f"{argv[2]} names no SQ_OPENBLAS_COMMIT", file=sys.stderr)  # noqa: T201
        return 1
    if len(argv) < 4:
        print(  # noqa: T201
            "No TARGET was given for this place.\n"
            "Fix: name it in the test's args (engine/bazel/blas/BUILD.bazel)",
            file=sys.stderr,
        )
        return 1
    found = failures(values, pinned[1], argv[3])
    for failure in found:
        print(failure, file=sys.stderr)  # noqa: T201
    if found:
        print(  # noqa: T201
            f"{len(found)} failures in all.\n"
            "Fix: give OpenBLAS's step engine/cmake/blas.cmake's arguments "
            "(engine/bazel/blas/step.sh)",
            file=sys.stderr,
        )
        return 1
    print(f"OpenBLAS was built with blas.cmake's arguments, TARGET {argv[3]}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
