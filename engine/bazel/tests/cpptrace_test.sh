#!/bin/sh
# The cpptrace test (//engine/bazel/tests:cpptrace_test): Bazel's form of
# engine/cmake/cpptrace.cmake's guard. cpptrace's archive calls none of
# libdwarf (LGPL-2.1, never in what ships, ADR 0066) or zstd, and takes its
# symbols through dladdr and, on macOS, its stack through the system's
# libunwind, the back-ends that file chooses.
#
#   cpptrace_test.sh <llvm-nm> <the files of @cpptrace>...
#
# The symbols are read by the locked llvm-nm (@sq_locked_llvm//:nm), which
# reads Mach-O and ELF alike.
set -u

nm=$1
shift

archive=
for file do
    case $file in
    */libcpptrace.a) archive=$file ;;
    esac
done
if [ -z "$archive" ]; then
    echo "No libcpptrace.a among $*." >&2
    echo "Fix: give the test @cpptrace's files, as \$(rootpaths @cpptrace)" >&2
    exit 1
fi

symbols=$("$nm" "$archive" 2>/dev/null)
failed=0
foreign=$(printf '%s\n' "$symbols" | grep -E ' [TtUu] _?(dwarf_|ZSTD_)' | sort -u | head -5)
if [ -n "$foreign" ]; then
    echo "$archive defines or calls libdwarf's or zstd's code:" >&2
    printf '%s\n' "$foreign" | sed 's/^/  /' >&2
    echo "Fix: keep CPPTRACE_GET_SYMBOLS_WITH_LIBDL, never _WITH_LIBDWARF, in engine/bazel/third_party/cpptrace.BUILD" >&2
    failed=1
fi
want=dladdr
if [ "$(uname -s)" = Darwin ]; then
    want="$want unw_init_local"
fi
for name in $want; do
    if ! printf '%s\n' "$symbols" | grep -qE " U _?$name\$"; then
        echo "$archive does not call $name: not the back-end engine/cmake/cpptrace.cmake chooses." >&2
        echo "Fix: see the local_defines of engine/bazel/third_party/cpptrace.BUILD" >&2
        failed=1
    fi
done
[ $failed = 0 ] && echo "$archive calls $want, and nothing of libdwarf or zstd."
exit $failed
