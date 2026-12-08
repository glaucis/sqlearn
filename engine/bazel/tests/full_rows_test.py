"""Hold the full tier's command, engine/bazel/full.sh, to its rules.

The full tier (docs/specs/bazel.md §5) is every row of a place, one Bazel
command a row, each test run afresh while every compile and link may come
from a cache. This test reads `full.sh --dry` for each place, beside
.bazelrc's flavours (`build:<flavour> --platform_suffix=...`) and
engine/bazel/flags.bzl's flavours of macOS alone, and fails naming each
fault:

- .bazelrc's flavours are flags.bzl's SQ_FLAVORS but sanitize, each
  written `build:<f> --platform_suffix=<f>` (another form is refused);
- every `bazel test` of a row has `--nocache_test_results`; the dev row's
  tag filter is the empty one, `--test_tag_filters=`, the release row's
  (and Windows' dev and debug rows') `--test_tag_filters=-check`, every
  other row's `--test_tag_filters=-check,-bench_build` (the benchmark
  programs' build_tests, which would build release and profile again with
  the row's compiler: a planted lsan row keeping them is checked to fail),
  and none has another;
- every test tagged `check` (//:check_tests lists them) is run by a row of
  each place, or, on Linux, is a line of skipped_on_linux.txt (macOS's
  alone); and it is run by the dev row alone, afresh once a tier, never
  again a flavour (spec §5): a planted check left out of every row, and
  one run by the release row, are checked to fail. The Linux exemption
  fires only for a row narrower than `//...`: today Linux's dev row names
  `//...`, which matches every check, macOS's alone among them, so it never
  does. That a check runs on Linux wherever it is compatible, and is
  skipped only where skipped_on_linux.txt lists it, is held by the skip
  check after each run (`just runner bazel skipped`, bazel.yml), not here;
- every flavour's `--config` is in a row of macOS's, or is named as having
  no row, with why; Linux's rows are its flavours (those flags.bzl does not
  keep to macOS), and no Linux row names a flavour of macOS's alone or
  `--config=llvm`;
- no row runs a benchmark: `//engine/bench` is built by name, in the
  release row, never named to `bazel test`, and no row is a `bazel run`;
- every target a row leaves out by name (`-//x:y`, not a `-//x/...` that a
  wider pattern of another row holds) is a pattern of another row of the
  same place, or, on Linux, of a row of macOS's, a proof of macOS's alone:
  so a deleted or mistyped row of its own (`sanitized-sql`,
  `python-coverage`) leaves no proof out of the tier unseen; a planted
  deletion of each such row is checked to fail;
- each place's dev row, the one that runs everything, tests `//...`, the
  by-change tier's patterns, less only targets left out by name;
- `full.sh --rows` names the rows `--dry` gives, in its order (bazel.yml
  reads each row's build events by it);
- with a stand-in Bazel whose tsan row fails, the script runs every later
  row, exits 1, and its closing table names tsan as failed, the others as
  passed.
- `--patterns cxx` is the patterns of Linux's tsan row, `--patterns every`
  its dev row's, and `--patterns release` its release row's;
  `--patterns python` is `//tests/...` less the coverage gate, which a
  row of macOS's runs;
- Windows' rows (ruling 12 of part 8a's plan) are the flavours MSVC builds
  (flags.bzl's `_MSVC_FLAVORS`), each a row or named as having none, with
  no `--config=llvm`; its dev row tests `--patterns every`, as the other
  places' dev rows do, its debug row `--patterns cxx`, and its release row
  `--patterns release` then `--patterns python` (part 8b's task 10), so
  the dev and release rows run the module's and the Python tests; each
  filters the checks out, its dev row too (where macOS's and Linux's run
  every check), so no check runs on Windows (ruling 9); no benchmark is
  built there (ruling 10). A stand-in tsan row, an unfiltered dev row, a
  row that runs a check, a benchmark's build and a release row without the
  Python tests are each checked to fail;
- with a stand-in Bazel and no `uptime` on the PATH, as in Git's bash,
  `full.sh --place windows` runs its three rows and its table's load
  column says `n/a`.
- `--row <name>` (once or more) runs those rows alone, in ROWS' order:
  `--dry --row tsan` prints the tsan row and nothing else; a row of
  another place, or of none, is refused with its `Fix:`, running nothing;
- `--cached` (just's `fast`) leaves `--nocache_test_results` out of every
  row, and nothing else changes;
- `--check` (just's `dry=yes`) is `--cached` with
  `--check_tests_up_to_date` on every row's test command, and no row's
  build but its analysis (`bazel build --nobuild` of the row's patterns),
  proved first: it asks which tests are out of date and runs none. Bazel
  answers 1 for a test out of date, which is no failure once the analysis
  passed, so with a stand-in Bazel whose tsan row answers 1 it exits 0;
  a tsan row whose analysis fails, or whose test command answers 2, fails
  it (exit 1), its table naming tsan failed;
- run outside just on macOS, with no DEVELOPER_DIR, full.sh hands Bazel
  the Xcode the tools' proof accepts (`python -m validation._tools
  developer`), as just does, so the two share Bazel's test cache; a
  DEVELOPER_DIR given is kept; off macOS none is set; when the proof
  accepts no Xcode, full.sh stops with exit 2 and runs no row.

    full_rows_test.py <full.sh> <.bazelrc> <flags.bzl> <check_tests.txt>
        <skipped_on_linux.txt>
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLACES = ("macos", "linux", "windows")
WINDOWS = "windows"
# The empty filter, as Bazel reads it: no test is left out for its tags.
NO_FILTER = "--test_tag_filters="
# Every other row's: the checks run in the dev row alone.
NO_CHECKS = "--test_tag_filters=-check"
# A flavour's row but release's (and Windows' debug, MSVC's): the benchmark
# programs' build_tests (engine/bench, tag bench_build) reach release and
# profile through their transitions, so a sanitizer's or the locked LLVM's
# row would build them again, with its own compiler under --config=llvm,
# into the folders Xcode's builds use; they prove nothing beyond the dev
# and release rows.
NO_BENCH = "--test_tag_filters=-check,-bench_build"
# The rows that keep the benchmark programs' build_tests.
BENCH_ROWS = ("dev", "release", "debug")
LLVM = "--config=llvm"
# The endings of a pattern that names a package, not one target.
PACKAGES = ("/...", ":all", ":*")
# The patterns of the by-change tier, which the dev row runs everything of.
EVERYTHING = "//..."
# The Python tests' patterns: every one but the coverage gate, macOS's row's.
PYTHON = ["//tests/...", "-//tests:coverage_test"]
# What Windows' rows run of the module and the Python tests (part 8b's task
# 10): a test of each, which the dev and release rows must run.
WINDOWS_PYTHON = ["//engine/module:module_imports_test", "//tests/engine:test_package"]
# Each Windows row's patterns, by the --patterns sets full.sh prints.
WINDOWS_ROWS = {
    "dev": ("every",),
    "debug": ("cxx",),
    "release": ("release", "python"),
}


def flavours(bazelrc: str) -> list[str]:
    """Return each flavour of .bazelrc: a config that sets the suffix.

    A line that sets the suffix any other way than `build:<f>
    --platform_suffix=<f>` is refused, so a flavour is never missed unseen.
    """
    found = []
    for line in bazelrc.splitlines():
        if "--platform_suffix" not in line or line.lstrip().startswith("#"):
            continue
        read = re.fullmatch(r"build:(\w+) --platform_suffix=(\w+)", line.strip())
        if read is None or read[1] != read[2]:
            sys.exit(
                f".bazelrc sets the suffix in a line this test cannot read: {line}\n"
                "Fix: write a flavour as build:<f> --platform_suffix=<f>"
            )
        found.append(read[1])
    return found


def declared(flags: str) -> list[str]:
    """Return flags.bzl's SQ_FLAVORS, every flavour of the build."""
    found = re.search(r"^SQ_FLAVORS = \[\n(.*?)\n\]", flags, re.S | re.MULTILINE)
    if found is None:
        sys.exit(
            "flags.bzl has no `SQ_FLAVORS = [...]`.\n"
            "Fix: read how flags.bzl now lists its flavours, and this test"
        )
    return re.findall(r'^    "(\w+)",', found[1], re.MULTILINE)


def macos_alone(flags: str) -> list[str]:
    """Return the flavours flags.bzl's _FLAVORS adds to macOS's place."""
    found = re.search(
        r'"macos_arm64": _place\([^\n]*\| \{\n(.*?)\n    \},', flags, re.S
    )
    if found is None:
        sys.exit(
            'flags.bzl has no `"macos_arm64": _place(...) | {...}` in _FLAVORS.\n'
            "Fix: read how flags.bzl now writes macOS's own flavours, and this test"
        )
    return re.findall(r'^        "(\w+)":', found[1], re.MULTILINE)


def msvc(flags: str) -> list[str]:
    """Return the flavours flags.bzl's _MSVC_FLAVORS builds on Windows."""
    found = re.search(r"^_MSVC_FLAVORS = \{\n(.*?)\n\}", flags, re.S | re.MULTILINE)
    if found is None:
        sys.exit(
            "flags.bzl has no `_MSVC_FLAVORS = {...}`.\n"
            "Fix: read how flags.bzl now writes MSVC's flavours, and this test"
        )
    return re.findall(r'^    "(\w+)": _msvc\(', found[1], re.MULTILINE)


def dry(script: str, place: str, mode: str = "--dry") -> list[str]:
    """Return the lines of `full.sh <mode> --place <place>`."""
    done = subprocess.run(
        ["bash", script, mode, "--place", place],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        sys.exit(
            f"full.sh {mode} --place {place} exited {done.returncode}:\n{done.stderr}"
        )
    return done.stdout.splitlines()


def commands(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Return each row's commands, (row, words), from --dry's lines."""
    found = []
    for line in lines:
        row, _, command = line.partition(": ")
        if row != "no row":
            found.append((row, command.split()))
    return found


def no_row(lines: list[str]) -> dict[str, str]:
    """Return each flavour --dry names as having no row, with its reason."""
    found = {}
    for line in lines:
        if line.startswith("no row: "):
            flavour, _, why = line.removeprefix("no row: ").partition(": ")
            found[flavour] = why
    return found


def configs(words: list[str]) -> list[str]:
    """Return the flavours a command's --config options name."""
    return [w.removeprefix("--config=") for w in words if w.startswith("--config=")]


def patterns(words: list[str]) -> list[str]:
    """Return a command's target patterns, the words after `--`."""
    return words[words.index("--") + 1 :] if "--" in words else []


def left_out(lines: list[str], elsewhere: list[str] | None = None) -> list[str]:
    """Return the faults of the targets a place's rows leave out by name.

    Each `-//x:y` of a row must be a pattern of another row of the place,
    or of `elsewhere` (macOS's rows' patterns, for Linux and Windows): the
    row of its own that runs it. A `-//x/...` or `-//x:all` is a package a
    flavour's row leaves to the rows that run everything, not a proof of
    its own.
    """
    rows = [(row, patterns(words)) for row, words in commands(lines)]
    faults = []
    for row, own in rows:
        for pattern in own:
            if not pattern.startswith("-") or pattern.endswith(PACKAGES):
                continue
            target = pattern[1:]
            others = {p for r, ps in rows if r != row for p in ps}
            if target not in others and target not in (elsewhere or []):
                faults.append(f"{row}: leaves out {target}, which no other row runs")
    return faults


def check_place(
    place: str,
    lines: list[str],
    every: list[str],
    alone: list[str],
    windows: tuple[list[str], dict[str, list[str]]],
) -> list[str]:
    """Return the faults of one place's rows.

    `windows` is MSVC's flavours and each Windows row's patterns: every
    Windows row is one of the first, tests its patterns and filters the
    checks out; its dev and release rows run the module's and the Python
    tests.
    """
    msvc_flavours, windows_patterns = windows
    faults = []
    rows = commands(lines)
    if not rows:
        return [f"{place}: full.sh --dry names no row"]
    named = no_row(lines)
    for flavour, why in named.items():
        if not why.strip():
            faults.append(f"{place}: {flavour} has no row and no reason")
    run: set[str] = set()
    for row, words in rows:
        if words[:1] != ["tools/bin/bazel"] or words[1:2] not in (["test"], ["build"]):
            faults.append(
                f"{place} {row}: not a bazel test or build: {' '.join(words)}"
            )
            continue
        given = patterns(words)
        if words[1] == "build":
            if given != ["//engine/bench:all"]:
                faults.append(f"{place} {row}: builds {given}, not //engine/bench:all")
            continue
        if "--nocache_test_results" not in words:
            faults.append(f"{place} {row}: no --nocache_test_results")
        filters = [w for w in words if w.startswith("--test_tag_filters")]
        # No check runs on Windows (ruling 9): its dev row filters them too.
        wanted_filter = NO_FILTER if row == "dev" and place != WINDOWS else NO_CHECKS
        if row not in BENCH_ROWS:
            wanted_filter = NO_BENCH
        if filters != [wanted_filter]:
            faults.append(
                f"{place} {row}: tag filters {filters}, not [{wanted_filter}] alone"
            )
        if not given:
            faults.append(f"{place} {row}: no target pattern after --")
        if any(p.lstrip("-").startswith("//engine/bench") for p in given):
            faults.append(f"{place} {row}: names //engine/bench to bazel test")
        flavour = [c for c in configs(words) if c in every]
        if len(flavour) != 1:
            faults.append(f"{place} {row}: flavours {flavour}, not one")
        run.update(flavour)
        if place == "linux" and (LLVM in words or set(flavour) & set(alone)):
            faults.append(f"{place} {row}: {flavour} or --config=llvm, macOS's alone")
        if place == WINDOWS:
            if LLVM in words or not set(flavour) <= set(msvc_flavours):
                faults.append(
                    f"{place} {row}: {flavour} or --config=llvm, not a flavour "
                    f"MSVC builds {msvc_flavours}"
                )
            if given != windows_patterns.get(row):
                faults.append(
                    f"{place} {row}: tests {given}, not "
                    f"{windows_patterns.get(row)} (ruling 12)"
                )
            missed = [label for label in WINDOWS_PYTHON if not runs(words, label, True)]
            if row in ("dev", "release") and missed:
                faults.append(
                    f"{place} {row}: runs no {missed}: the module's and the "
                    "Python tests go in Windows' dev and release rows"
                )
    if place == WINDOWS:
        builds = [row for row, words in rows if words[1:2] == ["build"]]
        if builds:
            faults.append(
                f"{place}: //engine/bench built in {builds}; no benchmark is "
                "built on Windows (ruling 10)"
            )
        if "dev" not in [row for row, _ in rows]:
            faults.append(f"{place}: no dev row")
        if run | set(named) != set(msvc_flavours):
            faults.append(
                f"{place}: rows {sorted(run)} and no row {sorted(named)}, "
                f"not the flavours MSVC builds {sorted(msvc_flavours)}"
            )
        if run & set(named):
            faults.append(
                f"{place}: {sorted(run & set(named))} both run and named as no row"
            )
        return faults
    every_row = [patterns(words) for row, words in rows if row == "dev"]
    for given in every_row:
        wide = [p for p in given if not p.startswith("-")]
        if wide != [EVERYTHING] or any(p.endswith("/...") for p in given[1:]):
            faults.append(
                f"{place} dev: tests {given}, not {EVERYTHING} less targets "
                "left out by name (the by-change tier's patterns)"
            )
    if len(every_row) != 1:
        faults.append(f"{place}: {len(every_row)} dev rows, not one")
    builds = [row for row, words in rows if words[1:2] == ["build"]]
    if builds != ["release"]:
        faults.append(
            f"{place}: //engine/bench built in {builds}, not in release alone"
        )
    wanted = set(every) if place == "macos" else set(every) - set(alone)
    if run | set(named) != wanted:
        faults.append(
            f"{place}: rows {sorted(run)} and no row {sorted(named)}, "
            f"not its flavours {sorted(wanted)}"
        )
    if run & set(named):
        faults.append(
            f"{place}: {sorted(run & set(named))} both run and named as no row"
        )
    return faults


def matches(pattern: str, label: str) -> bool:
    """Whether a positive target pattern of a row names a test's label."""
    package = label.removeprefix("//").partition(":")[0]
    if pattern == EVERYTHING:
        return True
    if pattern.endswith("/..."):
        below = pattern.removeprefix("//").removesuffix("/...")
        return package == below or package.startswith(below + "/")
    if pattern.endswith((":all", ":*")):
        return package == pattern.removeprefix("//").rpartition(":")[0]
    return pattern == label


def runs(words: list[str], label: str, filtered: bool = False) -> bool:
    """Whether a row's command runs a check: its patterns, then its filter.

    The patterns are read in order, as Bazel reads them (a `-` takes away
    what the patterns before it named); `-check` filters every check out,
    and `filtered` reads a test that is no check, which it lets through.
    """
    checks_out = NO_CHECKS in words or NO_BENCH in words
    if words[1:2] != ["test"] or (checks_out and not filtered):
        return False
    taken = False
    for pattern in patterns(words):
        if pattern.startswith("-"):
            taken = taken and not matches(pattern[1:], label)
        else:
            taken = taken or matches(pattern, label)
    return taken


def check_checks(
    place: str, lines: list[str], checks: list[str], alone: set[str]
) -> list[str]:
    """Return the faults of where a place's rows run each check.

    Each check is run by a row, or, on Linux, is macOS's alone (a line of
    skipped_on_linux.txt); and by the dev row alone, afresh once a tier. On
    Windows no row runs one (ruling 9): each is incompatible there.
    """
    rows = commands(lines)
    faults = []
    for label in checks:
        ran = [row for row, words in rows if runs(words, label)]
        if place == WINDOWS:
            faults += [
                f"{place} {row}: runs the check {label}; no check runs on "
                "Windows (ruling 9)"
                for row in ran
            ]
            continue
        if not ran and not (place == "linux" and label in alone):
            faults.append(
                f"{place}: {label} is a check no row runs"
                + (
                    " and skipped_on_linux.txt does not list"
                    if place == "linux"
                    else ""
                )
            )
        for row in ran:
            if row != "dev":
                faults.append(
                    f"{place} {row}: runs the check {label}, which runs "
                    "afresh in the dev row alone"
                )
    return faults


def listed(skipped: str) -> set[str]:
    """Return the labels skipped_on_linux.txt lists, in any section."""
    return {line.split()[0] for line in skipped.splitlines() if line.startswith("//")}


def check_planted_checks(macos: list[str], linux: list[str]) -> list[str]:
    """Return the faults of check_checks on rows planted wrong.

    A stand-in check the dev row leaves out by name, on each place, must be
    named as run by no row; one under //engine/ with the release row's
    filter taken off must be named as run by release.
    """
    faults = []
    left = "//stand/in:check"
    for place, lines in (("macos", macos), ("linux", linux)):
        planted = [
            f"{line} -{left}" if line.startswith("dev: ") else line for line in lines
        ]
        if not any(left in f for f in check_checks(place, planted, [left], set())):
            faults.append(f"planted: {place}'s dev row leaving out {left} passes")
    inside = "//engine/stand_in:check"
    planted = [
        line.replace(NO_CHECKS, NO_FILTER) if line.startswith("release: ") else line
        for line in macos
    ]
    found = check_checks("macos", planted, [inside], set())
    if not any(f.startswith("macos release: runs the check") for f in found):
        faults.append(f"planted: the release row running {inside} passes")
    return faults


def check_planted_bench(
    macos: list[str],
    every: list[str],
    alone: list[str],
    windows: tuple[list[str], dict[str, list[str]]],
) -> list[str]:
    """Return the faults of a planted LLVM row keeping the benchmarks' tests.

    macOS's lsan row with ``-check`` alone, building the benchmark programs'
    build_tests again, must be refused.
    """
    planted = [
        line.replace(NO_BENCH, NO_CHECKS) if line.startswith("lsan: ") else line
        for line in macos
    ]
    found = check_place("macos", planted, every, alone, windows)
    if not any(f.startswith("macos lsan: tag filters") for f in found):
        return ["planted: macOS's lsan row building the benchmarks' build_tests passes"]
    return []


FAKE = """#!/bin/sh
echo "$*" >> "$SQ_FAKE_LOG"
case " $* " in *" --config=tsan "*) exit 3 ;; esac
exit 0
"""


def printed(script: str, name: str) -> list[str]:
    """Return the words of `full.sh --patterns <name>`."""
    done = subprocess.run(
        ["bash", script, "--patterns", name],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        sys.exit(f"full.sh --patterns {name} exited {done.returncode}:\n{done.stderr}")
    return done.stdout.split()


def check_pattern_sets(script: str, linux: list[str]) -> list[str]:
    """Return the faults of the sets `full.sh --patterns` prints."""
    faults = []
    if printed(script, "python") != PYTHON:
        faults.append(f"--patterns python is {printed(script, 'python')}, not {PYTHON}")
    rows = dict(commands(linux))
    for name, row in (("cxx", "tsan"), ("every", "dev"), ("release", "release")):
        if printed(script, name) != patterns(rows.get(row, [])):
            faults.append(f"--patterns {name} is not Linux's {row} row's patterns")
    return faults


def check_failure(script: str) -> list[str]:
    """Return the faults of a run whose tsan row fails, by a stand-in Bazel."""
    with tempfile.TemporaryDirectory() as scratch:
        fake = Path(scratch) / "bazel"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        log = Path(scratch) / "log"
        done = subprocess.run(
            ["bash", script, "--place", "macos"],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "SQ_BAZEL": str(fake), "SQ_FAKE_LOG": str(log)},
        )
        ran = log.read_text().splitlines() if log.exists() else []
    wanted = len(commands(dry(script, "macos")))
    faults = []
    if done.returncode != 1:
        faults.append(f"a failed tsan row: full.sh exited {done.returncode}, not 1")
    if len(ran) != wanted:
        faults.append(
            f"a failed tsan row: {len(ran)} commands ran, not every row's {wanted}"
        )
    table = done.stdout[done.stdout.rfind("The full tier") :]
    if not re.search(r"^tsan +failed", table, re.MULTILINE):
        faults.append(f"a failed tsan row: the table names no tsan failed:\n{table}")
    if len(re.findall(r"^\S+ +failed", table, re.MULTILINE)) != 1:
        faults.append(f"a failed tsan row: not tsan alone failed:\n{table}")
    return faults


def check_planted(macos: list[str], linux: list[str]) -> list[str]:
    """Return the faults of left_out on the rows with a row of its own gone.

    Each row that runs a target another row leaves out by name is deleted
    in turn from macOS's lines: left_out must then find the target left
    out, on macOS and on Linux, or the check above proves nothing.
    """
    faults = []
    rows = commands(macos)
    named = {
        p[1:]
        for _, words in rows
        for p in patterns(words)
        if p.startswith("-") and not p.endswith(PACKAGES)
    }
    planted = [row for row, words in rows if set(patterns(words)) & named]
    if not planted:
        faults.append("planted: no row of macOS's runs a target another leaves out")
    for row in planted:
        kept = [line for line in macos if not line.startswith(f"{row}: ")]
        remaining = [p for _, w in commands(kept) for p in patterns(w)]
        if not left_out(kept):
            faults.append(f"planted: macOS without its {row} row passes left_out")
        if not left_out(linux, remaining):
            faults.append(f"planted: Linux without macOS's {row} row passes left_out")
    return faults


def check_planted_windows(
    lines: list[str],
    every: list[str],
    alone: list[str],
    windows: tuple[list[str], dict[str, list[str]]],
) -> list[str]:
    """Return the faults of Windows' rules on Windows' rows planted wrong.

    A tsan row (a flavour MSVC does not build), a dev row with the empty
    filter, a dev row that runs a check, a benchmark built in release, and
    a release row without the Python tests must each be found.
    """
    faults = []
    tsan = [line.replace("--config=debug", "--config=tsan") for line in lines]
    found = check_place(WINDOWS, tsan, every, alone, windows)
    if not any("not a flavour MSVC builds" in f for f in found):
        faults.append("planted: a tsan row on Windows passes")
    unfiltered = [
        line.replace(NO_CHECKS, NO_FILTER) if line.startswith("dev: ") else line
        for line in lines
    ]
    found = check_place(WINDOWS, unfiltered, every, alone, windows)
    if not any(f.startswith("windows dev: tag filters") for f in found):
        faults.append("planted: Windows' dev row with the empty filter passes")
    inside = "//engine/stand_in:check"
    if not check_checks(WINDOWS, unfiltered, [inside], set()):
        faults.append(f"planted: a Windows row running {inside} passes")
    bench = ["release: tools/bin/bazel build --config=release -- //engine/bench:all"]
    found = check_place(WINDOWS, bench + lines, every, alone, windows)
    if not any("no benchmark is built on Windows" in f for f in found):
        faults.append("planted: a benchmark built on Windows passes")
    narrow = [
        line.split(" //tests/...")[0] if line.startswith("release: ") else line
        for line in lines
    ]
    found = check_place(WINDOWS, narrow, every, alone, windows)
    if not any(f.startswith("windows release: runs no") for f in found):
        faults.append("planted: Windows' release row without the Python tests passes")
    return faults


# The programs full.sh calls but bash's builtins and the stand-in Bazel.
CALLED = ("date", "dirname", "sed")


def full(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Return what `full.sh <args>` did."""
    return subprocess.run(
        ["bash", script, *args], capture_output=True, text=True, check=False
    )


def check_one_row(script: str) -> list[str]:
    """Return the faults of `--row`: one row, two, and one refused."""
    faults = []
    every = dry(script, "macos")
    for chosen in (["tsan"], ["lsan", "tsan"]):
        words = [w for name in chosen for w in ("--row", name)]
        done = full(script, "--dry", "--place", "macos", *words)
        # In ROWS' order, whatever order they are named in.
        wanted = [line for line in every if line.partition(": ")[0] in chosen]
        if done.returncode != 0 or done.stdout.splitlines() != wanted or not wanted:
            faults.append(
                f"--dry --row {' --row '.join(chosen)} printed, exit "
                f"{done.returncode}:\n{done.stdout}{done.stderr}not:\n"
                + "\n".join(wanted)
            )
    for place, name in (("macos", "debug"), ("linux", "tysan"), ("macos", "none")):
        done = full(script, "--dry", "--place", place, "--row", name)
        if done.returncode != 2 or "Fix:" not in done.stderr or done.stdout:
            faults.append(
                f"--place {place} --row {name}: exit {done.returncode}, not 2 "
                f"with a Fix: line and nothing run:\n{done.stdout}{done.stderr}"
            )
    return faults


def check_cached(script: str) -> list[str]:
    """Return the faults of `--cached`: no `--nocache_test_results`.

    No row reruns its cached tests, and each command is otherwise the same.
    """
    faults = []
    for place in PLACES:
        done = full(script, "--dry", "--cached", "--place", place)
        fresh = dry(script, place)
        cached = done.stdout.splitlines()
        wanted = [line.replace(" --nocache_test_results", "") for line in fresh]
        if done.returncode != 0 or cached != wanted:
            faults.append(
                f"{place}: --cached --dry is not --dry less --nocache_test_results:"
                f"\n{done.stdout}{done.stderr}"
            )
    return faults


# A stand-in Bazel for --check: tsan's analysis (build --nobuild) answers
# SQ_FAKE_ANALYSIS, its test command SQ_FAKE_TEST; every other command 0.
FAKE_CHECK = """#!/bin/sh
echo "$*" >> "$SQ_FAKE_LOG"
case " $* " in
  *" --config=tsan "*"--nobuild "*) exit "${SQ_FAKE_ANALYSIS:-0}" ;;
  *" --config=tsan "*) exit "${SQ_FAKE_TEST:-0}" ;;
esac
exit 0
"""


def _checked(script: str, analysis: int, test: int) -> tuple[int, str, list[str]]:
    """Return full.sh --place linux --check's code, output and commands.

    FAKE_CHECK's tsan row answers `analysis` to its analysis and `test` to
    its test command.
    """
    with tempfile.TemporaryDirectory() as scratch:
        fake = Path(scratch) / "bazel"
        fake.write_text(FAKE_CHECK)
        fake.chmod(0o755)
        log = Path(scratch) / "log"
        done = subprocess.run(
            ["bash", script, "--place", "linux", "--check"],
            capture_output=True,
            text=True,
            check=False,
            env={
                **os.environ,
                "SQ_BAZEL": str(fake),
                "SQ_FAKE_LOG": str(log),
                "SQ_FAKE_ANALYSIS": str(analysis),
                "SQ_FAKE_TEST": str(test),
            },
        )
        ran = log.read_text().splitlines() if log.exists() else []
    return done.returncode, done.stdout, ran


def check_check(script: str) -> list[str]:
    """Return the faults of `--check`: `--cached` asking, analysing first.

    It builds nothing. Each test command is `--cached`'s with
    `--check_tests_up_to_date`, after one `build --nobuild` a row; an
    out-of-date answer (1) is no failure, a failed analysis or another code
    is.
    """
    faults = []
    for place in PLACES:
        done = full(script, "--dry", "--check", "--place", place)
        cached = full(script, "--dry", "--cached", "--place", place)
        wanted = [
            line.replace(" -- ", " --check_tests_up_to_date -- ", 1)
            for line in cached.stdout.splitlines()
            if " tools/bin/bazel build " not in line
        ]
        lines = done.stdout.splitlines()
        asked = [line for line in lines if " --nobuild " not in line]
        analysed = [line for line in lines if " --nobuild " in line]
        rows = [line for line in wanted if " tools/bin/bazel test " in line]
        if done.returncode != 0 or asked != wanted or len(analysed) != len(rows):
            faults.append(
                f"{place}: --check --dry is not --cached --dry asking, its builds "
                f"out but one analysis a row:\n{done.stdout}{done.stderr}"
            )
    code, _, ran = _checked(script, 0, 1)
    if code != 0:
        faults.append(f"--check: a tsan row answered 1, and full.sh exited {code}")
    tests = [r for r in ran if r.startswith("test ")]
    analyses = [r for r in ran if r.startswith("build ") and " --nobuild " in r]
    if len(tests) + len(analyses) != len(ran) or not ran:
        faults.append(f"--check ran a command but a test or an analysis: {ran}")
    if len(analyses) != len(tests):
        faults.append(f"--check: a row's analysis was not proved first: {ran}")
    if any("--check_tests_up_to_date" not in r for r in tests):
        faults.append(f"--check: a row asked no question: {ran}")
    for analysis, test, what in (
        (1, 0, "its analysis failed"),
        (0, 2, "it answered 2"),
    ):
        code, out, _ = _checked(script, analysis, test)
        table = out[out.rfind("The full tier") :]
        if code != 1 or not re.search(r"^tsan +failed", table, re.MULTILINE):
            faults.append(
                f"--check: a tsan row {what}, and full.sh exited {code}:\n{table}"
            )
    return faults


DEVELOPER = "/stand/in/Xcode.app/Contents/Developer"
# A stand-in Bazel that writes the DEVELOPER_DIR it is handed.
SAYS_DEVELOPER = """#!/bin/sh
echo "${DEVELOPER_DIR:-none}" >> "$SQ_FAKE_LOG"
"""


def check_developer_dir(script: str) -> list[str]:
    """Return the faults of the Xcode full.sh hands Bazel.

    A copy of full.sh in a scratch checkout with a `validation/_tools.py`,
    a stand-in `uv` that answers the proof's developer folder, and a
    stand-in Bazel that writes what it is handed.
    """
    faults = []
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "engine" / "bazel").mkdir(parents=True)
        shutil.copy(script, root / "engine" / "bazel" / "full.sh")
        (root / "validation").mkdir()
        (root / "validation" / "_tools.py").write_text("")
        folder = root / "bin"
        folder.mkdir()
        uv = folder / "uv"
        uv.write_text(f'#!/bin/sh\necho "$*" >> "{root}/uv.log"\necho {DEVELOPER}\n')
        uv.chmod(0o755)
        fake = folder / "bazel"
        fake.write_text(SAYS_DEVELOPER)
        fake.chmod(0o755)
        environment = {k: v for k, v in os.environ.items() if k != "DEVELOPER_DIR"} | {
            "PATH": f"{folder}{os.pathsep}{os.environ.get('PATH', '')}",
            "SQ_BAZEL": str(fake),
        }
        on_macos = sys.platform == "darwin"
        for given, wanted in (
            (None, DEVELOPER if on_macos else "none"),
            ("/given/Developer", "/given/Developer"),
        ):
            log = root / f"log-{given is None}"
            env = environment | {"SQ_FAKE_LOG": str(log)}
            if given is not None:
                env["DEVELOPER_DIR"] = given
            done = subprocess.run(
                [
                    "bash",
                    str(root / "engine" / "bazel" / "full.sh"),
                    "--place",
                    "macos",
                    "--row",
                    "tsan",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            said = log.read_text().split() if log.exists() else []
            if done.returncode != 0 or said != [wanted]:
                faults.append(
                    f"DEVELOPER_DIR {given or 'unset'}: Bazel was handed {said}, "
                    f"not [{wanted}] (exit {done.returncode}):\n{done.stderr}"
                )
        if on_macos:
            # The proof accepts no Xcode: full.sh stops, and runs no row.
            refuses = folder / "uv"
            refuses.write_text(
                f'#!/bin/sh\necho "$*" >> "{root}/uv.log"\n'
                'echo "Fix: use an accepted Xcode" >&2\nexit 1\n'
            )
            log = root / "log-refused"
            done = subprocess.run(
                [
                    "bash",
                    str(root / "engine" / "bazel" / "full.sh"),
                    "--place",
                    "macos",
                    "--row",
                    "tsan",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=environment | {"SQ_FAKE_LOG": str(log)},
            )
            if done.returncode != 2 or log.exists() or "Fix:" not in done.stderr:
                faults.append(
                    f"no accepted Xcode: full.sh exited {done.returncode}, not 2 "
                    f"with a Fix: line and no row run:\n{done.stderr}"
                )
        asked = (
            (root / "uv.log").read_text().split() if (root / "uv.log").exists() else []
        )
        if on_macos and asked[-2:] != ["validation._tools", "developer"]:
            faults.append(
                f"the proof was asked {asked}, not validation._tools developer"
            )
    return faults


def check_no_uptime(script: str) -> list[str]:
    """Return the faults of a Windows run where no `uptime` is found.

    Git's bash has none: full.sh must run every Windows row with a stand-in
    Bazel, exit 0, and say `n/a` in its table's load column.
    """
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "bin"
        folder.mkdir()
        for name in CALLED:
            found = shutil.which(name)
            if found is None:
                return [f"no uptime: {name} is not on this machine's PATH"]
            (folder / name).symlink_to(found)
        fake = folder / "bazel"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        log = Path(scratch) / "log"
        done = subprocess.run(
            [shutil.which("bash") or "/bin/bash", script, "--place", WINDOWS],
            capture_output=True,
            text=True,
            check=False,
            env={"PATH": str(folder), "SQ_BAZEL": str(fake), "SQ_FAKE_LOG": str(log)},
        )
        ran = log.read_text().splitlines() if log.exists() else []
    faults = []
    rows = [row for row, _ in commands(dry(script, WINDOWS))]
    if done.returncode != 0 or len(ran) != len(rows):
        faults.append(
            f"no uptime: full.sh --place windows exited {done.returncode} "
            f"after {len(ran)} of {len(rows)} commands:\n{done.stderr}"
        )
    table = done.stdout[done.stdout.rfind("The full tier") :]
    for row in rows:
        if not re.search(rf"^{row} +passed +\S+ +n/a$", table, re.MULTILINE):
            faults.append(f"no uptime: the table's {row} row has no n/a load:\n{table}")
    return faults


def main(argv: list[str]) -> int:
    """Check full.sh's rows for each place; 0 when every rule holds."""
    if len(argv) != 5:
        sys.stderr.write(
            "Fix: full_rows_test.py <full.sh> <.bazelrc> <flags.bzl> "
            "<check_tests.txt> <skipped_on_linux.txt>\n"
        )
        return 2
    script, bazelrc, flags, check_list, skipped = argv
    checks = Path(check_list).read_text(encoding="utf-8").split()
    if not checks:
        sys.stderr.write(f"{check_list} lists no check: read nothing to hold\n")
        return 1
    alone = listed(Path(skipped).read_text(encoding="utf-8"))
    every = flavours(Path(bazelrc).read_text(encoding="utf-8"))
    text = Path(flags).read_text(encoding="utf-8")
    alone_flavours = macos_alone(text)
    if not every or not alone_flavours:
        sys.stderr.write(
            f"Read no flavour: {every} in .bazelrc, {alone_flavours} of macOS's\n"
        )
        return 1
    faults = []
    # sanitize is reached by its transition alone (engine/bazel/sanitize.bzl):
    # every other flavour of flags.bzl is a --config of .bazelrc.
    configured = [f for f in declared(text) if f != "sanitize"]
    if sorted(configured) != sorted(every):
        faults.append(
            f"flags.bzl's SQ_FLAVORS {sorted(configured)} (but sanitize) are "
            f"not .bazelrc's flavours {sorted(every)}"
        )
    macos = [p for _, words in commands(dry(script, "macos")) for p in patterns(words)]
    windows = (
        msvc(text),
        {
            row: [p for name in names for p in printed(script, name)]
            for row, names in WINDOWS_ROWS.items()
        },
    )
    if not windows[0]:
        faults.append("flags.bzl's _MSVC_FLAVORS names no flavour")
    for place in PLACES:
        lines = dry(script, place)
        faults += check_place(place, lines, every, alone_flavours, windows)
        faults += check_checks(place, lines, checks, alone)
        elsewhere = macos if place != "macos" else None
        faults += [f"{place} {f}" for f in left_out(lines, elsewhere)]
        names = list(dict.fromkeys(row for row, _ in commands(lines)))
        if dry(script, place, "--rows") != names:
            faults.append(f"{place}: --rows is not --dry's rows {names}")
    faults += check_pattern_sets(script, dry(script, "linux"))
    faults += check_failure(script)
    faults += check_planted(dry(script, "macos"), dry(script, "linux"))
    faults += check_planted_checks(dry(script, "macos"), dry(script, "linux"))
    faults += check_planted_windows(
        dry(script, WINDOWS), every, alone_flavours, windows
    )
    faults += check_planted_bench(dry(script, "macos"), every, alone_flavours, windows)
    faults += check_no_uptime(script)
    faults += check_one_row(script)
    faults += check_cached(script)
    faults += check_check(script)
    faults += check_developer_dir(script)
    for fault in faults:
        sys.stderr.write(fault + "\n")
    if faults:
        sys.stderr.write(
            "Fix: write each row in full.sh's ROWS, a flavour without one in "
            "NO_ROW with its reason (docs/architecture/testing.md)\n"
        )
        return 1
    print(  # noqa: T201
        f"full.sh's rows hold: {len(every)} flavours, macOS's alone "
        f"{alone_flavours}, MSVC's {windows[0]}; {len(checks)} checks, each "
        "in the dev row alone, none on Windows"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
