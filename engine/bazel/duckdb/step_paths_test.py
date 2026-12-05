"""Hold DuckDB's step to what Bazel declares.

The step's paths test (//engine/bazel/duckdb:step_paths_test). The step runs
outside Bazel's sandbox, so nothing stops it reading what it does not
declare: this test reads its own records (CMake's cache and compile
database) and fails on any path outside the places it may read (`allowed`):
Bazel's repositories and the execution root's declared folders, Bazel's
repository cache
(where the output base's external repositories really are), the locked
tools, the toolchain's Xcode on macOS, and the system's few tools it names,
each by name (step_records.py reads every path, by its shape). A few places
are named on their own (`forbidden`) for a clearer message. It also fails
when Python, numpy, nanobind, the compiler or the archiver is not the one
Bazel gave it (docs/specs/bazel.md §6.5): Xcode's archiver and linker on
macOS, the locked LLVM's on Linux (@sq_build_tools' links).

    step_paths_test.py <compile_commands.json> <CMakeCache.txt> <pins.cmake> <cc>

`pins.cmake` is engine/cmake's, whose real path names the checkout; `cc` is the
toolchain's C compiler, as Bazel names it ($(CC)).
"""

import json
import os
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import (
    DUCKDB_SYSTEM_TOOLS,
    allowed,
    cache,
    compiler_failures,
    developer,
    forbidden,
    output_base,
    path_failures,
    tool_failures,
)

UNDER_OUTPUT_BASE = (
    "Python_EXECUTABLE",
    "Python3_EXECUTABLE",
    "Python_INCLUDE_DIR",
    "Python_NumPy_INCLUDE_DIR",
    "nanobind_ROOT",
)
"""The cache entries that must name Bazel's own files."""


def main(argv: list[str]) -> int:
    """Return 0 when every property holds; print each that does not."""
    database, cache_file = Path(argv[1]), Path(argv[2])
    checkout = Path(os.path.realpath(argv[3])).parents[2]
    compiler = argv[4]
    base = output_base(cache_file)
    texts = {
        "compile_commands.json": database.read_text(encoding="utf-8"),
        "CMakeCache.txt": cache_file.read_text(encoding="utf-8"),
    }
    json.loads(texts["compile_commands.json"])
    values = cache(cache_file)
    xcode = None if sys.platform.startswith("linux") else developer(values)
    failures = path_failures(
        texts,
        allowed(base, checkout, xcode),
        forbidden(checkout),
        DUCKDB_SYSTEM_TOOLS,
    )
    for name in UNDER_OUTPUT_BASE:
        value = values.get(name, "")
        if not value.startswith(base + "/"):
            failures.append(
                f"{name} is {value or 'not set'}, not under Bazel's output base {base}"
            )
    failures += compiler_failures(values, base, compiler, ("C", "CXX"))
    failures += tool_failures(values, base, xcode)
    for failure in failures[:40]:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            f"{len(failures)} failures in all.\n"
            "Fix: give DuckDB's step each path from Bazel (engine/bazel/duckdb/"
            "step.bzl, step.sh), never one it finds by itself",
            file=sys.stderr,
        )
        return 1
    print(f"Every path of the step's records is Bazel's own or the system's ({base})")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
