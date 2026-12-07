"""The types of a ``just`` command that Bazel runs, in one Bazel run.

A type of a task is a recipe ``_<task>-<type>``; one whose ``[metadata]``
says ``bazel`` is a query of Bazel's tests (``SELECTIONS``), each a
query expression over ``//...`` on tags or packages (docs/specs/bazel.md
§6.10). A command's Bazel types become one union of their expressions, one
``bazel query`` naming the labels, and one ``bazel test`` over them
(``--target_pattern_file``), in one flavour, going on past a failure: each
Bazel run pays its analysis once. A selection that names no test fails, as
Bazel's exit 4, "no test targets", does. The closing table's row of each
type is read back from the run's build events (``rows``), by its labels.

Two guards hold the table whole (``tests/validation/test__bazel.py``): every
test tagged ``check`` lies in a check type's selection, so a new kind of
check cannot be left out of ``just check local all``; and ``test python``'s
selection with the full tier's twins (``TWINS``) is ``tests(//tests/...)``
less ``PYTHON_EXCLUDED``.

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
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from validation import _bazel_runs, _tools

DEPTHS = ("fast", "deep")
"""How far Bazel's caches are trusted: ``deep`` reruns every test."""

NO_TESTS = 4
"""Bazel's exit code when no test target was found: a failure here."""


@dataclass(frozen=True)
class Selection:
    """The tests of one type.

    Attributes
    ----------
    query : str
        A Bazel query expression over ``//...``.
    flavor : str or None
        The flavour it runs in; None for the command's ``flavor=``.
    build_only : bool
        ``bazel build`` its targets, not ``bazel test``.
    """

    query: str
    flavor: str | None = None
    build_only: bool = False


def _every(expression: str) -> str:
    """Return the tests `expression` names, the checks and the full tier out."""
    tests = f"tests({expression})"
    return f'{tests} except attr(tags, "\\b(check|full)\\b", {tests})'


def _tagged(tag: str) -> str:
    """Return the tests tagged `tag`, the full tier's out (a test's twins)."""
    return (
        f'attr(tags, "\\b{tag}\\b", tests(//...)) '
        'except attr(tags, "\\bfull\\b", tests(//...))'
    )


CXX = (
    "//engine/...",
    "-//engine/extension/...",
    "-//engine/module/...",
    "-//engine/wheel/...",
    "-//engine/sqllogic/...",
    "-//engine/bazel/duckdb/...",
)
"""Our C++ in a flavour: ``engine/bazel/full.sh``'s ``CXX`` patterns, word for
word (``test__bazel`` holds them equal)."""


def _patterns(patterns: Sequence[str]) -> str:
    """Return target patterns as a query expression: ``-p`` is ``- p``."""
    return " ".join(f"- {p[1:]}" if p.startswith("-") else p for p in patterns)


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
    **{("check", kind): Selection(_tagged(f"check_{kind}")) for kind in CHECKS},
    ("test", "python"): Selection(_every("//tests/...")),
    ("test", "engine"): Selection(_every(_patterns(CXX))),
    ("test", "sql"): Selection(
        _every("//engine/extension/...")
        + " except tests(//engine/extension:sql_sanitized)"
    ),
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
        for package in ("", "/checks", "/docs", "/engine", "/githooks", "/validation")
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


def python(versions: str) -> Selection:
    """Return ``test python``'s selection on `versions` (``python=``).

    Parameters
    ----------
    versions : str
        One version, a list as ``3.12,3.14``, or ``all``.

    Returns
    -------
    Selection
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
    parts = []
    for version in chosen:
        if version == PYTHONS[0]:
            parts.append(SELECTIONS["test", "python"].query)
            continue
        twin = "_py" + version.replace(".", "")
        parts.append(
            f'filter("{twin}$", tests(//tests/...)) '
            f'except filter("_slow{twin}$", tests(//tests/...))'
        )
    if len(parts) == 1:
        return Selection(parts[0])
    return Selection(" + ".join(f"({part})" for part in parts))


def selection(task: str, kind: str, environ: Mapping[str, str]) -> Selection:
    """Return the selection of the type `kind` of `task`, under the options
    of `environ` (``python=`` for ``test python``)."""
    if (task, kind) == ("test", "python"):
        return python(environ.get("SQ_PYTHON", PYTHONS[0]))
    return SELECTIONS[task, kind]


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
    done = subprocess.run(
        [bazel(root), "query", "--output=label", expression],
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
    return sorted(line for line in done.stdout.splitlines() if line.strip())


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
    found = query(root, " + ".join(f"({s.query})" for s in chosen))
    if not found:
        named = _named(chosen)
        msg = (
            f"{named}: Bazel's query names no test, so nothing would run.\n"
            f"Fix: tag its tests (check_<type> for a check), or correct its "
            f"query in validation/_bazel.py's SELECTIONS"
        )
        raise NoTests(msg)
    return found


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
    chosen: Sequence[Selection],
    *,
    flavor: str,
    depth: str,
    dry: bool,
    events: Path,
) -> int:
    """Run the tests of `chosen` in one Bazel command.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    chosen : sequence of Selection
        The selections, all of one kind (tests, or builds alone).
    flavor : str
        The flavour (``.bazelrc``'s config).
    depth : str
        ``fast`` takes Bazel's cached results; ``deep`` runs every test.
    dry : bool
        Ask which tests are out of date (``--check_tests_up_to_date``), and
        run none.
    events : Path
        Where the build events go.

    Returns
    -------
    int
        Bazel's exit code, 4 (no test target) as 1; 0 when `dry`, whatever
        Bazel answered.

    Raises
    ------
    ValueError
        For a depth it does not know, or tests and builds in one run.
    NoTests
        When the selections name no test.
    """
    if depth not in DEPTHS:
        msg = f"depth {depth} is none of {', '.join(DEPTHS)}"
        raise ValueError(msg)
    built = {s.build_only for s in chosen}
    if len(built) != 1:
        msg = "one Bazel run either tests or builds: split the selections"
        raise ValueError(msg)
    found = labels(root, chosen)
    build_only = built.pop()
    with tempfile.TemporaryDirectory() as scratch:
        patterns = Path(scratch) / "labels.txt"
        patterns.write_text("".join(f"{label}\n" for label in found), encoding="utf-8")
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
        if depth == "deep" and not build_only:
            command.append("--nocache_test_results")
        if dry:
            command.append(
                "--check_up_to_date" if build_only else "--check_tests_up_to_date"
            )
        _say(f"$ {' '.join(command)}")
        code = subprocess.run(
            command, cwd=root, env=environment(), check=False
        ).returncode
    if dry:
        return 0
    return 1 if code == NO_TESTS else code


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
    """

    type: str
    passed: int
    failed: int
    cached: int
    skipped: int
    would_run: int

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
        if self.would_run:
            return f"would run: {self.would_run} of {total} tests{skipped}"
        if self.failed:
            return f"failed: {self.failed} of {total} tests{skipped}"
        if not (self.passed or self.cached):
            return f"failed: no test ran here, {total} skipped (incompatible)"
        return f"passed: {self.passed} ran, {self.cached} cached{skipped}"


def _events(path: Path) -> Iterator[dict[str, object]]:
    """Yield each event of the build-event file `path`."""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def _dry(path: Path) -> bool:
    """Return whether the run of `path` was ``--check_tests_up_to_date``."""
    for event in _events(path):
        line = event.get("structuredCommandLine")
        if not isinstance(line, dict) or line.get("commandLineLabel") != "canonical":
            continue
        for section in line.get("sections", []):
            for option in section.get("optionList", {}).get("option", []):
                if option.get("optionName") == "check_tests_up_to_date":
                    return True
    return False


def rows(events: Path, kinds: Mapping[str, Sequence[str]]) -> list[Row]:
    """Return each type's row, read from a Bazel run's build events.

    Parameters
    ----------
    events : Path
        The build-event file.
    kinds : mapping of str to sequence of str
        Each type's labels, in the table's order.

    Returns
    -------
    list of Row
        One a type. A label with no passing result was not run: a failure,
        or in a dry run (``--check_tests_up_to_date``) a test that would
        run, whose result has no status.
    """
    present = events.exists() and events.stat().st_size > 0
    outcomes = {o.label: o for o in _bazel_runs.tested(events)} if present else {}
    skipped = set(_bazel_runs.skipped(events)) if present else set()
    dry = present and _dry(events)
    found = []
    for kind, names in kinds.items():
        count = dict.fromkeys(("passed", "failed", "cached", "skipped", "would_run"), 0)
        for label in names:
            outcome = outcomes.get(label)
            passed = outcome is not None and outcome.status in ("PASSED", "FLAKY")
            if label in skipped:
                count["skipped"] += 1
            elif dry:
                # A test out of date has no status, or none at all.
                count["cached" if passed else "would_run"] += 1
            elif outcome is None or not passed:
                count["failed"] += 1
            else:
                count["cached" if outcome.cached else "passed"] += 1
        found.append(Row(kind, **count))
    return found


def cli(argv: Sequence[str]) -> int:
    """Run one type's selection alone: ``<task> <type> <depth>``.

    Parameters
    ----------
    argv : sequence of str
        The task, the type and the depth.

    Returns
    -------
    int
        The run's code, or the row's when the run passed and it failed.
    """
    task, kind, depth = argv
    root = Path.cwd()
    try:
        chosen = selection(task, kind, os.environ)
    except ValueError as error:
        _say(str(error), err=True)
        return 2
    flavor = chosen.flavor or os.environ.get("SQ_FLAVOR") or "dev"
    dry = os.environ.get("SQ_DRY") == "yes"
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        events = Path(scratch) / "events.json"
        try:
            found = labels(root, [chosen])
            code = test(
                root,
                [chosen],
                flavor=flavor,
                depth="deep" if depth == "sweep" else depth,
                dry=dry,
                events=events,
            )
        except (NoTests, QueryFailed) as error:
            _say(str(error), err=True)
            return 1
        (row,) = rows(events, {kind: found})
    _say(f"\n{task} {kind}: {row.said}  {time.monotonic() - start:.1f} s")
    return code or row.code


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
