"""The types of a ``just`` command that Bazel runs, in one Bazel run.

A type of a task is a recipe ``_<task>-<type>``; one whose ``[metadata]``
says ``bazel`` is a selection of Bazel's tests (``SELECTIONS``), by a tag or
by packages (docs/specs/bazel.md §6.10). Each selection is written once, as
data, and gives both its query expression (``Selection.query``) and the same
test in Python (``Selection.holds``), so a command's Bazel types cost one
``bazel query`` of their union, each label sorted into its types by its tags
and package (``found``), and one ``bazel test`` over the labels
(``--target_pattern_file``), in one flavour, going on past a failure: each
Bazel call pays its analysis once. A type that names no test fails, as
Bazel's exit 4, "no test targets", does. The closing table's row of each
type is read back from the run's build events (``rows``), by its labels.

Two guards hold the table whole (``tests/validation/test__bazel_real.py``):
every test tagged ``check`` lies in a check type's selection, so a new kind
of check cannot be left out of ``just check local all``; and the
selection of ``test python`` with the full tier's twins (``TWINS``) is
``tests(//tests/...)`` less ``PYTHON_EXCLUDED``.

The full tier's types are rows of ``engine/bazel/full.sh`` (``ROWS``):
``test sanitize``, ``mutate``, ``coverage`` and ``fuzz`` run their rows
there (``rows_test``), ``fast`` taking Bazel's cached results
(``--cached``), ``deep`` rerunning every test; ``test leaks`` runs the
``leaks_*`` tests of the release row alone, in its flavour; ``fuzz`` with a
``seconds=`` other than 60 runs each merge of its corpus instead
(``full_type``).

``sweep`` runs a type's tests at ``fast``, then afresh, and names each test
that passed from a cache in the first and failed in the second, a missed
rerun (``missed``, read from the two runs' build events). ``dry=yes`` asks
Bazel which tests are out of date (``--check_tests_up_to_date``, a row's
through ``full.sh --check``) and runs none; at ``deep`` every test would
run, so nothing is asked (a build type, which keeps no results to rerun,
is still asked). ``verify``'s by-change tier is ``tier``: every
test less those tagged ``full`` or ``push`` (``LEFT_OUT``), in one Bazel run
in ``dev``.

Every Bazel command ``just`` starts has ``DEVELOPER_DIR`` set to the Xcode
the tools' proof accepts (``environment``). Bazel is ``SQ_BAZEL``, else the
checkout's ``tools/bin/bazel``, as for ``engine/bazel/full.sh``. Run as
``python -m validation._bazel <task> <type> <depth>``, a recipe's body, it
runs that type alone. It imports the standard library alone.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from validation import _bazel_runs, _tools

DEPTHS = ("fast", "deep")
"""How far Bazel's caches are trusted: ``deep`` reruns every test."""

NO_TESTS = 4
"""Bazel's exit code when no test target was found: a failure here."""

LEFT_OUT = ("full", "push")
"""The tags the by-change tier and every type here leave out: the full
tier's, and ``push``, a test run at push time (``.githooks/pre-push``) and by
GitHub's by-change runs instead, whose filter leaves out ``full`` alone
(``pins_test``, which reads git's state Bazel does not see)."""

_LEFT_OUT = "|".join(LEFT_OUT)


def _tagged(tag: str) -> str:
    """Return the tests tagged `tag`, those tagged ``LEFT_OUT`` out (the
    full tier's, a test's twins, and the push's)."""
    return (
        f'attr(tags, "\\b{tag}\\b", tests(//...)) '
        f'except attr(tags, "\\b({_LEFT_OUT})\\b", tests(//...))'
    )


def _patterns(patterns: Sequence[str]) -> str:
    """Return target patterns as a query expression: ``-p`` is ``- p``, and
    a pattern after the first is ``+ p``, read in order as Bazel reads them."""
    words = []
    for at, pattern in enumerate(patterns):
        if pattern.startswith("-"):
            words.append(f"- {pattern[1:]}")
        else:
            words.append(f"+ {pattern}" if at else pattern)
    return " ".join(words)


def _matches(pattern: str, label: str) -> bool:
    """Return whether the target pattern `pattern` (``//a/...`` or a label)
    names `label`."""
    if pattern == "//...":
        return True
    if pattern.endswith("/..."):
        package = pattern.removeprefix("//").removesuffix("/...")
        found = label.removeprefix("//").partition(":")[0]
        return (
            package in ("", ".") or found == package or found.startswith(package + "/")
        )
    return pattern == label


def _within(label: str, patterns: Sequence[str]) -> bool:
    """Return whether `patterns`, read in order as Bazel does, name `label`."""
    named = False
    for pattern in patterns:
        if pattern.startswith("-"):
            named = named and not _matches(pattern[1:], label)
        else:
            named = named or _matches(pattern, label)
    return named


@dataclass(frozen=True)
class Selection:
    """The tests of one type, written once: its query and its test of a
    label are both read from these fields.

    Attributes
    ----------
    tag : str or None
        Its tests are those tagged `tag`, those tagged ``LEFT_OUT`` out.
    patterns : tuple of str
        Else the tests of these target patterns (``-p`` leaves ``p`` out),
        the checks and those tagged ``LEFT_OUT`` out.
    name : str or None
        With `patterns`: the tests whose label this regular expression finds
        alone, the full tier's kept (another Python's twins).
    build_only : bool
        ``bazel build`` its targets, not ``bazel test``.
    """

    tag: str | None = None
    patterns: tuple[str, ...] = ()
    name: str | None = None
    build_only: bool = False

    @property
    def query(self) -> str:
        """Its Bazel query expression."""
        if self.tag is not None:
            return _tagged(self.tag)
        tests = f"tests({_patterns(self.patterns)})"
        if self.name is not None:
            return f'filter("{self.name}", {tests})'
        return f'{tests} except attr(tags, "\\b(check|{_LEFT_OUT})\\b", {tests})'

    def holds(self, label: str, tags: Collection[str]) -> bool:
        """Return whether a test, `label` tagged `tags`, is one of its own.

        The query's own test in Python, for a test of any selection's answer
        (``found``); ``test__bazel_real`` holds the two equal on the real Bazel.
        """
        if self.tag is not None:
            return self.tag in tags and not set(LEFT_OUT) & set(tags)
        if not _within(label, self.patterns):
            return False
        if self.name is not None:
            return re.search(self.name, label) is not None
        return not {"check", *LEFT_OUT} & set(tags)


CXX = (
    "//engine/...",
    "-//engine/extension/...",
    "-//engine/module/...",
    "-//engine/wheel/...",
    "-//engine/sqllogic/...",
    "-//engine/bazel/duckdb/...",
    "//engine/bazel/duckdb/tests/...",
)
"""Our C++ in a flavour: ``engine/bazel/full.sh``'s ``CXX`` patterns, word for
word (``test__bazel`` holds them equal)."""


CHECKS = (
    "format",
    "lint",
    "spelling",
    "typing",
    "docstrings",
    "analysis",
    "includes",
    "headers",
    "links",
    "libraries",
    "devdata",
    "stubs",
    "workflows",
)
"""The types of ``check`` that Bazel runs, each its tests tagged
``check_<type>`` (part 6's tags, and part 7's ``headers``, ``links``,
``libraries`` and ``stubs``)."""

SELECTIONS: dict[tuple[str, str], Selection] = {
    **{("check", kind): Selection(tag=f"check_{kind}") for kind in CHECKS},
    ("test", "python"): Selection(patterns=("//tests/...",)),
    ("test", "engine"): Selection(patterns=CXX),
    # Its sanitized twins (:sql_sanitized) are the full tier's.
    ("test", "sql"): Selection(patterns=("//engine/extension/...",)),
    # What test engine tests, built and not run.
    ("build", "engine"): Selection(patterns=CXX, build_only=True),
    # Sphinx's html and doctest builders over the docs (//:docs_test).
    ("build", "docs"): Selection(tag="check_docs"),
    **{
        ("validate", area): Selection(
            patterns=("//validation/...",), name=f":validate_{area}_test$"
        )
        for area in ("gram", "linalg", "dist", "agg", "preprocessing")
    },
}
"""Each Bazel type of a task, by ``(task, type)``."""

TWINS = 'filter("_(py313|py314|slow)$", tests(//tests/...))'
"""The full tier's other targets of each Python test file: each other
version's twin and the slow tier (``_bazel_runs.TWINS``)."""

_FORMATTED = "the format check of its own files (sq_checks), check format's"
_LINTED = "the lint check of its own files (sq_checks), check lint's"
_SPELT = "the spelling check of its own files (sq_checks), check spelling's"

PYTHON_EXCLUDED = {
    "//tests:coverage_test": (
        "the Python coverage gate, every Python test once more under "
        "pytest-cov: the full tier's row python-coverage"
    ),
    **{
        f"//tests{package}:{check}": why
        for package in (
            "",
            "/checks",
            "/docs",
            "/engine",
            "/githooks",
            "/library",
            "/validation",
        )
        for check, why in (
            ("format", _FORMATTED),
            ("lint", _LINTED),
            ("spelling", _SPELT),
        )
    },
    "//tests:format_assumed": _FORMATTED,
    "//tests:lint_assumed": _LINTED,
    "//tests:spelling_assumed": _SPELT,
    "//tests/engine:spelling_data": _SPELT,
    "//tests/validation:spelling_data": _SPELT,
}
"""Each test of ``//tests/...`` that ``test python`` leaves out, but the
twins, with its reason."""


PYTHONS = ("3.12", "3.13", "3.14")
"""The Python versions the tests run on; the first is ``test python``'s."""


ROWS: dict[tuple[str, str], tuple[str, ...]] = {
    ("sanitize", "macos"): ("llvm-dev", "tsan", "lsan", "tysan", "sanitized-sql"),
    ("sanitize", "linux"): ("tsan", "lsan"),
    # Its leaks_* tests alone (LEAKS), in the row's flavour.
    ("leaks", "macos"): ("release",),
    ("fuzz", "macos"): ("fuzzing",),
    ("mutate", "macos"): ("mutate",),
    ("coverage", "macos"): ("coverage", "python-coverage"),
}
"""The full tier's types of ``test``, by ``(type, place)``: the rows of
``engine/bazel/full.sh --place <place>`` each runs (ruling 7 of part 7a);
``test__bazel`` holds each a row ``full.sh --rows`` prints."""

TWINS_ROW = "dev"
"""The row of full.sh whose targets are the twins ``python=3.13``, ``3.14``
or ``all`` adds to ``test python``: they run by its selection (``python``),
in the command's one Bazel run and flavour, never by full.sh."""

TIER = "//..."
"""The by-change tier's pattern: every test, those tagged ``LEFT_OUT`` out by
the tier's tag filter (``tier``)."""

LEAKS = Selection(patterns=("//engine/...",), name=r":leaks_\w+$")
"""``test leaks``: macOS's ``leaks`` on each group's release program, the
release row's ``leaks_<group>`` tests (engine/bazel/leaks.bzl)."""

MERGES = 'attr(name, "^merge_", //engine/fuzz:all)'
"""The merges of the fuzz corpus and what they run: a merge is an
``sh_binary``, ``bazel run //engine/fuzz:merge_<target> -- <seconds>``
(engine/bazel/fuzz.bzl); ``merge_<target>_program`` is the program it runs."""

FUZZ_SECONDS = "60"
"""The fuzzing row's seconds a target: ``seconds=`` other than it merges."""


def python(versions: str) -> tuple[Selection, ...]:
    """Return ``test python``'s selection on `versions` (``python=``).

    Parameters
    ----------
    versions : str
        One version, a list as ``3.12,3.14``, or ``all``.

    Returns
    -------
    tuple of Selection
        3.12's targets, and each other version's twins (``_py313``), the
        slow tier's out: the twins are the full tier's, named here by hand.

    Raises
    ------
    ValueError
        For a version the project does not test on, with its ``Fix:``.
    """
    chosen = PYTHONS if versions == "all" else tuple(versions.replace(",", " ").split())
    unknown = [v for v in chosen if v not in PYTHONS]
    if unknown or not chosen:
        msg = (
            f"python={versions} is not a version the project tests on: "
            f"{' '.join(PYTHONS)}\nFix: just python=3.13 ..., python=3.12,3.14 or "
            "python=all"
        )
        raise ValueError(msg)
    return tuple(
        SELECTIONS["test", "python"]
        if version == PYTHONS[0]
        else Selection(
            patterns=("//tests/...",),
            name=f"(?<!_slow)_py{version.replace('.', '')}$",
        )
        for version in chosen
    )


def selections(
    task: str, kind: str, environ: Mapping[str, str]
) -> tuple[Selection, ...]:
    """Return the selections of the type `kind` of `task`, under the options
    of `environ` (``python=`` for ``test python``)."""
    if (task, kind) == ("test", "python"):
        return python(environ.get("SQ_PYTHON", PYTHONS[0]))
    return (SELECTIONS[task, kind],)


class NoTests(Exception):  # noqa: N818
    """A selection that names no test; its text is what the user reads."""


class QueryFailed(Exception):  # noqa: N818
    """Bazel's query failed; its text is Bazel's error."""


def _say(text: str, *, err: bool = False) -> None:
    """Print `text` at once."""
    print(text, file=sys.stderr if err else sys.stdout, flush=True)


def bazel(root: Path) -> str:
    """Return the Bazel to run: ``SQ_BAZEL``, else `root`'s locked one."""
    return os.environ.get("SQ_BAZEL") or str(root / "tools" / "bin" / "bazel")


def environment() -> dict[str, str]:
    """Return the environment of a Bazel command: this one, and on macOS
    ``DEVELOPER_DIR`` the Xcode the tools' proof accepts."""
    found = dict(os.environ)
    developer = _tools.developer_dir()
    if developer is not None:
        found["DEVELOPER_DIR"] = developer
    return found


def _named(chosen: Sequence[Selection]) -> str:
    """Return the types `chosen` are the selections of, as a sentence."""
    names = [
        f"{task} {kind}"
        for (task, kind), selection in SELECTIONS.items()
        if selection in chosen
    ]
    return ", ".join(names) or "the selection"


def no_tests(named: str) -> NoTests:
    """Return the failure of the type `named`, whose selection names no test."""
    return NoTests(
        f"{named}: Bazel's query names no test, so nothing would run.\n"
        "Fix: tag its tests (check_<type> for a check), or correct its "
        "selection in validation/_bazel.py's SELECTIONS"
    )


def _run_query(root: Path, expression: str, *options: str) -> str:
    """Return what Bazel's query of `expression` prints, with `options`."""
    done = subprocess.run(
        [bazel(root), "query", *options, expression],
        cwd=root,
        env=environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        msg = (
            f"bazel query {expression} failed (exit {done.returncode}):\n{done.stderr}"
        )
        raise QueryFailed(msg)
    return done.stdout


def query(root: Path, expression: str) -> list[str]:
    """Return the labels Bazel's query of `expression` finds, sorted.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    expression : str
        A query expression.

    Returns
    -------
    list of str
        The labels.

    Raises
    ------
    QueryFailed
        When the query fails.
    """
    found = _run_query(root, expression, "--output=label")
    return sorted(line for line in found.splitlines() if line.strip())


def tagged(root: Path, expression: str) -> dict[str, list[str]]:
    """Return each test Bazel's query of `expression` finds, with its tags.

    One query, its answer as JSON a target (``streamed_jsonproto``), the
    tags alone of each rule's attributes.

    Raises
    ------
    QueryFailed
        When the query fails.
    """
    found = _run_query(
        root,
        expression,
        "--output=streamed_jsonproto",
        "--proto:output_rule_attrs=tags",
        "--noproto:rule_inputs_and_outputs",
        "--noproto:locations",
    )
    tests: dict[str, list[str]] = {}
    for line in found.splitlines():
        if not line.strip():
            continue
        rule = json.loads(line).get("rule")
        if not isinstance(rule, dict):
            continue
        tags = next(
            (
                a.get("stringListValue", [])
                for a in rule.get("attribute", [])
                if a.get("name") == "tags"
            ),
            [],
        )
        tests[str(rule["name"])] = [str(tag) for tag in tags]
    return tests


def found(root: Path, kinds: Mapping[str, Sequence[Selection]]) -> dict[str, list[str]]:
    """Return each type's labels, by one query of the union of them all.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    kinds : mapping of str to sequence of Selection
        Each type's selections.

    Returns
    -------
    dict of str to list of str
        Each type's labels, sorted; an empty list for a type that names no
        test, which its caller fails (``no_tests``).

    Raises
    ------
    QueryFailed
        When the query fails.
    """
    union = [s for chosen in kinds.values() for s in chosen]
    tests = tagged(root, " + ".join(f"({s.query})" for s in union))
    return {
        kind: sorted(
            label
            for label, tags in tests.items()
            if any(s.holds(label, tags) for s in chosen)
        )
        for kind, chosen in kinds.items()
    }


def labels(root: Path, chosen: Sequence[Selection]) -> list[str]:
    """Return the labels the union of `chosen` names, by one query.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    chosen : sequence of Selection
        The selections.

    Returns
    -------
    list of str
        The labels, sorted.

    Raises
    ------
    NoTests
        When they name no test.
    """
    answer = query(root, " + ".join(f"({s.query})" for s in chosen))
    if not answer:
        raise no_tests(_named(chosen))
    return answer


def needs_llvm(root: Path) -> list[str]:
    """Return the flavours of the locked LLVM alone on macOS, as
    ``engine/bazel/flags.bzl``'s ``SQ_NEEDS_LLVM`` names them; none in a
    scratch repository that has no such file."""
    flags = root / "engine" / "bazel" / "flags.bzl"
    if not flags.exists():
        return []
    text = flags.read_text(encoding="utf-8")
    found = re.search(r"^SQ_NEEDS_LLVM = \[(.*?)\]", text, re.MULTILINE | re.DOTALL)
    if found is None:
        msg = "engine/bazel/flags.bzl has no SQ_NEEDS_LLVM list this reads"
        raise ValueError(msg)
    return re.findall(r'"([^"]+)"', found[1])


def flavors(root: Path) -> list[str]:
    """Return ``.bazelrc``'s flavours: each config that sets the suffix."""
    text = (root / ".bazelrc").read_text(encoding="utf-8")
    return re.findall(r"^build:(\S+) --platform_suffix=", text, re.MULTILINE)


def unknown_flavor(root: Path, flavor: str) -> str | None:
    """Return why `flavor` is no flavour of `root`'s ``.bazelrc``, with its
    ``Fix:`` line; None when it is one (or there is no ``.bazelrc``)."""
    known = flavors(root) if (root / ".bazelrc").exists() else [flavor]
    if flavor in known:
        return None
    return (
        f"flavor={flavor} is no flavour of .bazelrc: {', '.join(known)}.\n"
        "Fix: just flavor=dev ..."
    )


def reads_flavor(root: Path, task: str, kind: str) -> bool:
    """Return whether the type `kind` of `task` reads ``flavor=``, as its
    recipe's ``[metadata]`` in `root`'s justfile says."""
    # Imported here: the command imports this module.
    from validation import _command

    found = _command.types(root, task).get(kind)
    return found is not None and "flavor" in found.options


def system() -> str:
    """Return this machine's system, by the grammar's word."""
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def configs(root: Path, flavor: str, place: str | None = None) -> list[str]:
    """Return the options naming `flavor`: on macOS a flavour of the locked
    LLVM alone takes ``--config=llvm`` first, as full.sh's rows do."""
    llvm = (place or system()) == "macos" and flavor in needs_llvm(root)
    return [*(["--config=llvm"] if llvm else []), f"--config={flavor}"]


def test(
    root: Path,
    labels: Sequence[str],
    *,
    build_only: bool,
    flavor: str,
    depth: str,
    dry: bool,
    events: Path,
    tag_filters: str | None = None,  # noqa: PT028 (no pytest test: Bazel's verb)
) -> int:
    """Run the tests `labels` in one Bazel command.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    labels : sequence of str
        The tests, as ``found`` sorted them into types: no query is asked.
    build_only : bool
        ``bazel build`` them, not ``bazel test``.
    flavor : str
        The flavour (``.bazelrc``'s config).
    depth : str
        ``fast`` takes Bazel's cached results; ``deep`` runs every test.
    dry : bool
        Ask which tests are out of date (``--check_tests_up_to_date``), and
        run none.
    events : Path
        Where the build events go.
    tag_filters : str or None
        Bazel's ``--test_tag_filters``, when `labels` are patterns.

    Returns
    -------
    int
        Bazel's exit code, 4 (no test target) as 1. When `dry`, 0 for
        Bazel's answer (0, or 1 for a test out of date) once the analysis,
        proved first, passed; else the analysis's code, Bazel's, or 1 when
        it wrote no events.

    Raises
    ------
    ValueError
        For a depth it does not know.
    NoTests
        When `labels` is empty.
    """
    if depth not in DEPTHS:
        msg = f"depth {depth} is none of {', '.join(DEPTHS)}"
        raise ValueError(msg)
    if not labels:
        raise no_tests("the command")
    with tempfile.TemporaryDirectory() as scratch:
        patterns = Path(scratch) / "labels.txt"
        patterns.write_text("".join(f"{label}\n" for label in labels), encoding="utf-8")
        command = [
            bazel(root),
            "build" if build_only else "test",
            *configs(root, flavor),
            "--keep_going",
            "--skip_incompatible_explicit_targets",
            # A failed test's log, so the command names what failed.
            "--test_output=errors",
            f"--target_pattern_file={patterns}",
            f"--build_event_json_file={events}",
        ]
        if tag_filters is not None:
            command.append(f"--test_tag_filters={tag_filters}")
        if depth == "deep" and not build_only:
            command.append("--nocache_test_results")
        if dry:
            command.append(
                "--check_up_to_date" if build_only else "--check_tests_up_to_date"
            )
            analysed = analysis(root, flavor, patterns)
            if analysed != 0:
                return analysed
        _say(f"$ {' '.join(command)}")
        code = subprocess.run(
            command, cwd=root, env=environment(), check=False
        ).returncode
    if dry:
        return dry_code(code, events)
    return 1 if code == NO_TESTS else code


OUT_OF_DATE = 1
"""Bazel 9.3.3's exit under ``--check_tests_up_to_date`` (and a build's
``--check_up_to_date``) when a test or a target is out of date: its
BUILD_FAILURE, the code a package that fails to load or analyse also gives,
which its build events tell apart in neither under ``--keep_going``. So a dry
run proves the analysis first (``analysis``)."""


def analysis(root: Path, flavor: str, patterns: Path) -> int:
    """Analyse the targets of the file `patterns` in `flavor`, building
    nothing (``bazel build --nobuild``), and return Bazel's code: 0 when
    every package loads and every target analyses.

    A dry run's 1 is its answer only after this passed: Bazel answers 1 to
    an out-of-date test and to a broken BUILD file alike (``OUT_OF_DATE``).
    """
    # `bazel build` reads none of .bazelrc's `test:` lines, so a failure of
    # the test configuration alone passes here and still reads "out of date".
    command = [
        bazel(root),
        "build",
        *configs(root, flavor),
        "--keep_going",
        "--skip_incompatible_explicit_targets",
        "--nobuild",
        f"--target_pattern_file={patterns}",
    ]
    _say(f"$ {' '.join(command)}")
    code = subprocess.run(command, cwd=root, env=environment(), check=False).returncode
    if code != 0:
        _say(
            f"The analysis failed (exit {code}): Bazel could not say which tests "
            "are out of date.\nFix: read Bazel's errors above, then "
            "tools/bin/bazel build --nobuild <the patterns> until it passes",
            err=True,
        )
    return code


def dry_code(code: int, events: Path) -> int:
    """Return a dry run's code from Bazel's `code` and its `events`: 0 for
    its answer (0, or ``OUT_OF_DATE``) with events written, else Bazel's code,
    or 1 when it wrote none."""
    if code not in (0, OUT_OF_DATE):
        return 1 if code == NO_TESTS else code
    if not events.exists() or events.stat().st_size == 0:
        _say(
            "Bazel wrote no build events: it said nothing of the tests.\n"
            "Fix: read Bazel's errors above",
            err=True,
        )
        return 1
    return 0


@dataclass(frozen=True)
class Row:
    """What happened to the tests of one type in a Bazel run.

    Attributes
    ----------
    type : str
        The type.
    passed : int
        Tests that ran and passed.
    failed : int
        Tests that failed, or did not run for a failed build.
    cached : int
        Tests whose passing result came from a cache.
    skipped : int
        Tests skipped as incompatible with this machine.
    would_run : int
        Tests a dry run found out of date.
    built : bool
        Its targets were built, not run (``bazel build``): `passed` counts
        those built.
    dry : bool
        Bazel was only asked which are out of date: `cached` counts those
        that are not.
    """

    type: str
    passed: int
    failed: int
    cached: int
    skipped: int
    would_run: int
    built: bool = False
    dry: bool = False

    @property
    def code(self) -> int:
        """1 when a test failed, or when none ran or passed here; else 0."""
        if self.failed:
            return 1
        return 0 if self.passed or self.cached or self.would_run else 1

    @property
    def said(self) -> str:
        """The row's words in the closing table."""
        total = self.passed + self.failed + self.cached + self.skipped + self.would_run
        skipped = f", {self.skipped} skipped (incompatible)" if self.skipped else ""
        what = "targets" if self.built else "tests"
        if self.would_run:
            return f"would run: {self.would_run} of {total} {what}{skipped}"
        if self.dry and (self.cached or not total):
            return f"would be skipped: {self.cached} up to date{skipped}"
        if self.failed:
            return f"failed: {self.failed} of {total} {what}{skipped}"
        if not (self.passed or self.cached):
            done = "target built" if self.built else "test ran"
            return f"failed: no {done} here, {total} skipped (incompatible)"
        if self.built:
            fresh = f", {self.cached} up to date" if self.cached else ""
            return f"passed: {self.passed} built{fresh}{skipped}"
        return f"passed: {self.passed} ran, {self.cached} cached{skipped}"


def _events(path: Path) -> Iterator[dict[str, object]]:
    """Yield each event of the build-event file `path`."""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def _dry(path: Path) -> bool:
    """Return whether the run of `path` was ``--check_tests_up_to_date``, or
    a build's ``--check_up_to_date``."""
    for event in _events(path):
        line = event.get("structuredCommandLine")
        if not isinstance(line, dict) or line.get("commandLineLabel") != "canonical":
            continue
        for section in line.get("sections", []):
            for option in section.get("optionList", {}).get("option", []):
                if option.get("optionName") in (
                    "check_tests_up_to_date",
                    "check_up_to_date",
                ):
                    return True
    return False


def _built(path: Path) -> set[str]:
    """Return the targets the run of `path` completed with success."""
    found = set()
    for event in _events(path):
        key = event.get("id", {})
        completed = event.get("completed")
        if (
            isinstance(key, dict)
            and "targetCompleted" in key
            and isinstance(completed, dict)
            and completed.get("success") is True
        ):
            found.add(str(key["targetCompleted"]["label"]))
    return found


def rows(
    events: Path, kinds: Mapping[str, Sequence[str]], *, built: bool = False
) -> list[Row]:
    """Return each type's row, read from a Bazel run's build events.

    Parameters
    ----------
    events : Path
        The build-event file.
    kinds : mapping of str to sequence of str
        Each type's labels, in the table's order.
    built : bool
        The run was ``bazel build``: a label passed when it was built.

    Returns
    -------
    list of Row
        One a type. A label with no passing result was not run: a failure,
        or in a dry run (``--check_tests_up_to_date``) a test that would
        run, whose result has no status. Of a build, a label not built is a
        failure, or in a dry run (``--check_up_to_date``) one that would be.
    """
    present = events.exists() and events.stat().st_size > 0
    outcomes = {o.label: o for o in _bazel_runs.tested(events)} if present else {}
    done = _built(events) if present and built else set()
    skipped = set(_bazel_runs.skipped(events)) if present else set()
    dry = present and _dry(events)
    # Bazel calls a test that takes no cached result up to date all the same.
    uncached = set(_bazel_runs.uncached(events)) if dry else set()
    found = []
    for kind, names in kinds.items():
        count = dict.fromkeys(("passed", "failed", "cached", "skipped", "would_run"), 0)
        for label in names:
            outcome = outcomes.get(label)
            passed = outcome is not None and outcome.status in ("PASSED", "FLAKY")
            if label in skipped:
                count["skipped"] += 1
            elif built and dry:
                count["cached" if label in done else "would_run"] += 1
            elif built:
                count["passed" if label in done else "failed"] += 1
            elif dry:
                # A test out of date has no status, or none at all.
                fresh = passed and label not in uncached
                count["cached" if fresh else "would_run"] += 1
            elif outcome is None or not passed:
                count["failed"] += 1
            else:
                count["cached" if outcome.cached else "passed"] += 1
        found.append(Row(kind, **count, built=built, dry=dry))
    return found


PASSING = ("PASSED", "FLAKY")
"""Bazel's words for a test that passed."""

MISSED_FIX = (
    "Fix: declare what it reads in its target (data, deps or env in its "
    "BUILD.bazel), so a change to it reruns the test; "
    "bazel test --nocache_test_results <label> runs it afresh"
)
"""What a missed rerun's line ends with."""


def tier(root: Path, *, depth: str, dry: bool, events: Path) -> int:
    """Run the by-change tier: every test, those tagged ``LEFT_OUT`` out, in
    one Bazel run in ``dev`` (``verify``'s, ruling 8 of part 7a).

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    depth : str
        ``fast`` takes Bazel's cached results; ``deep`` runs every test.
    dry : bool
        Ask which tests are out of date, and run none.
    events : Path
        Where the build events go.

    Returns
    -------
    int
        As ``test``.
    """
    return test(
        root,
        [TIER],
        build_only=False,
        flavor="dev",
        depth=depth,
        dry=dry,
        events=events,
        tag_filters=",".join(f"-{tag}" for tag in LEFT_OUT),
    )


def would_run(events: Path) -> list[str]:
    """Return the tests a dry run's events (``--check_tests_up_to_date``)
    found out of date: each chosen, not skipped, with no passing result; and
    each that takes no cached result (``external``, ``no-cache``), which
    Bazel calls up to date though it runs each time."""
    if not events.exists() or events.stat().st_size == 0:
        return []
    passed = {o.label for o in _bazel_runs.tested(events) if o.status in PASSING}
    passed -= set(_bazel_runs.uncached(events))
    skipped = set(_bazel_runs.skipped(events))
    return [
        label
        for label in _bazel_runs.selected(events)
        if label not in passed and label not in skipped
    ]


def missed(fast: Path, deep: Path) -> list[str]:
    """Return each test that passed from a cache in the run `fast` and failed
    afresh in the run `deep`: a missed rerun, an input it reads and does not
    declare (docs/specs/bazel.md §6.10).

    Parameters
    ----------
    fast, deep : Path
        The two runs' build-event files, in one flavour.

    Returns
    -------
    list of str
        The labels, sorted. A test of `deep` failed when its result is not a
        pass, or when it was chosen, not skipped, and has none (its build
        failed).
    """
    present = [p for p in (fast, deep) if p.exists() and p.stat().st_size > 0]
    if len(present) < len((fast, deep)):
        return []
    cached = {
        o.label for o in _bazel_runs.tested(fast) if o.cached and o.status in PASSING
    }
    results = {o.label: o.status for o in _bazel_runs.tested(deep)}
    chosen = set(_bazel_runs.selected(deep)) - set(_bazel_runs.skipped(deep))
    failed = {label for label, status in results.items() if status not in PASSING}
    failed |= {label for label in chosen if label not in results}
    return sorted(cached & failed)


def say_missed(holes: Sequence[str]) -> None:
    """Print each missed rerun of `holes`, then its ``Fix:``."""
    for label in holes:
        _say(
            f"\n{label}: a missed rerun: it passed from Bazel's cache, and "
            "fails afresh: an input it reads and does not declare.",
            err=True,
        )
    if holes:
        _say(MISSED_FIX, err=True)


def sweep(
    root: Path,
    labels: Sequence[str],
    *,
    build_only: bool,
    flavor: str,
    folder: Path,
) -> tuple[int, Path, list[str]]:
    """Run `labels` at ``fast``, then afresh, and compare (``sweep``).

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    labels : sequence of str
        The tests.
    build_only : bool
        ``bazel build`` them: a build keeps no results, so it runs once.
    flavor : str
        The flavour of both runs.
    folder : Path
        Where each run's build events go (``fast.json``, ``deep.json``).

    Returns
    -------
    tuple of int, Path and list of str
        The second run's code, its events (the command's rows) and each
        missed rerun (``missed``); the code is 1 when there is one.
    """
    deep = folder / "deep.json"
    if build_only:
        code = test(
            root,
            labels,
            build_only=True,
            flavor=flavor,
            depth="fast",
            dry=False,
            events=deep,
        )
        return code, deep, []
    fast = folder / "fast.json"
    test(
        root,
        labels,
        build_only=False,
        flavor=flavor,
        depth="fast",
        dry=False,
        events=fast,
    )
    code = test(
        root,
        labels,
        build_only=False,
        flavor=flavor,
        depth="deep",
        dry=False,
        events=deep,
    )
    holes = missed(fast, deep)
    return (code or (1 if holes else 0)), deep, holes


def place_rows(root: Path, place: str) -> list[str]:
    """Return the rows of ``engine/bazel/full.sh --place <place>``, in its
    order (``--rows``).

    Raises
    ------
    QueryFailed
        When full.sh does not answer.
    """
    script = root / "engine" / "bazel" / "full.sh"
    done = subprocess.run(
        ["bash", str(script), "--place", place, "--rows"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        msg = f"full.sh --place {place} --rows failed:\n{done.stderr}"
        raise QueryFailed(msg)
    return done.stdout.split()


def rows_test(
    root: Path,
    rows: Sequence[str],
    *,
    place: str,
    depth: str,
    events: Path,
    dry: bool = False,
) -> int:
    """Run `rows` of ``engine/bazel/full.sh --place <place>``.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    rows : sequence of str
        The rows (``ROWS``), run in full.sh's order, each one Bazel run,
        every one even when another fails; none names every row.
    place : str
        The place whose rows they are.
    depth : str
        ``fast`` takes Bazel's cached results (``--cached``); ``deep`` runs
        every test again.
    events : Path
        The folder each row's build events go to, ``<row>.json``.
    dry : bool
        Ask which tests are out of date (``--check``), and run none.

    Returns
    -------
    int
        full.sh's exit code: 1 when a row failed, 2 for a row the place has
        not; under `dry`, 1 when Bazel could not answer for a row (its
        analysis failed, or it answered other than 0 or ``OUT_OF_DATE``, or
        wrote no events).

    Raises
    ------
    ValueError
        For a depth it does not know.
    """
    if depth not in DEPTHS:
        msg = f"depth {depth} is none of {', '.join(DEPTHS)}"
        raise ValueError(msg)
    command = [
        "bash",
        str(root / "engine" / "bazel" / "full.sh"),
        "--place",
        place,
        *(word for row in rows for word in ("--row", row)),
        *(["--cached"] if depth == "fast" else []),
        *(["--check"] if dry else []),
        "--events",
        str(events),
    ]
    _say(f"$ {' '.join(command)}")
    return subprocess.run(command, cwd=root, env=environment(), check=False).returncode


def merges(root: Path) -> list[str]:
    """Return the merges of the fuzz corpus Bazel's query finds, sorted: each
    ``sh_binary`` of ``MERGES``, never the program a merge runs.

    Raises
    ------
    QueryFailed
        When the query fails.
    """
    found = _run_query(
        root,
        MERGES,
        "--output=streamed_jsonproto",
        "--proto:output_rule_attrs=tags",
        "--noproto:rule_inputs_and_outputs",
        "--noproto:locations",
    )
    rules = (json.loads(line).get("rule") for line in found.splitlines() if line)
    return sorted(
        str(rule["name"])
        for rule in rules
        if isinstance(rule, dict) and rule.get("ruleClass") == "sh_binary"
    )


def _merge(root: Path, seconds: str) -> int:
    """Run each merge of the fuzz corpus for `seconds`, every one even when
    another fails; return the first failure's code, 1 when none is found."""
    try:
        found = merges(root)
    except QueryFailed as error:
        _say(str(error), err=True)
        return 1
    if not found:
        _say(str(no_tests(f"fuzz seconds={seconds}")), err=True)
        return 1
    code = 0
    for label in found:
        command = [bazel(root), "run", label, "--", seconds]
        _say(f"$ {' '.join(command)}")
        ran = subprocess.run(command, cwd=root, env=environment(), check=False)
        code = code or ran.returncode
    return code


def row(events: Path, name: str) -> Row:
    """Return the row `name` of full.sh, read from its build events: every
    test the row chose (``_bazel_runs.selected``), dry or not."""
    present = events.exists() and events.stat().st_size > 0
    labels = _bazel_runs.selected(events) if present else []
    labels += [o.label for o in _bazel_runs.tested(events)] if present else []
    (counted,) = rows(events, {name: sorted(set(labels))})
    return counted


def _rows_type(
    root: Path, kind: str, chosen: Sequence[str], *, place: str, depth: str, dry: bool
) -> int:
    """Run the rows `chosen` of the type `kind`, saying each row's tests;
    at ``sweep`` fast then afresh, naming each missed rerun."""
    if dry and depth != "fast":
        # deep reruns every test: there is nothing to ask Bazel.
        for name in chosen:
            _say(f"test {kind}, row {name}: would run: every test of it, afresh")
        return 0
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        if depth == "sweep":
            rows_test(root, chosen, place=place, depth="fast", events=folder / "fast")
        code = rows_test(
            root,
            chosen,
            place=place,
            depth="deep" if depth == "sweep" else depth,
            dry=dry,
            events=folder / "deep",
        )
        said = [row(folder / "deep" / f"{name}.json", name) for name in chosen]
        holes = (
            [
                label
                for name in chosen
                for label in missed(
                    folder / "fast" / f"{name}.json", folder / "deep" / f"{name}.json"
                )
            ]
            if depth == "sweep"
            else []
        )
    for each in said:
        _say(f"test {kind}, row {each.type}: {each.said}")
    say_missed(holes)
    if dry:
        return code
    return code or (1 if holes else 0) or max((r.code for r in said), default=1)


def _leaks(root: Path, flavor: str, *, depth: str, dry: bool) -> int:
    """Run the leaks_* tests of the release row alone, in its flavour."""
    kind = "leaks"
    if dry and depth != "fast":
        _say(f"test {kind}: would run: every leaks_* test of the row {flavor}, afresh")
        return 0
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        try:
            names = found(root, {kind: (LEAKS,)})[kind]
            if depth == "sweep":
                code, events, holes = sweep(
                    root, names, build_only=False, flavor=flavor, folder=folder
                )
            else:
                events, holes = folder / "deep.json", []
                code = test(
                    root,
                    names,
                    build_only=False,
                    flavor=flavor,
                    depth=depth,
                    dry=dry,
                    events=events,
                )
        except (NoTests, QueryFailed) as error:
            _say(str(error), err=True)
            return 1
        (said,) = rows(events, {f"{flavor} ({kind})": names})
    _say(f"test {kind}, row {said.type}: {said.said}")
    say_missed(holes)
    return code or said.code


def full_type(
    root: Path,
    kind: str,
    *,
    place: str,
    depth: str,
    dry: bool = False,
    seconds: str = FUZZ_SECONDS,
) -> int:
    """Run the full tier's type `kind` of ``test`` on `place`, saying each
    row's tests.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    kind : str
        ``sanitize``, ``leaks``, ``fuzz``, ``mutate`` or ``coverage``.
    place : str
        This machine's place.
    depth : str
        ``fast``, ``deep`` or ``sweep`` (fast, then afresh, compared).
    dry : bool
        Ask which tests are out of date and run none: at ``fast`` Bazel is
        asked (``full.sh --check``); afresh every test would run.
    seconds : str
        ``fuzz``'s ``seconds=``: other than ``FUZZ_SECONDS``, each merge of
        the corpus runs for it instead of the fuzzing row.

    Returns
    -------
    int
        0 when every row passed; 1 for a missed rerun; 2 for a type with no
        row on `place`.
    """
    if kind == "fuzz" and seconds != FUZZ_SECONDS:
        if dry:
            _say(f"test fuzz: would run: each merge of the corpus, {seconds} s")
            return 0
        return _merge(root, seconds)
    chosen = ROWS.get((kind, place))
    if chosen is None:
        where = ", ".join(p for k, p in ROWS if k == kind)
        _say(
            f"test {kind} has no row of full.sh on {place}.\n"
            f"Fix: run it where it has one: {where}",
            err=True,
        )
        return 2
    if kind == "leaks":
        return _leaks(root, chosen[0], depth=depth, dry=dry)
    return _rows_type(root, kind, chosen, place=place, depth=depth, dry=dry)


def cli(argv: Sequence[str]) -> int:
    """Run one type's selection alone: ``<task> <type> <depth>``.

    Parameters
    ----------
    argv : sequence of str
        The task, the type and the depth.

    Returns
    -------
    int
        The run's code, or the row's when the run passed and it failed; 1
        for a missed rerun at ``sweep``.
    """
    task, kind, depth = argv
    root = Path.cwd()
    dry = os.environ.get("SQ_DRY") == "yes"
    if task == "test" and any(k == kind for k, _ in ROWS):
        return full_type(
            root,
            kind,
            place=system(),
            depth=depth,
            dry=dry,
            seconds=os.environ.get("SQ_SECONDS", FUZZ_SECONDS),
        )
    try:
        chosen = selections(task, kind, os.environ)
    except ValueError as error:
        _say(str(error), err=True)
        return 2
    built = {s.build_only for s in chosen}
    build_only = built.pop()
    # As the command does: a type that reads flavor= takes it as given (an
    # empty one refused below), every other one dev.
    flavor = (
        os.environ.get("SQ_FLAVOR", "dev") if reads_flavor(root, task, kind) else "dev"
    )
    refused = unknown_flavor(root, flavor)
    if refused is not None:
        # It reaches Bazel's --config=: refused before anything runs.
        _say(refused, err=True)
        return 2
    if dry and depth != "fast" and not build_only:
        # Afresh every test would run: Bazel is asked nothing.
        _say(f"{task} {kind}: would run: every test of it, afresh")
        return 0
    start = time.monotonic()
    holes: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        events = Path(scratch) / "events.json"
        try:
            names = found(root, {kind: chosen})[kind]
            if not names:
                raise no_tests(f"{task} {kind}")
            if depth == "sweep" and not dry:
                code, events, holes = sweep(
                    root,
                    names,
                    build_only=build_only,
                    flavor=flavor,
                    folder=Path(scratch),
                )
            else:
                code = test(
                    root,
                    names,
                    build_only=build_only,
                    flavor=flavor,
                    depth="deep" if depth == "sweep" else depth,
                    dry=dry,
                    events=events,
                )
        except (NoTests, QueryFailed) as error:
            _say(str(error), err=True)
            return 1
        (said,) = rows(events, {kind: names}, built=build_only)
    _say(f"\n{task} {kind}: {said.said}  {time.monotonic() - start:.1f} s")
    say_missed(holes)
    return code or said.code


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
