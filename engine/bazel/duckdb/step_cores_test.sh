#!/bin/sh
# The step's count of the cores (//engine/bazel/duckdb:step_cores_test):
# step.sh counts them itself (getconf _NPROCESSORS_ONLN; on Windows Git's
# nproc, part 8b's task 8), and stops with a Fix: line when the counter
# fails, prints nothing or prints no number, never handing Ninja a -j it
# cannot read. A stand-in counter comes first on the PATH; a count that is a
# number passes the check (step.sh then stops later, at its first argument
# not given, the ccache store).
#
#   step_cores_test.sh <step.sh>
set -u

step=$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")
failed=0
fail() {
    echo "FAIL: $*" >&2
    failed=1
}

scratch=$(mktemp -d "${TEST_TMPDIR:-/tmp}/step_cores_test.XXXXXX")

# The counter step.sh runs on this system. On Windows the scratch folder is
# given Git's spelling, /c/..., since C:/... would split the PATH at its colon.
case $(uname -s) in
MINGW* | MSYS*)
    counter=nproc
    scratch=$(cygpath -u "$scratch")
    ;;
*) counter=getconf ;;
esac

# run NAME BODY: step.sh with a counter whose script is BODY; its stderr in
# NAME.err, its exit printed.
run() {
    mkdir -p "$scratch/$1"
    printf '#!/bin/sh\n%s\n' "$2" >"$scratch/$1/$counter"
    chmod +x "$scratch/$1/$counter"
    (cd "$scratch" && PATH=$scratch/$1:/usr/bin:/bin sh "$step" 2>"$scratch/$1.err" >/dev/null)
    echo $?
}

for case in "fails:exit 1" "prints nothing:exit 0" "prints no number:echo many"; do
    name=${case%%:*}
    status=$(run "$(echo "$name" | tr ' ' _)" "${case#*:}")
    err=$scratch/$(echo "$name" | tr ' ' _).err
    if [ "$status" -eq 0 ] || ! grep -q "cores could not be counted" "$err" ||
        ! grep -q '^Fix: ' "$err"; then
        fail "step.sh, its $counter one that $name, exited $status: $(cat "$err")"
    else
        echo "A $counter that $name stops step.sh with a Fix: line."
    fi
done

run counts 'echo 8' >/dev/null
if grep -q "cores could not be counted" "$scratch/counts.err" ||
    ! grep -q "store" "$scratch/counts.err"; then
    fail "step.sh did not take a count of 8 and go on to its store: $(cat "$scratch/counts.err")"
else
    echo "A count of 8 passes the check."
fi
exit "$failed"
