#!/bin/sh
# conda's settings file (//engine/bazel/toolchain/probe:conda_config_test,
# Linux alone): the locked Clang reads a settings file on Linux, which gives
# it the lock's glibc 2.28 sysroot and its linker, as the CMake build has it
# (ADR 0085). No flag comes from anywhere but engine/bazel/flags.bzl
# (docs/specs/bazel.md, §6.2), so this test runs the wrapped clang++ with -###
# on a compile and on a link, with the file and without it
# (--no-default-config), prints both lines of each, and fails, naming each,
# on any argument the file adds outside ALLOWED below, and on any -O, -f, -D,
# -W, -m or -std the file adds.
#
#   conda_config_test.sh <the wrapped clang++> <the lock's sysroot>
#
# ALLOWED, what the file may add (an item is an option and its value):
#   --sysroot=*                     the sysroot, as the linker is given it
#   -isysroot <the sysroot>         the same, as the compiler is given it
#   -internal-isystem <the sysroot>/*, -internal-externc-isystem <the
#                                   sysroot>/*: the sysroot's header folders
#   -L<the sysroot>/*, <the sysroot>/*: its libraries and start files
#   -fuse-ld=*, --ld-path=*, and another linker program on the link line:
#                                   the linker the file chooses
# Anything else is a failure: a wider list is a ruling, not a fix.
set -u

clangxx=$1
sysroot=$2
# A runfiles path is relative to where the test starts; the runs below are
# in a scratch folder (run 47431053750 found clang++ "not found" there).
case $clangxx in
/*) ;;
*) clangxx=$PWD/$clangxx ;;
esac
failed=0
fail() {
    printf 'FAIL: %s\n' "$@" >&2
    failed=1
}

if [ ! -x "$clangxx" ]; then
    fail "no clang++ to run at $clangxx"
    exit 1
fi
if [ -z "$sysroot" ] || [ ! -d "$sysroot" ]; then
    fail "the lock's sysroot is not at '$sysroot'" \
        "Fix: bash tools/fetch.sh, then see SYSROOT in @sq_locked_llvm//:defs.bzl (engine/bazel/toolchain/repos.bzl)"
    exit 1
fi

scratch=$(mktemp -d "${TEST_TMPDIR:-/tmp}/conda_config_test.XXXXXX")
cd "$scratch" || exit 1
printf 'int main() { return 0; }\n' >x.cpp
# The driver checks that a link's input exists, and reads nothing of it.
: >x.o

# items NAME ARGUMENTS...: the last command clang++ -### prints for
# ARGUMENTS, into NAME.line as printed and NAME.items one item a line: its
# program, then each option, joined to its value when the value is a word of
# its own.
items() {
    name=$1
    shift
    if ! "$clangxx" -### "$@" >"$name.out" 2>&1; then
        fail "$clangxx -### $* failed:" "$(cat "$name.out")"
        : >"$name.line"
        : >"$name.items"
        return
    fi
    grep '^ "' "$name.out" | tail -1 >"$name.line"
    xargs -n 1 printf '%s\n' <"$name.line" | awk '
        BEGIN {
            split("-isysroot -internal-isystem -internal-externc-isystem " \
                "-isystem -idirafter -iquote -I -L -resource-dir " \
                "-dynamic-linker -o -main-file-name -triple -target-cpu " \
                "-target-feature -target-abi -mrelocation-model -pic-level " \
                "-x -mllvm -m -z -plugin -plugin-opt", list, " ")
            for (i in list) takes[list[i]] = 1
        }
        held != "" { print held " " $0; held = ""; next }
        NR > 1 && ($0 in takes) { held = $0; next }
        { print }
        END { if (held != "") print held }
    ' >"$name.items"
}

# check KIND ARGUMENTS...: the items the file adds to KIND's line.
check() {
    kind=$1
    shift
    items "$kind.config" "$@"
    items "$kind.plain" --no-default-config "$@"
    echo "The $kind line, with conda's settings file:"
    sed 's/^/  /' "$kind.config.line"
    grep '^Configuration file' "$kind.config.out" | sed 's/^/  /'
    echo "The $kind line, with --no-default-config:"
    sed 's/^/  /' "$kind.plain.line"
    program=$(head -1 "$kind.config.items")
    plain_program=$(head -1 "$kind.plain.items")
    if [ "$program" != "$plain_program" ]; then
        case $kind:$(basename "$program") in
        link:ld | link:ld.* | link:*-ld | link:*-ld.* | link:lld | link:ld64.lld)
            echo "  allowed: the linker the file chooses, $program" ;;
        *)
            fail "the file runs $program on the $kind line, not $plain_program" ;;
        esac
    fi
    tail -n +2 "$kind.plain.items" >"$kind.plain.rest"
    tail -n +2 "$kind.config.items" | grep -vxF -f "$kind.plain.rest" >"$kind.added"
    while IFS= read -r item; do
        case $item in
        --sysroot=* | "-isysroot $sysroot" | \
            "-internal-isystem $sysroot"/* | "-internal-externc-isystem $sysroot"/* | \
            "-L$sysroot"/* | "$sysroot"/* | \
            -fuse-ld=* | --ld-path=*)
            echo "  allowed: $item" ;;
        -O* | -f* | -D* | -W* | -m* | -std=*)
            fail "conda's settings file adds the flag '$item' to the $kind line" \
                "Fix: a flag comes from engine/bazel/flags.bzl alone: lock a Clang package whose settings file adds none, or give the toolchain --no-default-config (a ruling: ADR 0085)" ;;
        *)
            fail "conda's settings file adds '$item' to the $kind line, outside ALLOWED" \
                "Fix: find what adds it in the settings file Configuration file names; widening ALLOWED is a ruling" ;;
        esac
    done <"$kind.added"
}

check compile -c x.cpp -o x.cpp.o
check link x.o -o x

[ "$failed" = 0 ] && echo "conda's settings file adds nothing outside ALLOWED."
exit "$failed"
