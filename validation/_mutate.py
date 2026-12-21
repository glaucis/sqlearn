"""Mutation testing of sqlearn's C++ with Mull (``just test local mutate``).

The ``mutate`` flavour compiles our groups with Mull's plugin for LLVM 23
(``engine/bazel/flags.bzl``), which builds every mutant of the paths
``engine/mull.yml`` takes into the programs, each off until mull-runner turns
it on. ``//engine:mutate_test`` (``engine/bazel/mutate.bzl``) gives the
groups' programs by path with ``--programs``; ``run`` runs mull-runner on
each, mutants on lines no test reaches included, into one SQLite report,
then mull-reporter over it, so a mutant counts as killed when any program
kills it (a core mutant the raw group's tests never reach is killed by
core's). The programs share one cache of results, made empty for the run and
removed after it, so a later program runs only the mutants the earlier ones
left alive: a cheap group's tests first spare the compositor's slow program
the mutants they kill. Nothing is kept from one run to the next: Mull's own
cache keeps a killed mutant killed after the tests change. The report goes
to the test's kept outputs (``TEST_UNDECLARED_OUTPUTS_DIR``), or a temporary
folder outside Bazel. A mutant run times out after ``MINIMUM_TIMEOUT``, not
Mull's own ten baseline runs, and the run of a program without its mutants
after ``WARMUP_TIMEOUT``.

A survivor (``Survived``, or ``NoCoverage``: no test reached it) fails the
run unless ``engine/mull.yml``'s ``survivors`` list names it with a reason;
an entry whose mutant no longer survives fails too, so the list stays true.
Mull reads the file's other keys and leaves that list alone. A mutant is
named ``<path under engine/>:<line>:<column>:<mutator>``. With ``--scope``
only the mutants and entries under those folders are run and judged: a
program linking DuckDB carries the mutants of every group it links, which
another test judges, or none yet. A program given as
``<path>::<Catch2 test spec>`` runs those tests alone, so a slow program's
quick tests can run first and its slow ones only on the mutants they leave.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from validation import _llvm

MINIMUM_TIMEOUT = 10_000
"""How long one mutant run may take, in milliseconds, before Mull ends it as
timed out, which counts as killed. Mull's own limit is ten times a baseline
run: under half a second for our programs, which a stall on a busy machine
exceeds, so a mutant that can only survive was timed out and its
``mull.yml`` entry called stale. Only a mutant that loops waits this long."""

BAZEL_TEST_PROTOCOL = frozenset(
    {
        "BAZEL_TEST",
        "TEST_PREMATURE_EXIT_FILE",
        "XML_OUTPUT_FILE",
        "TEST_SHARD_INDEX",
        "TEST_TOTAL_SHARDS",
        "TEST_SHARD_STATUS_FILE",
        "TESTBRIDGE_TEST_ONLY",
    }
)
"""Bazel's test protocol, which Catch2 follows when ``BAZEL_TEST`` is set:
its premature-exit file, its XML report, its shards and its test filter.
mull-runner runs each program many times at once, which then race on the one
exit file ("Error when removing the exit guard file") and write over the
test's own report, so a surviving mutant is called killed at random. The
programs run without them (``//engine:mutate_test``)."""

WARMUP_TIMEOUT = 1_800_000
"""How long the run of a program without its mutants may take, in
milliseconds. Mull's own limit is a few seconds, which the compositor's
program, linking the sanitized DuckDB (about 40 seconds alone), exceeds, and
then Mull refuses the program."""

SANITIZED_DUCKDB = {"ASAN_OPTIONS": "detect_container_overflow=0"}
"""The environment a program linking the sanitized DuckDB runs in under Mull
(``SQ_MUTATE_DUCKDB_LINKOPTS``, ``engine/bazel/flags.bzl``): our objects
carry Mull's mutants and no sanitizer, so a container they grow inside
DuckDB's instrumented code is never annotated, and AddressSanitizer would
call DuckDB's next read of it an overflow. The programs without DuckDB link
no sanitizer and ignore it."""

SURVIVING = frozenset({"Survived", "NoCoverage"})
"""The statuses of a mutant no test killed, in Mull's Elements report."""

ENTRY = re.compile(r"^  - mutant: (\S+)\n    reason: *(.*)$", re.MULTILINE)
"""One entry of the ``survivors`` list: its mutant, then its reason."""


def _say(text: str, *, error: bool = False) -> None:
    """Print `text` at once (to stderr when `error`), before a program run after."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def in_scope(name: str, scope: Sequence[str]) -> bool:
    """Return whether a mutant or entry is judged by a run of this scope.

    Parameters
    ----------
    name : str
        The mutant, as ``<path under engine/>:<line>:<column>:<mutator>``.
    scope : sequence of str
        The folders and files under ``engine/`` judged; empty for all.

    Returns
    -------
    bool
        True when no scope is given, or the path is one of its files or under
        one of its folders.
    """
    path = name.split(":", 1)[0]
    return not scope or any(
        path == entry or path.startswith(entry.rstrip("/") + "/") for entry in scope
    )


def _is_file(entry: str) -> bool:
    """Say whether an entry of a scope names a source file, not a folder."""
    return entry.endswith((".cpp", ".hpp", ".h"))


def split_program(program: Path | str) -> tuple[Path, list[str]]:
    """Return a program given to ``--programs`` and the arguments it runs with.

    Parameters
    ----------
    program : Path or str
        The program's path, or ``<path>::<Catch2 test spec>`` for a pass of
        its tests alone (``~[slow]``, then ``[slow]``).

    Returns
    -------
    (Path, list of str)
        Its path, and the test spec as its one argument, or none.
    """
    path, _, spec = str(program).partition("::")
    return Path(path), [spec] if spec else []


def scoped_config(config: Path, scope: Sequence[str], out: Path) -> Path:
    """Write the config mull-runner reads for a run of a scope.

    mull-runner filters the mutants built into a program by the config's
    ``includePaths`` again when it runs them, so a run of a scope runs the
    mutants of its folders alone, not those of every group its programs link.

    Parameters
    ----------
    config : Path
        ``engine/mull.yml``.
    scope : sequence of str
        The folders and files under ``engine/`` judged.
    out : Path
        The run's folder, where the copy goes.

    Returns
    -------
    Path
        The copy, its ``includePaths`` the scope's folders.
    """
    paths = "".join(
        f'  - ".*/engine/{entry.replace(".", "[.]")}"\n'
        if _is_file(entry)
        else f'  - ".*/engine/{entry.strip("/")}/.*"\n'
        for entry in scope
    )
    text, count = re.subn(
        r"^includePaths:\n(?:  .*\n)+",
        f"includePaths:\n{paths}",
        config.read_text(),
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(
            f"{config} has no includePaths list to narrow to {', '.join(scope)}.\n"
            "Fix: keep its includePaths a list, one path a line"
        )
    scoped = out / "mull.yml"
    scoped.write_text(text)
    return scoped


def survivors(report: dict[str, Any], engine: Path) -> set[str]:
    """Return the mutants of the report no test killed.

    Parameters
    ----------
    report : dict
        Mull's Elements report (mutation-testing-elements' JSON).
    engine : Path
        The ``engine`` directory, the root of the names.

    Returns
    -------
    set of str
        Each one as ``<path under engine/>:<line>:<column>:<mutator>``.
    """
    found: set[str] = set()
    for path, entry in report["files"].items():
        try:
            name = Path(path).relative_to(engine).as_posix()
        except ValueError:
            raise ValueError(
                f"Mull's report names {path}, outside {engine}: an object "
                "compiled in another checkout, whose path Mull's mutants hold.\n"
                "Fix: run `just test local mutate` again from this checkout; "
                "under Bazel, `tools/bin/bazel test --config=llvm "
                "--config=mutate --disk_cache= //engine:mutate_test`, so no "
                "object comes from the shared disk cache"
            ) from None
        for mutant in entry["mutants"]:
            if mutant["status"] in SURVIVING:
                start = mutant["location"]["start"]
                found.add(
                    f"{name}:{start['line']}:{start['column']}:{mutant['mutatorName']}"
                )
    return found


def recorded(text: str) -> dict[str, str]:
    """Return the survivors ``mull.yml`` keeps, each with its reason.

    Parameters
    ----------
    text : str
        ``engine/mull.yml``.

    Returns
    -------
    dict of str to str
        Each mutant's reason.

    Raises
    ------
    ValueError
        With a ``Fix:`` line, when the list is missing, an entry has no
        reason or one YAML would not read as plain text, a mutant is named
        twice, or a line of the list is no entry.
    """
    form = "  - mutant: <path>:<line>:<column>:<mutator>\n    reason: <why it survives>"
    head = re.search(r"^survivors:(.*)$", text, re.MULTILINE)
    if head is None:
        raise ValueError(
            f"mull.yml has no survivors list.\nFix: add `survivors: []`, or\n{form}"
        )
    if head.group(1).strip() == "[]":
        return {}
    body = text[head.end() + 1 :]
    block = re.match(r"(?:(?:  .*|\s*#.*)?(?:\n|$))*", body)
    lines = block.group(0) if block else ""
    kept: dict[str, str] = {}
    for match in ENTRY.finditer(lines):
        mutant, reason = match.group(1), match.group(2).strip()
        if not reason:
            raise ValueError(
                f"mull.yml keeps {mutant} with no reason.\nFix: give it one:\n{form}"
            )
        if ": " in reason or " #" in reason or reason.endswith(":"):
            raise ValueError(
                f"mull.yml's reason for {mutant} is no plain YAML text: a ': ' or "
                "' #' in it ends it, and Mull, failing to read the file, runs "
                "with its defaults.\nFix: write ', ' for ': ', and no ' #'"
            )
        if mutant in kept:
            raise ValueError(f"mull.yml keeps {mutant} twice.\nFix: keep one entry")
        kept[mutant] = reason
    rest = ENTRY.sub("", lines)
    stray = [
        x for x in rest.splitlines() if x.strip() and not x.strip().startswith("#")
    ]
    if stray:
        raise ValueError(
            "mull.yml's survivors list has a line that is no entry: "
            f"{stray[0].strip()}\n"
            f"Fix: write each as\n{form}"
        )
    return kept


def verdict(found: set[str], kept: dict[str, str]) -> tuple[list[str], list[str]]:
    """Return the survivors with no entry, and the entries with no survivor.

    Parameters
    ----------
    found : set of str
        ``survivors``' result.
    kept : dict of str to str
        ``recorded``'s result.

    Returns
    -------
    (list of str, list of str)
        Both sorted; the run passes when both are empty.
    """
    return sorted(found - kept.keys()), sorted(kept.keys() - found)


def run(
    engine: Path,
    tools: Path,
    programs: Sequence[Path | str],
    out: Path,
    shown: Path | None = None,
    scope: Sequence[str] = (),
) -> int:
    """Run Mull on each of `programs` and judge the survivors.

    Parameters
    ----------
    engine : Path
        The ``engine`` directory, whose ``mull.yml`` the run reads.
    tools : Path
        The directory of ``mull-runner`` and ``mull-reporter``.
    programs : sequence of Path or str
        The programs to run, built in the ``mutate`` flavour, in order; one
        as ``<path>::<Catch2 test spec>`` runs those tests alone
        (``split_program``).
    out : Path
        Where the report goes; emptied first.
    shown : Path, optional
        Where a reader finds ``out`` once the run ends, when that is
        elsewhere (Bazel's kept outputs, in bazel-testlogs).
    scope : sequence of str, optional
        The folders and files under ``engine/`` whose mutants are run and
        whose mutants and entries are judged; all when empty.

    Returns
    -------
    int
        0 when every survivor is kept with a reason and every entry still
        survives; Mull's exit code when it fails; 1 otherwise.
    """
    config = engine / "mull.yml"
    try:
        kept = {
            name: reason
            for name, reason in recorded(config.read_text()).items()
            if in_scope(name, scope)
        }
    except ValueError as error:
        _say(str(error), error=True)
        return 1
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in BAZEL_TEST_PROTOCOL
    }
    env["MULL_CONFIG"] = str(config)
    env.update(SANITIZED_DUCKDB)
    report = ["--report-dir", str(out), "--report-name", "engine"]
    cache = out / "cache.sqlite"
    if scope:
        try:
            env["MULL_CONFIG"] = str(scoped_config(config, scope, out))
        except ValueError as error:
            _say(str(error), error=True)
            return 1
    for program in programs:
        path, runner_args = split_program(program)
        done = subprocess.run(
            [
                str(tools / "mull-runner"),
                "--allow-surviving",
                "--include-not-covered",
                "--cache-path",
                str(cache),
                "--no-output",
                "--timeout",
                str(WARMUP_TIMEOUT),
                "--minimum-timeout",
                str(MINIMUM_TIMEOUT),
                # LLVM's libc++, which the programs load through their rpath
                "--ld-search-path",
                str(_llvm.libcxx_dir()),
                "--reporters",
                "SQLite",
                *report,
                str(path),
                *runner_args,
            ],
            env=env,
            check=False,
        )
        if done.returncode != 0:
            _say(f"mull-runner failed on {path}.", error=True)
            return done.returncode
    cache.unlink(missing_ok=True)
    done = subprocess.run(
        [
            str(tools / "mull-reporter"),
            "--allow-surviving",
            "--reporters",
            "Elements",
            *report,
            str(out / "engine.sqlite"),
        ],
        env=env,
        check=False,
    )
    if done.returncode != 0:
        _say("mull-reporter failed.", error=True)
        return done.returncode
    elements = json.loads((out / "engine.json").read_text())
    total = sum(len(entry["mutants"]) for entry in elements["files"].values())
    if total == 0:
        _say(
            "Mull's report holds no mutant: the programs were built without "
            "Mull's plugin, or it found no mull.yml, or its paths matched "
            "nothing.\n"
            "Fix: build the programs in the mutate flavour, with "
            "-fpass-plugin=<Mull's plugin> on each compile of ours; give each "
            "compile MULL_CONFIG naming engine/mull.yml; and make its "
            "includePaths match the sources' paths",
            error=True,
        )
        return 1
    try:
        found = {name for name in survivors(elements, engine) if in_scope(name, scope)}
    except ValueError as error:
        _say(str(error), error=True)
        return 1
    judged = sum(
        len(entry["mutants"])
        for path, entry in elements["files"].items()
        if in_scope(Path(path).relative_to(engine).as_posix(), scope)
    )
    unrecorded, stale = verdict(found, kept)
    outside = (
        f" (of {total} in the report, the rest outside --scope)"
        if judged < total
        else ""
    )
    _say(
        f"\nmutants: {judged}{outside}, killed: {judged - len(found)}, "
        f"kept survivors: {len(kept)}"
    )
    if unrecorded:
        _say("\nSurvivors with no reason in engine/mull.yml:", error=True)
        for name in unrecorded:
            _say(f"  {name}", error=True)
        html = (shown or out) / "engine.html"
        if html.is_relative_to(engine.parent):
            html = html.relative_to(engine.parent)
        _say(
            f"Fix: add the test that kills each (the report is {html}); keep "
            "one only with its reason in mull.yml's survivors",
            error=True,
        )
    if stale:
        _say(
            "\nEntries of engine/mull.yml whose mutant no longer survives:",
            error=True,
        )
        for name in stale:
            _say(f"  {name}", error=True)
        _say("Fix: remove them from mull.yml's survivors", error=True)
    return 1 if unrecorded or stale else 0


def cli(argv: Sequence[str]) -> int:
    """Run Mull on the working tree's engine.

    Parameters
    ----------
    argv : sequence of str
        The arguments after the program's name: the directory of Mull's tools
        (or ``mull-runner`` in it), then ``--programs`` and the programs'
        paths.

    Returns
    -------
    int
        ``run``'s exit code.
    """
    parser = argparse.ArgumentParser(prog="python -m validation._mutate")
    parser.add_argument(
        "tools",
        type=Path,
        help="the directory of mull-runner and mull-reporter, or mull-runner",
    )
    parser.add_argument(
        "--scope",
        nargs="+",
        default=[],
        help="the folders and files under engine/ judged (src/core, "
        "src/compose/apply.cpp ...); all when left out",
    )
    parser.add_argument(
        "--programs",
        nargs="+",
        required=True,
        help="the programs to run, built in the mutate flavour, in order; "
        "<path>::<Catch2 test spec> runs those tests alone",
    )
    args = parser.parse_args(argv)
    tools = args.tools.resolve()
    if tools.is_file():
        tools = tools.parent
    # Bazel's runfiles link engine/mull.yml to the checkout's, which
    # Mull's report names its files under.
    engine = Path("engine/mull.yml").resolve().parent
    programs = [
        f"{path.absolute()}::{spec[0]}" if spec else path.absolute()
        for path, spec in map(split_program, args.programs)
    ]
    kept = os.environ.get("TEST_UNDECLARED_OUTPUTS_DIR")
    if not kept:
        # Outside Bazel the report has no home: a temporary folder,
        # removed at the end (ADR 0082: no store without a cleaner).
        with tempfile.TemporaryDirectory() as scratch:
            return run(
                engine, tools, programs, Path(scratch) / "mull", scope=args.scope
            )
    # Bazel keeps the outputs in bazel-testlogs/<package>/<name>/.
    target = os.environ.get("TEST_TARGET", "")
    shown = None
    if target.startswith("//") and ":" in target:
        package, name = target.removeprefix("//").split(":", 1)
        shown = Path("bazel-testlogs", package, name, "test.outputs", "mull")
    return run(engine, tools, programs, Path(kept) / "mull", shown, args.scope)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
