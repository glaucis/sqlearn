"""Hold runner_paths_test's refusal of a program it cannot place.

runner_paths_test reads the cache root from where the runner really is,
under Bazel's execution root; given a program anywhere else it cannot know
the cache root, and must say so with a Fix: line, never a traceback (ADR
0065: no crash reaches the user).

    runner_paths_cases_test.py <runner_paths_test.py> <pins.cmake>
"""

import subprocess
import sys
import tempfile
from pathlib import Path


def main(argv: list[str]) -> int:
    """Return 0 when a program outside an execution root is refused with a Fix: line."""
    if len(argv) != 3:
        print(  # noqa: T201
            "runner_paths_cases_test.py: wants <runner_paths_test.py> <pins.cmake>.\n"
            "Fix: run it as //engine/bazel/duckdb/tests:runner_paths_cases_test",
            file=sys.stderr,
        )
        return 2
    script, pins = Path(argv[1]), Path(argv[2])
    with tempfile.TemporaryDirectory() as scratch:
        lines = Path(scratch) / "lines.jsonl"
        lines.write_text("", encoding="utf-8")
        program = Path(scratch) / "unittest"
        program.write_bytes(b"")
        done = subprocess.run(
            [sys.executable, str(script), str(lines), str(program), str(pins)],
            capture_output=True,
            text=True,
            check=False,
        )
    problems = []
    if done.returncode != 1:
        problems.append(f"exit {done.returncode}, not 1")
    if "Traceback" in done.stderr:
        problems.append("a traceback reached the user")
    if "is not under an execution root" not in done.stderr:
        problems.append("the program is not named as outside an execution root")
    if "\nFix: " not in "\n" + done.stderr:
        problems.append("no Fix: line")
    if problems:
        print(  # noqa: T201
            "runner_paths_test.py, given a program outside an execution root: "
            + "; ".join(problems)
            + f"\nIt said:\n{done.stderr}"
            + "Fix: return a failure with a Fix: line from runner_paths_test.py's "
            "places()",
            file=sys.stderr,
        )
        return 1
    print("a program outside an execution root is refused with a Fix: line")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
