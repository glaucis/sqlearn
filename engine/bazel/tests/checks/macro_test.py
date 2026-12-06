"""The tests sq_checks made in the fixture (engine/bazel/tests/checks/fixture).

Its files: a/x.py and a/y.md, b/z.txt, and its own BUILD.bazel. So a test of
each kind for the package's own folder (Bazel's file is formatted, linted
and spelt), and for a; spelling alone for b, which holds no file a format or
lint tool takes. Each tagged `check` and `check_<kind>`, each given its
folder's files of the kind and no other.

    macro_test.py <observed.json>
"""

import json
import sys
from pathlib import Path

FIXTURE = "engine/bazel/tests/checks/fixture"

EXPECTED = {
    "format": ["BUILD.bazel"],
    "lint": ["BUILD.bazel"],
    "spelling": ["BUILD.bazel"],
    "format_a": ["a/x.py", "a/y.md"],
    "lint_a": ["a/x.py", "a/y.md"],
    "spelling_a": ["a/x.py", "a/y.md"],
    "spelling_b": ["b/z.txt"],
}


def _files(args: list[str]) -> list[str]:
    """Return the places given as --file, under the fixture."""
    return [
        args[i + 1].removeprefix(FIXTURE + "/")
        for i, arg in enumerate(args)
        if arg == "--file"
    ]


def problems(observed: dict[str, dict[str, list[str]]]) -> list[str]:
    """Return what the macro made that the fixture's files do not ask for."""
    found = []
    if sorted(observed) != sorted(EXPECTED):
        found.append(f"the tests are {sorted(observed)}, not {sorted(EXPECTED)}")
    for name, files in EXPECTED.items():
        if name not in observed:
            continue
        kind = name.split("_", 1)[0]
        if observed[name]["tags"] != sorted(["check", f"check_{kind}"]):
            found.append(f"{name} is tagged {observed[name]['tags']}")
        if _files(observed[name]["args"]) != files:
            found.append(
                f"{name} is given {_files(observed[name]['args'])}, not {files}"
            )
        args = observed[name]["args"]
        if args[args.index("--kind") + 1] != kind:
            found.append(f"{name} runs the kind {args[args.index('--kind') + 1]}")
    if "--buildifier-warnings" not in observed.get("lint", {}).get("args", []):
        found.append("lint runs buildifier's lint with no list of warnings")
    return found


def main(argv: list[str]) -> int:
    """Return 0 when the macro made what the fixture asks for."""
    observed = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    found = problems(observed)
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    if found:
        print("Fix: read engine/bazel/checks.bzl's sq_check_plan", file=sys.stderr)  # noqa: T201
        return 1
    print(f"{len(observed)} tests, as the fixture asks")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
