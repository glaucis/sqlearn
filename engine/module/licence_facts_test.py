"""The licence check's facts of the module (//engine/module:licence_facts).

What its compiles read and its link takes, placed as THIRD_PARTY.md's rows
name places, with nothing of Bazel's own folders left in them.

Run with the facts folder as its one argument.
"""

import sys
from pathlib import Path, PurePosixPath

SYSTEM = ("/usr/lib/", "/System/", "/Library/Developer/", "/Applications/Xcode")
"""Where an absolute input of the link may lie: the system's and Xcode's."""


def problems(folder: Path) -> list[str]:
    """Return what is wrong with the facts in `folder`, one line each."""
    compiled = (folder / "compiled.txt").read_text(encoding="utf-8").splitlines()
    link = (folder / "link.txt").read_text(encoding="utf-8").splitlines()
    found = []
    if "engine/src/core/parse_version.cpp" not in compiled:
        found.append("compiled.txt does not name engine/src/core/parse_version.cpp")
    if not any(
        p.startswith("engine/duckdb-python/external/duckdb/src/") for p in compiled
    ):
        found.append("compiled.txt names no file of DuckDB's src")
    # Places DuckDB's compiles alone give, now Bazel's (part 5 of the build
    # loop): a unity wrapper of src/'s, generated for duckdb-python's
    # repository and so placed in the build, and a source of a library
    # DuckDB compiles, never a header duckdb_headers gives too. Nothing of
    # DuckDB's CMake step's build.
    if not any(
        p.startswith("<build>/engine/duckdb-python/duckdb_core_")
        and PurePosixPath(p).name.startswith("ub_")
        for p in compiled
    ):
        found.append("compiled.txt names no unity wrapper of DuckDB's src")
    if not any(
        p.startswith("engine/duckdb-python/external/duckdb/third_party/brotli/")
        and p.endswith(".cpp")
        for p in compiled
    ):
        found.append("compiled.txt names no source of Brotli, which parquet compiles")
    if not any(p.startswith("engine/duckdb-python/src/") for p in compiled):
        found.append("compiled.txt names no source of duckdb-python's own")
    for place in compiled:
        if place.startswith("<build>/duckdb-python/"):
            found.append(f"compiled.txt holds a place of DuckDB's CMake step: {place}")
    # A header is placed as a source is, whatever folder it is read through.
    if "engine/third_party/cpptrace/include/cpptrace/cpptrace.hpp" not in compiled:
        found.append("compiled.txt names no header of cpptrace's, file by file")
    if not any("/site-packages/nanobind/src/" in p for p in compiled):
        found.append("compiled.txt names no file of nanobind's src")
    if compiled != sorted(set(compiled)):
        found.append("compiled.txt is not sorted, each place once")
    for place in compiled:
        if "bazel-out/" in place or place.startswith(
            ("external/", "<build>/external/")
        ):
            found.append(f"compiled.txt holds Bazel's own folder: {place}")
    if not link:
        found.append("link.txt names no input")
    for line in link:
        path = line.split(" ", 1)[-1] if line.startswith("-framework ") else line
        if path.startswith("/") and not path.startswith(SYSTEM):
            found.append(
                f"link.txt holds an absolute path outside the system's: {line}"
            )
        if "bazel-out/" in line:
            found.append(f"link.txt holds Bazel's own folder: {line}")
    return found


def main(argv: list[str]) -> int:
    """Print each problem of the facts folder `argv[0]`; 1 when there is one."""
    found = problems(Path(argv[0]))
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
