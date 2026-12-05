#!/bin/sh
# The hook's gap check under Bazel (//engine/tests/tysan:tysan_hook_needed),
# the twin of expect_gap.cmake:
#
#   expect_gap.sh <program>
#
# Runs <program>, exception_reuse.cpp built without the hook
# (aligned_alloc_hook.cpp), and passes only while TypeSanitizer fails it with
# its report: the gap the hook closes is still there. The day the program
# passes, TypeSanitizer clears the types of aligned_alloc's memory itself, and
# this check fails so that the hook is deleted, not kept for nothing. A
# failure without the report says nothing about the gap, so it fails too.
set -u

program=${1:-}
if [ ! -x "$program" ]; then
    echo "No program to check." >&2
    echo "Fix: expect_gap.sh <program>" >&2
    exit 2
fi

output=$("$program" 2>&1)
code=$?
printf '%s\n' "$output"
if [ "$code" -eq 0 ]; then
    echo "$program exited 0: TypeSanitizer no longer reports an exception that reuses freed memory, so its runtime hooks aligned_alloc itself." >&2
    echo "Fix: delete the hook (engine/tests/tysan/, its targets and tests in engine/tests/tysan/BUILD.bazel and engine/tests/CMakeLists.txt, SQ_PROGRAM_DEPS in engine/bazel/flags.bzl, and its link in sq_target_flavor, engine/cmake/hardening.cmake)" >&2
    exit 1
fi
if ! printf '%s\n' "$output" | grep -q -F -e "ERROR: TypeSanitizer: type-aliasing-violation"; then
    echo "$program failed ($code) without TypeSanitizer's report: something else failed it, which says nothing about the hook." >&2
    echo "Fix: read its output above; the program must only throw one exception type after another" >&2
    exit 1
fi
echo "$program failed ($code) with TypeSanitizer's report: the gap the hook closes is still there"
