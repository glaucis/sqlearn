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
# flavour). python=3.13, 3.14 or all adds each version's twins, the full
# tier's dev row's targets, to that run. sanitize, leaks, fuzz, mutate and
# coverage are the full tier's rows (engine/bazel/full.sh --row), each row its
# own Bazel run in its own flavour. Bazel's caches remember what passed: fast
# takes a test's cached result when nothing it reads changed, deep runs every
# test again. fuzz with a seconds= of its own runs each merge of the corpus,
# which always fuzzes. Coverage is which share of the lines the tests execute,
# failing below 95 %.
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
test *words:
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

# The full tier's types are rows of engine/bazel/full.sh (validation/_bazel.py's
# ROWS, ruling 7 of part 7a), each row one Bazel run in its flavour, every row
# even when one fails; fast takes Bazel's cached results (--cached), deep runs
# every test again; Bazel's caches are their memory. Each row's tests are said
# after it.
# On macOS the rows llvm-dev (address and undefined behaviour under the locked
# LLVM), tsan, lsan, tysan (#87), each with its canaries, and sanitized-sql (the
# extension's SQL tests on the sanitized DuckDB, minutes the first time); on
# Linux tsan and lsan.
# Run the C++ tests under each sanitizer
[private]
[metadata('rows')]
[metadata('systems=macos linux')]
_test-sanitize depth="fast":
    {{ bazel_type }} test sanitize {{ depth }}

# The release row's leaks_<group> tests alone, in its flavour: each group's test
# program of the release build under leaks --atExit, which looks for memory no
# pointer reaches at the end (engine/bazel/leaks.bzl). A failing program, any
# leak, or no test found fails.
# Look for leaks in the C++ tests of the release build
[private]
[metadata('rows')]
[metadata('systems=macos')]
_test-leaks depth="fast":
    {{ bazel_type }} test leaks {{ depth }}

# The fuzzing row: each target for 60 s under libFuzzer, on its corpus, and its
# replays (engine/bazel/fuzz.bzl). With a seconds= of its own, each merge of the
# corpus instead, bazel run //engine/fuzz:merge_<target> -- <seconds>, which
# fuzzes that long and merges the new inputs into engine/fuzz/corpus/<target>/.
# Fuzz each target
[private]
[metadata('rows')]
[metadata('options=seconds')]
[metadata('systems=macos')]
_test-fuzz depth="fast":
    {{ bazel_type }} test fuzz {{ depth }}

# The mutate row: Mull's mutants compiled into our groups, run on their tests. A
# surviving mutant engine/mull.yml gives no reason for fails.
# Run mutation testing on the C++
[private]
[metadata('rows')]
[metadata('systems=macos')]
_test-mutate depth="fast":
    {{ bazel_type }} test mutate {{ depth }}

# The coverage row, the C++ gate (LLVM's source-based coverage, the lines of
# engine/src outside bindings/), and the python-coverage row, the Python gate
# (every Python test on 3.12 under pytest-cov, [tool.coverage.report]'s
# floor). Both run, a failing one included.
# Hold the C++ and the Python to their coverage gates
[private]
[metadata('rows')]
[metadata('systems=macos')]
_test-coverage depth="fast":
    {{ bazel_type }} test coverage {{ depth }}
