#!/usr/bin/env bash
# One SQL test (engine/bazel/sql_test.bzl): DuckDB's sqllogictest runner over
# one file of the extension's tests, as CTest's sqllogic test runs them all
# (engine/sqllogic/CMakeLists.txt).
#
#   sql_test.sh <runner> <test directory> <file>
#
# The runner works in the test directory, where the file's path is read
# (test/sql/<file>), and keeps its scratch files in Bazel's temporary
# folder, never in the source tree nor in the folder compiled into it. A file
# whose `require sqlearn` finds no extension is skipped by default, so
# --require makes that a failure; and a file the runner does not find exits
# 0 with "No tests ran", which fails the test too: a test never passes
# having run nothing.
set -euo pipefail

if [ $# -ne 3 ]; then
    echo "sql_test.sh: wants <runner> <test directory> <file>, given $#." >&2
    echo "Fix: run it through sq_sql_tests (engine/bazel/sql_test.bzl)" >&2
    exit 2
fi
runner=$1
directory=$2
file=$3

# The runner works in the test directory: a sanitizer's symbolizer named by a
# path relative to the runfiles ($(rootpath), sq_launched_test) would lead
# nowhere there, and a report would name an address, not file and line
# ("invalid path to external symbolizer"). Each is made absolute first.
for variable in ASAN_SYMBOLIZER_PATH LSAN_SYMBOLIZER_PATH UBSAN_SYMBOLIZER_PATH \
    TSAN_SYMBOLIZER_PATH TYSAN_SYMBOLIZER_PATH; do
    value=${!variable:-}
    case $value in
    '' | /*) ;;
    *) export "$variable=$PWD/$value" ;;
    esac
done

# Each file tests the extension: one without a line `require sqlearn` would
# not ask the runner for it, and --require would hold it to nothing.
if ! grep -q -x -F "require sqlearn" "$directory/$file"; then
    echo "sql_test.sh: $file has no line \"require sqlearn\"." >&2
    echo "Fix: begin $file with require sqlearn, as every file under $directory/test/sql does" >&2
    exit 1
fi

log=$TEST_TMPDIR/unittest.log
status=0
"$runner" --test-dir "$PWD/$directory" --temp-dir-root "$TEST_TMPDIR/unittest" \
    --require sqlearn "$file" 2>&1 | tee "$log" || status=$?

if [ "$status" -ne 0 ]; then
    echo "sql_test.sh: the runner failed on $file (exit $status, above)." >&2
    exit 1
fi
if grep -q -F "No tests ran" "$log"; then
    echo "sql_test.sh: the runner ran nothing of $file." >&2
    echo "Fix: name a file the runner finds under $directory, as test/sql/<file>.test" >&2
    exit 1
fi
# The runner's own success line, with one assertion at least: a file with
# no statement exits 0 with "assertions: - none -", and one whose every
# statement is skipped (a `require` of an extension not linked) with "All
# tests were skipped"; neither has run anything.
if ! grep -q -E '^All tests passed \([1-9][0-9]* assertions? in [1-9][0-9]* test cases?\)$' "$log"; then
    echo "sql_test.sh: the runner asserted nothing in $file (no line \"All tests passed (N assertions in M test cases)\", above)." >&2
    echo "Fix: give $file a statement or a query the runner checks, and require only extensions the runner links (sqlearn, core_functions)" >&2
    exit 1
fi
