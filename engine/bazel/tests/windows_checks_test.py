"""Hold every check to the one function that keeps it off Windows.

No check runs on Windows (ruling 9 of
docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md):
each test tagged `check` is incompatible there through
`sq_check_compatibility()` of engine/bazel/platforms.bzl, which adds
`SQ_NOT_ON_WINDOWS` to what its caller gives, and Windows' by-change run
filters the tag out (`--test_tag_filters=-full,-check`, bazel.yml). The
filter hides a test from the run; this test holds that it hides none that
could run there: every rule call of a Bazel file of ours whose `tags` hold
the string "check" takes its `target_compatible_with` from a call of
`sq_check_compatibility`, and that function adds `SQ_NOT_ON_WINDOWS`.

A test cannot run `bazel query`, so the files' text is what it reads, with
Python's tokenize (Starlark's tokens are Python's), as one_home_test reads
the Bazel files: a comment naming a call is not counted. A call whose tags
come from a name alone (`tags = _TAGS`) is not seen; every check macro of
ours writes "check" in its call.

    windows_checks_test.py <every Bazel file of ours ...>

The files are //:checked_bazel_files. Before it reads them, the test runs
its reading on stand-in macro files (CASES): a check that sets its own
`target_compatible_with`, one that sets none, one that passes it through
`**kwargs`, and one whose `sq_check_compatibility` drops `SQ_NOT_ON_WINDOWS`
must each be named; a check that takes it from the function, and a test
tagged otherwise, must not.
"""

import ast
import io
import sys
import tokenize
from pathlib import Path

PLATFORMS_BZL = "engine/bazel/platforms.bzl"
FUNCTION = "sq_check_compatibility"
CONSTANT = "SQ_NOT_ON_WINDOWS"

# The check macros' homes: each must make at least one check, so the test
# never passes on files it no longer reads.
MACROS = (
    "engine/bazel/checks.bzl",
    "engine/bazel/tidy.bzl",
    "engine/bazel/validate.bzl",
)

_OPEN = {"(", "[", "{"}
_CLOSE = {")", "]", "}"}

_GOOD_PLATFORMS = (
    "SQ_NOT_ON_WINDOWS = select({})\n"
    "def sq_check_compatibility(given = []):\n"
    "    return given + SQ_NOT_ON_WINDOWS\n"
)

# A stand-in file's text, the number of checks it must make, and the number
# of faults the reading must name in it.
CASES: dict[str, tuple[str, int, int]] = {
    "a check that takes the function's compatibility": (
        'py_test(name = "a", tags = ["check", "check_x"],'
        " target_compatible_with = sq_check_compatibility())\n",
        1,
        0,
    ),
    "a check that adds its own to the function's": (
        'py_test(name = "a", tags = ["check"] + tags,'
        ' target_compatible_with = sq_check_compatibility(["@platforms//os:macos"]))\n',
        1,
        0,
    ),
    "a check that sets its own compatibility": (
        'py_test(name = "a", tags = ["check", "check_x"],'
        ' target_compatible_with = ["@platforms//os:macos"])\n',
        1,
        1,
    ),
    "a check that sets none": (
        'py_test(name = "a", tags = ["check"])\n',
        1,
        1,
    ),
    "a check that passes kwargs through": (
        'def m(**kwargs):\n    py_test(name = "a", tags = ["check"], **kwargs)\n',
        1,
        1,
    ),
    "a test tagged otherwise": (
        'sh_test(name = "a", tags = ["checks", "full"])\n',
        0,
        0,
    ),
}


def _tokens(text: str) -> list[tokenize.TokenInfo]:
    """Return a file's tokens, comments and layout left out."""
    skipped = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }
    return [
        token
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type not in skipped
    ]


def _string(token: tokenize.TokenInfo) -> str | None:
    """Return a string literal's value, None for any other token."""
    if token.type != tokenize.STRING:
        return None
    value = ast.literal_eval(token.string)
    return value if isinstance(value, str) else None


def _keywords(
    tokens: list[tokenize.TokenInfo], start: int, end: int
) -> dict[str, list[tokenize.TokenInfo]]:
    """Return a call's keyword arguments, each name to its value's tokens.

    `start` is the call's opening parenthesis, `end` its closing one; `**`
    is named `**` with the expression after it.
    """
    found: dict[str, list[tokenize.TokenInfo]] = {}
    depth = 0
    k = start + 1
    while k < end:
        token = tokens[k]
        named = (
            depth == 0 and token.type == tokenize.NAME and tokens[k + 1].string == "="
        )
        if named or (depth == 0 and token.string == "**"):
            name = token.string
            k += 2 if named else 1
            value = []
            inner = 0
            while k < end and not (inner == 0 and tokens[k].string == ","):
                inner += tokens[k].string in _OPEN
                inner -= tokens[k].string in _CLOSE
                value.append(tokens[k])
                k += 1
            found[name] = value
            continue
        depth += token.string in _OPEN
        depth -= token.string in _CLOSE
        k += 1
    return found


def checks(path: str, text: str) -> tuple[int, list[str]]:
    """Return the number of check rule calls in a file, and their faults."""
    tokens = _tokens(text)
    made = 0
    faults = []
    for i, token in enumerate(tokens[:-1]):
        if token.type != tokenize.NAME or tokens[i + 1].string != "(":
            continue
        if i and tokens[i - 1].string in {"def", "."}:
            continue
        depth = 0
        end = i + 1
        for j in range(i + 1, len(tokens)):
            depth += tokens[j].string in _OPEN
            depth -= tokens[j].string in _CLOSE
            if depth == 0:
                end = j
                break
        given = _keywords(tokens, i + 1, end)
        if "check" not in {_string(t) for t in given.get("tags", [])}:
            continue
        made += 1
        value = given.get("target_compatible_with", [])
        place = f"{path}:{token.start[0]}"
        if not value:
            faults.append(
                f"{place}: {token.string}(...) is tagged check and sets no "
                f"target_compatible_with"
            )
        elif value[0].string != FUNCTION or value[1].string != "(":
            faults.append(
                f"{place}: {token.string}(...) is tagged check and takes its "
                f"target_compatible_with from {value[0].string}, not {FUNCTION}()"
            )
    return made, faults


def function_faults(text: str) -> list[str]:
    """Return a fault unless platforms.bzl's function adds SQ_NOT_ON_WINDOWS."""
    tokens = _tokens(text)
    for i, token in enumerate(tokens[:-1]):
        if token.string == "def" and tokens[i + 1].string == FUNCTION:
            body = []
            for later in tokens[i + 2 :]:
                if later.string == "def":
                    break
                body.append(later.string)
            if "return" in body and CONSTANT in body[body.index("return") :]:
                return []
            return [f"{PLATFORMS_BZL}: {FUNCTION}() returns no {CONSTANT}"]
    return [f"{PLATFORMS_BZL} defines no {FUNCTION}()"]


def problems(files: dict[str, str]) -> list[str]:
    """Return every fault of the files: a check off the function, or none read."""
    found = function_faults(files.get(PLATFORMS_BZL, ""))
    for path, text in files.items():
        made, faults = checks(path, text)
        found += faults
        if path in MACROS and not made:
            found.append(
                f"{path} makes no test tagged check: the test reads the wrong "
                "file, or the macro's tags lost the string"
            )
    found += [
        f"{path} is not among the files read: give the test //:checked_bazel_files"
        for path in MACROS
        if path not in files
    ]
    return found


def stand_in_faults() -> list[str]:
    """Return how the reading misjudges a stand-in file, if it does."""
    wrong = []
    for case, (text, made, faulty) in CASES.items():
        found = checks("stand_in.bzl", text)
        if found[0] != made or len(found[1]) != faulty:
            wrong.append(
                f"the stand-in {case!r}: {found[0]} checks and {len(found[1])} "
                f"faults read, not {made} and {faulty}"
            )
    if function_faults(_GOOD_PLATFORMS):
        wrong.append("the stand-in function that adds the constant is refused")
    dropped = _GOOD_PLATFORMS.replace(" + SQ_NOT_ON_WINDOWS", "")
    if not function_faults(dropped):
        wrong.append("the stand-in function that drops the constant is taken")
    return wrong


def main(argv: list[str]) -> int:
    """Return 0 when every check takes its compatibility from the function."""
    wrong = stand_in_faults()
    for line in wrong:
        print(line, file=sys.stderr)  # noqa: T201
    if wrong:
        print(  # noqa: T201
            "Fix: the reading of a rule call (windows_checks_test.py) is "
            "wrong; mend it before trusting what it says of the files",
            file=sys.stderr,
        )
        return 1
    files = {path: Path(path).read_text(encoding="utf-8") for path in argv[1:]}
    found = problems(files)
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    if found:
        print(  # noqa: T201
            f"Fix: give each test tagged check target_compatible_with = "
            f"{FUNCTION}(<its own>), loaded from {PLATFORMS_BZL}, so Windows' "
            "filter of the tag hides no test that could run there",
            file=sys.stderr,
        )
        return 1
    made = sum(checks(path, text)[0] for path, text in files.items())
    print(  # noqa: T201
        f"{len(files)} files: {made} check calls, each never on Windows "
        f"through {FUNCTION}()."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
