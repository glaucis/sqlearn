#!/bin/sh
# The wrapper's test (//engine/bazel/toolchain/tests:wrapper_test): the
# wrapper of engine/bazel/toolchain/wrapper.sh, written with a stand-in tool,
# copies a params file that holds the execution root's word into TMPDIR, and
# leaves no copy there however it ends: killed (TERM) while the tool runs,
# killed before the tool starts (it then exits 143, the tool never run), or
# after a tool that fails, whose exit it keeps. A link whose environment
# names SQ_DSYM_PATH runs dsymutil on the program after it passes, never
# after it fails, and fails with a Fix: line when its wrapper has none.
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

# write NAME BODY [DSYMUTIL]: the wrapper for a stand-in tool NAME whose
# script is BODY, and DSYMUTIL the dsymutil it runs after a link that asks.
write() {
    printf '#!/bin/sh\n%s\n' "$2" >"$scratch/$1"
    chmod +x "$scratch/$1"
    sed "s|@TOOL@|$scratch/$1|g; s|@DSYMUTIL@|${3:-}|g" "$template" >"$scratch/$1.wrapper"
    chmod +x "$scratch/$1.wrapper"
}

# The params file a long link writes, with the word the wrapper replaces.
printf '%s\n' -o out __BAZEL_EXECUTION_ROOT__/a.o >"$scratch/args.params"

# copies FOLDER: the params copies the wrapper left in FOLDER.
copies() {
    find "$1" -name 'sq_params.*' 2>/dev/null
}

# made FOLDER: wait up to 10 s for the wrapper's params copy in FOLDER (a
# loaded machine is slow to start it); fail when none is made.
made() {
    tries=0
    while [ -z "$(copies "$1")" ]; do
        tries=$((tries + 1))
        if [ "$tries" -gt 100 ]; then
            return 1
        fi
        sleep 0.1
    done
}

# Killed while the tool runs.
write sleeps 'exec sleep 30'
mkdir "$scratch/killed"
TMPDIR=$scratch/killed "$scratch/sleeps.wrapper" "@$scratch/args.params" &
wrapper=$!
if ! made "$scratch/killed"; then
    fail "the wrapper made no params copy in TMPDIR in 10 s, so the case tests nothing"
fi
# The copy is made before the tool starts: give the tool a moment to start.
sleep 1
kill -TERM "$wrapper"
wait "$wrapper"
status=$?
left=$(copies "$scratch/killed")
if [ -n "$left" ]; then
    fail "the wrapper, killed by TERM (exit $status), left its params copy: $left"
else
    echo "Killed by TERM (exit $status), the wrapper left no params copy."
fi

# Killed before the tool starts: a params file long enough that the
# wrapper is still copying it (seconds) when TERM comes. It exits 143, with
# no copy left, and never starts the tool, which would leave its mark.
write marks "touch '$scratch/started'"
i=0
while [ $i -lt 2000 ]; do
    printf '__BAZEL_EXECUTION_ROOT__/unit_%s.o\n' "$i"
    i=$((i + 1))
done >"$scratch/long.params"
mkdir "$scratch/early"
TMPDIR=$scratch/early "$scratch/marks.wrapper" "@$scratch/long.params" &
wrapper=$!
if ! made "$scratch/early"; then
    fail "the wrapper made no params copy in TMPDIR in 10 s, so the case tests nothing"
fi
kill -TERM "$wrapper"
wait "$wrapper"
status=$?
left=$(copies "$scratch/early")
if [ -e "$scratch/started" ]; then
    fail "the wrapper, killed by TERM before the tool started, started it (exit $status)"
elif [ "$status" -ne 143 ]; then
    fail "the wrapper, killed by TERM before the tool started, exited $status, not 143"
elif [ -n "$left" ]; then
    fail "the wrapper, killed by TERM before the tool started, left its params copy: $left"
else
    echo "Killed by TERM before the tool started, the wrapper exits 143, the tool not run, no copy left."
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

# A link that asks for a .dSYM: dsymutil, a stand-in that writes down its
# arguments, run on the program beside it once the link passed.
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >"%s/dsymutil.ran"\n' "$scratch" >"$scratch/dsymutil"
chmod +x "$scratch/dsymutil"
write links 'exit 0' "$scratch/dsymutil"
SQ_DSYM_PATH=$scratch/prog.dSYM "$scratch/links.wrapper" -o "$scratch/prog"
status=$?
ran=$(cat "$scratch/dsymutil.ran" 2>/dev/null)
if [ "$status" -ne 0 ] || [ "$ran" != "-o $scratch/prog.dSYM $scratch/prog" ]; then
    fail "a passing link that asks for a .dSYM exited $status and ran dsymutil with \"$ran\", not \"-o $scratch/prog.dSYM $scratch/prog\""
else
    echo "A passing link that asks for a .dSYM ran dsymutil on the program."
fi
rm -f "$scratch/dsymutil.ran"
"$scratch/links.wrapper" -o "$scratch/prog"
if [ -e "$scratch/dsymutil.ran" ]; then
    fail "a link that asks for no .dSYM ran dsymutil"
else
    echo "A link that asks for no .dSYM ran no dsymutil."
fi
write fails_link 'exit 3' "$scratch/dsymutil"
SQ_DSYM_PATH=$scratch/prog.dSYM "$scratch/fails_link.wrapper" -o "$scratch/prog"
status=$?
if [ "$status" -ne 3 ] || [ -e "$scratch/dsymutil.ran" ]; then
    fail "a failed link that asks for a .dSYM exited $status (not 3) or ran dsymutil"
else
    echo "A failed link that asks for a .dSYM exits 3 and runs no dsymutil."
fi
write links_alone 'exit 0'
said=$(SQ_DSYM_PATH=$scratch/prog.dSYM "$scratch/links_alone.wrapper" -o "$scratch/prog" 2>&1)
status=$?
case $said in
*"Fix: "*) named=yes ;;
*) named=no ;;
esac
if [ "$status" -eq 0 ] || [ "$named" = no ]; then
    fail "a link that asks for a .dSYM, its wrapper with no dsymutil, exited $status with \"$said\""
else
    echo "A link that asks for a .dSYM, its wrapper with no dsymutil, fails with a Fix: line."
fi
exit $failed
