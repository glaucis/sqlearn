#!/usr/bin/env bash
# Bazel runs what CTest runs (docs/plans/2026-12-03-bazel.md, parts 1 and 5):
# for the CMake presets dev, release, sqllogic, tsan, lsan, tysan and
# llvm-dev, lists CTest's tests and Bazel's (tests(//engine/...)), and names
# each CTest test with no Bazel twin, or whose twin Bazel would skip in that
# flavour (a canary's select could skip it unseen). CTest's one sqllogic
# test has one twin a SQL test file, the tests of //engine/extension:sql, as
# many as the files its runner takes.
# Run by hand until part 7: it reads CMake's build folders, which are not
# Bazel's inputs.
#
#   bash engine/bazel/tests/parity.sh [<workspace>] [<CMake build root>]
#
# The workspace defaults to this checkout, the build root to its engine/build
# (each preset's folder must have been configured: just test local engine
# for dev and release, just test local sql for sqllogic, just test local
# sanitize for tsan, lsan, tysan and llvm-dev).
# Exits 0 when every test has its twin, 1 when one has none, 2 on bad input.
#
# It runs Bazel with each preset's --config, which discards Bazel's analysis
# cache: do not run it just before a warm timing.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
root=$(cd "${1:-$here/../../..}" && pwd -P)
builds=${2:-$root/engine/build}
bazel=$root/tools/bin/bazel
ctest=$root/tools/bin/ctest
presets=(dev release sqllogic tsan lsan tysan llvm-dev)

# The configs of the flavour a preset builds, which its twins must run in:
# the sqllogic preset builds the release's, as the runner the SQL tests run
# is; llvm-dev is dev under the locked LLVM, which lsan and tysan need too.
configs() {
    case $1 in
        sqllogic) echo --config=release ;;
        llvm-dev) echo --config=llvm --config=dev ;;
        lsan | tysan) echo "--config=llvm --config=$1" ;;
        *) echo "--config=$1" ;;
    esac
}

# CTest's tests with no twin yet, each with the part that brings it: none,
# part 5 having given the last ones theirs.
not_in_this_part() {
    return 1
}

# The Bazel labels of a CTest test, one a line, or nothing when no rule names
# one: one label, but for sqllogic, whose twins are the SQL tests.
twin() {
    case $1 in
        test_*) echo "//engine/src/${1#test_}:${1#test_}_test" ;;
        must_not_compile.*) echo "//engine/tests/must_not_compile:${1#must_not_compile.}" ;;
        canary.*) echo "//engine/tests/canary:${1#canary.}" ;;
        replay_*) echo "//engine/fuzz:${1}_test" ;;
        tysan_hook.*) echo "//engine/tests/tysan:tysan_hook_${1#tysan_hook.}" ;;
        # No SQL test is no twin: the caller, `if ! labels=$(twin ...)`, reads
        # the failure.
        sqllogic) [ -n "$sql_tests" ] || return 1; echo "$sql_tests" ;;
        *) return 1 ;;
    esac
}

for tool in "$bazel" "$ctest" jq; do
    if ! command -v "$tool" >/dev/null; then
        echo "parity: $tool is not found." >&2
        echo "Fix: run bash tools/fetch.sh (jq is macOS's own /usr/bin/jq)" >&2
        exit 2
    fi
done
for preset in "${presets[@]}"; do
    if [ ! -f "$builds/$preset/CTestTestfile.cmake" ]; then
        echo "parity: $builds/$preset holds no configured CTest build." >&2
        echo "Fix: just test local engine (it configures dev and release), just test local sql (sqllogic), and just test local sanitize (tsan, lsan, tysan, llvm-dev)" >&2
        exit 2
    fi
done

cd "$root"
log=$(mktemp)
trap 'rm -f "$log"' EXIT
# Bazel's own lines go to the log, shown only when the query fails.
query_failed() {
    cat "$log" >&2
    echo "parity: bazel $1 failed (above)." >&2
    echo "Fix: run tools/bin/bazel $1 'tests(//engine/...)' and mend what it reports" >&2
    exit 2
}
bazel_tests=$("$bazel" query 'tests(//engine/...)' --output=label 2>"$log") ||
    query_failed query
sql_tests=$("$bazel" query 'tests(//engine/extension:sql)' --output=label 2>"$log") ||
    query_failed query
# The files DuckDB's runner takes, as engine/cmake/sql_tests.cmake selects
# them: one SQL test each.
sql_files=$(find engine/extension/test/sql -type f \
    \( -name '*.test' -o -name '*.test_slow' -o -name '*.test_coverage' \) | wc -l)
sql_files=$((sql_files))

failed=0
for preset in "${presets[@]}"; do
    names=$("$ctest" --test-dir "$builds/$preset" --show-only=json-v1 |
        jq -r '.tests[].name')
    twins=()
    count=0
    for name in $names; do
        count=$((count + 1))
        if part=$(not_in_this_part "$name"); then
            echo "$preset: $name: not yet ($part)"
            continue
        fi
        if ! labels=$(twin "$name"); then
            echo "$preset: $name: no rule names its Bazel twin" >&2
            failed=1
            continue
        fi
        for label in $labels; do
            if ! grep -q -x -F -e "$label" <<<"$bazel_tests"; then
                echo "$preset: $name: its Bazel twin $label is not among Bazel's tests" >&2
                failed=1
                continue
            fi
            twins+=("$label")
        done
        if [ "$name" = sqllogic ]; then
            found=$(wc -l <<<"$labels")
            echo "$preset: sqllogic: $((found)) twins, one a SQL test file:" $labels
            if [ "$((found))" -ne "$sql_files" ]; then
                echo "$preset: sqllogic: $((found)) SQL tests for $sql_files files under engine/extension/test/sql" >&2
                failed=1
            fi
        fi
    done
    echo "$preset: $count CTest tests, ${#twins[@]} Bazel twins"
    # A preset whose CTest lists nothing proves nothing: a build configured
    # without its tests would pass every check below.
    if [ "$count" -eq 0 ]; then
        echo "$preset: CTest lists no test in $builds/$preset." >&2
        echo "Fix: configure and build the preset again (just test local engine for dev and release, just test local sql for sqllogic, just test local sanitize for tsan, lsan, tysan and llvm-dev)" >&2
        failed=1
    fi

    # Each twin must run in the preset's own flavour, not be skipped by a
    # select on the flavour, //engine:flavor_<name> (target_compatible_with).
    if [ "${#twins[@]}" -gt 0 ]; then
        expression=$(printf ' + %s' "${twins[@]}")
        # shellcheck disable=SC2046  # the configs are words, one a config
        skipped=$("$bazel" cquery $(configs "$preset") "${expression# + }" \
            --output=starlark \
            --starlark:expr='str(target.label) if "IncompatiblePlatformProvider" in providers(target) else ""' \
            2>"$log") || query_failed cquery
        for label in $skipped; do
            echo "$preset: $label is skipped in $preset, where CTest runs its test" >&2
            failed=1
        done
    fi
done

if [ "$failed" -ne 0 ]; then
    echo "parity: Bazel does not run every test CTest runs (above)." >&2
    echo "Fix: give each test named above its Bazel twin, in the flavour CTest runs it in, or list it under not_in_this_part with the part that brings it" >&2
    exit 1
fi
echo "parity: every CTest test of ${presets[*]} has its Bazel twin, run in its flavour"
