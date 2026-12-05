#!/bin/sh
# A canary's check under Bazel (sq_canary, engine/bazel/compile_test.bzl),
# the twin of expect_finding.cmake:
#
#   REPORT=<the sanitizer's report> [WHERE=<the fault's file>:] expect_finding.sh <program>
#
# Runs <program>, a canary with the one fault its sanitizer finds, and passes
# only when the program failed (a non-zero exit, or a signal) and its output
# holds REPORT. A bare non-zero exit would also pass a program that crashed
# for another reason, and the report alone a sanitizer that let the program
# succeed; so both are asked for. WHERE, when given, must be in the output
# too: the report names the fault's file and line (asan.cpp:12), not only an
# address in the program (main+0x2dc), which a report that found no debug
# information gives.
set -u

program=${1:-}
if [ -z "${REPORT:-}" ] || [ ! -x "$program" ]; then
    echo "No canary to check." >&2
    echo "Fix: REPORT=<the sanitizer's report> expect_finding.sh <program>" >&2
    exit 2
fi

output=$("$program" 2>&1)
code=$?
printf '%s\n' "$output"
if [ "$code" -eq 0 ]; then
    echo "$program exited 0: its sanitizer did not fail it." >&2
    echo "Fix: build it in a flavour with its sanitizer (--config=dev), and keep -fno-sanitize-recover=all (engine/bazel/flags.bzl)" >&2
    exit 1
fi
if ! printf '%s\n' "$output" | grep -q -F -e "$REPORT"; then
    echo "$program failed ($code) without the report \"$REPORT\": something else failed it, not its sanitizer." >&2
    echo "Fix: read its output above; the canary must hold its one fault and no other" >&2
    exit 1
fi
if [ -n "${WHERE:-}" ] && ! printf '%s\n' "$output" | grep -q -F -e "$WHERE"; then
    echo "$program failed ($code) with the report \"$REPORT\", but the report names no \"$WHERE\": the sanitizer found no debug information for the program." >&2
    echo "Fix: on macOS the program's .dSYM must be beside it in its runfiles, and the sanitizer's symbolizer declared (engine/bazel/compile_test.bzl, sq_canary)" >&2
    exit 1
fi
echo "$program failed ($code) with its sanitizer's report: $REPORT${WHERE:+, at $WHERE}"
