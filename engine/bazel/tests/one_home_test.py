"""Hold what the Bazel build writes once to one home.

Part 2 wrote some things twice: the settings of which compiler builds on
macOS, cpptrace's definition, Accelerate's link option, the hand-written
search for the C++ toolchain, and the message of a place not built yet; part
8 adds the settings of the Windows places. Each now has one home, in
`engine/bazel/platforms/BUILD.bazel` or `engine/bazel/platforms.bzl`, and
this test fails, naming each second copy, when one comes back. A flag of
FLAG_LITERALS (the SQL runner's exported symbols, part 5 of the build loop)
is written once, in `engine/bazel/flags.bzl`.

    one_home_test.py --skips <skipped_on_linux.txt> <skipped_on_windows.txt>
        <skipped_on_macos.txt> <every Bazel file of ours ...>

The files are //:checked_bazel_files: every BUILD.bazel, .bzl,
MODULE.bazel and REPO.bazel of the repository the checks take. The tests
a run skips as incompatible are listed in one list a system,
engine/bazel/skipped_on_linux.txt, engine/bazel/skipped_on_windows.txt and
engine/bazel/skipped_on_macos.txt, and there alone: no Bazel file writes one
of their labels (the workflow's test holds bazel.yml to them). The three are
one scheme, read by one check:
each names that check (`python -m validation._bazel_runs skipped`, which
bazel.yml runs with the list of its system), opens with its `[change]`
section, and holds only `[row]` lines and lines of a label, a space and a
reason.
The tag "external" is written with "no-cache" beside it, in the same brackets.
A select on the place is written with platforms.bzl's sq_by_place, never
keyed on `@platforms//os:<x>` outside it, unless RAW_ALLOWED names it with
its reason.
String literals and calls are read with Python's tokenize (Starlark's tokens
are Python's), so a comment that names one is not counted.
"""

import ast
import io
import sys
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

PLATFORMS_BUILD = "engine/bazel/platforms/BUILD.bazel"
PLATFORMS_BZL = "engine/bazel/platforms.bzl"
FLAGS_BZL = "engine/bazel/flags.bzl"

# The settings written once, in the platforms' package.
SETTINGS = (
    "apple_on_macos",
    "llvm_on_macos",
    "sanitize_on_llvm_on_macos",
    "macos_arm64",
    "linux_x86_64",
    "linux_aarch64",
    "windows_x86_64",
    "windows_aarch64",
)

# The string literals written once, in platforms.bzl.
LITERALS = ("CPPTRACE_STATIC_DEFINE", "Accelerate")

# The flags written once, in flags.bzl: a compile's or a link's flag of
# DuckDB's or of ours (CLAUDE.md: our flags are in one file).
FLAG_LITERALS = ("-rdynamic",)

# The calls made once, in platforms.bzl.
CALLS = ("find_cc_toolchain",)

# Text that appears nowhere, comments included: the macro it named is gone.
GONE = ("sq_on_macos",)

# Text in platforms.bzl alone, once, inside one string: the constant every
# no_match_error's Fix: line ends with, for the places not built (ruling 11
# of docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md).
ONE_CONSTANT = "Windows builds the two stages of part 8 alone; the rest waits for #89"

_OPEN = {"(", "[", "{"}
_CLOSE = {")", "]", "}"}


@dataclass(frozen=True)
class Place:
    """Where a token is: a file of the repository and a line."""

    path: str
    line: int

    def __str__(self) -> str:
        """Return `path:line`."""
        return f"{self.path}:{self.line}"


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


def _calls(tokens: list[tokenize.TokenInfo]) -> Iterator[tuple[str, int, int]]:
    """Yield each call's name, its opening parenthesis and its closing one."""
    for i, token in enumerate(tokens[:-1]):
        if token.type != tokenize.NAME or tokens[i + 1].string != "(":
            continue
        depth = 0
        for j in range(i + 1, len(tokens)):
            if tokens[j].string in _OPEN:
                depth += 1
            elif tokens[j].string in _CLOSE:
                depth -= 1
                if depth == 0:
                    yield token.string, i + 1, j
                    break


def settings_named(path: str, text: str) -> Iterator[tuple[str, Place]]:
    """Yield the name of each config_setting and config_setting_group in a file.

    A name that is no one string literal (a comprehension's) is yielded as
    the text of its expression, so a setting named so is still seen.
    """
    tokens = _tokens(text)
    for name, start, end in _calls(tokens):
        if name not in {"config_setting", "config_setting_group"}:
            continue
        depth = 0
        for k in range(start, end):
            if tokens[k].string in _OPEN:
                depth += 1
            elif tokens[k].string in _CLOSE:
                depth -= 1
            elif (
                depth == 1
                and tokens[k].string == "name"
                and tokens[k + 1].string == "="
            ):
                expression = []
                inner = 0
                for t in tokens[k + 2 : end]:
                    if inner == 0 and t.string == ",":
                        break
                    inner += t.string in _OPEN
                    inner -= t.string in _CLOSE
                    expression.append(t)
                value = _string(expression[0]) if len(expression) == 1 else None
                shown = " ".join(_string(t) or t.string for t in expression)
                yield value or shown, Place(path, tokens[k].start[0])


def literals(path: str, text: str) -> Iterator[tuple[str, Place]]:
    """Yield each string literal of a file, with its place."""
    for token in _tokens(text):
        value = _string(token)
        if value is not None:
            yield value, Place(path, token.start[0])


def calls(path: str, text: str) -> Iterator[tuple[str, Place]]:
    """Yield the name of each call in a file, with its place."""
    tokens = _tokens(text)
    for name, start, _ in _calls(tokens):
        yield name, Place(path, tokens[start].start[0])


def text_places(path: str, text: str, needle: str) -> list[Place]:
    """Return the place of each line that holds `needle`, comments included."""
    return [
        Place(path, number)
        for number, line in enumerate(text.splitlines(), start=1)
        if needle in line
    ]


def loads(text: str) -> Iterator[str]:
    """Yield the label of each load statement of a file."""
    tokens = _tokens(text)
    for name, start, _ in _calls(tokens):
        if name == "load" and tokens[start - 1].start[1] == 0:
            label = _string(tokens[start + 1])
            if label is not None:
                yield label


def missing_loads(files: dict[str, str]) -> list[str]:
    """Return each loaded .bzl file of engine/ that is not among `files`."""
    problems = []
    for path, text in files.items():
        for label in loads(text):
            package, _, name = label.removeprefix("@").removeprefix("@").partition(":")
            if package.startswith("//"):
                wanted = f"{package[2:]}/{name}"
            elif not package:
                wanted = f"{Path(path).parent}/{name}"
            else:
                continue
            if wanted.startswith("engine/") and wanted not in files:
                problems.append(
                    f"{path} loads {wanted}, which //engine:bazel_files does not hold"
                )
    return problems


def _once(what: str, places: list[Place], home: str) -> list[str]:
    """Return a problem unless `places` is one place, in `home`."""
    if len(places) == 1 and places[0].path == home:
        return []
    found = ", ".join(str(p) for p in places) or "nowhere"
    return [f"{what} must be written once, in {home}; found: {found}"]


SKIPS = (
    "engine/bazel/skipped_on_linux.txt",
    "engine/bazel/skipped_on_windows.txt",
    "engine/bazel/skipped_on_macos.txt",
)

# The one check that reads both lists, as each names it in its header.
SKIP_CHECK = "python -m validation._bazel_runs skipped"


def skip_labels(text: str) -> list[str]:
    """Return the labels of the skip list's lines, every row's."""
    return [line.split()[0] for line in text.splitlines() if line.startswith("//")]


def skip_scheme(name: str, text: str) -> list[str]:
    """Return how a skip list leaves the one scheme both lists share.

    It names the one check that reads it, its first section is `[change]`,
    and each line but a comment or a blank is a `[row]` or a label, a space
    and a reason.
    """
    found = []
    if SKIP_CHECK not in text:
        found.append(f"{name} does not name its check, `{SKIP_CHECK}`")
    sections = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sections.append(line)
        elif not line.startswith("//") or not line.partition(" ")[2].strip():
            found.append(f"{name}:{number}: neither a [row] nor a label and its reason")
    if sections[:1] != ["[change]"]:
        found.append(f"{name} does not open with its [change] section")
    return found


def second_skip_lists(files: dict[str, str], skips: dict[str, str]) -> list[str]:
    """Return each place a Bazel file writes a label of a skip list."""
    # Each list's labels and each file's literals read once: read again for
    # every literal they took over 60 s on Windows' runner (part 7, task 22).
    labels = {name: set(skip_labels(listed)) for name, listed in skips.items()}
    strings = {path: list(literals(path, text)) for path, text in files.items()}
    return [
        f"{place}: {value} is listed in {name}, the one list of the tests "
        "skipped on its system"
        for name in skips
        for path in files
        for value, place in strings[path]
        if value in labels[name]
    ]


def external_without_no_cache(files: dict[str, str]) -> list[str]:
    """Return each place a Bazel file writes "external" alone.

    The tag "external" goes with "no-cache" in the same brackets: a test run
    every time must never put its results into the disk cache, which every
    run would then save again.
    """
    found = []
    for path, text in files.items():
        groups: list[list[tuple[str, int]]] = [[]]
        previous = None
        for token in _tokens(text):
            # A string followed by ":" is a dict's key, as sq_pytest's
            # {"external": True}, which writes both tags itself: no tag.
            if (
                token.string == ":"
                and previous is not None
                and groups[-1]
                and _string(previous) is not None
            ):
                groups[-1].pop()
            previous = token
            if token.string in _OPEN:
                groups.append([])
            elif token.string in _CLOSE and len(groups) > 1:
                group = groups.pop()
                values = {value for value, _ in group}
                found += [
                    f'{Place(path, line)}: the tag "external" without '
                    '"no-cache" beside it'
                    for value, line in group
                    if value == "external" and "no-cache" not in values
                ]
            else:
                value = _string(token)
                if value is not None:
                    groups[-1].append((value, token.start[0]))
    return found


# The prefix of a select's key that names an operating system directly. A
# select on the place reads platforms.bzl's (sq_by_place and its kin), whose
# no_match_error names the place not built; a target_compatible_with list of
# these constraints is no select, and stays allowed.
RAW_KEY = "@platforms//os:"

# The selects keyed on RAW_KEY that may stay so: (file, the name the select is
# assigned to or passed as) to the reason, which a reader of this file reads.
RAW_ALLOWED: dict[tuple[str, str], str] = {}


def _context(tokens: list[tokenize.TokenInfo], at: int) -> str:
    """Return the name a call at `at` is assigned to, passed as or returned by.

    Walks back from the call: the first `<name> =` met at the call's own
    depth or outside it, or the function whose `return` it is.
    """
    depth = 0
    for j in range(at - 1, -1, -1):
        text = tokens[j].string
        if text in _CLOSE:
            depth += 1
        elif text in _OPEN:
            depth -= 1
        elif depth <= 0 and text == "=" and tokens[j - 1].type == tokenize.NAME:
            return tokens[j - 1].string
        elif depth <= 0 and text == "return":
            for k in range(j, 0, -1):
                if tokens[k - 1].string == "def":
                    return tokens[k].string
    return "?"


def raw_place_selects(path: str, text: str) -> Iterator[tuple[str, Place]]:
    """Yield the context of each select of a file keyed on RAW_KEY, with its place."""
    tokens = _tokens(text)
    for name, start, end in _calls(tokens):
        if name != "select":
            continue
        depth = 0
        for k in range(start, end):
            if tokens[k].string in _OPEN:
                depth += 1
            elif tokens[k].string in _CLOSE:
                depth -= 1
            value = _string(tokens[k])
            if (
                depth == 2
                and value is not None
                and value.startswith(RAW_KEY)
                and tokens[k + 1].string == ":"
            ):
                yield _context(tokens, start - 1), Place(path, tokens[k].start[0])
                break


def raw_place_keys(path: str, text: str) -> Iterator[tuple[str, Place]]:
    """Yield the context of each dict key of a file starting RAW_KEY, with its place.

    Every such key outside a select's own parentheses (raw_place_selects
    names those): a dict named first and handed to select by its name
    (`select(_NAMED)`) is a select on the place as much as one written inline.
    """
    tokens = _tokens(text)
    inside = [(start, end) for name, start, end in _calls(tokens) if name == "select"]
    for k, token in enumerate(tokens[:-1]):
        value = _string(token)
        if (
            value is not None
            and value.startswith(RAW_KEY)
            and tokens[k + 1].string == ":"
            and not any(start < k < end for start, end in inside)
        ):
            yield _context(tokens, k), Place(path, token.start[0])


def raw_selects(files: dict[str, str]) -> list[str]:
    """Return each select keyed on an operating system outside platforms.bzl.

    A select whose dict is inline is named by the select's context; a dict
    keyed on an operating system anywhere else, by the dict's. One allowed by
    RAW_ALLOWED is left; an entry of RAW_ALLOWED that no select needs is a
    problem too, so the list never outlives its selects.
    """
    found = []
    used = set()
    for path, text in files.items():
        if path == PLATFORMS_BZL:
            continue
        selects = [("a select", *found) for found in raw_place_selects(path, text)]
        keys = [("a dict", *found) for found in raw_place_keys(path, text)]
        for what, context, place in selects + keys:
            if (path, context) in RAW_ALLOWED:
                used.add((path, context))
                continue
            found.append(
                f"{place}: {what} of {context} keyed on {RAW_KEY}<x>; "
                f"write it with sq_by_place ({PLATFORMS_BZL}), which fails "
                "on a place not built"
            )
    found += [
        f"RAW_ALLOWED names {path}'s select of {context}, which is no longer "
        "keyed on an operating system: take it off the list"
        for path, context in RAW_ALLOWED
        if (path, context) not in used and path in files
    ]
    return found


def problems(files: dict[str, str]) -> list[str]:
    """Return what is written more than once, or outside its one home."""
    found: list[str] = raw_selects(files)
    settings = [s for path, text in files.items() for s in settings_named(path, text)]
    for setting in SETTINGS:
        places = [place for name, place in settings if name == setting]
        found += _once(f'config_setting(name = "{setting}")', places, PLATFORMS_BUILD)
    found += [
        f"{place}: a config_setting named by an expression that may be one of "
        f"the platforms' ({name}): write it in {PLATFORMS_BUILD}"
        for name, place in settings
        if name not in SETTINGS
        and any(
            part in name for part in ("_on_macos", "macos_arm64", "linux_", "windows_")
        )
    ]
    strings = [s for path, text in files.items() for s in literals(path, text)]
    for literal in LITERALS:
        places = [place for value, place in strings if value == literal]
        found += _once(f'the string "{literal}"', places, PLATFORMS_BZL)
    for literal in FLAG_LITERALS:
        places = [place for value, place in strings if value == literal]
        found += _once(f'the flag "{literal}"', places, FLAGS_BZL)
    called = [c for path, text in files.items() for c in calls(path, text)]
    for call in CALLS:
        places = [place for name, place in called if name == call]
        found += _once(f"the call {call}(", places, PLATFORMS_BZL)
    for gone in GONE:
        found += [
            f"{place}: {gone} is gone; read sq_on_our_platforms from {PLATFORMS_BZL}"
            for path, text in files.items()
            for place in text_places(path, text, gone)
        ]
    places = [
        place
        for path, text in files.items()
        for place in text_places(path, text, ONE_CONSTANT)
    ]
    found += _once(f'the text "{ONE_CONSTANT}"', places, PLATFORMS_BZL)
    in_strings = [place for value, place in strings if ONE_CONSTANT in value]
    if places and len(in_strings) != 1:
        found.append(
            f'the text "{ONE_CONSTANT}" must be one string literal of '
            f"{PLATFORMS_BZL}, the constant every no_match_error's Fix: line "
            "ends with"
        )
    return found + missing_loads(files)


def main(argv: list[str]) -> int:
    """Return 0 when everything written once has one home."""
    given = argv[2 : 2 + len(SKIPS)]
    if (
        argv[1:2] != ["--skips"]
        or len(given) != len(SKIPS)
        or [Path(g).name for g in given] != [Path(s).name for s in SKIPS]
    ):
        print(  # noqa: T201
            f"one_home_test.py takes --skips {' '.join(SKIPS)} first.\n"
            "Fix: give it $(rootpath //engine/bazel:skipped_on_linux.txt), "
            "$(rootpath //engine/bazel:skipped_on_windows.txt) and "
            "$(rootpath //engine/bazel:skipped_on_macos.txt) after --skips "
            "in its BUILD.bazel",
            file=sys.stderr,
        )
        return 1
    skips = {
        name: Path(path).read_text(encoding="utf-8")
        for name, path in zip(SKIPS, given, strict=True)
    }
    if not skip_labels(skips[SKIPS[0]]):
        print(  # noqa: T201
            f"{given[0]} lists no test.\nFix: give one_home_test {SKIPS[0]}",
            file=sys.stderr,
        )
        return 1
    files = {
        path: Path(path).read_text(encoding="utf-8") for path in argv[2 + len(SKIPS) :]
    }
    if "engine/BUILD.bazel" not in files:
        print(  # noqa: T201
            "//engine:bazel_files holds no engine/BUILD.bazel.\n"
            "Fix: give //engine/bazel/tests:one_home_test every BUILD.bazel and "
            ".bzl under engine/ (sq_bazel_files, engine/bazel/bazel_files.bzl)",
            file=sys.stderr,
        )
        return 1
    found = (
        problems(files)
        + [f for name, text in skips.items() for f in skip_scheme(name, text)]
        + second_skip_lists(files, skips)
        + external_without_no_cache(files)
    )
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    if found:
        print(  # noqa: T201
            f"Fix: read the one home ({PLATFORMS_BZL}, {FLAGS_BZL}, "
            "//engine/bazel/platforms, "
            f"{' and '.join(SKIPS)}) in place of each second copy, write "
            'each skip list by their one scheme, and write "no-cache" '
            'beside each "external"',
            file=sys.stderr,
        )
        return 1
    print(f"{len(files)} files: everything written once has one home.")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
