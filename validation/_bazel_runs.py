"""What a run of ``bazel.yml`` reads of itself: its tests, and its cache.

``tested``, ``ran``, ``selected`` and ``skipped`` read a build-event file (Bazel's
``--build_event_json_file``, one JSON event a line); ``skipped`` sets the
tests skipped as incompatible beside one row of the list of the place's
system (``skip_list``: ``engine/bazel/skipped_on_<system>.txt``, the one list
of them on macOS, Linux or Windows), or of a list named. ``listing``,
``changed`` and ``prune`` keep the three paths of the run's one Actions cache
entry (``STORES``, docs/architecture/stores.md): the entry is saved only when
the run added a file (``changed`` names each store's first it counts), and
Bazel's disk cache is pruned, after a whole run that passed (bazel.yml's
``//...`` and the wheel), of each entry the run did not read or write, since
Bazel refreshes an entry's time when it reads it. ``select`` writes the
labels of the types a command names (``test:python``), resolved by this
checkout's own query of ``_bazel.SELECTIONS``, for ``--target_pattern_file``;
``table`` writes the rows ``validation._remote`` prints, from the run's build
events. ``ported`` and ``today`` run the test files Bazel has targets for
as ``just test local python`` runs them, to set today's Linux beside
Bazel's. Run as ``python -m validation._bazel_runs <what> ...`` (``just
runner bazel``). It imports the standard library only, as
``validation._bazel`` (which ``select`` and ``table`` read) does: a runner
reads it before it has an environment.
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

STORES = {
    "disk": ".cache/sqlearn/bazel-disk-cache",
    "repository": ".cache/sqlearn/bazel-repository-cache/content_addressable",
    "ccache": ".cache/sqlearn/duckdb-ccache",
}
"""The entry's three paths under the home folder, by name: Bazel's disk cache
(``.bazelrc``), its downloads (never the unpacked ``contents/``) and DuckDB's
step's ccache (``engine/bazel/toolchain/repos.bzl``)."""

ROOT = Path(__file__).resolve().parents[1]
"""The checkout, which holds the skip lists."""

SKIP_LISTS = {
    "macos": "engine/bazel/skipped_on_macos.txt",
    "linux": "engine/bazel/skipped_on_linux.txt",
    "windows": "engine/bazel/skipped_on_windows.txt",
}
"""The tests each system skips as incompatible, one list a system."""

PROCESSORS = ("arm64", "x64")
"""A place's second word, its processor."""

PRUNED = ("ac", "cas")
"""The disk cache's folders of entries; ``gc/`` and ``tmp/`` are Bazel's own."""

TWINS = ("_py313", "_py314", "_slow")
"""The endings of a test file's other targets: each version's, the slow tier's."""


@dataclass(frozen=True)
class Outcome:
    """One test target of a run.

    Attributes
    ----------
    label : str
        Its label.
    status : str
        Bazel's word for it, as ``PASSED``, ``FAILED`` or ``FLAKY``.
    cached : bool
        Whether every attempt came from a cache: the output base's own
        (``cachedLocally``) or the disk cache (``executionInfo.cachedRemotely``).
    """

    label: str
    status: str
    cached: bool


def _events(bep: Path) -> Iterator[dict[str, object]]:
    """Yield each event of the build-event file `bep`."""
    for line in bep.read_text().splitlines():
        if line.strip():
            yield json.loads(line)


def tested(bep: Path) -> list[Outcome]:
    """Return each test target of the run `bep` records, in its order.

    Parameters
    ----------
    bep : Path
        A build-event file, as ``--build_event_json_file`` writes it.

    Returns
    -------
    list of Outcome
        One a target that has an attempt: its summary's status (else its last
        attempt's), and cached when every attempt was.
    """
    statuses: dict[str, str] = {}
    cached: dict[str, bool] = {}
    summaries: dict[str, str] = {}
    for event in _events(bep):
        key = event.get("id", {})
        if not isinstance(key, dict):
            continue
        if "testResult" in key and "testResult" in event:
            label = str(key["testResult"]["label"])
            result = event["testResult"]
            assert isinstance(result, dict)
            info = result.get("executionInfo", {})
            hit = bool(result.get("cachedLocally")) or bool(
                isinstance(info, dict) and info.get("cachedRemotely")
            )
            statuses[label] = str(result.get("status", "NO_STATUS"))
            cached[label] = cached.get(label, True) and hit
        elif "testSummary" in key and "testSummary" in event:
            summary = event["testSummary"]
            assert isinstance(summary, dict)
            label = str(key["testSummary"]["label"])
            summaries[label] = str(summary.get("overallStatus", "NO_STATUS"))
    return [
        Outcome(label, summaries.get(label, status), cached[label])
        for label, status in statuses.items()
    ]


def ran(bep: Path, allowed: Sequence[str]) -> list[str]:
    """Return the tests of `bep` that ran, from no cache, outside `allowed`.

    Parameters
    ----------
    bep : Path
        A build-event file.
    allowed : sequence of str
        The labels that may run: the ``external`` tests, which read what
        Bazel cannot see.

    Returns
    -------
    list of str
        Their labels, in the run's order.
    """
    return [o.label for o in tested(bep) if not o.cached and o.label not in allowed]


def _tag_filters(event: dict[str, object]) -> list[str] | None:
    """Return the ``--test_tag_filters`` of a canonical command line's event,
    the last given (a .bazelrc's among them); None for another event or when
    none is given."""
    line = event.get("structuredCommandLine")
    if not isinstance(line, dict) or line.get("commandLineLabel") != "canonical":
        return None
    found = None
    for section in line.get("sections", []):
        for option in section.get("optionList", {}).get("option", []):
            if option.get("optionName") == "test_tag_filters":
                value = str(option.get("optionValue", ""))
                found = [tag for tag in value.split(",") if tag]
    return found


def _passes(tags: Sequence[str], filters: Sequence[str]) -> bool:
    """Return whether a test of `tags` passes Bazel's tag `filters`: none of
    the excluded (``-tag``), and one of the wanted when any is."""
    excluded = {f[1:] for f in filters if f.startswith("-")}
    wanted = {f.removeprefix("+") for f in filters if not f.startswith("-")}
    return not excluded & set(tags) and (not wanted or bool(wanted & set(tags)))


def skipped(bep: Path) -> list[str]:
    """Return the tests of `bep` that Bazel skipped as incompatible, in order.

    Parameters
    ----------
    bep : Path
        A build-event file of ``bazel test``.

    Returns
    -------
    list of str
        Each test target (a target with a test size) whose completion was
        aborted as ``SKIPPED`` and whose tags pass the command's
        ``--test_tag_filters``: a test the filter leaves out is built, so
        skipped too when incompatible, but would not have run.
    """
    filters: list[str] = []
    tests: dict[str, list[str]] = {}
    found = []
    for event in _events(bep):
        key = event.get("id", {})
        if not isinstance(key, dict):
            continue
        given = _tag_filters(event)
        if given is not None:
            filters = given
        if "targetConfigured" in key and "configured" in event:
            configured = event["configured"]
            if isinstance(configured, dict) and "testSize" in configured:
                label = str(key["targetConfigured"]["label"])
                tests[label] = [str(t) for t in configured.get("tag", [])]
        elif "targetCompleted" in key:
            aborted = event.get("aborted")
            label = str(key["targetCompleted"]["label"])
            if (
                isinstance(aborted, dict)
                and aborted.get("reason") == "SKIPPED"
                and label in tests
                and _passes(tests[label], filters)
            ):
                found.append(label)
    return found


def selected(bep: Path) -> list[str]:
    """Return the tests the run `bep` chose, in its order.

    Parameters
    ----------
    bep : Path
        A build-event file of ``bazel test``.

    Returns
    -------
    list of str
        Each test target configured (a target with a test size) whose tags
        pass the command's ``--test_tag_filters``: those skipped as
        incompatible among them, and those a run with
        ``--check_tests_up_to_date`` found out of date, which have no
        result of their own.
    """
    filters: list[str] = []
    for event in _events(bep):
        given = _tag_filters(event)
        if given is not None:
            filters = given
    tests = _configured_tags(bep)
    return [label for label, tags in tests.items() if _passes(tags, filters)]


UNCACHED = ("external", "no-cache")
"""The tags of a test whose result Bazel never takes from a cache."""


def uncached(bep: Path) -> list[str]:
    """Return the tests the run `bep` chose that take no cached result, each
    tagged one of ``UNCACHED``: they run every time, though
    ``--check_tests_up_to_date`` calls them up to date."""
    tags = _configured_tags(bep)
    return [
        label for label in selected(bep) if set(UNCACHED) & set(tags.get(label, ()))
    ]


def _configured_tags(bep: Path) -> dict[str, list[str]]:
    """Return each test target configured in the run `bep`, with its tags."""
    tests: dict[str, list[str]] = {}
    for event in _events(bep):
        key = event.get("id", {})
        configured = event.get("configured")
        if (
            isinstance(key, dict)
            and "targetConfigured" in key
            and isinstance(configured, dict)
            and "testSize" in configured
        ):
            label = str(key["targetConfigured"]["label"])
            tests[label] = [str(t) for t in configured.get("tag", [])]
    return tests


def skip_list(place: str) -> Path:
    """Return the list of the tests `place` skips as incompatible.

    Parameters
    ----------
    place : str
        A place of ``bazel.yml``, as ``macos-arm64``: its system, a dash and
        its processor.

    Returns
    -------
    Path
        The one list of its system under the checkout (``SKIP_LISTS``).

    Raises
    ------
    ValueError
        When the place is not a known system and processor.
    """
    system, _, processor = place.partition("-")
    if system not in SKIP_LISTS or processor not in PROCESSORS:
        msg = (
            f"There is no skip list for the place '{place}': a place is a "
            f"system ({', '.join(SKIP_LISTS)}), a dash and a processor "
            f"({', '.join(PROCESSORS)})."
        )
        raise ValueError(msg)
    return ROOT / SKIP_LISTS[system]


def expected(path: Path, row: str) -> dict[str, str]:
    """Return the tests `path` lists as skipped in `row`, each with its reason.

    Parameters
    ----------
    path : Path
        The list (``engine/bazel/skipped_on_linux.txt``): a ``[row]`` line
        opens each row's section, then one test a line, its label, a space
        and its reason; ``#`` opens a comment line.
    row : str
        The section to read: ``change``, or one of the full tier's rows.

    Returns
    -------
    dict of str to str
        Each label with its reason, in the file's order.

    Raises
    ------
    ValueError
        When a line is no label with its reason, a label is listed twice in
        one row, a row's header twice, a line comes before any row, or `row`
        has no section.
    """
    rows: dict[str, dict[str, str]] = {}
    here: dict[str, str] | None = None
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        place = f"{path}:{number}"
        if text.startswith("[") and text.endswith("]"):
            if text[1:-1] in rows:
                msg = f"{place}: {text} twice: one section a row"
                raise ValueError(msg)
            here = rows[text[1:-1]] = {}
            continue
        label, _, reason = text.partition(" ")
        if here is None:
            msg = f"{place}: {label} comes before any [row]"
            raise ValueError(msg)
        if not label.startswith("//") or ":" not in label:
            msg = f"{place}: {label} is not a label (//package:name)"
            raise ValueError(msg)
        if not reason.strip():
            msg = f"{place}: {label} has no reason: say why it is skipped"
            raise ValueError(msg)
        if label in here:
            msg = f"{place}: {label} is listed twice in one row"
            raise ValueError(msg)
        here[label] = reason.strip()
    if row not in rows:
        msg = f"{path} has no [{row}] section"
        raise ValueError(msg)
    return rows[row]


def _files(store: Path) -> Iterator[Path]:
    """Yield every file under `store`, links as files."""
    for folder, _, names in os.walk(store):
        for name in names:
            yield Path(folder, name)


def listing(store: Path) -> dict[str, int]:
    """Return each file under `store`, its path from `store`, with its size.

    A missing store is an empty one.
    """
    return {
        path.relative_to(store).as_posix(): path.lstat().st_size
        for path in _files(store)
    }


def prune(store: Path, since: float) -> tuple[int, int]:
    """Delete each entry of Bazel's disk cache `store` older than `since`.

    Parameters
    ----------
    store : Path
        Bazel's disk cache: only its entries' folders (`PRUNED`) are read.
    since : float
        A time, as ``time.time()``: what the run read or wrote is newer.

    Returns
    -------
    tuple of (int, int)
        The files deleted and their bytes. The folders they leave empty go
        too, never the entries' folders themselves.
    """
    files = size = 0
    for part in PRUNED:
        top = store / part
        for path in _files(top):
            info = path.lstat()
            if info.st_mtime < since:
                path.unlink()
                files += 1
                size += info.st_size
        for folder, _, _ in sorted(os.walk(top), reverse=True):
            here = Path(folder)
            if here != top and not any(here.iterdir()):
                here.rmdir()
    return files, size


def _stores(home: Path) -> dict[str, Path]:
    """Return the entry's paths in `home`."""
    return {name: home / path for name, path in STORES.items()}


SHOWN = 20
"""How many of a store's files ``changed`` counts it names."""


def resized(saved: dict[str, dict[str, int]], home: Path) -> dict[str, list[str]]:
    """Return, a store, each file of `home`'s stores that `saved` does not
    hold, or whose size moved, sorted.

    Parameters
    ----------
    saved : dict of str to dict of str to int
        A listing, as ``list`` writes it: each store's files and sizes.
    home : Path
        The home folder the stores are under.

    Returns
    -------
    dict of str to list of str
        Each store that has one, with one line a file:
        ``<store>/<path>: added, <n> bytes`` or
        ``<store>/<path>: <before> bytes, now <after>``.
    """
    found: dict[str, list[str]] = {}
    for name, store in sorted(_stores(home).items()):
        before = saved.get(name, {})
        lines = []
        for path, size in listing(store).items():
            was = before.get(path)
            if was is None:
                lines.append(f"{name}/{path}: added, {size} bytes")
            elif was != size:
                lines.append(f"{name}/{path}: {was} bytes, now {size}")
        if lines:
            found[name] = sorted(lines)
    return found


def ported(root: Path) -> list[str]:
    """Return the test files that have a target under ``//tests/...``.

    Parameters
    ----------
    root : Path
        The checkout, whose ``tools/bin/bazel`` is asked.

    Returns
    -------
    list of str
        Each ``py_test``'s file from `root`, its version's and tier's endings
        (`TWINS`) taken off, once each, sorted; a target not named
        ``test_*`` (a check, the coverage gate) names no file.

    Raises
    ------
    RuntimeError
        When Bazel's query fails, or a target's file is not under `root`.
    """
    done = subprocess.run(
        [str(root / "tools/bin/bazel"), "query", "kind(py_test, //tests/...)"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        msg = (
            f"bazel query of the Python tests failed ({done.returncode}):\n"
            f"{done.stderr.strip()}\n"
            "Fix: run `tools/bin/bazel query 'kind(py_test, //tests/...)'` "
            "here and read why"
        )
        raise RuntimeError(msg)
    found: set[str] = set()
    for label in done.stdout.split():
        package, name = label.removeprefix("//").split(":", 1)
        # The package's checks (format, lint, spelling) and the coverage
        # gate are py_tests of no test file: each test file is test_*.py.
        if not name.startswith("test_"):
            continue
        for ending in TWINS:
            name = name.removesuffix(ending)
        found.add(f"{package}/{name}.py")
    missing = [path for path in sorted(found) if not (root / path).is_file()]
    if missing:
        msg = (
            "a Python test target names no file here, so today's pytest "
            f"would run nothing of it: {', '.join(missing)}\n"
            "Fix: name the target after its file (test_<x> for "
            "test_<x>.py, the endings of TWINS aside), or add an ending to "
            "TWINS in validation/_bazel_runs.py"
        )
        raise RuntimeError(msg)
    return sorted(found)


TIERS = (
    ("fast", ("-n", "auto", "-m", "not slow")),
    ("slow", ("-p", "no:xdist", "-m", "slow")),
)
"""The fast tier in parallel, then the slow tier alone, as today."""

NO_TESTS = 5
"""pytest's exit code when it collects no test: a tier may hold none."""


def today(out: Path, root: Path) -> int:
    """Run the ported files under ``uv run --locked pytest``, each tier's
    JUnit file into `out`; return 1 when a tier failed, after both ran."""
    files = ported(root)
    out.mkdir(parents=True, exist_ok=True)
    code = 0
    for name, options in TIERS:
        command = [
            "uv",
            "run",
            "--locked",
            "pytest",
            "-p",
            "no:cacheprovider",
            *options,
            f"--junitxml={out / f'{name}.xml'}",
            *files,
        ]
        print(f"today, the {name} tier: {len(files)} files", flush=True)  # noqa: T201
        done = subprocess.run(command, cwd=root, check=False)
        if done.returncode not in (0, NO_TESTS):
            code = 1
    return code


def _say(text: str, *, err: bool = False) -> None:
    """Print `text` at once."""
    print(text, file=sys.stderr if err else sys.stdout, flush=True)


def _tested(bep: Path) -> int:
    """Print each test of `bep` and the counts; 1 when none is named, or
    when `bep` was not written."""
    if not bep.is_file():
        return _not_written(bep)
    outcomes = tested(bep)
    for o in outcomes:
        _say(f"{o.label} {o.status}{' (cached)' if o.cached else ''}")
    if not outcomes:
        _say(
            f"{bep} names no test: the patterns matched none, or Bazel stopped "
            "before testing\nFix: read the run's log, then the patterns given",
            err=True,
        )
        return 1
    passed = sum(o.status == "PASSED" for o in outcomes)
    flaky = sum(o.status == "FLAKY" for o in outcomes)
    failed = len(outcomes) - passed - flaky
    hits = sum(o.cached for o in outcomes)
    _say(
        f"{len(outcomes)} tests: {passed} passed, {flaky} flaky, {failed} failed, "
        f"{hits} cached, {len(outcomes) - hits} run"
    )
    return 0


def _not_written(bep: Path) -> int:
    """Say that the build-event file `bep` was not written; return 1."""
    _say(
        f"{bep} was not written: the step that tests did not run, or "
        "Bazel stopped before it began\nFix: read the step before this "
        "one in the run's log",
        err=True,
    )
    return 1


def _skipped(bep: Path, listed: Path, row: str) -> int:
    """Print the tests `bep` skipped as incompatible beside `row` of
    `listed`; 1 when one is not listed, one listed was not skipped, or a
    file cannot be read."""
    if not bep.is_file():
        return _not_written(bep)
    try:
        wanted = expected(listed, row)
    except ValueError as error:
        _say(
            f"{error}\nFix: write each line of {listed} as a label, a space "
            "and its reason, under its row's [row] line",
            err=True,
        )
        return 1
    found = skipped(bep)
    ran_here = {o.label for o in tested(bep)}
    problems = [f"skipped, not listed: {x}" for x in found if x not in wanted]
    problems += [
        f"listed, not skipped: {label} "
        f"({'it was tested' if label in ran_here else 'not in the run'})"
        for label in wanted
        if label not in found
    ]
    for label in found:
        _say(f"{label} skipped: {wanted.get(label, 'not listed')}")
    for problem in problems:
        _say(problem, err=True)
    if problems:
        _say(
            "Fix: a test skipped as incompatible is a check this place lost: "
            f"make it compatible, or list it with its reason under [{row}] in "
            f"{listed}; a listed test that is not skipped comes off the list",
            err=True,
        )
        return 1
    _say(f"{len(found)} tests skipped, as the row {row} lists")
    return 0


def _select(out: Path, named: Sequence[str]) -> int:
    """Write the labels of the types `named` (``task:type``) to `out`, one a
    line for ``--target_pattern_file``, and each type's to `out` with the
    suffix ``.json``, by one query of this checkout (``_bazel.found``); 2
    for a type ``_bazel.SELECTIONS`` has not, 1 when a type names no test or
    the query fails, nothing written then."""
    # Here alone: _bazel imports this module.
    from validation import _bazel

    kinds = {}
    for name in named:
        task, _, kind = name.partition(":")
        if (task, kind) not in _bazel.SELECTIONS:
            known = " ".join(f"{t}:{k}" for t, k in _bazel.SELECTIONS)
            _say(
                f"{name} is not a Bazel type: the runner resolves "
                f"{known}\nFix: name the types as task:type; a full tier's row "
                "runs with tier=full",
                err=True,
            )
            return 2
        kinds[name] = (_bazel.SELECTIONS[task, kind],)
    root = Path(__file__).resolve().parents[1]
    try:
        found = _bazel.found(root, kinds)
    except _bazel.QueryFailed as error:
        _say(str(error), err=True)
        return 1
    empty = [name for name, labels in found.items() if not labels]
    if empty:
        for name in empty:
            _say(str(_bazel.no_tests(name)), err=True)
        return 1
    labels = sorted({label for chosen in found.values() for label in chosen})
    out.with_suffix(".json").write_text(json.dumps(found))
    out.write_text("".join(f"{label}\n" for label in labels))
    _say(f"{len(labels)} tests of {' '.join(named)} in {out}")
    return 0


def _table(out: Path, args: argparse.Namespace) -> int:
    """Write the run's table to `out`, the rows ``validation._remote`` reads:
    a row a type selected, else one of every test, and the wheel's; or a
    row a row of the full tier."""
    from validation import _bazel

    place = args.place
    named = []
    if args.full is not None:
        for name in args.rows:
            row = _bazel.row(args.full / f"{name}.json", name)
            named.append((f"{place} row {name}", row.said, row.code))
    else:
        present = args.events.is_file() and args.events.stat().st_size > 0
        if args.selected is not None and args.selected.is_file():
            kinds = json.loads(args.selected.read_text())
        else:
            every = [o.label for o in tested(args.events)] if present else []
            every += skipped(args.events) if present else []
            kinds = {"by change": sorted(set(every))}
        for name, row in zip(kinds, _bazel.rows(args.events, kinds), strict=True):
            named.append((f"{place} {name.replace(':', ' ')}", row.said, row.code))
        if args.wheel is not None:
            row = _bazel.row(args.wheel, "wheel")
            named.append((f"{place} wheel", row.said, row.code))
    table = [
        {"name": name, "said": said, "code": code, "seconds": None}
        for name, said, code in named
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(table))
    for each in table:
        _say(f"{each['name']}: {each['said']}")
    return 0


def cli(argv: Sequence[str], *, home: Path | None = None) -> int:
    """Run one of ``list``, ``changed``, ``prune``, ``tested``, ``ran``,
    ``skipped``, ``select``, ``table`` and ``today``.

    Parameters
    ----------
    argv : sequence of str
        The command and its arguments.
    home : Path, optional
        The home folder the stores are under; the user's by default.

    Returns
    -------
    int
        0, 1 for what the command found, or 2 for the arguments.
    """
    parser = argparse.ArgumentParser(prog="python -m validation._bazel_runs")
    commands = parser.add_subparsers(dest="what", required=True)
    for name in ("list", "changed", "prune"):
        commands.add_parser(name).add_argument("file", type=Path)
    commands.add_parser("tested").add_argument("bep", type=Path)
    one = commands.add_parser("ran")
    one.add_argument("bep", type=Path)
    one.add_argument("--only", nargs="*", default=[])
    check = commands.add_parser("skipped")
    check.add_argument("bep", type=Path)
    listed = check.add_mutually_exclusive_group(required=True)
    listed.add_argument("--expected", type=Path)
    listed.add_argument("--place")
    check.add_argument("--row", required=True)
    commands.add_parser("today").add_argument("out", type=Path)
    chosen = commands.add_parser("select")
    chosen.add_argument("out", type=Path)
    chosen.add_argument("types", nargs="+")
    table = commands.add_parser("table")
    table.add_argument("out", type=Path)
    table.add_argument("--place", required=True)
    table.add_argument("--events", type=Path)
    table.add_argument("--selected", type=Path)
    table.add_argument("--wheel", type=Path)
    table.add_argument("--full", type=Path)
    table.add_argument("rows", nargs="*")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    home = Path.home() if home is None else home
    stores = _stores(home)
    if args.what == "list":
        found = {name: listing(store) for name, store in stores.items()}
        args.file.write_text(json.dumps(found))
        files = sum(len(one) for one in found.values())
        _say(f"listed {files} files of {len(stores)} stores in {args.file}")
        return 0
    if args.what == "changed":
        found = resized(json.loads(args.file.read_text()), home)
        if not found:
            _say("0 files added or resized")
        for name, lines in found.items():
            first = f", the first {SHOWN}" if len(lines) > SHOWN else ""
            _say(f"{name}: {len(lines)} files added or resized{first}:")
            for line in lines[:SHOWN]:
                _say(f"  {line}")
        _say(f"changed={'true' if found else 'false'}")
        return 0
    if args.what == "prune":
        files, size = prune(stores["disk"], args.file.stat().st_mtime)
        _say(f"pruned {files} files, {size / 10**9:.2f} GB, of {stores['disk']}")
        return 0
    if args.what == "tested":
        return _tested(args.bep)
    if args.what == "skipped":
        if args.place is None:
            return _skipped(args.bep, args.expected, args.row)
        try:
            listed = skip_list(args.place)
        except ValueError as error:
            _say(
                f"{error}\nFix: give bazel.yml's place, as macos-arm64 or "
                "linux-x64, or the list itself with --expected",
                err=True,
            )
            return 1
        return _skipped(args.bep, listed, args.row)
    if args.what == "select":
        return _select(args.out, args.types)
    if args.what == "table":
        if (args.full is None) == (args.events is None):
            _say("table takes --events or --full, one of them", err=True)
            return 2
        return _table(args.out, args)
    if args.what == "ran":
        found = ran(args.bep, args.only)
        for label in found:
            _say(f"ran, from no cache: {label}", err=True)
        if found:
            _say(
                "Fix: find what moved in each one's inputs (the two runs' build "
                "events side by side)",
                err=True,
            )
        return 1 if found else 0
    return today(args.out, Path(__file__).resolve().parents[1])


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
