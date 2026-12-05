#!/usr/bin/env bash
# The fuzz targets' run under Bazel (engine/bazel/fuzz.bzl), Bazel's form of
# just/slow.just's _fuzz-run, in two modes:
#
#   fuzz.sh test <program> <corpus file>...
#   fuzz.sh merge <program> <cap> <target> [seconds]
#
# test (each fuzz_<target>_test, the full tier): libFuzzer fuzzes a copy of
# the kept corpus in TEST_TMPDIR for SQ_FUZZ_SECONDS (60 by default,
# --test_env=SQ_FUZZ_SECONDS=120 to change). An input it writes (a crash, a
# leak, out of memory or time) fails the test, named and kept in the test's
# outputs; nothing is written into the tree.
#
# merge (bazel run //engine/fuzz:merge_<target> -- [seconds]): the same
# fuzzing, then the new inputs merged into the workspace's
# engine/fuzz/corpus/<target>/, whose cap <cap> checks
# (validation/_fuzz.py); a failing input is kept there, named, and fails.
#
# The merge mode runs the program bare, not through the sanitizers'
# launcher (engine/bazel/sanitizer_env.sh), as just/slow.just's _fuzz-run
# runs it: the fuzzing flavour puts no sanitizer option of its own in the
# environment (engine/bazel/flags.bzl's SQ_TEST_ENVIRONMENT).
#
# Every run passes -max_len=4096, validation/_fuzz.py's MAX_LEN, so no
# input libFuzzer writes is longer, and the rest of _fuzz-run's options
# (-timeout=10 -detect_leaks=0).
set -euo pipefail

max_len=4096

# The seconds of the test's timeout the copy, the start and the report
# keep: the test mode fuzzes at most the rest of TEST_TIMEOUT (Bazel's;
# `moderate`'s 300 s by default, so 280 s), and --test_timeout gives more.
spare_seconds=20

usage() {
    echo "fuzz.sh: $1" >&2
    echo "Fix: fuzz.sh test <program> <corpus file>... or fuzz.sh merge <program> <cap> <target> [seconds]" >&2
    exit 2
}

[ "$#" -ge 2 ] || usage "no mode and program."
mode="$1"
program="$2"
shift 2
name="${program##*/}"
target="${name#fuzz_}"

# Whether a file is a failure kept from an earlier run, not an input.
kept_failure() {
    case "${1##*/}" in
        crash-* | leak-* | oom-* | timeout-*) return 0 ;;
    esac
    return 1
}

# fuzz <work> <found> <seconds> <log>: fuzz <work> in place; libFuzzer's
# output goes to <log>, then to stderr; sets `code` to its exit status.
# (No tee through a process substitution: macOS's bash 3.2 cannot wait for
# one, so the log could be read before it is whole.)
fuzz() {
    local work="$1" found="$2" seconds="$3" log="$4"
    code=0
    "$program" -max_len="$max_len" -max_total_time="$seconds" -timeout=10 -detect_leaks=0 \
        -artifact_prefix="$found/" "$work" >"$log" 2>&1 || code=$?
    cat "$log" >&2
}

# The failing inputs libFuzzer wrote under <found>: this run's alone.
written() {
    find "$1" -maxdepth 1 -type f \( -name 'crash-*' -o -name 'leak-*' -o -name 'oom-*' -o -name 'timeout-*' \) | sort
}

# Fails when libFuzzer failed with no input, or ran none.
check_ran() {
    local log="$1" runs
    if [ "$code" -ne 0 ]; then
        echo "$name failed (exit $code) without writing an input: libFuzzer itself failed (its output is above)" >&2
        echo "Fix: run $program on engine/fuzz/corpus/$target by hand to see why" >&2
        exit 1
    fi
    runs="$(sed -n 's/^Done \([0-9][0-9]*\) runs.*/\1/p' "$log" | tail -n 1)"
    if [ -z "$runs" ] || [ "$runs" -eq 0 ]; then
        echo "$name ran no input: libFuzzer's output above has no \"Done <n> runs\" with n above 0." >&2
        echo "Fix: run $program on engine/fuzz/corpus/$target by hand to see why" >&2
        exit 1
    fi
    echo "$name: $runs runs, no input failed."
}

case "$mode" in
    test)
        seconds="${SQ_FUZZ_SECONDS:-60}"
        if [[ ! "$seconds" =~ ^[1-9][0-9]*$ ]]; then
            echo "SQ_FUZZ_SECONDS=$seconds is not a number of seconds." >&2
            echo "Fix: --test_env=SQ_FUZZ_SECONDS=120, or leave it out for 60" >&2
            exit 2
        fi
        timeout="${TEST_TIMEOUT:-300}"
        most_seconds=$((timeout - spare_seconds))
        if [ "$seconds" -gt "$most_seconds" ]; then
            echo "SQ_FUZZ_SECONDS=$seconds is past the $most_seconds s the test's timeout ($timeout s) leaves for fuzzing." >&2
            echo "Fix: --test_timeout=$((seconds + spare_seconds)) beside --test_env=SQ_FUZZ_SECONDS=$seconds, or fuzz at most $most_seconds s" >&2
            exit 2
        fi
        work="${TEST_TMPDIR:?}/corpus"
        found="$TEST_TMPDIR/found"
        rm -rf "$work" "$found"
        mkdir -p "$work" "$found"
        for input in "$@"; do
            kept_failure "$input" || cp "$input" "$work/"
        done
        if [ -z "$(ls -A "$work")" ]; then
            echo "$name has no input to start from: engine/fuzz/corpus/$target/ gave none." >&2
            echo "Fix: keep the target's inputs in engine/fuzz/corpus/$target/" >&2
            exit 1
        fi
        log="$TEST_TMPDIR/fuzz.log"
        fuzz "$work" "$found" "$seconds" "$log"
        inputs="$(written "$found")"
        if [ -n "$inputs" ]; then
            outputs="${TEST_UNDECLARED_OUTPUTS_DIR:-}"
            # bazel-testlogs/<package>/<test>/test.outputs/, from the test's
            # own label (//engine/fuzz:fuzz_<target>_test)
            label="${TEST_TARGET:-}"
            label="${label#@@}"
            label="${label#@}"
            label="${label#//}"
            where="bazel-testlogs/${label%%:*}/${label#*:}/test.outputs/"
            echo "$name failed (exit $code); its input, to keep in engine/fuzz/corpus/$target/:" >&2
            while IFS= read -r input; do
                [ -n "$input" ] || continue
                base="${input##*/}"
                if [ -n "$outputs" ]; then
                    cp "$input" "$outputs/"
                    if [ -n "$label" ]; then
                        echo "  $base (in the test's outputs: $where)" >&2
                    else
                        echo "  $base (in the test's outputs)" >&2
                    fi
                else
                    echo "  $base" >&2
                fi
            done <<<"$inputs"
            echo "Fix: the parser, then just test local engine runs it again" >&2
            exit 1
        fi
        check_ran "$log"
        ;;
    merge)
        [ "$#" -ge 2 ] || usage "merge needs <cap> <target>."
        cap="$1"
        target="$2"
        seconds="${3:-60}"
        if [[ ! "$seconds" =~ ^[1-9][0-9]*$ ]]; then
            echo "$seconds is not a number of seconds." >&2
            echo "Fix: tools/bin/bazel run //engine/fuzz:merge_$target -- 120" >&2
            exit 2
        fi
        if [ -z "${BUILD_WORKSPACE_DIRECTORY:-}" ]; then
            echo "fuzz.sh merge writes into the checkout's corpus, which only bazel run names." >&2
            echo "Fix: tools/bin/bazel run //engine/fuzz:merge_$target" >&2
            exit 2
        fi
        corpus="$BUILD_WORKSPACE_DIRECTORY/engine/fuzz/corpus/$target"
        if [ ! -d "$corpus" ]; then
            echo "$corpus is no directory." >&2
            echo "Fix: keep the target's inputs in engine/fuzz/corpus/$target/" >&2
            exit 2
        fi
        # The program by its real path, which the cap's fix names and which
        # stays after the run.
        real="$(realpath "$program")"
        scratch="$(mktemp -d)"
        trap 'rm -rf "$scratch"' EXIT
        work="$scratch/corpus"
        found="$scratch/found"
        mkdir -p "$work" "$found"
        # the corpus's inputs, not the failures kept from an earlier run
        for input in "$corpus"/*; do
            [ -f "$input" ] || continue
            kept_failure "$input" || cp "$input" "$work/"
        done
        log="$scratch/fuzz.log"
        fuzz "$work" "$found" "$seconds" "$log"
        inputs="$(written "$found")"
        if [ -n "$inputs" ]; then
            echo "$name failed (exit $code); its input is kept in engine/fuzz/corpus/$target:" >&2
            while IFS= read -r input; do
                [ -n "$input" ] || continue
                cp "$input" "$corpus/"
                echo "  engine/fuzz/corpus/$target/${input##*/}" >&2
            done <<<"$inputs"
            echo "Fix: the parser, then just test local engine runs it again" >&2
            exit 1
        fi
        check_ran "$log"
        "$program" -max_len="$max_len" -merge=1 "$corpus" "$work"
        # the merged corpus keeps the cap: at most 500 files and 1 MiB
        "$cap" --program "$real" "$corpus"
        ;;
    *)
        usage "no mode $mode."
        ;;
esac
