#!/bin/sh
# Each test program and canary of ours carries its debug information where a
# symbolizer finds it at the test's run (//engine/bazel/tests:report_lines_test;
# finding 1 of part 1's review): on macOS a .dSYM beside the program in the
# runfiles, which the toolchain makes at the link (generate_dsym_file,
# engine/bazel/toolchain/BUILD.bazel), so a sanitizer's report names the
# file and line, not an address (main+0x2dc).
#
#   report_lines_test.sh <dsym|real|elf> <llvm-symbolizer> <llvm-nm> <program> ...
#
# For each program, its main is read by the locked llvm-symbolizer at the
# path the runfiles give: it looks for <program>.dSYM beside that path alone,
# where Xcode's atos may find a .dSYM anywhere through Spotlight's index, so
# a .dSYM left out of the runfiles fails here. `dsym` (macOS) asks for the
# .dSYM beside the runfiles path; `real` (macOS) beside the program's real
# path in bazel-out, where AddressSanitizer's symbolizer looks, as a test
# whose runfiles hold no .dSYM finds it; `elf` (Linux) reads the program's
# own debug lines.
set -u

form=${1:-}
symbolizer=${2:-}
nm=${3:-}
case $form in
dsym | real | elf) ;;
*) form= ;;
esac
if [ -z "$form" ] || [ ! -x "$symbolizer" ] || [ ! -x "$nm" ] || [ "$#" -lt 4 ]; then
    echo "No programs to read." >&2
    echo "Fix: report_lines_test.sh <dsym|real|elf> <llvm-symbolizer> <llvm-nm> <program> ..." >&2
    exit 2
fi
shift 3

failed=0
for program do
    if [ "$form" = real ]; then
        program=$(realpath "$program")
    fi
    name=${program##*/}
    dwarf=$program.dSYM/Contents/Resources/DWARF/$name
    if [ "$form" = elf ]; then
        dwarf=$program
    elif [ ! -f "$dwarf" ]; then
        echo "FAIL: $program has no .dSYM beside it ($dwarf)." >&2
        if [ "$form" = real ]; then
            echo "Fix: keep .bazelrc's --remote_download_regex for .dSYM folders, which fetches a .dSYM beside its program when the link came from the disk cache" >&2
        else
            echo "Fix: give the test the program's dsyms output group as data, and keep generate_dsym_file on (engine/bazel/toolchain/BUILD.bazel)" >&2
        fi
        failed=1
        continue
    fi
    # main is _main in Mach-O, main in ELF.
    address=$("$nm" --defined-only "$program" | awk '$3 == "_main" || $3 == "main" { print $1; exit }')
    if [ -z "$address" ]; then
        echo "FAIL: $program defines no main." >&2
        echo "Fix: name a program to this test, not a library" >&2
        failed=1
        continue
    fi
    # Two lines: the function, then file:line:column.
    where=$("$symbolizer" --obj="$program" "0x$address" | sed -n 2p)
    case $where in
    ??:* | *:0:*)
        echo "FAIL: $program's main is at $where: the symbolizer read no debug lines from $dwarf." >&2
        if [ "$form" != elf ]; then
            echo "Fix: the .dSYM must be the one dsymutil made at the program's link, in the execution root (engine/bazel/toolchain/wrapper.sh)" >&2
        else
            echo "Fix: compile the program with -g, as dev's flags do (engine/bazel/flags.bzl)" >&2
        fi
        failed=1
        ;;
    *)
        echo "$program: main at $where"
        ;;
    esac
done
exit "$failed"
