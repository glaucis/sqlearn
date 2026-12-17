"""Run the validation runners, write their results, gate on failure.

Each runner computes its cases with sqlearn and compares them with exact
values and the reference libraries (ADR 0016). ``python -m validation
--write [<module> ...]`` (``just build local results``) runs the runners
named, every one when none is, here in ``.venv``, writes each one's cases to
``<name>.results.json`` beside it and ``validation/environment.json``: the
files committed. ``--out <folder>`` writes the same files into that folder
alone, as each runner's Bazel test, ``//validation:validate_<area>_test``
(``just validate local <area>``), does. Either exits 1 when a sqlearn case
fails (ADR 0016: a failure blocks the merge). No record of a run is kept:
Bazel's cache remembers its tests' passes. ``copy_results`` is ``bazel run
//validation:results -- <area> ...``, which copies a passed Bazel run's
files into the tree, for inspecting one.
"""

import argparse
import importlib
import sys
import zipfile
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree

from validation import _cases

ROOT = Path(__file__).parent

RUNNERS: tuple[str, ...] = (
    "validation.sqlearn.gram.validate_gram",
    "validation.sqlearn.linalg.validate_linalg",
    "validation.sqlearn.dist.validate_dist",
    "validation.sqlearn.agg.validate_agg",
    "validation.sqlearn.preprocessing.validate_preprocessing",
)
"""The runners, by module. Each is a type of ``just validate local <area>``
(``_validate-<area>`` in ``just/validate.just``), the area its name without
``validate_``. The old Python's runners are in ``old_python/validation/``; the
C++'s are written group by group."""


WRITERS: tuple[str, ...] = ("validation.sqlearn.dist.references",)
"""The modules whose ``write()`` makes a committed reference file a runner
reads (mpmath's values, computed once): ``--write`` runs each before the
runners, which rewrites its file only when its grid changed. ``--out`` (the
Bazel test) never does: the gate reads the committed file."""


def area(name: str) -> str:
    """Return a runner's area, its type of ``just validate local <area>``:
    ``validate_gram`` is ``gram``."""
    return name.rsplit(".", 1)[-1].removeprefix("validate_")


def results_path(runner: ModuleType) -> Path:
    """Return where a runner's results go: ``validate_x.py`` → ``x.results.json``."""
    source = Path(runner.__file__ or "")
    return source.with_name(source.stem.removeprefix("validate_") + ".results.json")


def results_place(name: str, repo: Path) -> Path:
    """Return where the runner `name` of `repo` keeps its results, unimported.

    The place `results_path` gives the imported runner: ``validation.a.validate_x``
    keeps ``validation/a/x.results.json``.
    """
    source = repo.joinpath(*name.split(".")).with_suffix(".py")
    return source.with_name(area(name) + ".results.json")


def _run(
    runners: Sequence[str],
    place: Callable[[str, ModuleType], Path],
    environment: Path,
) -> int:
    """Run each of `runners` here, writing its results where `place` says
    and the environment to `environment`.

    Each runner's counts are printed, and every failed case. Exit 1 when a
    sqlearn case failed (ADR 0016); the results are written all the same. A
    runner with no case at all is refused, with its `Fix:` line, and gets no
    results.
    """
    _cases.write_json(environment, _cases.environment())
    failed = False
    for name in runners:
        runner = importlib.import_module(name)
        cases = runner.cases()
        if not cases:
            print(  # noqa: T201
                f"{name}: no case.\n"
                "Why: a runner that checks nothing would pass as one whose "
                "cases all hold.\n"
                f"Fix: return {name}'s cases from its cases(), or take it out "
                "of RUNNERS",
                file=sys.stderr,
            )
            failed = True
            continue
        _cases.write_json(place(name, runner), {"rules": _cases.RULES, "cases": cases})
        counts: dict[str, int] = {}
        for c in cases:
            counts[c["result"]] = counts.get(c["result"], 0) + 1
        print(f"{name}: {dict(sorted(counts.items()))}", flush=True)  # noqa: T201
        for c in cases:
            if c["result"] == "fail":
                failed = True
                print(f"FAIL: {c}", file=sys.stderr)  # noqa: T201
    return 1 if failed else 0


def run_out(runners: Sequence[str], out: Path) -> int:
    """Run each of `runners` here, writing its results and the environment to `out`.

    A runner's Bazel test (``--out "$TEST_UNDECLARED_OUTPUTS_DIR"``,
    engine/bazel/validate_main.py): nothing is written beside the runner.
    Exit 1 when a sqlearn case failed, as `_run`.
    """
    return _run(
        runners,
        lambda name, runner: out / f"{area(name)}.results.json",
        out / "environment.json",
    )


def write(runners: Sequence[str], repo: Path) -> int:
    """Run each of `runners` here, writing its results beside it and the
    environment to `repo`'s ``validation/environment.json``.

    ``just build local results``: the committed files, from ``.venv``
    (its module Bazel's, its numpy Accelerate's on macOS). Exit 1 when a
    sqlearn case failed, as `_run`; the results are written all the same.
    Each of `WRITERS` writes its reference file first; one that cannot
    fails the run, its old file kept.
    """
    refused = [w for w in WRITERS if importlib.import_module(w).write() != 0]
    code = _run(
        runners,
        lambda name, runner: results_path(runner),
        repo / "validation" / "environment.json",
    )
    return 1 if refused else code


def _passed_outputs(name: str, testlogs: Path) -> dict[str, bytes] | str:
    """Return the results and environment of `name`'s test's last passed run.

    Read from the test's folder of `testlogs` (``bazel-testlogs``): its
    verdict, ``test.xml``, and its outputs, ``test.outputs/outputs.zip``
    or, under ``--nozip_undeclared_test_outputs``, the files themselves.
    Return why not, as text, when that run failed or is missing.
    """
    folder = testlogs / "validation" / f"validate_{area(name)}_test"
    verdict = folder / "test.xml"
    if not verdict.is_file():
        return f"no run of it in {folder}"
    try:
        # Bazel's own file, of a test it ran here
        suites = ElementTree.parse(verdict).getroot()
    except ElementTree.ParseError as error:
        return f"its verdict {verdict} is unreadable ({error})"
    if [*suites.iter("failure"), *suites.iter("error")]:
        return f"its last run failed ({verdict})"
    wanted = (f"{area(name)}.results.json", "environment.json")
    outputs = folder / "test.outputs"
    found: dict[str, bytes] = {}
    if (outputs / "outputs.zip").is_file():
        with zipfile.ZipFile(outputs / "outputs.zip") as packed:
            names = set(packed.namelist())
            found = {w: packed.read(w) for w in wanted if w in names}
    else:
        found = {
            w: (outputs / w).read_bytes() for w in wanted if (outputs / w).is_file()
        }
    missing = [w for w in wanted if w not in found]
    if missing:
        return f"its last run left no {', '.join(missing)} in {outputs}"
    return found


def _run_time(name: str, testlogs: Path) -> str:
    """Return when `name`'s test last ran: its verdict's time, local, to the second.

    Bazel's ``test.xml`` holds no time of its own; the file is written when
    the run ends.
    """
    verdict = testlogs / "validation" / f"validate_{area(name)}_test" / "test.xml"
    return datetime.fromtimestamp(verdict.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def copy_results(areas: Sequence[str], testlogs: Path, repo: Path) -> int:
    """Copy each area's last passed results and the environment into `repo`.

    ``bazel run //validation:results -- <area> ...`` (every runner when none
    is named): each area's runner test's outputs in `testlogs` give
    ``<area>.results.json``, written where the old command writes it
    (`results_place`), and ``environment.json``, written to
    ``validation/``. Every area is read before anything is written: an area
    whose last run failed, or that has none, refuses the whole copy, with
    its `Fix:` line. ``bazel run`` points ``bazel-testlogs`` at the default
    configuration's (dev) before it runs this: a runner test run under
    another ``--config`` is not what it reads. Each area copied is printed
    with its run's time: the copy is of the last run, whatever changed
    since. Exit 1 then, 0 when every file was written.
    """
    by_area = {area(name): name for name in RUNNERS}
    unknown = [a for a in areas if a not in by_area]
    if unknown:
        print(  # noqa: T201
            f"no runner of the area {', '.join(unknown)}: RUNNERS holds "
            f"{', '.join(sorted(by_area))}.\nFix: name an area of those",
            file=sys.stderr,
        )
        return 1
    read: dict[str, dict[str, bytes]] = {}
    for a in areas or sorted(by_area):
        outputs = _passed_outputs(by_area[a], testlogs)
        if isinstance(outputs, str):
            print(  # noqa: T201
                f"{a}: not copied, {outputs}.\n"
                f"Fix: tools/bin/bazel test //validation:validate_{a}_test"
                " (with no --config: bazel-testlogs is the default dev"
                " configuration's when bazel run reads it)",
                file=sys.stderr,
            )
            return 1
        read[a] = outputs
    environments = {o["environment.json"] for o in read.values()}
    if len(environments) > 1:
        print(  # noqa: T201
            f"{', '.join(read)}: not copied, their runs' environments differ.\n"
            "Fix: tools/bin/bazel test "
            + " ".join(f"//validation:validate_{a}_test" for a in read),
            file=sys.stderr,
        )
        return 1
    for a, outputs in read.items():
        place = results_place(by_area[a], repo)
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(outputs[f"{a}.results.json"])
        ran = _run_time(by_area[a], testlogs)
        print(f"{a}: {place.relative_to(repo)}, the run of {ran}", flush=True)  # noqa: T201
    environment = repo / "validation" / "environment.json"
    environment.write_bytes(environments.pop())
    print(f"environment: {environment.relative_to(repo)}", flush=True)  # noqa: T201
    return 0


def _cli(argv: Sequence[str]) -> int:
    """Parse ``(--write | --out <folder>) [<module> ...]``."""
    parser = argparse.ArgumentParser(prog="python -m validation")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument(
        "--write",
        action="store_true",
        help="write the results beside each runner and validation/environment.json",
    )
    where.add_argument(
        "--out",
        metavar="FOLDER",
        type=Path,
        help="write the results and the environment into FOLDER alone",
    )
    parser.add_argument(
        "runners",
        nargs="*",
        metavar="MODULE",
        help="the runners to run, of RUNNERS; every one when none is named",
    )
    args = parser.parse_args(argv)
    unknown = [r for r in args.runners if r not in RUNNERS]
    if unknown:
        parser.error(
            f"no runner {', '.join(unknown)}: RUNNERS holds {', '.join(RUNNERS)}"
        )
    runners = tuple(args.runners) or RUNNERS
    if args.out is not None:
        return run_out(runners, args.out)
    # The repository's, wherever the command runs from: beside the results.
    return write(runners, ROOT.parent)


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
