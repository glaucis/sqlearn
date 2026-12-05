#!/bin/sh
# macOS's leak check of one release test program (sq_leaks_test,
# engine/bazel/leaks.bzl), as just/slow.just's _leaks-run:
#
#   leaks_test.sh <program> <args...>
#
# The program runs alone first: leaks' exit says whether it found a leak,
# not whether the tests passed. Then /usr/bin/leaks --atExit runs it again
# and reads its heap as it exits; a leak fails the test with leaks' report.
set -u

if [ "$#" -lt 1 ]; then
    echo "leaks_test.sh: no program to check." >&2
    echo "Fix: leaks_test.sh <program> <args...>" >&2
    exit 2
fi
program=$1
shift
name=$(basename "$program")

code=0
"$program" "$@" || code=$?
if [ "$code" -eq 0 ]; then
    /usr/bin/leaks --atExit -- "$program" "$@" || code=$?
    what="leaked, or leaks could not read it (its report above)"
else
    what="failed its tests, so leaks did not run"
fi
if [ "$code" -ne 0 ]; then
    echo "leaks: $name $what (exit $code)" >&2
    echo "Fix: the failing tests, or free what the report names (RAII, ADR 0065), then tools/bin/bazel test --config=release --test_tag_filters= //engine/src/..." >&2
    exit 1
fi
echo "leaks: $name passed alone and leaked nothing"
