"""Hold DuckDB and its SQL test runner to no path of the machine.

runner_paths_test (engine/bazel/duckdb/tests/BUILD.bazel): no action under
the SQL tests' program, DuckDB's and its runner's compiles and links among
them, names the checkout or the cache root in its command line or in the
text it writes, and the program holds neither: so their objects are the same
in every checkout and worktree, and Bazel's caches serve them all (part 5 of
the build loop). DuckDB's CMake compiled its root and build folders into the
runner (DUCKDB_ROOT_DIRECTORY, DUCKDB_BUILD_DIRECTORY) as absolute paths;
Bazel gives them as relative ones.

    runner_paths_test.py <lines.jsonl> <program> <pins.cmake>

`lines.jsonl` is sq_action_lines' (action_lines.bzl), `program` the runner,
`pins.cmake` engine/cmake's, whose real path names the checkout. The cache
root is the output base's grandparent (tools/bazel_cache_rc.sh: <root>/bazel
holds the output base), and the output base is where the program really is.
"""

import json
import os
import sys
from pathlib import Path


def places(program: Path, pins: Path) -> "dict[str, str] | str":
    """Return the machine's places no action may name, each by what it is.

    Returns
    -------
    dict[str, str] | str
        The places, or the failure, with its Fix: line, when the program is
        not under Bazel's execution root, so the cache root is not known.
    """
    checkout = Path(os.path.realpath(pins)).parents[2]
    real = os.path.realpath(program)
    base, found, _ = real.partition("/execroot/")
    if not found:
        return (
            f"{real} is not under an execution root, so the cache root is not "
            "known.\nFix: give the runner Bazel builds, "
            "$(rootpath :runner_release), as runner_paths_test's BUILD.bazel does"
        )
    return {
        "the checkout": str(checkout),
        "the cache root": str(Path(base).parent.parent),
    }


def line_failures(lines: list[str], named: dict[str, str]) -> list[str]:
    """Return one failure an action whose line or text names a place."""
    failures = []
    for text in lines:
        if not text.strip():
            continue
        action = json.loads(text)
        words = [*(action["argv"] or []), action["content"] or ""]
        for what, place in named.items():
            hits = [word for word in words if place in word]
            if hits:
                failures.append(
                    f"{action['mnemonic']} of {action['owner']} names {what} "
                    f"({place}): {hits[0][:300]}"
                )
    return failures


def program_failures(program: Path, named: dict[str, str]) -> list[str]:
    """Return one failure a place the program holds as text."""
    data = program.read_bytes()
    return [
        f"{program.name} holds {what} ({place}) as text"
        for what, place in named.items()
        if place.encode() in data
    ]


def main(argv: list[str]) -> int:
    """Return 0 when nothing names a place of the machine; print each that does."""
    if len(argv) != 4:
        print(  # noqa: T201
            f"runner_paths_test.py: wants <lines.jsonl> <program> <pins.cmake>, "
            f"given {len(argv) - 1}.\nFix: run it as //engine/bazel/duckdb/tests:"
            "runner_paths_test",
            file=sys.stderr,
        )
        return 2
    lines_file, program, pins = Path(argv[1]), Path(argv[2]), Path(argv[3])
    named = places(program, pins)
    if isinstance(named, str):
        print(named, file=sys.stderr)  # noqa: T201
        return 1
    lines = lines_file.read_text(encoding="utf-8").splitlines()
    failures = line_failures(lines, named) + program_failures(program, named)
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: give DuckDB's and the runner's definitions relative values "
            "(engine/bazel/third_party/duckdb_targets.bzl, sq_duckdb_runner), "
            "never a path of the machine",
            file=sys.stderr,
        )
        return 1
    print(f"{len(lines)} actions and {program.name} name no place of the machine")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
