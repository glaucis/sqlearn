"""Hold every failure of the toolchain's repository rules to a Fix: line.

A repository rule that fails stops every build on the machine it runs on, so
each `fail(` of `engine/bazel/toolchain/*.bzl` says how to fix it: its
message's text holds a line that starts `Fix: `. The locked LLVM is the
toolchain of Linux, where Xcode is not, so its failures (`_locked_llvm_impl`'s
calls of `_run` and `_developer`, given the fix they print) never send the
reader to `xcode-select`, and each names `bash tools/fetch.sh`. MSVC's
repository (`_msvc_impl` and every function named `_msvc...`) fails only on
Windows, where Visual Studio is, so each of its failures names Visual
Studio's C++ tools for the processor in its Fix: line, or gives `_msvc_fix`,
whose text does; each of its calls of `_run` gives `_msvc_fix`.
`@sq_build_tools` on Windows (`_windows_build_tools`, part 8b's task 8)
refuses a machine with no Visual Studio, whose CMake and Ninja the step
runs, by `_msvc_fix`, and a ccache other than `just runner tools`' pinned
one, naming that recipe: each of its failures ends with a Fix: line that
fits it.

    toolchain_failures_test.py <engine/bazel/toolchain/*.bzl ...>

The files are read with Python's tokenize (Starlark's tokens are Python's),
so a comment is not counted; a message is the string literals of its call.
"""

import ast
import io
import sys
import tokenize
from collections.abc import Iterator
from pathlib import Path

FIX = "\nFix: "
LLVM_FIX = "_LLVM_FIX"
NOT_FOR_LLVM = "xcode-select"
FETCH = "bash tools/fetch.sh"
MSVC_FIX = "_msvc_fix"
MSVC_TOOLS = "Visual Studio's C++ tools for"
WINDOWS_BUILD_TOOLS = "_windows_build_tools"
RUNNER_TOOLS = "just runner tools"

_OPEN = {"(", "[", "{"}
_CLOSE = {")", "]", "}"}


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


def _calls(
    tokens: list[tokenize.TokenInfo], name: str
) -> Iterator[list[tokenize.TokenInfo]]:
    """Yield the tokens inside each call of `name`, its parentheses left out."""
    for i, token in enumerate(tokens[:-1]):
        if token.type != tokenize.NAME or token.string != name:
            continue
        if tokens[i + 1].string != "(" or (
            i > 0 and tokens[i - 1].string in {".", "def"}
        ):
            continue
        depth = 0
        for j in range(i + 1, len(tokens)):
            if tokens[j].string in _OPEN:
                depth += 1
            elif tokens[j].string in _CLOSE:
                depth -= 1
                if depth == 0:
                    yield tokens[i + 2 : j]
                    break


def _text(tokens: list[tokenize.TokenInfo]) -> str:
    """Return the string literals among tokens, joined."""
    return "".join(value for t in tokens if (value := _string(t)) is not None)


def _function(tokens: list[tokenize.TokenInfo], name: str) -> list[tokenize.TokenInfo]:
    """Return the tokens of a top-level function, empty when it is not defined."""
    for i, token in enumerate(tokens[:-1]):
        if token.string == "def" and tokens[i + 1].string == name:
            end = next(
                (
                    j
                    for j in range(i + 1, len(tokens))
                    if tokens[j].start[1] == 0 and tokens[j].string != ")"
                ),
                len(tokens),
            )
            return tokens[i:end]
    return []


def _constant(tokens: list[tokenize.TokenInfo], name: str) -> str | None:
    """Return a top-level constant's string value, None when it is not one."""
    for i, token in enumerate(tokens[:-2]):
        if token.start[1] == 0 and token.string == name and tokens[i + 1].string == "=":
            values = []
            for t in tokens[i + 2 :]:
                if t.start[1] == 0 and values:
                    break
                value = _string(t)
                if value is None and t.string not in {"(", ")", "+"}:
                    return None
                if value is not None:
                    values.append(value)
            return "".join(values)
    return None


def failures_without_fix(path: str, text: str) -> list[str]:
    """Return a line for each fail( of a file whose message holds no Fix: line."""
    return [
        f"{path}:{inside[0].start[0] if inside else '?'}: fail({_text(inside)!r}) "
        "has no line that starts 'Fix: '"
        for inside in _calls(_tokens(text), "fail")
        if FIX not in _text(inside)
    ]


def llvm_failures_naming_xcode(path: str, text: str) -> list[str]:
    """Return a line for each failure of the locked LLVM's that names xcode-select.

    `_locked_llvm_impl`'s calls of `_run` and `_developer` take the fix they
    print; each must give `_LLVM_FIX`, whose text names `bash tools/fetch.sh`
    and never `xcode-select`.
    """
    tokens = _tokens(text)
    body = _function(tokens, "_locked_llvm_impl")
    if not body:
        return []
    problems = []
    for name in ("_run", "_developer"):
        for inside in _calls(body, name):
            given = {t.string for t in inside if t.type == tokenize.NAME}
            if LLVM_FIX not in given or NOT_FOR_LLVM in _text(inside):
                problems.append(
                    f"{path}:{inside[0].start[0]}: the locked LLVM's {name}(...) "
                    f"does not give {LLVM_FIX}, its own fix"
                )
    fix = _constant(tokens, LLVM_FIX)
    if fix is None:
        problems.append(f"{path}: {LLVM_FIX} is no string constant")
    elif NOT_FOR_LLVM in fix or FETCH not in fix:
        problems.append(
            f"{path}: {LLVM_FIX} = {fix!r} names {NOT_FOR_LLVM} or not {FETCH}"
        )
    return problems


def _functions(tokens: list[tokenize.TokenInfo], prefix: str) -> list[str]:
    """Return the names of the top-level functions whose name starts with `prefix`."""
    return [
        tokens[i + 1].string
        for i, token in enumerate(tokens[:-1])
        if token.string == "def"
        and token.start[1] == 0
        and tokens[i + 1].string.startswith(prefix)
    ]


def msvc_failures_without_tools(path: str, text: str) -> list[str]:
    """Return a line for each failure of MSVC's repository that names no Visual Studio.

    Each `fail(` of a function named `_msvc...` holds a Fix: line, and that
    line names Visual Studio's C++ tools for the processor, or the call
    gives `_msvc_fix`, whose text does; each `_run(` there gives `_msvc_fix`.
    """
    tokens = _tokens(text)
    problems = []
    for name in _functions(tokens, "_msvc"):
        body = _function(tokens, name)
        for inside in _calls(body, "fail"):
            message = _text(inside)
            names = {t.string for t in inside if t.type == tokenize.NAME}
            fix = message.split(FIX, 1)[1] if FIX in message else ""
            if FIX not in message or (MSVC_TOOLS not in fix and MSVC_FIX not in names):
                problems.append(
                    f"{path}:{inside[0].start[0] if inside else '?'}: {name}'s "
                    f"fail({message!r}) has no Fix: line naming {MSVC_TOOLS!r}"
                )
        for inside in _calls(body, "_run"):
            if MSVC_FIX not in {t.string for t in inside if t.type == tokenize.NAME}:
                problems.append(
                    f"{path}:{inside[0].start[0]}: {name}'s _run(...) does not "
                    f"give {MSVC_FIX}, MSVC's own fix"
                )
    if MSVC_TOOLS not in _text(_function(tokens, MSVC_FIX)):
        problems.append(f"{path}: {MSVC_FIX} returns no text naming {MSVC_TOOLS!r}")
    return problems


def windows_build_tools_failures(path: str, text: str) -> list[str]:
    """Return a line for each refusal of Windows' build tools without its own fix.

    `_windows_build_tools` refuses a machine with no Visual Studio (its
    CMake and Ninja) by `_msvc_fix`, or a text naming Visual Studio's C++
    tools, and a ccache that is not the pinned one by a Fix: line naming
    `just runner tools`; it holds one refusal of each kind at least.
    """
    tokens = _tokens(text)
    body = _function(tokens, WINDOWS_BUILD_TOOLS)
    if not body:
        return [f"{path}: no {WINDOWS_BUILD_TOOLS}, @sq_build_tools' Windows tools"]
    problems = []
    kinds = set()
    for inside in _calls(body, "fail"):
        message = _text(inside)
        names = {t.string for t in inside if t.type == tokenize.NAME}
        fix = message.split(FIX, 1)[1] if FIX in message else ""
        if "ccache" in message.split(FIX, 1)[0]:
            kinds.add("ccache")
            fits = RUNNER_TOOLS in fix
        else:
            kinds.add("Visual Studio")
            fits = MSVC_TOOLS in fix or MSVC_FIX in names
        if FIX not in message or not fits:
            problems.append(
                f"{path}:{inside[0].start[0] if inside else '?'}: "
                f"{WINDOWS_BUILD_TOOLS}'s fail({message!r}) has no Fix: line "
                "that fits it"
            )
    problems += [
        f"{path}: {WINDOWS_BUILD_TOOLS} refuses no {kind}"
        for kind in ("Visual Studio", "ccache")
        if kind not in kinds
    ]
    return problems


def main(paths: list[str]) -> int:
    """Read each file, print each failure without a fix; 1 when there is one."""
    if not paths:
        print(  # noqa: T201
            "No .bzl file given.\nFix: give the test //engine/bazel/toolchain:rules",
            file=sys.stderr,
        )
        return 1
    problems = []
    read_llvm = False
    read_msvc = False
    for path in paths:
        text = Path(path).read_text()
        problems += failures_without_fix(path, text)
        if "def _locked_llvm_impl" in text:
            read_llvm = True
            problems += llvm_failures_naming_xcode(path, text)
        if "def _msvc_impl" in text:
            read_msvc = True
            problems += msvc_failures_without_tools(path, text)
        if "def _build_tools_impl" in text:
            problems += windows_build_tools_failures(path, text)
    if not read_llvm:
        problems.append("No file given defines _locked_llvm_impl (repos.bzl).")
    if not read_msvc:
        problems.append("No file given defines _msvc_impl (repos.bzl).")
    for problem in problems:
        print(problem, file=sys.stderr)  # noqa: T201
    if problems:
        print(  # noqa: T201
            "Fix: end each message with a line 'Fix: <what to do>' "
            "on the system it fails on",
            file=sys.stderr,
        )
        return 1
    print(f"Each fail( of {len(paths)} files says how to fix it.")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
