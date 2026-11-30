# The Python versions the package is tested on
matrix := "3.12 3.13 3.14"

# Run the hook tests
[group('test')]
test-hooks:
    uv run --locked pytest tests/githooks -m ""

# Run every test with coverage, and write the slow tier's entries in tests.json
[group('test')]
test-all:
    uv run --locked pytest --cov -m "" -p validation._tests_report

# Run the package's tests on every Python in the matrix, each in the three passes (fast in parallel, serial, slow): the first (the floor) with coverage and its gate, the hook tests and the report in validation/tests.json, the others with none of these
[group('test')]
test-python-versions:
    #!/usr/bin/env bash
    set -euo pipefail
    matrix=({{ matrix }})
    for v in "${matrix[@]}"; do
        # UV_PYTHON too, for the uv a test starts: without it that uv takes
        # .python-version's 3.12 and remakes this environment mid-run.
        export UV_PROJECT_ENVIRONMENT=.venvs/py$v UV_PYTHON=$v
        # Exactly the lock first: uv run leaves a package the lock no longer
        # has, such as an official duckdb over sqlearn's.
        uv sync --locked
        touch "$UV_PROJECT_ENVIRONMENT/.sq-last-used"
        if [ "$v" = "${matrix[0]}" ]; then
            uv run --locked python -m validation._pytest_sets --suite --coverage --report
        else
            uv run --locked python -m validation._pytest_sets --suite --ignore tests/githooks
        fi
    done

# Build a preset's C++ groups, then run their tests and the must-not-compile tests with CTest
[group('test')]
test-engine preset="dev": (build-engine preset)
    cd engine && ctest --preset {{ preset }}

# Build a preset, then run each C++ group's tests whose program changed since they passed (validation/_ctest.py); --all runs every group; `just test` runs it on dev
[group('test')]
test-engine-changed preset="dev" *flags:
    uv run --locked python -m validation._ctest {{ preset }} {{ flags }}

# Build DuckDB's unittest with the sqlearn extension (the sqllogic preset, minutes the first time), then run engine/extension/test/sql/*.test when the program or a test file changed since they passed; --all runs them whatever the record; `just sql` runs this when its inputs changed
[group('test')]
test-sql *flags:
    uv run --locked python -m validation._ctest sqllogic {{ flags }}

# Fuzz each target for `seconds` (libFuzzer on the fuzzing preset, Homebrew LLVM) on a scratch copy of its corpus, then merge the new inputs (each at most 4,096 bytes) into engine/fuzz/corpus/<target>/, which fails past 500 files or 1 MiB (validation/_fuzz.py); a crash, leak, out-of-memory or timeout input is kept there, named, and fails
[group('test')]
fuzz seconds="60":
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
        "$binary" -max_len=4096 -max_total_time={{ seconds }} -timeout=10 -detect_leaks=0 \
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
            echo "Fix: the parser, then just test-engine dev runs it again" >&2
            exit 1
        fi
        "$binary" -max_len=4096 -merge=1 "$corpus" "$work"
        # the merged corpus keeps the cap: at most 500 files and 1 MiB
        (cd .. && uv run --locked python -m validation._fuzz "engine/$corpus")
    done

# Build each sanitizer preset and run every C++ group's tests and its canaries under it: dev (AddressSanitizer, UndefinedBehaviorSanitizer), tsan, lsan, tysan (validation/_ctest.py, --all); every preset runs, a failing one included, and the first failure's code is the exit
[group('test')]
sanitize:
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    for preset in dev tsan lsan tysan; do
        code=0
        uv run --locked python -m validation._ctest "$preset" --all || code=$?
        if [ "$first" -eq 0 ]; then first=$code; fi
    done
    exit "$first"

# Build the release preset (Apple clang) and run each group's test program, then again under macOS's leaks --atExit, which looks for memory no pointer reaches when the program ends; a failing program (its output shown), any leak, or no program found fails. test_crash is left out (below)
[group('test')]
leaks-engine: (build-engine "release")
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
        echo "leaks-engine: no test_* program in $build: nothing was checked" >&2
        echo "Fix: configure $build with SQ_BUILD_TESTS on (cmake --preset release -DSQ_BUILD_TESTS=ON in engine/), then just leaks-engine" >&2
        exit 1
    fi
    out=$(mktemp)
    trap 'rm -f "$out"' EXIT
    first=0
    for program in $programs; do
        name=$(basename "$program")
        if printf '%s\n' "${skip[@]}" | grep -qx "$name"; then
            echo "leaks-engine: $name left out (its forked children hang under leaks)"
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
            echo "leaks-engine: $name failed or leaked (exit $code)" >&2
            if [ "$first" -eq 0 ]; then first=$code; fi
        fi
    done
    if [ "$first" -ne 0 ]; then
        echo "Fix: the failing tests, or free what the report names (RAII, ADR 0065), then just leaks-engine" >&2
    fi
    exit "$first"

# Build the coverage preset (Homebrew LLVM's source-based coverage), run every C++ test under it, print the line, region and branch coverage of engine/src outside bindings/, and fail below 95 % of lines (validation/_coverage.py)
[group('test')]
coverage-engine: (build-engine "coverage")
    uv run --locked python -m validation._coverage

# Audit the C++ groups' claims (validation/_audit.py): build the coverage wheel (sqlearn's C++ with source-based coverage, DuckDB not) into .venvs/coverage, measure a bare import, then each Python test set and validation runner a group claims, and fail when one ran a group outside its declared groups; a second DuckDB build, then up to an hour on every core
[group('test')]
audit-groups:
    #!/usr/bin/env bash
    set -euo pipefail
    export UV_PROJECT_ENVIRONMENT=.venvs/coverage SQLEARN_AUDIT_COVERAGE=1
    uv sync --locked --reinstall-package sqlearn
    touch .venvs/coverage/.sq-last-used
    # The audit's own process loads the module too: its profile goes apart,
    # never measured.
    rm -rf build/audit-self && mkdir -p build/audit-self
    LLVM_PROFILE_FILE="$PWD/build/audit-self/%p.profraw" uv run --locked python -m validation._audit

# Build the mutate preset (Mull's mutants compiled into our groups), run Mull on test_core and test_raw, and fail on a surviving mutant engine/mull.yml gives no reason for (validation/_mutate.py)
[group('test')]
mutate-engine: _fetch-mull (build-engine "mutate")
    uv run --locked python -m validation._mutate "engine/build/mull/{{ mull_version }}/bin"
