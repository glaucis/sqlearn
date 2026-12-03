# The slow tools' programs: what `test local leaks`, `fuzz`, `mutate` and
# `coverage` run when something they read changed (validation/_checks.py), and
# no one types. Each builds its own preset of the engine first; none remembers
# anything itself.

# Run each group's program of the release build, then under leaks
[private]
_leaks-run: (_engine-build "release")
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

# Fuzz each target on a scratch copy of its corpus, then merge
[private]
_fuzz-run:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ ! "$SQ_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
        echo "seconds=$SQ_SECONDS is not a number of seconds." >&2
        echo "Fix: just seconds=120 test local fuzz" >&2
        exit 2
    fi
    cd engine
    cmake --preset fuzzing
    cmake --build --preset fuzzing
    touch build/fuzzing/.sq-last-used
    scratch="$(mktemp -d)"
    trap 'rm -rf "$scratch"' EXIT
    kinds=(-name 'crash-*' -o -name 'leak-*' -o -name 'oom-*' -o -name 'timeout-*')
    targets=(parse_version)
    # fuzzing runs on macOS alone (just/test.just); the moments' target is built
    # where BLAS is, which Windows lacks until #89, so it keeps its own guard;
    # the linear algebra's where LAPACK is, macOS alone for now (SQ_LAPACK)
    if [ "$(uname)" = Darwin ]; then targets+=(moments linalg); fi
    for target in "${targets[@]}"; do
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

# Build the mutants and run Mull on them
[private]
_mutate-run: _fetch-mull (_engine-build "mutate")
    uv run --locked python -m validation._mutate "engine/build/mull/{{ mull_version }}/bin"

# Run both gates, a failing one included
[private]
_coverage-run: (_engine-build "coverage")
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    uv run --locked python -m validation._coverage || first=$?
    uv run --locked python -m validation._pytest_sets --suite --coverage --report || { code=$?; [ "$first" -ne 0 ] || first=$code; }
    exit "$first"
