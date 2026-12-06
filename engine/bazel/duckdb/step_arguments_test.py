"""Hold the reading of a compile's arguments to its place.

step_flags_test.py reads each compile of DuckDB's step's records as its
arguments (`compile_arguments`): on macOS and Linux a command is split by
POSIX's rules, a backslash an escape, whatever the command holds; on Windows
a backslash is a path's, kept, and each word's quotes taken off. The place
decides, never the command's text: a POSIX command with an escaped quote is
still read as POSIX.

    step_arguments_test.py
"""

import sys

from engine.bazel.duckdb.step_records import compile_arguments

CASES = (
    (
        "a POSIX command with an escaped quote, on macOS or Linux",
        {"command": '/usr/bin/clang -DNAME=\\"duckdb\\" -O3 -c /x/a.cpp'},
        False,
        ["/usr/bin/clang", '-DNAME="duckdb"', "-O3", "-c", "/x/a.cpp"],
    ),
    (
        "a POSIX command with no backslash, on macOS or Linux",
        {"command": "/usr/bin/clang -O3 -c '/x/a b.cpp'"},
        False,
        ["/usr/bin/clang", "-O3", "-c", "/x/a b.cpp"],
    ),
    (
        "a Windows command, its paths' backslashes kept",
        {"command": 'C:\\VS\\cl.exe /nologo /O2 "C:\\x y\\a.cpp"'},
        True,
        ["C:\\VS\\cl.exe", "/nologo", "/O2", "C:\\x y\\a.cpp"],
    ),
    (
        "a Windows command with no backslash",
        {"command": "cl.exe /nologo /O2 a.cpp"},
        True,
        ["cl.exe", "/nologo", "/O2", "a.cpp"],
    ),
    (
        "an entry's own arguments, as they are, on either",
        {"arguments": ["clang", "-DA=\\x"], "command": "ignored"},
        False,
        ["clang", "-DA=\\x"],
    ),
)


def main() -> int:
    """Return 0 when every case reads as it should; print each that does not."""
    failures = []
    for what, entry, windows, wanted in CASES:
        got = compile_arguments(entry, windows=windows)
        if got != wanted:
            failures.append(f"{what}: read as {got}, not {wanted}")
    for failure in failures:
        print(failure)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: split by the place in compile_arguments "
            "(engine/bazel/duckdb/step_records.py), never by the command's text"
        )
        return 1
    print(f"{len(CASES)} cases read as they should.")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
