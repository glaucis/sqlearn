#!/bin/sh
# The sanitizers' options before the user's (engine/bazel/sanitizer_env.sh):
#
#   sanitizer_env_test.sh <sanitizer_env.sh> <the flavour's expected entries>
#
# Runs the launcher with a stand-in program, printenv, which prints the
# variables it was given: the flavour's options come first and the user's
# after them, so the user's win; with nothing held, the flavour's alone;
# with no entry, nothing changes; a malformed entry is refused. Then the
# flavour's case: SQ_SANITIZER_ENV as this test was given it, from the
# flavour's entries of engine/bazel/flags.bzl's SQ_TEST_ENVIRONMENT, must be
# the entries written in its BUILD file for that flavour, and each must reach
# the program before what the environment held.
set -u

launcher=${1:-}
expected=${2-}
if [ ! -f "$launcher" ]; then
    echo "No launcher to test." >&2
    echo "Fix: sanitizer_env_test.sh <sanitizer_env.sh> <the flavour's entries>" >&2
    exit 2
fi
flavour=${SQ_SANITIZER_ENV-}
failed=0

# Expect "$1" from the launcher's run of printenv <variable> under the
# environment given after it.
check() {
    want=$1
    variable=$2
    shift 2
    got=$(env "$@" /bin/sh "$launcher" printenv "$variable")
    if [ "$got" = "$want" ]; then
        echo "ok: $* -> $variable=$got"
    else
        echo "FAIL: $* -> $variable=$got, not $want" >&2
        failed=1
    fi
}

# The user's options after the flavour's, so the user's win.
check "halt_on_error=1:verbosity=1" TSAN_OPTIONS \
    SQ_SANITIZER_ENV=TSAN_OPTIONS=halt_on_error=1 TSAN_OPTIONS=verbosity=1
# Nothing held: the flavour's alone.
check "halt_on_error=1" TSAN_OPTIONS \
    -u TSAN_OPTIONS SQ_SANITIZER_ENV=TSAN_OPTIONS=halt_on_error=1
# Each entry its own variable, an option with = and : kept whole.
check "detect_leaks=1:log_path=a=b" ASAN_OPTIONS \
    "SQ_SANITIZER_ENV=TSAN_OPTIONS=halt_on_error=1 ASAN_OPTIONS=detect_leaks=1" ASAN_OPTIONS=log_path=a=b
# No entry: nothing changes.
check "verbosity=1" TSAN_OPTIONS -u SQ_SANITIZER_ENV TSAN_OPTIONS=verbosity=1
check "verbosity=1" TSAN_OPTIONS SQ_SANITIZER_ENV= TSAN_OPTIONS=verbosity=1

# SQ_PATH_FIRST goes first on the PATH, a space in it kept; empty, the PATH
# is as it was (MSVC's AddressSanitizer runtime on Windows, flags.bzl).
check "/x y/z:/bin:/usr/bin" PATH SQ_SANITIZER_ENV= "SQ_PATH_FIRST=/x y/z" PATH=/bin:/usr/bin
check "/bin:/usr/bin" PATH SQ_SANITIZER_ENV= SQ_PATH_FIRST= PATH=/bin:/usr/bin

# The program's arguments reach it as they were, a space inside one kept.
got=$(env SQ_SANITIZER_ENV= /bin/sh "$launcher" printf '[%s]' "a b" "*" "")
if [ "$got" = "[a b][*][]" ]; then
    echo "ok: the arguments pass as they were"
else
    echo "FAIL: the arguments reached the program as $got" >&2
    failed=1
fi

# A malformed entry is refused with its Fix: line, the program not run.
for entry in "halt_on_error" "=1" "1X=1" "TSAN_OPTIONS=" "A-B=1"; do
    if out=$(env "SQ_SANITIZER_ENV=$entry" /bin/sh "$launcher" printenv 2>&1); then
        echo "FAIL: the entry \"$entry\" was taken: the program ran" >&2
        failed=1
    elif ! printf '%s\n' "$out" | grep -q "Fix:"; then
        echo "FAIL: the entry \"$entry\" was refused without a Fix: line: $(printf '%s' "$out" | head -n 2)" >&2
        failed=1
    else
        echo "ok: the entry \"$entry\" is refused"
    fi
done

# The flavour's case: this test's own SQ_SANITIZER_ENV, from
# SQ_TEST_ENVIRONMENT, is the BUILD file's entries for the flavour.
if [ "$flavour" = "$expected" ]; then
    echo "ok: the flavour gives \"$flavour\""
else
    echo "FAIL: the flavour gives SQ_SANITIZER_ENV=\"$flavour\", not \"$expected\"." >&2
    echo "Fix: the flavour's entries of SQ_TEST_ENVIRONMENT (engine/bazel/flags.bzl) are CMake's SQ_TEST_ENVIRONMENT (engine/cmake/hardening.cmake)" >&2
    failed=1
fi
for entry in $expected; do
    name=${entry%%=*}
    check "${entry#*=}:user=1" "$name" "SQ_SANITIZER_ENV=$flavour" "$name=user=1"
done

if [ "$failed" -ne 0 ]; then
    echo "sanitizer_env.sh does not put the flavour's options before the user's (above)." >&2
    exit 1
fi
echo "sanitizer_env.sh puts the flavour's options before the user's"
