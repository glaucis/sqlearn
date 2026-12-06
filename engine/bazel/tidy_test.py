"""The body of a translation unit's clang-tidy test (engine/bazel/tidy.bzl).

Run as:

    tidy_test.py --unit <unit.json> --clang-tidy <program>
        --settings <.clang-tidy> ... [--expect <check> ...]

The unit's file holds its CppCompile action's arguments, its source, and
each input by its execution path and its place under the runfiles. The
body rebuilds the execution root in TEST_TMPDIR, each input linked at its
execution path to its runfile and each settings file at its own path, and
`engine/.clang-tidy` also at `bazel-out/.clang-tidy`, so a header read from
Bazel's output folder is governed by the strict settings, never by none. It
rewrites the line (compile_lines.rewrite, with the root, so every header is
named by an absolute path HeaderFilterRegex matches), puts in its first
place the compiler a wrapper of ours runs (compile_lines.compiler), writes
a compile database of the one entry, and runs clang-tidy on the source,
the compile asked to list the headers it reads (-H). The output names each
file by its path under the root, that list left out of it.

A header of ours the compile read at its `_virtual_includes` path
(compile_lines.read_virtually) fails the test, named, whatever clang-tidy
found: read there, no `.clang-tidy` of ours governs it, and engine/.clang-tidy
leaves Bazel's output folder out of its findings, as it does CMake's build
folder, for the header Bazel generates. Otherwise it passes when clang-tidy
exits 0 and names no finding; with `--expect`, only when clang-tidy fails
and names exactly the checks expected.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import compile_lines

FINDING = re.compile(
    r"(?:warning|error): .* \[([a-z0-9.-]+)(?:,-warnings-as-errors)?\]$"
)
"""A finding's check, as clang-tidy names it at the end of the line."""

READ = re.compile(r"^\.+ (?P<path>.+)$")
"""A header the compile read, as -H lists it."""


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A unit's clang-tidy test.")
    parser.add_argument("--unit", required=True)
    parser.add_argument("--clang-tidy", required=True)
    parser.add_argument("--settings", action="append", default=[])
    parser.add_argument("--expect", action="append", default=[])
    return parser.parse_args(argv)


def _link(place: Path, target: Path) -> None:
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to(target)


def execution_root(unit: dict, runfiles: Path, settings: list[str], root: Path) -> None:
    """Link each input of the unit and each settings file under `root`."""
    missing = []
    for path, runfile in unit["inputs"].items():
        found = runfiles / runfile
        if not found.exists():
            missing.append(runfile)
            continue
        _link(root / path, found)
    if missing:
        sys.exit(
            "These inputs of the compile are not among the test's runfiles:\n  "
            + "\n  ".join(sorted(missing))
            + "\nFix: give the unit's inputs to its runfiles (engine/bazel/tidy.bzl)"
        )
    for path in settings:
        _link(root / path, Path(path).absolute())


def main(argv: list[str]) -> int:
    """Return 0 when clang-tidy gives the unit what the test expects."""
    given = _arguments(argv)
    unit = json.loads(Path(given.unit).read_text(encoding="utf-8"))
    runfiles = Path(os.environ.get("RUNFILES_DIR") or os.environ["TEST_SRCDIR"])
    temporary = Path(os.environ["TEST_TMPDIR"])
    root = temporary / "execroot"
    execution_root(unit, runfiles, given.settings, root)
    try:
        line = compile_lines.rewrite(unit["arguments"], unit["inputs"], str(root))
    except compile_lines.UnplacedError as refused:
        print(refused, file=sys.stderr)  # noqa: T201
        return 1
    line[0] = compile_lines.compiler(root / unit["arguments"][0])
    source = root / unit["source"]
    database = temporary / "database"
    database.mkdir()
    (database / "compile_commands.json").write_text(
        json.dumps([{"directory": str(root), "file": str(source), "arguments": line}])
    )
    done = subprocess.run(
        [
            str(Path(given.clang_tidy).absolute()),
            "-p",
            str(database),
            "--quiet",
            "--extra-arg=-H",
            str(source),
        ],
        cwd=root,
        env={"PATH": "/usr/bin:/bin", "HOME": str(temporary), "TMPDIR": str(temporary)},
        capture_output=True,
        text=True,
        check=False,
    )
    prefix = str(root) + "/"
    rows = (done.stdout + done.stderr).splitlines()
    read = [m["path"] for row in rows if (m := READ.match(row))]
    out = "\n".join(r for r in rows if not READ.match(r)).replace(prefix, "")
    print(out)  # noqa: T201
    ours = [
        p.removeprefix(prefix)
        for p in read
        if not p.startswith("/") or p.startswith(prefix)
    ]
    escaped = compile_lines.read_virtually(ours, unit["inputs"])
    if not read:
        print(  # noqa: T201
            f"{unit['source']}: the compile listed no file it read.\n"
            "Fix: clang-tidy must pass -H to the compile (engine/bazel/tidy_test.py)",
            file=sys.stderr,
        )
        return 1
    if escaped:
        print(  # noqa: T201
            f"{unit['source']}: these headers were read at their "
            "_virtual_includes paths, where no .clang-tidy of ours governs them:\n  "
            + "\n  ".join(escaped)
            + "\nFix: compile_lines.rewrite puts each folder's include root before "
            "it (engine/bazel/compile_lines.py); read the line it gave",
            file=sys.stderr,
        )
        return 1
    checks = {m.group(1) for row in out.splitlines() if (m := FINDING.search(row))}
    if given.expect:
        if done.returncode != 0 and checks == set(given.expect):
            return 0
        print(  # noqa: T201
            f"{unit['source']}: clang-tidy gave exit {done.returncode} and the "
            f"checks {sorted(checks)}, not a failure with exactly "
            f"{sorted(given.expect)}.\nFix: the case must break its one check "
            "and no other (engine/tests/must_not_pass_tidy/)",
            file=sys.stderr,
        )
        return 1
    if done.returncode != 0 or checks:
        print(  # noqa: T201
            f"{unit['source']}: clang-tidy found {sorted(checks) or 'an error'}.\n"
            "Fix: mend each finding above, at its file and line",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
