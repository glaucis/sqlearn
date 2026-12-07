"""Hold Bazel's Windows lists of Python test files to today's.

On Windows the Python tests are today's scope (ruling 18 of
docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md):
the targets of the files and folders of `SQ_WINDOWS_SKIPPED`
(engine/bazel/pytest.bzl) are incompatible there, and that list must be
tests/conftest.py's `WINDOWS_SKIPPED`, which the old commands skip on
Windows, entry for entry, both ways, so the stage's scope cannot drift from
today's while both exist. The second list, `SQ_WINDOWS_NOT_BUILT`, holds the
files whose subject is not built or not exercised on Windows, each with its
reason (ruling 18 as amended by task 10: `test_crash_report.py`'s tests are
all POSIX signals', skipped on win32, though its subject is built): none of
them may be an entry of the first, or lie under one, so the first stays
exactly conftest.py's, and each must be a test file of the checkout (the
BUILD file gives each as data), so a renamed or deleted file is not left
named there.

    windows_skipped_test.py <lists.json> <tests/conftest.py> <cases.json>
        [<a file of SQ_WINDOWS_NOT_BUILT, as found> ...]

`lists.json` is what `sq_windows_lists` writes (`{"skipped": [...],
"not_built": {file: reason}}`); conftest.py's tuple is read with `ast`,
never imported. Before it reads them, the test holds its reading to the
stand-ins of `cases.json` (windows_skipped_cases.json): each case's lists
and the faults the reading must name in them, so a reading that names
nothing fails here first.
"""

import ast
import json
import sys
from pathlib import Path

NAME = "WINDOWS_SKIPPED"


def conftest_skipped(text: str) -> list[str]:
    """Return conftest.py's WINDOWS_SKIPPED, read from its text with ast."""
    for node in ast.parse(text).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == NAME
        ):
            value = ast.literal_eval(node.value)
            if not isinstance(value, tuple) or not all(
                isinstance(v, str) for v in value
            ):
                return []
            return list(value)
    return []


def faults(
    skipped: list[str],
    not_built: dict[str, str],
    today: list[str],
    found_files: set[str] | None = None,
) -> list[str]:
    """Return each fault of Bazel's lists beside today's tuple, one a line.

    `found_files` are the files of the checkout given; None reads no file
    (the stand-ins, whose names are made up).
    """
    found = []
    if not today:
        found.append(
            f"tests/conftest.py gives no {NAME} tuple of strings.\n"
            "Fix: read the tuple where conftest.py defines it, or say where it went"
        )
    found.extend(
        f"{entry} is in conftest.py's {NAME} and not in SQ_WINDOWS_SKIPPED.\n"
        "Fix: add it to SQ_WINDOWS_SKIPPED (engine/bazel/pytest.bzl)"
        for entry in today
        if entry not in skipped
    )
    found.extend(
        f"{entry} is in SQ_WINDOWS_SKIPPED and not in conftest.py's {NAME}.\n"
        "Fix: take it out of SQ_WINDOWS_SKIPPED, or give its reason in "
        "SQ_WINDOWS_NOT_BUILT (engine/bazel/pytest.bzl)"
        for entry in skipped
        if entry not in today
    )
    found.extend(
        f"{entry} is twice in SQ_WINDOWS_SKIPPED.\nFix: name it once"
        for entry in sorted({e for e in skipped if skipped.count(e) > 1})
    )
    for file, reason in sorted(not_built.items()):
        if file.startswith((*skipped, *today)):
            found.append(
                f"{file} is in SQ_WINDOWS_NOT_BUILT and among the files of "
                f"{NAME}, which SQ_WINDOWS_SKIPPED holds as today's.\n"
                "Fix: take it out of SQ_WINDOWS_NOT_BUILT"
            )
        if not reason.strip():
            found.append(
                f"{file} is in SQ_WINDOWS_NOT_BUILT with no reason.\n"
                "Fix: say why its subject is not built on Windows"
            )
        if not (file.startswith("tests/") and file.endswith(".py")):
            found.append(
                f"{file} in SQ_WINDOWS_NOT_BUILT is not a test file under tests/.\n"
                "Fix: name the file as tests/<path>.py"
            )
        elif found_files is not None and file not in found_files:
            found.append(
                f"{file} in SQ_WINDOWS_NOT_BUILT is no file of the checkout.\n"
                "Fix: take it out, or name the file it became "
                "(engine/bazel/pytest.bzl)"
            )
    return found


def main(argv: list[str]) -> int:
    """Run the stand-ins, then the real lists; 0 when all is as it must be."""
    if len(argv) < 3:
        print(  # noqa: T201
            "windows_skipped_test.py <lists.json> <tests/conftest.py> <cases.json> "
            "[<a file of SQ_WINDOWS_NOT_BUILT> ...]"
        )
        return 2
    lists, conftest, cases = (Path(a) for a in argv[:3])
    found_files = {a for a in argv[3:] if Path(a).is_file()}
    problems = []
    for case in json.loads(cases.read_text()):
        today = conftest_skipped(case["conftest"])
        got = len(faults(case["skipped"], case["not_built"], today))
        if got != case["faults"]:
            problems.append(
                f"The stand-in '{case['name']}' gave {got} faults, not "
                f"{case['faults']}: the reading is wrong.\n"
                "Fix: read windows_skipped_test.py's faults() beside the case"
            )
    given = json.loads(lists.read_text())
    today = conftest_skipped(conftest.read_text())
    problems += faults(given["skipped"], given["not_built"], today, found_files)
    for problem in problems:
        print(problem, end="\n\n")  # noqa: T201
    if not problems:
        print(  # noqa: T201
            f"SQ_WINDOWS_SKIPPED is conftest.py's {NAME} ({len(today)} entries); "
            f"SQ_WINDOWS_NOT_BUILT holds {len(given['not_built'])} files besides"
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
