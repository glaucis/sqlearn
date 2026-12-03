# test: what runs the code. The tests of the numbers against exact values are
# `validate`, and what only reads files is `check`.
#
#   just [options] test local <type ...> [fast | deep | sweep]
#
#   python    the Python tests, in three passes: quick in parallel, alone, slow
#   engine    the C++ tests, and the tests that must fail to compile
#   sql       DuckDB's test program with the sqlearn extension, on our SQL tests
#   sanitize  the C++ tests under each sanitizer, and on macOS the SQL tests
#   leaks     the C++ tests of the release build under macOS's leaks
#   fuzz      each fuzz target, for seconds=
#   mutate    mutation testing of the C++ with Mull
#   coverage  both coverage gates: the C++ lines and the Python's
#
# Every type remembers what passed. python, engine, sql and sanitize do by what
# each test reads; leaks, fuzz, mutate and coverage by the fingerprints of the
# groups they work on, so a change to Python runs none of the first three, and a
# comment in the C++ neither. fuzz with a seconds= of its own always fuzzes, and
# that is remembered as no pass.
# Coverage is which share of the lines the
# tests execute, failing below 95 %: nothing is skipped by it.
#
# Options: preset= (engine: the build, dev by default), python= (python: one
# version, a list as 3.12,3.14, or all; only 3.12's passes are remembered),
# seconds= (fuzz: 60 by default).
#
# leaks, mutate, fuzz and coverage exist on macOS alone; sql and sanitize are
# not on Windows yet (#89), where engine and python run by CMake and pytest.

# The Python versions the package is tested on
matrix := "3.12 3.13 3.14"

# Test what is named: python, engine, sql, sanitize, leaks, fuzz, mutate, coverage
[group('tasks')]
[positional-arguments]
test *words: _compiler-stamp
    @{{ command }} test "$@"

# Each version has an environment of its own in .venvs/, made from the lock, but
# 3.12 (the floor), which is the project's: there each set of tests is skipped
# while what it reads is unchanged (validation/_pytest_sets.py). The others run
# every test, whole. A version's uv is told its Python, or a uv a test starts
# would take .python-version's and remake the environment mid-run.
# Run the Python tests
[private]
[metadata('memory')]
[metadata('options=python')]
_test-python depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    versions="$SQ_PYTHON"
    if [ "$versions" = all ]; then versions="{{ matrix }}"; fi
    versions="${versions//,/ }"
    # Every version first: a run of no test, or of part of a list, is no pass.
    known=0
    for v in $versions; do
        known=1
        case " {{ matrix }} " in *" $v "*) ;; *) known=0; break ;; esac
    done
    if [ "$known" -eq 0 ]; then
        echo "python=$SQ_PYTHON is not a version the project supports: {{ matrix }}" >&2
        echo "Fix: just python=3.13 ..., python=3.12,3.14 or python=all" >&2
        exit 2
    fi
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    if [ "{{ os() }}" = windows ]; then
        if [ "$versions" != 3.12 ]; then
            echo "Windows has its tests on 3.12 alone (#89), not python=$SQ_PYTHON." >&2
            echo "Fix: leave python= out" >&2
            exit 2
        fi
        uv run --locked pytest -m ""
        exit
    fi
    # The skip of one version is not the skip of them all.
    if [ "$versions" != 3.12 ]; then unset SQ_REPORT; fi
    for v in $versions; do
        if [ "$v" = 3.12 ]; then
            run uv run --locked python -m validation._pytest_sets {{ if depth == "fast" { "" } else { "--all" } }}
            continue
        fi
        export UV_PROJECT_ENVIRONMENT=.venvs/py$v UV_PYTHON=$v
        # Exactly the lock first: uv run leaves a package the lock no longer
        # has, such as an official duckdb over sqlearn's.
        uv sync --locked
        touch "$UV_PROJECT_ENVIRONMENT/.sq-last-used"
        run uv run --locked python -m validation._pytest_sets --suite --ignore tests/githooks
        unset UV_PROJECT_ENVIRONMENT UV_PYTHON
    done
    exit "$first"

# With no project (--no-project): these tests need no DuckDB, and uv would build it.
# Each group whose program changed since it passed (validation/_ctest.py), and
# the must-not-compile tests. On Windows the preset is built and tested by CMake
# alone, going on past a failed file, so one run names every file MSVC refuses.
# Build the C++ and run its tests
[private]
[metadata('memory')]
[metadata('options=preset')]
_test-engine depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ "{{ os() }}" != windows ]; then
        exec uv run --no-project python -m validation._ctest "$SQ_PRESET" {{ if depth == "fast" { "" } else { "--all" } }}
    fi
    head -n 1 engine/.compiler-stamp
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    run cmake -S engine --preset "$SQ_PRESET"
    run cmake --build engine/build/"$SQ_PRESET" --parallel -- -k 0
    run ctest --test-dir engine/build/"$SQ_PRESET" --output-on-failure
    exit "$first"

# DuckDB's unittest with the sqlearn extension (the sqllogic preset, minutes the
# first time), then engine/extension/test/sql/*.test.
# Run the sqlearn extension's SQL tests
[private]
[metadata('memory')]
[metadata('systems=macos linux')]
_test-sql depth="fast":
    {{ checks }} sql {{ depth }}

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
