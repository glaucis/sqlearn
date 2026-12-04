#!/bin/sh
# The wrapper's test (//engine/bazel/toolchain/tests:wrapper_test): the
# wrapper of engine/bazel/toolchain/wrapper.sh, written with a stand-in tool,
# copies a params file that holds the execution root's word into TMPDIR, and
# leaves no copy there however it ends: killed (TERM) while the tool runs, or
# after a tool that fails, whose exit it keeps.
#
#   wrapper_test.sh <wrapper.sh>
set -u

template=$1
failed=0
fail() {
    echo "FAIL: $*" >&2
    failed=1
}

scratch=$(mktemp -d "${TEST_TMPDIR:-/tmp}/wrapper_test.XXXXXX")

# write NAME BODY: the wrapper for a stand-in tool NAME whose script is BODY.
write() {
    printf '#!/bin/sh\n%s\n' "$2" >"$scratch/$1"
    chmod +x "$scratch/$1"
    sed "s|@TOOL@|$scratch/$1|g" "$template" >"$scratch/$1.wrapper"
    chmod +x "$scratch/$1.wrapper"
}

# The params file a long link writes, with the word the wrapper replaces.
printf '%s\n' -o out __BAZEL_EXECUTION_ROOT__/a.o >"$scratch/args.params"

# copies FOLDER: the params copies the wrapper left in FOLDER.
copies() {
    find "$1" -name 'sq_params.*' 2>/dev/null
}

# Killed while the tool runs.
write sleeps 'exec sleep 30'
mkdir "$scratch/killed"
TMPDIR=$scratch/killed "$scratch/sleeps.wrapper" "@$scratch/args.params" &
wrapper=$!
sleep 1
if [ -z "$(copies "$scratch/killed")" ]; then
    fail "the wrapper made no params copy in TMPDIR, so the case tests nothing"
fi
kill -TERM "$wrapper"
wait "$wrapper"
status=$?
left=$(copies "$scratch/killed")
if [ -n "$left" ]; then
    fail "the wrapper, killed by TERM (exit $status), left its params copy: $left"
else
    echo "Killed by TERM (exit $status), the wrapper left no params copy."
fi

# A tool that fails: its exit, and no copy.
write fails 'exit 3'
mkdir "$scratch/failed"
TMPDIR=$scratch/failed "$scratch/fails.wrapper" "@$scratch/args.params"
status=$?
if [ "$status" -ne 3 ]; then
    fail "the wrapper of a tool that exits 3 exited $status"
fi
left=$(copies "$scratch/failed")
if [ -n "$left" ]; then
    fail "the wrapper of a tool that failed left its params copy: $left"
else
    echo "After a tool that exits 3, the wrapper exits $status and left no params copy."
fi
exit $failed
