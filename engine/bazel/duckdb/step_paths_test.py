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
import pwd
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import cache, path_failures

UNDER_OUTPUT_BASE = (
    "Python_EXECUTABLE",
    "Python3_EXECUTABLE",
    "Python_INCLUDE_DIR",
    "Python_NumPy_INCLUDE_DIR",
    "nanobind_ROOT",
)
"""The cache entries that must name Bazel's own files."""

TOOLCHAIN_TOOLS = ("CMAKE_AR", "CMAKE_RANLIB", "CMAKE_LINKER")
"""The cache entries that must be the toolchain's Xcode's own tools on macOS,
not xcrun's shims, which follow xcode-select's Xcode."""

LINUX_TOOLS = {
    "CMAKE_AR": "llvm-ar",
    "CMAKE_RANLIB": "llvm-ranlib",
    "CMAKE_LINKER": "ld.lld",
}
"""The same entries on Linux, each the locked LLVM's tool as @sq_build_tools
links it under Bazel's output base, never the system's."""


def home() -> Path:
    """Return the user's home folder, from the system, not HOME (a test's own)."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def output_base(record: Path) -> str:
    """Return Bazel's output base, from where a record of the step really is."""
    real = os.path.realpath(record)
    base, found, _ = real.partition("/execroot/")
    if not found:
        raise ValueError(f"{real} is not under an execution root")
    return base


def developer(values: dict[str, str]) -> str:
    """Return the toolchain's developer folder, the SDK's path before Platforms/."""
    sdk = values.get("CMAKE_OSX_SYSROOT", "")
    folder, found, _ = sdk.partition("/Platforms/")
    if not found:
        raise ValueError(f"CMAKE_OSX_SYSROOT is {sdk or 'not set'}, no Xcode's SDK")
    return folder


def forbidden(checkout: Path) -> dict[str, str]:
    """Return places the step must not read, each by what it is."""
    user = home()
    return {
        "a .venv": "/.venv",
        "Homebrew": "/opt/homebrew",
        "/usr/local": "/usr/local",
        "the checkout's build/": f"{checkout}/build/",
        "the checkout's engine/build/": f"{checkout}/engine/build/",
        "uv's cache": f"{user}/.cache/uv",
        "uv's cache (macOS)": f"{user}/Library/Caches/uv",
        "uv's own Pythons": f"{user}/.local/share/uv",
    }


def allowed(base: str, checkout: Path, xcode: str | None) -> tuple[str, ...]:
    """Return the folders the step may read, each ending with /.

    Of Bazel's output base, its repositories and its execution root alone,
    never the whole base; of the root, the reader takes only the folders the
    step declares (step_records.THROUGH_EXECUTION_ROOT). The toolchain's
    Xcode on macOS; on Linux none, the system root being the lock's, under
    tools/.pixi.
    """
    places = (
        f"{base}/external/",
        f"{base}/execroot/",
        f"{home()}/.cache/sqlearn/bazel-repository-cache/contents/",
        f"{checkout}/tools/.pixi/",
    )
    return (*places, f"{xcode}/") if xcode else places


def tool_failures(values: dict[str, str], base: str, xcode: str | None) -> list[str]:
    """Return each archiver or linker of the cache that is not the toolchain's."""
    failures = []
    if xcode:
        for name in TOOLCHAIN_TOOLS:
            value = values.get(name, "")
            if not value.startswith(xcode + "/"):
                failures.append(
                    f"{name} is {value or 'not set'}, "
                    f"not a tool of the toolchain's Xcode {xcode}"
                )
        return failures
    for name, tool in LINUX_TOOLS.items():
        value = values.get(name, "")
        if not (value.startswith(base + "/") and value.endswith("/bin/" + tool)):
            failures.append(
                f"{name} is {value or 'not set'}, not the locked {tool} "
                f"under Bazel's output base {base}"
            )
    return failures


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
    failures = path_failures(texts, allowed(base, checkout, xcode), forbidden(checkout))
    for name in UNDER_OUTPUT_BASE:
        value = values.get(name, "")
        if not value.startswith(base + "/"):
            failures.append(
                f"{name} is {value or 'not set'}, not under Bazel's output base {base}"
            )
    wanted = {
        "CMAKE_C_COMPILER": compiler,
        "CMAKE_CXX_COMPILER": f"{compiler}++",
    }
    for name, tool in wanted.items():
        value = values.get(name, "")
        if not (value.startswith(base + "/") and value.endswith("/" + tool)):
            failures.append(
                f"{name} is {value or 'not set'}, not the toolchain's {tool}"
            )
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
