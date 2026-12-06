"""Hold report_lines_test's programs to every test program the build declares.

report_lines_test (engine/bazel/tests/BUILD.bazel, `_REPORT_LINES_PROGRAMS`)
reads main's file and line from each test program and canary of ours; a
program left off its list would go unread. This test reads every Bazel file
of engine/ and names the programs the macros make: `test_<name>` of each
`sq_group` given `tests` (engine/bazel/group.bzl), `replay_<name>` of each
`sq_fuzz_target` and `canary_<name>` of each `sq_canary`
(engine/bazel/compile_test.bzl). Each must be read by
report_lines_test or be named `--elsewhere`: a canary not built in dev, whose
own test asks its report for the fault's file in the flavour that builds it.
It fails naming each program on one side alone.

    report_lines_list_test.py --programs <label> ... [--elsewhere <label> ...]
        --files <BUILD.bazel> ...
"""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

# Each macro that makes a test program, and the program's name from its own.
MACROS = {
    "sq_group": "test_{}",
    "sq_fuzz_target": "replay_{}",
    "sq_canary": "canary_{}",
}


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    """Return the value of a call's keyword argument, None when not given."""
    return next((k.value for k in call.keywords if k.arg == name), None)


def programs_of(path: str, text: str) -> Iterator[str]:
    """Yield the label of each test program a BUILD file's macros make."""
    package = Path(path).parent.as_posix()
    for node in ast.walk(ast.parse(text, filename=path)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        form = MACROS.get(node.func.id)
        if form is None:
            continue
        name = _keyword(node, "name")
        if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
            sys.exit(
                f"{path}:{node.lineno}: {node.func.id}'s name is no one string.\n"
                "Fix: name it by a string literal, which this test reads"
            )
        if node.func.id == "sq_group":
            tests = _keyword(node, "tests")
            if tests is None or (
                isinstance(tests, ast.Constant) and tests.value is None
            ):
                continue
        yield f"//{package}:{form.format(name.value)}"


def main(argv: list[str]) -> int:
    """Compare the programs named with those the files declare; 0 when equal."""
    if "--programs" not in argv or "--files" not in argv:
        sys.stderr.write(
            "Fix: report_lines_list_test.py --programs <label> ... "
            "[--elsewhere <label> ...] --files <BUILD.bazel> ...\n"
        )
        return 2
    at = argv.index("--files")
    programs = argv[argv.index("--programs") + 1 : at]
    if "--elsewhere" in programs:
        split = programs.index("--elsewhere")
        programs = programs[:split] + programs[split + 1 :]
    named = set(programs)
    files = [f for f in argv[at + 1 :] if Path(f).name == "BUILD.bazel"]
    declared = {
        label
        for path in files
        for label in programs_of(path, Path(path).read_text(encoding="utf-8"))
    }
    said = [
        f"FAIL: {label} is a test program report_lines_test does not read.\n"
        for label in sorted(declared - named)
    ] + [
        f"FAIL: report_lines_test reads {label}, which no sq_group, "
        "sq_fuzz_target or sq_canary makes.\n"
        for label in sorted(named - declared)
    ]
    if said:
        sys.stderr.write("".join(said))
        sys.stderr.write(
            "Fix: make _REPORT_LINES_PROGRAMS and _REPORT_LINES_ELSEWHERE in "
            "engine/bazel/tests/BUILD.bazel the programs above\n"
        )
        return 1
    sys.stdout.write(
        f"report_lines_test reads all {len(declared)} test programs: "
        f"{', '.join(sorted(declared))}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
