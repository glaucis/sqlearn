#!/bin/sh
# The site's refusal (//engine/bazel:site_version_line_test): site.bzl's
# command stops, with a Fix: line and before it copies anything, when the
# line duckdb/_version.py reads its version with occurs other than once,
# as when duckdb-python changes it upstream. Stand-ins for every input; a
# file holding the line once goes on, past the check, to its copies.
#
#   site_version_line_test.sh <site_command.sh>
set -u

command=$1
failed=0
fail() {
    echo "FAIL: $*" >&2
    failed=1
}

scratch=$(mktemp -d "${TEST_TMPDIR:-/tmp}/site_version_line_test.XXXXXX")
line='__version__ = "the version line"'
cat >"$scratch/pins.cmake" <<'PINS'
set(SQ_DUCKDB_TAG "v2.0.1")
set(SQ_DUCKDB_COMMIT "abc")
set(SQ_DUCKDB_PYTHON_COMMIT "def")
PINS
echo module >"$scratch/module.so"
echo metadata >"$scratch/METADATA"
: >"$scratch/copies"

# run NAME TEXT: the command over a _version.py holding TEXT; its stderr in
# NAME.err, its exit printed.
run() {
    printf '%s' "$2" >"$scratch/$1.py"
    sh "$command" "$scratch/$1-site" "$scratch/module.so" "$scratch/pins.cmake" \
        "$scratch/$1.py" "$line" 1.2.3 "$scratch/copies" "$scratch/METADATA" \
        2>"$scratch/$1.err" >/dev/null
    echo $?
}

for case in missing doubled; do
    case $case in
    missing) text="other = 1
" ;;
    doubled) text="$line
$line
" ;;
    esac
    status=$(run "$case" "$text")
    if [ "$status" -eq 0 ] || ! grep -q "changed upstream" "$scratch/$case.err" ||
        ! grep -q '^Fix: ' "$scratch/$case.err" || [ -e "$scratch/$case-site" ]; then
        fail "a version line $case: exit $status, $(cat "$scratch/$case.err")"
    else
        echo "A version line $case is refused with a Fix: line."
    fi
done

status=$(run once "$line
")
if [ "$status" -ne 0 ] ||
    ! grep -qx '__version__: str = "2.0.1"' "$scratch/once-site/duckdb/_version.py"; then
    fail "the line once: exit $status, $(cat "$scratch/once.err")"
else
    echo "The line once is substituted."
fi
exit "$failed"
