"""The body of a translation unit's include-what-you-use test (sq_iwyu_test).

sq_iwyu_test is engine/bazel/tidy.bzl's.

Run as:

    iwyu_test.py --unit <unit.json> --iwyu <program> --mapping <file> ...
        --shipped <the mappings include-what-you-use ships> ...

The unit's file is clang-tidy's (tidy_test.py): the compile's arguments, its
source, and each input by its execution path and its runfile. The body
rebuilds the execution root in TEST_TMPDIR as clang-tidy's test does
(tidy_test.execution_root), rewrites the line with the root
(compile_lines.rewrite: every group header named by its absolute source
path), and runs the locked include-what-you-use on it, with today's
arguments (validation/_tidy.py's iwyu): `--error`, `--no_fwd_decls`, each
mapping (engine/iwyu.imp, and python3.8.imp, which include-what-you-use
ships), and `--check_also` for the headers of engine/src under the root, so
a header with no source of its own (core/expects.hpp) is checked through the
units that include it. The compile is asked to list the headers it reads
(-H), and a header of ours read at its `_virtual_includes` path fails the
test, named: there `--check_also` would not reach it.

It passes when include-what-you-use exits 0. Its output names each file by
its path under the root.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import compile_lines
import tidy_test


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A unit's include-what-you-use test.")
    parser.add_argument("--unit", required=True)
    parser.add_argument("--iwyu", required=True)
    parser.add_argument("--mapping", action="append", default=[])
    parser.add_argument("--shipped", action="extend", nargs="*", default=[])
    return parser.parse_args(argv)


SHIPPED = ("python3.8.imp",)
"""The mappings include-what-you-use ships that it is given: Python's C API's."""


def main(argv: list[str]) -> int:
    """Return 0 when the unit includes what it uses, and nothing more."""
    given = _arguments(argv)
    unit = json.loads(Path(given.unit).read_text(encoding="utf-8"))
    runfiles = Path(os.environ.get("RUNFILES_DIR") or os.environ["TEST_SRCDIR"])
    temporary = Path(os.environ["TEST_TMPDIR"])
    root = temporary / "execroot"
    tidy_test.execution_root(unit, runfiles, [], root)
    try:
        line = compile_lines.rewrite(unit["arguments"], unit["inputs"], str(root))
    except compile_lines.UnplacedError as refused:
        print(refused, file=sys.stderr)  # noqa: T201
        return 1
    options = ["--error", "--no_fwd_decls"]
    mappings = [*given.mapping, *(m for m in given.shipped if Path(m).name in SHIPPED)]
    if len(mappings) != len(given.mapping) + len(SHIPPED):
        print(  # noqa: T201
            f"include-what-you-use ships none of {', '.join(SHIPPED)} among "
            f"{given.shipped}.\nFix: bash tools/fetch.sh",
            file=sys.stderr,
        )
        return 1
    options += [f"--mapping_file={Path(m).absolute()}" for m in mappings]
    options.append(f"--check_also={root}/engine/src/*.hpp")
    done = subprocess.run(
        [
            str(Path(given.iwyu).absolute()),
            *[a for o in options for a in ("-Xiwyu", o)],
            *line[1:],
            "-H",
        ],
        cwd=root,
        env={"PATH": "/usr/bin:/bin", "HOME": str(temporary), "TMPDIR": str(temporary)},
        capture_output=True,
        text=True,
        check=False,
    )
    prefix = str(root) + "/"
    rows = (done.stdout + done.stderr).splitlines()
    read = [m["path"] for row in rows if (m := tidy_test.READ.match(row))]
    out = "\n".join(r for r in rows if not tidy_test.READ.match(r)).replace(prefix, "")
    print(out, flush=True)  # noqa: T201
    if not read:
        print(  # noqa: T201
            f"{unit['source']}: the compile listed no file it read.\n"
            "Fix: include-what-you-use must pass -H to the compile "
            "(engine/bazel/iwyu_test.py)",
            file=sys.stderr,
        )
        return 1
    ours = [
        p.removeprefix(prefix)
        for p in read
        if not p.startswith("/") or p.startswith(prefix)
    ]
    escaped = compile_lines.read_virtually(ours, unit["inputs"])
    if escaped:
        print(  # noqa: T201
            f"{unit['source']}: these headers were read at their "
            "_virtual_includes paths, which --check_also does not reach:\n  "
            + "\n  ".join(escaped)
            + "\nFix: compile_lines.rewrite puts each folder's include root before "
            "it (engine/bazel/compile_lines.py); read the line it gave",
            file=sys.stderr,
        )
        return 1
    if done.returncode != 0:
        print(  # noqa: T201
            f"{unit['source']}: include-what-you-use gave exit {done.returncode}.\n"
            "Fix: add and remove the includes above, at each file it names",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
