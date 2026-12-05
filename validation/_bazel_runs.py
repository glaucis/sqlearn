"""What a run of ``bazel.yml`` reads of itself: its tests, and its cache.

``tested`` and ``ran`` read a build-event file (Bazel's
``--build_event_json_file``, one JSON event a line). ``listing``, ``changed``
and ``prune`` keep the three paths of the run's one Actions cache entry
(``STORES``, docs/architecture/stores.md): the entry is saved only when the
run added a file, and Bazel's disk cache is pruned, after a whole run that
passed (bazel.yml's default patterns and the wheel), of each entry the run did
not read or write, since Bazel refreshes an entry's time when it reads it.
``ported`` and ``today`` run the test files Bazel has targets for as ``just
test local python`` runs them, to set today's Linux beside Bazel's. Run as
``python -m validation._bazel_runs <what> ...`` (``just runner bazel``). It
imports the standard library only: a runner reads it before it has an
environment.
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


def _changed(saved: dict[str, dict[str, int]], home: Path) -> bool:
    """Return whether a store of `home` holds a file `saved` does not, or a
    file whose size moved."""
    for name, store in _stores(home).items():
        before = saved.get(name, {})
        for path, size in listing(store).items():
            if before.get(path) != size:
                return True
    return False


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
        (`TWINS`) taken off, once each, sorted.

    Raises
    ------
    RuntimeError
        When Bazel's query fails.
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
        for ending in TWINS:
            name = name.removesuffix(ending)
        found.add(f"{package}/{name}.py")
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
        _say(
            f"{bep} was not written: the step that tests did not run, or "
            "Bazel stopped before it began\nFix: read the step before this "
            "one in the run's log",
            err=True,
        )
        return 1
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


def cli(argv: Sequence[str], *, home: Path | None = None) -> int:
    """Run one of ``list``, ``changed``, ``prune``, ``tested``, ``ran`` and
    ``today``.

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
    commands.add_parser("today").add_argument("out", type=Path)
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
        saved = json.loads(args.file.read_text())
        _say(f"changed={'true' if _changed(saved, home) else 'false'}")
        return 0
    if args.what == "prune":
        files, size = prune(stores["disk"], args.file.stat().st_mtime)
        _say(f"pruned {files} files, {size / 10**9:.2f} GB, of {stores['disk']}")
        return 0
    if args.what == "tested":
        return _tested(args.bep)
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
