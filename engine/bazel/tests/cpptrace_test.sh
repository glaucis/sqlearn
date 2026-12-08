#!/bin/sh
# The cpptrace test (//engine/bazel/tests:cpptrace_test): Bazel's form of
# CMake's cpptrace guard. cpptrace's archive calls none of libdwarf
# (LGPL-2.1, never in what ships, ADR 0066) or zstd, and takes its symbols
# and stack through the back-ends engine/bazel/third_party/cpptrace.BUILD
# chooses: dladdr and, on
# macOS, the system's libunwind; on Windows dbghelp's SymInitialize and the
# Windows API's RtlCaptureStackBackTrace.
#
#   cpptrace_test.sh <llvm-nm, or - on Windows> <the files of @cpptrace>...
#
# The symbols are read by the locked llvm-nm (@sq_locked_llvm//:nm), which
# reads Mach-O and ELF alike. On Windows, where the archive is MSVC's
# (cpptrace.lib) and no llvm-nm is locked, its names are read from the
# archive itself: each external symbol's name is held whole, between two
# NUL bytes, in its string tables, so a C name (none of them mangled) is a
# line of its own once each NUL is a line's end.
set -u

nm=$1
shift

archive=
for file do
    case $file in
    */libcpptrace.a | */cpptrace.lib) archive=$file ;;
    esac
done
if [ -z "$archive" ]; then
    echo "No libcpptrace.a or cpptrace.lib among $*." >&2
    echo "Fix: give the test @cpptrace's files, as \$(rootpaths @cpptrace)" >&2
    exit 1
fi

case $archive in
*.lib)
    # MSVC's: a name an object calls through a DLL is __imp_<name>.
    names=$(tr '\000' '\n' < "$archive" | sed -n 's/^\(__imp_\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)$/\2/p' | sort -u)
    symbols=$(printf '%s\n' "$names" | sed 's/^/ U /')
    want="SymInitialize RtlCaptureStackBackTrace"
    ;;
*)
    symbols=$("$nm" "$archive" 2>/dev/null)
    want=dladdr
    if [ "$(uname -s)" = Darwin ]; then
        want="$want unw_init_local"
    fi
    ;;
esac

failed=0
foreign=$(printf '%s\n' "$symbols" | grep -E ' [TtUu] _?(dwarf_|ZSTD_)' | sort -u | head -5)
if [ -n "$foreign" ]; then
    echo "$archive defines or calls libdwarf's or zstd's code:" >&2
    printf '%s\n' "$foreign" | sed 's/^/  /' >&2
    echo "Fix: keep CPPTRACE_GET_SYMBOLS_WITH_LIBDL (DBGHELP on Windows), never _WITH_LIBDWARF, in engine/bazel/third_party/cpptrace.BUILD" >&2
    failed=1
fi
for name in $want; do
    if ! printf '%s\n' "$symbols" | grep -qE " U _?$name\$"; then
        echo "$archive does not call $name: not the back-end cpptrace.BUILD chooses." >&2
        echo "Fix: see the local_defines of engine/bazel/third_party/cpptrace.BUILD" >&2
        failed=1
    fi
done
[ $failed = 0 ] && echo "$archive calls $want, and nothing of libdwarf or zstd."
exit $failed
