"""Run the validation runners that changed, write the results, gate on failure.

``python -m validation`` (``just validate local all``) reruns each runner only when a
file it imported changed since a passed run (``_record``); ``--all`` (the
depth ``deep``) reruns every one. Each runner runs in its own
process, writes its cases to ``<name>.results.json`` beside it, and saves its
record; ``environment.json`` is written at the top when any runner ran. Exit 1
when any sqlearn case fails (ADR 0016: a failure blocks the merge).

Under Bazel (until part 7 retires the records): ``--out <folder>`` runs the
runners named into that folder and keeps no record, as each runner's test,
``//validation:validate_<area>_test``, does; ``copy_results`` is
``bazel run //validation:results -- <area> ...``, which copies a passed
run's files into the tree.
"""

import argparse
import importlib
import subprocess
import sys
import zipfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree

from validation import _cases, _checks, _groups, _record

ROOT = Path(__file__).parent

RUNNERS: tuple[str, ...] = (
    "validation.sqlearn.gram.validate_gram",
    "validation.sqlearn.linalg.validate_linalg",
)
"""The runners, by module. Each is a type of ``just validate local <area>``
(``_validate-<area>`` in ``just/validate.just``), the area its name without
``validate_``. The old Python's runners are in ``old_python/validation/``; the
C++'s are written group by group."""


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


def run_out(runners: Sequence[str], out: Path) -> int:
    """Run each of `runners` here, writing its results and the environment to `out`.

    A runner's Bazel test (``--out "$TEST_UNDECLARED_OUTPUTS_DIR"``,
    engine/bazel/validate_main.py): nothing is written beside the runner,
    and no record is kept, as Bazel's cache is the record. Each runner's
    counts are printed, and every failed case. Exit 1 when a sqlearn case
    failed (ADR 0016); the results are written all the same. A runner with
    no case at all is refused, with its `Fix:` line, and gets no results.
    """
    _cases.write_json(out / "environment.json", _cases.environment())
    failed = False
    for name in runners:
        cases = importlib.import_module(name).cases()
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
        _cases.write_json(
            out / f"{area(name)}.results.json", {"rules": _cases.RULES, "cases": cases}
        )
        counts: dict[str, int] = {}
        for c in cases:
            counts[c["result"]] = counts.get(c["result"], 0) + 1
        print(f"{name}: {dict(sorted(counts.items()))}", flush=True)  # noqa: T201
        for c in cases:
            if c["result"] == "fail":
                failed = True
                print(f"FAIL: {c}", file=sys.stderr)  # noqa: T201
    return 1 if failed else 0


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


def run_one(name: str, repo: Path, groups: str | None = None) -> int:
    """Run the runner `name` in this process, write its results, save its record.

    The child's half of `main` (``--one``): what it imported is known only
    in the process that ran it. The files it could depend on are hashed
    before it is imported, and those hashes recorded; a file it loaded that
    changed while it ran, or was not there before, or a C++ group it uses that
    changed, saves no record of a pass; nor does a run under groups that could
    not be read (``_checks.UNREADABLE``). Exit 1 when a sqlearn case failed.
    `groups` is the identity of the C++ groups the runner uses, which `main`
    took once for every runner; `main` then takes it again after all of them
    and drops the passes of a runner whose groups moved. Run alone (None), the
    identity is computed here, and again after the run.
    """
    before = _record.candidates(repo)
    environment = _cases.environment()
    environment["groups"] = groups if groups is not None else _record.engine(repo, name)
    runner = importlib.import_module(name)
    cases = runner.cases()
    _cases.write_json(results_path(runner), {"rules": _cases.RULES, "cases": cases})
    counts: dict[str, int] = {}
    for c in cases:
        counts[c["result"]] = counts.get(c["result"], 0) + 1
    print(f"{name}: {dict(sorted(counts.items()))}", flush=True)  # noqa: T201
    failed = [c for c in cases if c["result"] == "fail"]
    depends, moved = _record.as_before(_record.loaded_files(repo), before, repo)
    # run alone, the identity was taken before the run: take it again, so a
    # pass is never recorded for groups that changed since; `main` does so
    # once for every runner it ran
    if groups is None and _record.engine(repo, name) != environment["groups"]:
        moved.append("the C++ groups it uses")
    # a failed run is saved whatever moved: it only ever makes a runner rerun,
    # and cancels an earlier pass of the same inputs. Under groups that could
    # not be read nothing is saved: such a record stands for no build, and a
    # failure under it cancels no pass (``matching`` compares environments)
    if environment["groups"] == _checks.UNREADABLE:
        print(  # noqa: T201
            f"{name}: not recorded, the C++ groups are unreadable", flush=True
        )
    elif moved and not failed:
        print(  # noqa: T201
            f"{name}: not recorded, these files or groups changed while it ran or"
            f" were not there before: {', '.join(moved)}",
            flush=True,
        )
    else:
        _record.save(
            _record.record_dir(repo),
            _record.Record(
                runner=name,
                depends=depends,
                environment=environment,
                counts=counts,
                passed=not failed,
            ),
        )
    for c in failed:
        print(f"FAIL: {c}", file=sys.stderr)  # noqa: T201
    return 1 if failed else 0


def _drop_moved(repo: Path, ran: dict[str, str], readable: bool) -> None:
    """Drop the passes of runners in `ran` whose C++ groups moved while they ran.

    `ran` maps a runner to the identity it ran under; the identity is taken
    again here, once for every runner, so a pass is never kept for groups
    that changed since. Nothing to do when the build was unreadable (nothing
    was recorded then).
    """
    if not readable:
        return
    try:
        after = _groups.fingerprints(repo, _groups.WHEEL_BUILD)
    except _groups.Unreadable:
        after = None
    directory = _record.record_dir(repo)
    for name, identity in ran.items():
        now = _record.engine(repo, name, after) if after else _checks.UNREADABLE
        if now != identity:
            had = any(
                r["passed"] and r["environment"].get("groups") == identity
                for r in _record.load(directory, name)
            )
            _record.forget_passes(directory, name, identity)
            if had:
                print(  # noqa: T201
                    f"{name}: not recorded, the C++ groups it uses changed"
                    " while it ran or were not there before",
                    flush=True,
                )


def main(runners: Sequence[str], root: Path, *, everything: bool = False) -> int:
    """Run each of `runners` that changed since a passed run; write the environment.

    `root` is ``validation/``; its parent is the repository whose files a
    record hashes. A runner whose record matches is reported unchanged and
    its results file left alone; every other one (all of them with
    `everything`) runs in its own process, ``-m validation --one <name>``.
    """
    if not runners:
        print("no validation runners: nothing to validate", flush=True)  # noqa: T201
        return 0
    repo = root.resolve().parent
    base = _cases.environment()
    directory = _record.record_dir(repo)
    try:
        prints = _groups.fingerprints(repo, _groups.WHEEL_BUILD)
    except _groups.Unreadable as error:
        # no record matches: every runner reruns, and none keeps a match
        print(f"the C++ groups are unreadable: {error}", flush=True)  # noqa: T201
        prints = None
    failed = False
    ran: dict[str, str] = {}
    try:
        for name in runners:
            # a record's environment holds the identity of the groups the runner
            # uses; environment.json is committed, so it keeps the versions alone
            identity = (
                _record.engine(repo, name, prints) if prints else _checks.UNREADABLE
            )
            environment = {**base, "groups": identity}
            records = _record.load(directory, name)
            if not everything and _record.matching(records, repo, environment):
                print(f"{name}: unchanged since a passed run", flush=True)  # noqa: T201
                _checks.report(area(name), _checks.UNCHANGED)
                continue
            ran[name] = identity
            child = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "validation",
                    "--one",
                    name,
                    "--groups",
                    identity,
                ],
                cwd=repo,
                check=False,
            )
            failed = failed or child.returncode != 0
    finally:
        # a child given groups saves its pass without an after-check of its own,
        # so a run cut short must still forget the passes of groups that moved
        if ran:
            _drop_moved(repo, ran, prints is not None)
    if ran:
        _cases.write_json(root / "environment.json", base)
    return 1 if failed else 0


def _cli(argv: Sequence[str]) -> int:
    """Parse ``[--all | --out <folder>] [<module> ...]`` or ``--one <module>``."""
    parser = argparse.ArgumentParser(prog="python -m validation")
    # --all reruns past the records, which --out never keeps.
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--all", action="store_true", help="rerun every runner")
    parser.add_argument(
        "runners",
        nargs="*",
        metavar="MODULE",
        help="the runners to run, of RUNNERS; every one when none is named",
    )
    how.add_argument(
        "--out",
        metavar="FOLDER",
        type=Path,
        help="write the results and the environment there, keeping no record",
    )
    parser.add_argument("--one", metavar="MODULE", help=argparse.SUPPRESS)
    parser.add_argument("--groups", metavar="IDENTITY", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.one:
        return run_one(args.one, Path.cwd().resolve(), args.groups)
    unknown = [r for r in args.runners if r not in RUNNERS]
    if unknown:
        parser.error(
            f"no runner {', '.join(unknown)}: RUNNERS holds {', '.join(RUNNERS)}"
        )
    if args.out is not None:
        return run_out(tuple(args.runners) or RUNNERS, args.out)
    return main(tuple(args.runners) or RUNNERS, ROOT, everything=args.all)


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
