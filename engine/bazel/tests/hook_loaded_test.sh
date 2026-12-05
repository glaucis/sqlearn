#!/bin/sh
# Every program of the tysan flavour loads TypeSanitizer's hook for
# aligned_alloc but the one built without it
# (//engine/bazel/tests:hook_loaded_test; SQ_PROGRAM_DEPS,
# engine/bazel/flags.bzl):
#
#   hook_loaded_test.sh <llvm-objdump> <the hook's file name> <unhooked> <program>...
#
# Reads each program's libraries (llvm-objdump --macho --dylibs-used): each
# <program> must name the hook, the unhooked one must not, so a program that
# lost the hook, or the one meant to show the gap with it, fails here, not by
# a false TypeSanitizer report one run in six (#87).
set -u

objdump=${1:-}
hook=${2:-}
unhooked=${3:-}
if [ ! -x "$objdump" ] || [ -z "$hook" ] || [ ! -f "$unhooked" ] || [ "$#" -lt 4 ]; then
    echo "No programs to read." >&2
    echo "Fix: hook_loaded_test.sh <llvm-objdump> <the hook's file name> <unhooked> <program>..." >&2
    exit 2
fi
shift 3

# Whether a program names the hook among the libraries it loads.
loads_hook() {
    if ! libraries=$("$objdump" --macho --dylibs-used "$1" 2>&1); then
        echo "FAIL: $objdump could not read $1: $libraries" >&2
        return 2
    fi
    printf '%s\n' "$libraries" | grep -q -F -e "$hook"
}

failed=0
for program in "$@"; do
    loads_hook "$program"
    case $? in
        0) echo "ok: $program loads $hook" ;;
        1)
            echo "FAIL: $program does not load $hook: TypeSanitizer may report a thrown exception's reused memory, which is no fault (#87)." >&2
            echo "Fix: link it with SQ_PROGRAM_DEPS (engine/bazel/flags.bzl), as every program of ours" >&2
            failed=1
            ;;
        *) failed=1 ;;
    esac
done
loads_hook "$unhooked"
case $? in
    0)
        echo "FAIL: $unhooked loads $hook: it is the one program meant to show the gap without it." >&2
        echo "Fix: give it no SQ_PROGRAM_DEPS (engine/tests/tysan/BUILD.bazel)" >&2
        failed=1
        ;;
    1) echo "ok: $unhooked does not load $hook" ;;
    *) failed=1 ;;
esac
if [ "$failed" -ne 0 ]; then
    exit 1
fi
echo "every program of the tysan flavour loads $hook, but $unhooked"
