#!/usr/bin/env bash
# The program's machine type (//engine/bazel/toolchain/probe/windows:machine_test,
# part 8a's ruling 19 and review focus 1): hello.exe, built by MSVC's toolchain,
# is a program of the machine's own processor, never an x64 one run emulated
# on arm64. The PE header's machine field, read with od at the offset the
# e_lfanew field at 0x3C gives, plus 4 (after the "PE\0\0" signature), against
# the processor the registry names (as tools/fetch.sh and `just runner check`
# read it: Git's bash is an emulated x64 program on arm64, so uname is not).
#
#     machine_test.sh <hello.exe>
set -u

program=$1

# number OFFSET SIZE FORMAT: the bytes at OFFSET of the program, as od reads
# them (this machine's order: little-endian on both processors, as PE is).
number() {
    od -An -t "$3" -j "$1" -N "$2" "$program" | tr -d ' \r\n'
}

if [ ! -f "$program" ]; then
    echo "FAIL: $program is not there." >&2
    echo "Fix: give machine_test the program MSVC's toolchain built (its \$(rootpath))" >&2
    exit 1
fi
if [ "$(number 0 2 x1)" != 4d5a ]; then
    echo "FAIL: $program does not start with MZ: it is no Windows program." >&2
    echo "Fix: build the probe with MSVC's toolchain (engine/bazel/toolchain:msvc_on_windows_*)" >&2
    exit 1
fi
header=$(number 60 4 u4)
if [ "$(number "$header" 4 x1)" != 50450000 ]; then
    echo "FAIL: $program has no PE signature at $header, where its e_lfanew points." >&2
    echo "Fix: build the probe with MSVC's toolchain (engine/bazel/toolchain:msvc_on_windows_*)" >&2
    exit 1
fi
machine=$(number $((header + 4)) 2 x2)

root=$(cygpath -u "${SYSTEMROOT:-${SystemRoot:-C:\\Windows}}")
processor=$("$root/System32/reg.exe" query 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' //v PROCESSOR_ARCHITECTURE 2> /dev/null |
    tr -d '\r' | awk '$1 == "PROCESSOR_ARCHITECTURE" { print $3 }')
case $processor in
AMD64) expected=8664 ;;
ARM64) expected=aa64 ;;
*)
    echo "FAIL: the registry names the processor '$processor', which the probe does not know." >&2
    echo "Fix: run it on Windows x64 or arm64, or add the processor's PE machine type here" >&2
    exit 1
    ;;
esac
echo "hello.exe: machine 0x$machine; the registry's processor: $processor (0x$expected)"
if [ "$machine" != "$expected" ]; then
    echo "FAIL: hello.exe is built for machine 0x$machine, this $processor machine's is 0x$expected." >&2
    echo "Fix: run the Bazel of the registry's processor (bash tools/fetch.sh) and vcvarsall.bat for it (@sq_msvc, engine/bazel/toolchain/repos.bzl)" >&2
    exit 1
fi
