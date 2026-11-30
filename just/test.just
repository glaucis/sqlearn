# test: what runs the code. The tests of the numbers against exact values are
# `validate`, and what only reads files is `check`.
#
#   just [options] test local <type ...> [fast | deep | sweep]
#
#   python    the Python tests, in three passes: quick in parallel, alone, slow
#   engine    the C++ tests, and the tests that must fail to compile
#   sql       DuckDB's test program with the sqlearn extension, on our SQL tests
#   sanitize  the C++ tests under each sanitizer
#   leaks     the C++ tests of the release build under macOS's leaks
#   fuzz      each fuzz target, for seconds=
#   mutate    mutation testing of the C++ with Mull
#   coverage  both coverage gates: the C++ lines and the Python's
#
# python, engine, sql and sanitize remember what passed, by what each test
# reads; the rest run whole each time. Coverage is which share of the lines the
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
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    if [ "{{ os() }}" = windows ]; then
        uv run --locked pytest -m ""
        exit
    fi
    # The skip of one version is not the skip of them all.
    if [ "$versions" != 3.12 ]; then unset SQ_REPORT; fi
    for v in $versions; do
        case " {{ matrix }} " in
            *" $v "*) ;;
            *)
                echo "python=$v is not a version the project supports: {{ matrix }}" >&2
                echo "Fix: just python=3.13 ..., python=3.12,3.14 or python=all" >&2
                exit 2
                ;;
        esac
    done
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
        exec uv run --locked python -m validation._ctest "$SQ_PRESET" {{ if depth == "fast" { "" } else { "--all" } }}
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
# with its canaries. Every preset runs, a failing one included.
# Run the C++ tests under each sanitizer
[private]
[metadata('memory')]
[metadata('systems=macos linux')]
_test-sanitize depth="fast":
    uv run --locked python -m validation._ctest dev tsan lsan {{ if os() == "macos" { "tysan" } else { "" } }} {{ if depth == "fast" { "" } else { "--all" } }}

# Each group's test program of the release build runs alone, then again under
# leaks --atExit, which looks for memory no pointer reaches at the end. A
# failing program, any leak, or no program found fails.
# Look for leaks in the C++ tests of the release build
[private]
[metadata('systems=macos')]
_test-leaks depth="fast": (_engine-build "release")
    #!/usr/bin/env bash
    set -euo pipefail
    build=engine/build/release
    # test_crash forks a child for each case, and under leaks --atExit those
    # children hang until their alarm ends them, so its cases fail for the
    # tool's sake; its leaks are LeakSanitizer's (the lsan preset, just
    # sanitize). tests/engine/test_sanitizers.py pins that it alone is out.
    skip=(test_crash)
    programs=$(ctest --test-dir "$build" --show-only=json-v1 |
        uv run --locked python -c 'import json, sys; [print(t["command"][0]) for t in json.load(sys.stdin)["tests"] if t["name"].startswith("test_")]')
    if [ -z "$programs" ]; then
        echo "leaks: no test_* program in $build: nothing was checked" >&2
        echo "Fix: configure $build with SQ_BUILD_TESTS on (cmake --preset release -DSQ_BUILD_TESTS=ON in engine/), then just test local leaks" >&2
        exit 1
    fi
    out=$(mktemp)
    trap 'rm -f "$out"' EXIT
    first=0
    for program in $programs; do
        name=$(basename "$program")
        if printf '%s\n' "${skip[@]}" | grep -qx "$name"; then
            echo "leaks: $name left out (its forked children hang under leaks)"
            continue
        fi
        code=0
        # leaks' exit says whether it found a leak, not whether the tests
        # passed: the program runs alone first.
        "$program" > "$out" 2>&1 || code=$?
        if [ "$code" -ne 0 ]; then
            cat "$out" >&2
        else
            /usr/bin/leaks --atExit -- "$program" || code=$?
        fi
        if [ "$code" -ne 0 ]; then
            echo "leaks: $name failed or leaked (exit $code)" >&2
            if [ "$first" -eq 0 ]; then first=$code; fi
        fi
    done
    if [ "$first" -ne 0 ]; then
        echo "Fix: the failing tests, or free what the report names (RAII, ADR 0065), then just test local leaks" >&2
    fi
    exit "$first"

# libFuzzer on the fuzzing preset, on a scratch copy of each target's corpus,
# then the new inputs (each at most 4,096 bytes) merged into
# engine/fuzz/corpus/<target>/, which fails past 500 files or 1 MiB
# (validation/_fuzz.py). An input that crashes, leaks, runs out of memory or
# time is kept there, named, and fails.
# Fuzz each target
[private]
[metadata('options=seconds')]
[metadata('systems=macos')]
_test-fuzz depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    cd engine
    cmake --preset fuzzing
    cmake --build --preset fuzzing
    touch build/fuzzing/.sq-last-used
    scratch="$(mktemp -d)"
    trap 'rm -rf "$scratch"' EXIT
    kinds=(-name 'crash-*' -o -name 'leak-*' -o -name 'oom-*' -o -name 'timeout-*')
    for target in parse_version; do
        corpus="fuzz/corpus/$target"
        binary="build/fuzzing/fuzz/fuzz_$target"
        work="$scratch/$target/corpus"
        found="$scratch/$target/found"
        mkdir -p "$work" "$found"
        # the corpus's inputs, not the failures kept from an earlier run
        find "$corpus" -maxdepth 1 -type f ! \( "${kinds[@]}" \) -exec cp {} "$work"/ \;
        code=0
        # -max_len: no input longer than validation/_fuzz.py's MAX_LEN
        "$binary" -max_len=4096 -max_total_time="$SQ_SECONDS" -timeout=10 -detect_leaks=0 \
            -artifact_prefix="$found/" "$work" || code=$?
        # libFuzzer writes each failing input under the prefix: this run's alone
        inputs="$(find "$found" -maxdepth 1 -type f \( "${kinds[@]}" \))"
        if [ "$code" -ne 0 ] && [ -z "$inputs" ]; then
            echo "fuzz_$target failed (exit $code) without writing an input: libFuzzer itself failed (its output is above)" >&2
            echo "Fix: run engine/$binary on engine/$corpus by hand to see why" >&2
            exit 1
        fi
        if [ -n "$inputs" ]; then
            echo "fuzz_$target failed (exit $code); its input is kept in engine/$corpus:" >&2
            while IFS= read -r input; do
                [ -n "$input" ] || continue
                cp "$input" "$corpus/"
                echo "  engine/$corpus/$(basename "$input")" >&2
            done <<<"$inputs"
            echo "Fix: the parser, then just test local engine runs it again" >&2
            exit 1
        fi
        "$binary" -max_len=4096 -merge=1 "$corpus" "$work"
        # the merged corpus keeps the cap: at most 500 files and 1 MiB
        (cd .. && uv run --locked python -m validation._fuzz "engine/$corpus")
    done

# Mull's mutants are compiled into our groups (the mutate preset) and run on
# test_core and test_raw. A surviving mutant engine/mull.yml gives no reason for
# fails (validation/_mutate.py).
# Run mutation testing on the C++
[private]
[metadata('systems=macos')]
_test-mutate depth="fast": _fetch-mull (_engine-build "mutate")
    uv run --locked python -m validation._mutate "engine/build/mull/{{ mull_version }}/bin"

# The C++ gate: the coverage preset (LLVM's source-based coverage), the lines of
# engine/src outside bindings/ (validation/_coverage.py). The Python gate: every
# Python test on 3.12, [tool.coverage.report]'s floor, whose outcomes are
# written to validation/tests.json. Both run, a failing one included.
# Hold the C++ and the Python to their coverage gates
[private]
[metadata('systems=macos')]
_test-coverage depth="fast": (_engine-build "coverage")
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    uv run --locked python -m validation._coverage || first=$?
    uv run --locked python -m validation._pytest_sets --suite --coverage --report || { code=$?; [ "$first" -ne 0 ] || first=$code; }
    exit "$first"

# A sweep ends with it: the skipping relies on these claims. It builds DuckDB a
# second time, then takes up to an hour on every core.
# Audit the C++ groups' claims (validation/_audit.py): build the coverage wheel (sqlearn's C++ with source-based coverage, DuckDB not) into .venvs/coverage, measure a bare import, then each Python test set and validation runner a group claims, and fail when one ran a group outside its declared groups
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
