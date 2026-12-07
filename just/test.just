# test: what runs the code. The tests of the numbers against exact values are
# `validate`, and what only reads files is `check`.
#
#   just [options] test local <type ...> [fast | deep | sweep]
#
#   python    the Python tests, each file's target on 3.12, its slow tier out
#   engine    the C++ tests, and the tests that must fail to compile
#   sql       DuckDB's test program with the sqlearn extension, on our SQL tests
#   sanitize  the C++ tests under each sanitizer, and on macOS the SQL tests
#   leaks     the C++ tests of the release build under macOS's leaks
#   fuzz      each fuzz target, for seconds=
#   mutate    mutation testing of the C++ with Mull
#   coverage  both coverage gates: the C++ lines and the Python's
#
# python, engine and sql are Bazel's, run in one Bazel run a command, so they
# share one flavour: just flavor=tsan test local engine python runs the
# Python tests in tsan's folder too (their module is release's whatever the
# flavour). The others remember what passed, by the fingerprints of the groups they work
# on, so a change to Python runs none of them, and a comment in the C++
# neither. fuzz with a seconds= of its own always fuzzes, and that is
# remembered as no pass.
# Coverage is which share of the lines the
# tests execute, failing below 95 %: nothing is skipped by it.
#
# Options: flavor= (engine: a config of .bazelrc, dev by default), python=
# (python: one version, a list as 3.12,3.14, or all), seconds= (fuzz: 60 by
# default).
#
# leaks, mutate, fuzz and coverage exist on macOS alone; sql and sanitize are
# not on Windows yet (#89), where Bazel runs engine and python with MSVC.

# Test what is named: python, engine, sql, sanitize, leaks, fuzz, mutate, coverage
[group('tasks')]
[positional-arguments]
test *words: _compiler-stamp
    @{{ command }} test "$@"

# python, engine and sql are Bazel's (validation/_bazel.py): a command runs
# every one it names in one Bazel run, fast taking Bazel's cached results,
# deep running every test again; each body runs its tests alone.
# python: each test file's target on Python 3.12, from a copy of what it
# declares (engine/bazel/pytest.bzl), its slow tier the full tier's; with
# python=3.13, 3.14, a list or all, each version's twins too.
# Run the Python tests
[private]
[metadata('bazel')]
[metadata('options=python')]
_test-python depth="fast":
    {{ bazel_type }} test python {{ depth }}

# Our C++ in the flavour (full.sh's CXX patterns): each group's tests, the
# tests that must fail to compile, the canaries and Bazel's own rules' tests,
# the checks and the full tier out.
# Build the C++ and run its tests
[private]
[metadata('bazel')]
[metadata('options=flavor')]
_test-engine depth="fast":
    {{ bazel_type }} test engine {{ depth }}

# DuckDB's unittest with the sqlearn extension, built in release whatever the
# flavour, on engine/extension/test/sql/*.test; the sanitized twins are the
# full tier's.
# Run the sqlearn extension's SQL tests
[private]
[metadata('bazel')]
[metadata('systems=macos linux')]
_test-sql depth="fast":
    {{ bazel_type }} test sql {{ depth }}

# dev (address, undefined behaviour), tsan, lsan, and on macOS tysan (#87), each
# with its canaries; on macOS the extension's SQL tests too, under
# AddressSanitizer with its leak check and UndefinedBehaviorSanitizer
# (sqllogic-sanitize: DuckDB's tree once more, minutes the first time; macOS
# alone for that cost, though sqlearn_gram is built on Linux too). Every
# preset runs, a failing one included.
# Run the C++ tests under each sanitizer
[private]
[metadata('memory')]
[metadata('systems=macos linux')]
_test-sanitize depth="fast":
    uv run --no-project python -m validation._ctest dev tsan lsan {{ if os() == "macos" { "tysan sqllogic-sanitize" } else { "" } }} {{ if depth == "fast" { "" } else { "--all" } }}

# Each group's test program of the release build runs alone, then again under
# leaks --atExit, which looks for memory no pointer reaches at the end. A
# failing program, any leak, or no program found fails.
# Look for leaks in the C++ tests of the release build
[private]
[metadata('memory')]
[metadata('systems=macos')]
_test-leaks depth="fast":
    {{ checks }} leaks {{ depth }}

# libFuzzer on the fuzzing preset, on a scratch copy of each target's corpus,
# then the new inputs (each at most 4,096 bytes) merged into
# engine/fuzz/corpus/<target>/, which fails past 500 files or 1 MiB
# (validation/_fuzz.py). An input that crashes, leaks, runs out of memory or
# time is kept there, named, and fails.
# Fuzz each target
[private]
[metadata('memory')]
[metadata('options=seconds')]
[metadata('systems=macos')]
_test-fuzz depth="fast":
    {{ checks }} fuzz {{ if seconds == "60" { depth } else { "deep --no-record" } }}

# Mull's mutants are compiled into our groups (the mutate preset) and run on
# test_core and test_raw. A surviving mutant engine/mull.yml gives no reason for
# fails (validation/_mutate.py).
# Run mutation testing on the C++
[private]
[metadata('memory')]
[metadata('systems=macos')]
_test-mutate depth="fast":
    {{ checks }} mutate {{ depth }}

# The C++ gate: the coverage preset (LLVM's source-based coverage), the lines of
# engine/src outside bindings/ (validation/_coverage.py). The Python gate: every
# Python test on 3.12, [tool.coverage.report]'s floor, whose outcomes are
# written to validation/tests.json. Both run, a failing one included.
# Hold the C++ and the Python to their coverage gates
[private]
[metadata('memory')]
[metadata('systems=macos')]
_test-coverage depth="fast":
    {{ checks }} coverage {{ depth }}

# A sweep ends with it: the skipping relies on these claims. It builds DuckDB a
# second time, then takes up to an hour on every core.
# Audit the C++ groups' claims (validation/_audit.py): build the coverage wheel
# (sqlearn's C++ with source-based coverage, DuckDB not) into .venvs/coverage,
# measure a bare import, then each Python test set and validation runner a group
# claims, and fail when one ran a group outside its declared groups
# Audit the C++ groups' claims by coverage
[private]
_audit-groups:
    #!/usr/bin/env bash
    set -euo pipefail
    export UV_PROJECT_ENVIRONMENT=.venvs/coverage SQLEARN_AUDIT_COVERAGE=1
    uv sync --locked --reinstall-package sqlearn
    touch .venvs/coverage/.sq-last-used
    # The audit's own process loads the module too: its profile goes apart,
    # never measured.
    rm -rf build/audit-self && mkdir -p build/audit-self
    LLVM_PROFILE_FILE="$PWD/build/audit-self/%p.profraw" uv run --locked python -m validation._audit
