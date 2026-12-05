"""The coverage gate of sqlearn's C++ (``just test local coverage``).

The ``coverage`` preset builds our groups and their tests with Clang's
source-based coverage (``-fprofile-instr-generate -fcoverage-mapping``,
``engine/cmake/hardening.cmake``) under the locked LLVM, whose
``llvm-profdata`` and ``llvm-cov`` read the profile format its clang
writes. ``run`` runs every CTest test of that build with
``LLVM_PROFILE_FILE`` pointing at a fresh directory, merges the profiles,
prints llvm-cov's report of ``engine/src/`` (lines, regions, functions and
branches, per file), and fails when fewer than ``FLOOR`` per cent of the
lines ran.

The report reads ``engine/src/`` alone, so the tests, the fuzz targets, the
benchmarks, the test libraries and the standard library are never in it;
the bindings (``engine/src/bindings/``) are left out too, since they are
built only in the wheel and run from Python, uninstrumented. A ``.cpp`` of
``engine/src/`` that no test program compiles would be missing from the
totals unseen, so it fails the gate, named with a ``Fix:`` line.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from validation import _groups, _llvm
from validation._mutate import BAZEL_TEST_PROTOCOL

LLVM = _llvm.bin_dir()
"""LLVM's tools, from ``_llvm``: the locked LLVM, off ``PATH``."""

FLOOR = 95.0
"""The least per cent of lines that must run, as the Python package's floor."""

PRESET = "coverage"
"""The preset the gate measures."""

KINDS = ("lines", "regions", "branches")
"""The totals printed; only the lines are gated."""

VIRTUAL = re.compile(
    r"^(?P<built>.*/engine/src/(?P<group>[^/]+)/_virtual_includes/[^/]+/(?P=group))/"
)
"""A header Bazel's compile read from a target's ``_virtual_includes``
folder, ``<bazel-out>/engine/src/<group>/_virtual_includes/<target>/<group>/``,
as its sources include it (``"raw/buffer.hpp"``). It assumes a group's
include prefix is its folder's name, as ``sq_group``'s
``strip_include_prefix = "/engine/src"`` makes it; a header of
``_virtual_includes`` it cannot place is refused (``unplaced``)."""

ANY_VIRTUAL = re.compile(
    r"^.*/engine/src/(?P<group>[^/]+)/_virtual_includes/[^/]+/(?P<included>.+)$"
)
"""Any file of a group's ``_virtual_includes`` folders, by its include path."""

FIXES = {
    "cmake": {
        "nothing": "Fix: just preset=coverage build local engine, then check that "
        "ctest --preset coverage lists the groups' programs",
        "unmeasured": "Fix: give its group TESTS in engine/CMakeLists.txt "
        "(sq_add_group)",
    },
    "bazel": {
        "nothing": "Fix: build the programs in the coverage flavour "
        "(--config=llvm --config=coverage), whose link carries "
        "-fprofile-instr-generate, and list them in //engine:coverage_test",
        "unmeasured": "Fix: put it in its group's srcs (engine/src/<group>/"
        "BUILD.bazel, sq_group), with the tests that reach it, and its "
        "group's program in //engine:coverage_test",
    },
}
"""The ``Fix:`` lines of each build the gate reads."""


def _say(text: str, *, error: bool = False) -> None:
    """Print `text` at once (to stderr when `error`), before a program run after."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def programs(listing: dict[str, Any], build: Path) -> list[Path]:
    """Return the programs of the build the tests run, each once, sorted.

    Parameters
    ----------
    listing : dict
        CTest's ``--show-only=json-v1`` listing.
    build : Path
        The build directory.

    Returns
    -------
    list of Path
        Each test's program, when it is a file inside `build`; a test whose
        command is another program (cmake, for the must-not-compile tests)
        has none.
    """
    found: set[Path] = set()
    for test in listing.get("tests", []):
        command = test.get("command")
        if not command:
            continue
        program = Path(command[0])
        if program.is_relative_to(build) and program.is_file():
            found.add(program)
    return sorted(found)


def totals(export: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Return the covered and the count of each kind in ``KINDS``.

    Parameters
    ----------
    export : dict
        ``llvm-cov export -summary-only``'s JSON.

    Returns
    -------
    dict of str to (int, int)
        Covered, count, for each kind llvm-cov reported.
    """
    found = export["data"][0]["totals"]
    return {
        kind: (int(found[kind]["covered"]), int(found[kind]["count"]))
        for kind in KINDS
        if kind in found
    }


def unmeasured(src: Path, export: dict[str, Any]) -> list[Path]:
    """Return the ``.cpp`` files of `src` outside bindings/ the report lacks.

    A source of another platform (``_groups.other_platform``) is not among
    them: no build here compiles it.

    Parameters
    ----------
    src : Path
        ``engine/src``.
    export : dict
        ``llvm-cov export``'s JSON.

    Returns
    -------
    list of Path
        The sources no test program compiled, sorted.
    """
    reported = {Path(f["filename"]) for f in export["data"][0]["files"]}
    return [
        path
        for path in sorted(src.rglob("*.cpp"))
        if not path.is_relative_to(src / "bindings")
        and path not in reported
        and not _groups.other_platform(path.as_posix())
    ]


def equivalences(names: Iterable[str], root: Path) -> list[str]:
    """Return llvm-cov's ``-path-equivalence`` for each header folder of Bazel's.

    Parameters
    ----------
    names : iterable of str
        The file names llvm-cov reports, read against `root`.
    root : Path
        Where ``engine/src`` lies: the runfiles' root, which is also the
        compilation folder llvm-cov is given.

    Returns
    -------
    list of str
        One argument a ``_virtual_includes`` folder of a group, mapping it to
        ``<root>/engine/src/<group>``, so its headers count under their
        source paths; sorted, each once.
    """
    found = set()
    for name in names:
        if match := VIRTUAL.match(name):
            source = root / "engine" / "src" / match["group"]
            found.add(f"-path-equivalence={match['built']},{source}")
    return sorted(found)


def unplaced(names: Iterable[str], root: Path) -> list[str]:
    """Return the ``_virtual_includes`` headers of a source ``equivalences`` misses.

    Parameters
    ----------
    names : iterable of str
        The file names llvm-cov reports, read against `root`.
    root : Path
        Where ``engine/src`` lies.

    Returns
    -------
    list of str
        Each name under a group's ``_virtual_includes`` that ``VIRTUAL`` does
        not map, though a file of its name lies in the group's folder: its
        lines would be left out of the totals unseen. A header Bazel
        generates (core's ``build_identity.hpp``) has no such file. Sorted.
    """
    found = []
    for name in names:
        match = ANY_VIRTUAL.match(name)
        if match is None or VIRTUAL.match(name):
            continue
        group = root / "engine" / "src" / match["group"]
        if any(group.rglob(Path(match["included"]).name)):
            found.append(name)
    return sorted(found)


def why_failed(found: dict[str, tuple[int, int]]) -> str | None:
    """Return why the lines fail the gate, or None when they pass.

    Parameters
    ----------
    found : dict of str to (int, int)
        ``totals``' result.

    Returns
    -------
    str or None
        ``"no file"`` when the report counts no line at all (no file of
        ``engine/src`` was measured), ``"below the floor"`` when fewer than
        ``FLOOR`` per cent ran.
    """
    covered, count = found.get("lines", (0, 0))
    if count == 0:
        return "no file"
    if 100.0 * covered < FLOOR * count:
        return "below the floor"
    return None


def passes(found: dict[str, tuple[int, int]]) -> bool:
    """Return whether at least ``FLOOR`` per cent of the lines ran.

    Parameters
    ----------
    found : dict of str to (int, int)
        ``totals``' result.

    Returns
    -------
    bool
        False also when there are no lines at all.
    """
    return why_failed(found) is None


def report_arguments(
    engine: Path,
    profile: Path,
    binaries: Sequence[Path],
    extra: Sequence[str] = (),
) -> list[str]:
    """Return llvm-cov's arguments for the report of ``engine/src``.

    Parameters
    ----------
    engine : Path
        The ``engine`` directory.
    profile : Path
        The merged profile.
    binaries : sequence of Path
        The instrumented programs, at least one.
    extra : sequence of str, default ()
        More options, after the bindings' (Bazel's compilation folder and
        ``equivalences``).

    Returns
    -------
    list of str
        The profile, the bindings left out, `extra`, the programs (the first
        positional, each other after ``-object``) and the sources.
    """
    first, *others = binaries
    arguments = [f"-instr-profile={profile}", "-ignore-filename-regex=/src/bindings/"]
    arguments += extra
    arguments.append(str(first))
    for other in others:
        arguments += ["-object", str(other)]
    arguments.append(str(engine / "src"))
    return arguments


def run_programs(runs: Sequence[Sequence[Path | str]], profiles: Path) -> int:
    """Run each program with its arguments, its profiles written to `profiles`.

    Bazel's test protocol is left out of their environment: each Catch2
    program would write the one XML report and exit file of the test that
    runs them all.

    Parameters
    ----------
    runs : sequence of sequence of Path or str
        Each program, then its arguments.
    profiles : Path
        The folder of the profiles, one a process and a module
        (``%p-%m.profraw``), made empty first.

    Returns
    -------
    int
        0 when every program passes; the first failing one's code.
    """
    shutil.rmtree(profiles, ignore_errors=True)
    profiles.mkdir(parents=True)
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in BAZEL_TEST_PROTOCOL
    }
    env["LLVM_PROFILE_FILE"] = str(profiles / "%p-%m.profraw")
    for program, *arguments in runs:
        done = subprocess.run(
            [str(program), *map(str, arguments)], env=env, check=False
        )
        if done.returncode != 0:
            _say(f"{Path(program).name} failed under the coverage build.", error=True)
            return done.returncode
    return 0


def _export(arguments: Sequence[str], llvm: Path) -> dict[str, Any]:
    """Return ``llvm-cov export -summary-only``'s JSON for `arguments`."""
    return json.loads(
        subprocess.run(
            [str(llvm / "llvm-cov"), "export", "-summary-only", *arguments],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )


def measure(
    profiles: Path,
    binaries: Sequence[Path],
    src: Path,
    work: Path,
    *,
    root: Path | None = None,
    llvm: Path = LLVM,
    build: str = "cmake",
) -> int:
    """Merge the profiles, print the report of `src`, and gate it.

    Parameters
    ----------
    profiles : Path
        The folder of the programs' ``.profraw`` files.
    binaries : sequence of Path
        The instrumented programs that wrote them.
    src : Path
        ``engine/src``, whose files outside ``bindings/`` are measured.
    work : Path
        Where the merged profile goes.
    root : Path, optional
        Bazel's: the folder llvm-cov reads the programs' relative paths
        against, ``src``'s parent's parent; its headers are mapped back
        (``equivalences``). None for CMake's absolute paths.
    llvm : Path, default ``LLVM``
        The folder of llvm-profdata and llvm-cov.
    build : str, default ``"cmake"``
        Whose ``Fix:`` lines the failures print, a key of ``FIXES``.

    Returns
    -------
    int
        0 when the gate passes; 1 otherwise, nothing measured included.
    """
    fixes = FIXES[build]
    raw = sorted(profiles.glob("*.profraw"))
    if not binaries or not raw:
        _say(
            "No instrumented program ran, so nothing was measured.\n"
            + fixes["nothing"],
            error=True,
        )
        return 1
    work.mkdir(parents=True, exist_ok=True)
    profile = work / "coverage.profdata"
    subprocess.run(
        [
            str(llvm / "llvm-profdata"),
            "merge",
            "-sparse",
            *map(str, raw),
            "-o",
            str(profile),
        ],
        check=True,
    )
    extra: list[str] = []
    if root is not None:
        extra.append(f"-compilation-dir={root}")
        first, *others = binaries
        every = [f"-instr-profile={profile}", *extra, str(first)]
        for other in others:
            every += ["-object", str(other)]
        names = [f["filename"] for f in _export(every, llvm)["data"][0]["files"]]
        missed = unplaced(names, root)
        if missed:
            _say(
                "These headers are under a _virtual_includes folder the gate "
                f"cannot map back to engine/src: {', '.join(missed)}.\n"
                "Fix: include a group's headers as <group>/<header> "
                "(sq_group's strip_include_prefix), or teach "
                "validation/_coverage.py's VIRTUAL the new folder",
                error=True,
            )
            return 1
        extra += equivalences(names, root)
    arguments = report_arguments(src.parent, profile, binaries, extra)
    subprocess.run(
        [str(llvm / "llvm-cov"), "report", "-show-branch-summary", *arguments],
        check=True,
    )
    export = _export(arguments, llvm)
    found = totals(export)
    _say("")
    for kind in KINDS:
        covered, count = found.get(kind, (0, 0))
        share = f"{100.0 * covered / count:.2f} %" if count else "-"
        gated = f" (gate: {FLOOR:g} %)" if kind == "lines" else " (not gated)"
        _say(f"{kind}: {covered}/{count}, {share}{gated}")
    failed = False
    missing = unmeasured(src, export)
    if missing:
        names = ", ".join(str(p.relative_to(src.parent)) for p in missing)
        _say(
            f"\nNo test program compiles {names}, so its lines are in no total.\n"
            + fixes["unmeasured"],
            error=True,
        )
        failed = True
    why = why_failed(found)
    if why == "no file":
        _say(
            "\nThe report measured no file of engine/src outside bindings/: "
            "the programs' coverage names none of its files.\n"
            "Fix: build the groups' programs in the coverage flavour, and give "
            "llvm-cov the folder their paths are relative to",
            error=True,
        )
        failed = True
    elif why is not None:
        _say(
            f"\nLines of engine/src outside bindings/ are below {FLOOR:g} %.\n"
            "Fix: add the tests the report's missed lines show "
            "(llvm-cov show, with the same arguments, marks them)",
            error=True,
        )
        failed = True
    return 1 if failed else 0


def run(engine: Path) -> int:
    """Run the tests of the coverage build, print the report, and gate it.

    Parameters
    ----------
    engine : Path
        The ``engine`` directory, its ``coverage`` preset built.

    Returns
    -------
    int
        0 when the gate passes; the tests' exit code when they fail; 1
        otherwise.
    """
    build = engine / "build" / PRESET
    profiles = build / "profiles"
    shutil.rmtree(profiles, ignore_errors=True)
    profiles.mkdir(parents=True)
    env = dict(os.environ, LLVM_PROFILE_FILE=str(profiles / "%p-%m.profraw"))
    tests = subprocess.run(
        ["ctest", "--preset", PRESET], cwd=engine, env=env, check=False
    )
    if tests.returncode != 0:
        _say("The C++ tests failed under the coverage build.", error=True)
        return tests.returncode
    listing = subprocess.run(
        ["ctest", "--preset", PRESET, "--show-only=json-v1"],
        cwd=engine,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    binaries = programs(json.loads(listing), build)
    return measure(profiles, binaries, engine / "src", build)


def run_bazel(runs: Sequence[Sequence[Path | str]], llvm: Path) -> int:
    """Run Bazel's programs, then gate their coverage (``//engine:coverage_test``).

    Parameters
    ----------
    runs : sequence of sequence of Path or str
        Each program, then its arguments, as runfiles' paths.
    llvm : Path
        The folder of the locked llvm-profdata and llvm-cov.

    Returns
    -------
    int
        The first failing program's code; else ``measure``'s.
    """
    root = Path.cwd().absolute()
    if not (root / "engine" / "src").is_dir():
        _say(
            f"{root} holds no engine/src: the gate reads the sources it measures "
            "from the runfiles.\n"
            "Fix: run it as tools/bin/bazel test --config=llvm --config=coverage "
            "--test_tag_filters= //engine:coverage_test",
            error=True,
        )
        return 1
    kept = os.environ.get("TEST_TMPDIR")
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(kept) if kept else Path(scratch)
        profiles = work / "profiles"
        code = run_programs(runs, profiles)
        if code != 0:
            return code
        binaries = sorted({Path(program).absolute() for program, *_ in runs})
        return measure(
            profiles,
            binaries,
            root / "engine" / "src",
            work,
            root=root,
            llvm=llvm,
            build="bazel",
        )


def cli(argv: Sequence[str]) -> int:
    """Run the gate on the working tree's engine.

    Parameters
    ----------
    argv : sequence of str
        The arguments after the program's name: none for CMake's coverage
        preset; for Bazel's programs, ``--llvm`` and a ``--run`` each.

    Returns
    -------
    int
        ``run``'s exit code, or ``run_bazel``'s.
    """
    parser = argparse.ArgumentParser(prog="python -m validation._coverage")
    parser.add_argument(
        "--llvm",
        type=Path,
        help="the folder of llvm-cov and llvm-profdata, or llvm-cov (Bazel's)",
    )
    parser.add_argument(
        "--run",
        nargs="+",
        action="append",
        metavar="PROGRAM",
        help="a program of Bazel's coverage flavour, then its arguments",
    )
    args = parser.parse_args(argv)
    if args.run:
        if args.llvm is None:
            parser.error("--run needs --llvm, the locked LLVM's llvm-cov")
        llvm = args.llvm.absolute()
        if llvm.is_file():
            llvm = llvm.parent
        return run_bazel(args.run, llvm)
    if args.llvm is not None:
        parser.error("--llvm is for Bazel's programs, with --run")
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return run(Path(top) / "engine")


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
