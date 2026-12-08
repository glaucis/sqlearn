#!/usr/bin/env bash
# engine/bazel/fuzz.sh held to a stub of libFuzzer (a script that answers as
# a fuzz program would), so the run's own rules are proved by change on
# every place, without the fuzzing flavour:
#
#   fuzz_sh_test.sh <fuzz.sh> <fuzz_cap>
#
# The test mode: a clean run passes; a run of no input fails; an input the
# program wrote fails, named, kept in the test's outputs and never in the
# tree, under the test's own outputs' path; a failure with no input fails;
# a log with no Done line fails; SQ_FUZZ_SECONDS reaches the program, and
# one that is no number or past the room the test's timeout (TEST_TIMEOUT)
# leaves is refused, and a longer timeout gives more room. The merge
# mode leaves kept failures out of what it fuzzes; a corpus that keeps the
# cap is merged into the workspace's; one the merge takes past the cap is
# refused with _fuzz.py's problem and the fix naming the program; a failing
# input is kept in the workspace's corpus, named; without
# BUILD_WORKSPACE_DIRECTORY it is refused. Every run of the program has -max_len=4096
# (validation/_fuzz.py's MAX_LEN).
set -euo pipefail

script="$PWD/$1"
cap="$PWD/$2"
root="${TEST_TMPDIR:?}/cases"
rm -rf "$root"
mkdir -p "$root"
failures=0

fail() {
    echo "FAIL: $*" >&2
    failures=$((failures + 1))
}

# The stub: logs its arguments, then acts by STUB (clean, none, crash,
# broken). With -merge=1 it copies its second directory's files into its
# first, plus one new input, as a merge that found one more.
stub="$root/fuzz_parse_version"
cat >"$stub" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$STUB_LOG"
# the files of the directory it fuzzes or merges from, its last argument
ls "${@: -1}" >>"$STUB_LOG.seen" 2>/dev/null || true
if [[ " $* " == *" -merge=1 "* ]]; then
    out="${@: -2:1}"
    in="${@: -1}"
    cp "$in"/* "$out"/ 2>/dev/null || true
    printf 'new' >"$out/new-input"
    exit 0
fi
prefix=""
for a in "$@"; do
    case $a in -artifact_prefix=*) prefix="${a#-artifact_prefix=}" ;; esac
done
case "${STUB:-clean}" in
    clean) echo "Done 42 runs in 1 second(s)" >&2 ;;
    none) echo "Done 0 runs in 0 second(s)" >&2 ;;
    silent) ;;
    crash)
        printf 'boom' >"${prefix}crash-0123abcd"
        echo "==1==ERROR: libFuzzer: deadly signal" >&2
        exit 77
        ;;
    broken) echo "INFO: something else went wrong" >&2; exit 1 ;;
esac
STUB
chmod +x "$stub"

corpus_of() {
    local dir="$1" n="$2"
    mkdir -p "$dir"
    for i in $(seq 1 "$n"); do printf '7' >"$dir/input-$i"; done
}

# Runs the test mode in a case's own TEST_TMPDIR, under a test's timeout of
# TIMEOUT seconds (300, moderate's, by default); its output in $case/out.
test_mode() {
    local case="$1"
    shift
    mkdir -p "$case/tmp" "$case/outputs"
    STUB_LOG="$case/log" TEST_TMPDIR="$case/tmp" TEST_TIMEOUT="${TIMEOUT:-300}" \
        TEST_UNDECLARED_OUTPUTS_DIR="$case/outputs" \
        "$script" test "$stub" "$@" >"$case/out" 2>&1
}

given="$root/given"
corpus_of "$given" 3
# a failure kept from an earlier run is no input to start from
printf 'old' >"$given/crash-kept"

# A clean run passes, given the corpus's inputs alone, with today's options.
c="$root/clean"
if STUB=clean SQ_FUZZ_SECONDS=7 test_mode "$c" "$given"/*; then
    grep -q -- "-max_len=4096 -max_total_time=7 -timeout=10 -detect_leaks=0" "$c/log" ||
        fail "clean: the program's options were $(cat "$c/log")"
    [ "$(find "$c/tmp/corpus" -type f | wc -l | tr -d ' ')" = 3 ] ||
        fail "clean: the scratch corpus is not the three inputs: $(ls "$c/tmp/corpus")"
else
    fail "clean: a clean run failed: $(cat "$c/out")"
fi

# SQ_FUZZ_SECONDS by default is 60.
c="$root/default"
STUB=clean test_mode "$c" "$given"/* || fail "default: $(cat "$c/out")"
grep -q -- "-max_total_time=60 " "$c/log" || fail "default: not 60 seconds: $(cat "$c/log")"

# A bad SQ_FUZZ_SECONDS is refused before the program runs.
c="$root/bad_seconds"
if STUB=clean SQ_FUZZ_SECONDS=ten test_mode "$c" "$given"/*; then
    fail "bad_seconds: passed"
else
    grep -q "Fix: --test_env=SQ_FUZZ_SECONDS=" "$c/out" || fail "bad_seconds: no Fix: $(cat "$c/out")"
    [ ! -e "$c/log" ] || fail "bad_seconds: the program ran"
fi

# Past what the test's timeout allows: refused, naming --test_timeout.
c="$root/too_long"
if STUB=clean SQ_FUZZ_SECONDS=281 test_mode "$c" "$given"/*; then
    fail "too_long: passed"
else
    grep -q "Fix: --test_timeout=301" "$c/out" || fail "too_long: no Fix: $(cat "$c/out")"
    [ ! -e "$c/log" ] || fail "too_long: the program ran"
fi
c="$root/at_most"
STUB=clean SQ_FUZZ_SECONDS=280 test_mode "$c" "$given"/* || fail "at_most: 280 s refused: $(cat "$c/out")"
# The Fix's longer timeout gives the room it names.
c="$root/longer_timeout"
STUB=clean TIMEOUT=301 SQ_FUZZ_SECONDS=281 test_mode "$c" "$given"/* ||
    fail "longer_timeout: 281 s under a 301 s timeout refused: $(cat "$c/out")"
grep -q -- "-max_total_time=281 " "$c/log" || fail "longer_timeout: not 281 seconds: $(cat "$c/log")"

# A log with no Done line at all fails as no input run.
c="$root/silent"
if STUB=silent test_mode "$c" "$given"/*; then
    fail "silent: a run with no Done line passed"
else
    grep -q "ran no input" "$c/out" || fail "silent: $(cat "$c/out")"
fi

# A run of no input fails: a proof that ran nothing is no pass.
c="$root/none"
if STUB=none test_mode "$c" "$given"/*; then
    fail "none: a run of no input passed"
else
    grep -q "ran no input" "$c/out" || fail "none: $(cat "$c/out")"
fi

# An input the program wrote fails the test, named, with today's Fix: line,
# kept in the test's outputs; nothing is written beside the corpus given.
c="$root/crash"
before="$(ls "$given")"
if STUB=crash TEST_TARGET=//engine/fuzz:fuzz_parse_version_test test_mode "$c" "$given"/*; then
    fail "crash: a failing input passed"
else
    grep -q "fuzz_parse_version failed (exit 77)" "$c/out" || fail "crash: no failure line: $(cat "$c/out")"
    grep -q "crash-0123abcd" "$c/out" || fail "crash: the input is not named: $(cat "$c/out")"
    grep -q "Fix: the parser, then just test local engine runs it again" "$c/out" ||
        fail "crash: not today's Fix: line: $(cat "$c/out")"
    [ -f "$c/outputs/crash-0123abcd" ] || fail "crash: the input is not in the test's outputs"
    grep -q "bazel-testlogs/engine/fuzz/fuzz_parse_version_test/test.outputs/" "$c/out" ||
        fail "crash: the outputs' path is not the test's: $(cat "$c/out")"
    [ "$(ls "$given")" = "$before" ] || fail "crash: the corpus given was written to"
fi

# A failure with no input names libFuzzer itself.
c="$root/broken"
if STUB=broken test_mode "$c" "$given"/*; then
    fail "broken: passed"
else
    grep -q "without writing an input" "$c/out" || fail "broken: $(cat "$c/out")"
fi

# No input at all to start from is refused.
c="$root/empty"
if STUB=clean test_mode "$c" "$given/crash-kept"; then
    fail "empty: passed with no input"
else
    grep -q "no input to start from" "$c/out" || fail "empty: $(cat "$c/out")"
fi

# Runs the merge mode in a workspace of its own whose corpus holds $2 inputs.
merge_mode() {
    local case="$1" n="$2"
    shift 2
    mkdir -p "$case/ws/engine/fuzz/corpus"
    corpus_of "$case/ws/engine/fuzz/corpus/parse_version" "$n"
    STUB_LOG="$case/log" BUILD_WORKSPACE_DIRECTORY="$case/ws" \
        "$script" merge "$stub" "$cap" parse_version "$@" >"$case/out" 2>&1
}

# Within the cap: merged into the workspace's corpus, both runs -max_len'd.
c="$root/merge_within"
if STUB=clean merge_mode "$c" 499 5; then
    [ -f "$c/ws/engine/fuzz/corpus/parse_version/new-input" ] || fail "merge_within: nothing merged"
    [ "$(grep -c -- "-max_len=4096 " "$c/log")" = 2 ] || fail "merge_within: $(cat "$c/log")"
    grep -q -- "-max_total_time=5 " "$c/log" || fail "merge_within: not 5 seconds: $(cat "$c/log")"
else
    fail "merge_within: $(cat "$c/out")"
fi

# A failure kept in the workspace's corpus is no input: left out of the
# scratch copy the program fuzzes.
c="$root/merge_kept"
mkdir -p "$c/ws/engine/fuzz/corpus/parse_version"
printf 'old' >"$c/ws/engine/fuzz/corpus/parse_version/crash-kept"
if STUB=clean merge_mode "$c" 3; then
    if grep -q crash-kept "$c/log.seen"; then
        fail "merge_kept: the kept failure was fuzzed: $(cat "$c/log.seen")"
    fi
    grep -q "input-1" "$c/log.seen" || fail "merge_kept: the inputs were not fuzzed: $(cat "$c/log.seen")"
else
    fail "merge_kept: $(cat "$c/out")"
fi

# Past the cap: refused with _fuzz.py's problem, naming the program.
c="$root/merge_past"
if STUB=clean merge_mode "$c" 500; then
    fail "merge_past: a corpus of 501 files passed"
else
    grep -q "fuzz corpus parse_version holds 501 files, at most 500" "$c/out" || fail "merge_past: $(cat "$c/out")"
    grep -q "Fix: keep only the inputs that add coverage: run /.*fuzz_parse_version -merge=1" "$c/out" ||
        fail "merge_past: the fix does not name the program: $(cat "$c/out")"
fi

# A failing input is kept in the workspace's corpus, named, and fails.
c="$root/merge_crash"
if STUB=crash merge_mode "$c" 3; then
    fail "merge_crash: passed"
else
    [ -f "$c/ws/engine/fuzz/corpus/parse_version/crash-0123abcd" ] || fail "merge_crash: the input is not kept"
    grep -q "engine/fuzz/corpus/parse_version/crash-0123abcd" "$c/out" || fail "merge_crash: $(cat "$c/out")"
    if grep -q -- "-merge=1" "$c/log"; then fail "merge_crash: merged after a failure"; fi
fi

# A merge's time that is none is refused before the program runs (`just
# seconds=<n> test local fuzz` hands it on): 0 would be no limit at all, and
# an empty one is no 60.
for bad in 0 "" -1 1.5 a "5; touch y"; do
    c="$root/merge_bad_seconds_$(printf '%s' "$bad" | tr -c 'a-z0-9' '_')"
    if STUB=clean merge_mode "$c" 3 "$bad"; then
        fail "merge_bad_seconds '$bad': passed"
    else
        grep -q "is not a number of seconds" "$c/out" || fail "merge_bad_seconds '$bad': $(cat "$c/out")"
        grep -q "Fix: tools/bin/bazel run //engine/fuzz:merge_parse_version -- 120" "$c/out" ||
            fail "merge_bad_seconds '$bad': no Fix: $(cat "$c/out")"
        [ ! -e "$c/log" ] || fail "merge_bad_seconds '$bad': the program ran"
        [ ! -e "$c/ws/y" ] && [ ! -e y ] || fail "merge_bad_seconds '$bad': a command ran"
    fi
done

# Not under bazel run: refused.
c="$root/merge_outside"
mkdir -p "$c"
if STUB_LOG="$c/log" "$script" merge "$stub" "$cap" parse_version >"$c/out" 2>&1; then
    fail "merge_outside: passed without a workspace"
else
    grep -q "Fix: tools/bin/bazel run //engine/fuzz:merge_parse_version" "$c/out" || fail "merge_outside: $(cat "$c/out")"
fi

if [ "$failures" -ne 0 ]; then
    echo "$failures case(s) of engine/bazel/fuzz.sh failed." >&2
    exit 1
fi
echo "engine/bazel/fuzz.sh: every case passed."
