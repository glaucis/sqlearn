#!/bin/sh
# The sanitizers' options before the user's (docs/specs/bazel.md, §6.3), the
# twin of CMake's sq_test_environment (engine/cmake/hardening.cmake):
#
#   SQ_SANITIZER_ENV='NAME=options ...' sanitizer_env.sh <program> <args...>
#
# For each NAME=options of SQ_SANITIZER_ENV (one a word, set by the test
# from its flavour's entries of engine/bazel/flags.bzl's SQ_TEST_ENVIRONMENT),
# exports NAME=options:<what NAME held>, or NAME=options when it held
# nothing, then runs <program> with <args> in its place. The sanitizers read
# their options left to right, so the flavour's come first and the user's
# (a --test_env=TSAN_OPTIONS=... of the command) win. With SQ_SANITIZER_ENV
# empty or unset it changes nothing. SQ_PATH_FIRST, when set, is a folder
# put first on the PATH. Every test program and canary of ours runs through
# it (sq_launched_test, engine/bazel/compile_test.bzl).
set -eu

if [ "$#" -lt 1 ]; then
    echo "sanitizer_env.sh: no program to run." >&2
    echo "Fix: sanitizer_env.sh <program> <args...>" >&2
    exit 2
fi

# The entries are words: no option of a sanitizer holds a space, and no
# word is a pattern to expand.
set -f
for entry in ${SQ_SANITIZER_ENV:-}; do
    name=${entry%%=*}
    options=${entry#*=}
    case $name in
        "" | [0-9]* | *[!A-Za-z0-9_]*) name="" ;;
    esac
    if [ -z "$name" ] || [ "$name" = "$entry" ] || [ -z "$options" ]; then
        echo "sanitizer_env.sh: SQ_SANITIZER_ENV has the entry \"$entry\", which is not NAME=options." >&2
        echo "Fix: write each entry as a variable's name, then =, then its options (TSAN_OPTIONS=halt_on_error=1), in engine/bazel/flags.bzl's SQ_TEST_ENVIRONMENT" >&2
        exit 2
    fi
    # The name is checked above: letters, digits and underscores alone.
    eval "held=\${$name:-}"
    if [ -n "$held" ]; then
        export "$name=$options:$held"
    else
        export "$name=$options"
    fi
done
set +f

# A folder put first on the PATH, SQ_PATH_FIRST, a variable of the test's
# own: on Windows the folder of MSVC's AddressSanitizer runtime, which dev's
# programs load (flags.bzl's SQ_TEST_ENVIRONMENT). Empty or unset, nothing.
if [ -n "${SQ_PATH_FIRST:-}" ]; then
    PATH="$SQ_PATH_FIRST:$PATH"
    export PATH
fi

exec "$@"
