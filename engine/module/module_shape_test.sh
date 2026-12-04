#!/bin/sh
# The module's shape (//engine/module:module_shape_test): the one binary
# Bazel links (engine/bazel/module.bzl) is what today's CMake build makes, a
# Mach-O bundle for arm64, built for macOS 27.0 (ADR 0062), loading
# Accelerate, libc++ and libSystem alone, with the entries of DuckDB's
# _duckdb and sqlearn's _native. Nothing of the test builds is in it: no
# function that only SQ_CRASH_TEST_HOOKS or SQ_LINALG_VARIANTS declares
# anywhere in the linker's map, which names the objects the link took, the
# dead-stripped ones too. And the map names an
# object of each group, of the extension and of DuckDB, so the link took
# all of them.
#
#   module_shape_test.sh <llvm-nm> <_duckdb.abi3.so> <_duckdb.map>
#
# The symbols are read by the locked llvm-nm (@sq_locked_llvm//:nm), given
# options Apple's nm and llvm-nm both take.
set -u

nm=$1
module=$2
map=$3
failed=0

fail() {
    printf '%s\n' "$@" >&2
    failed=1
}

kind=$(file -b "$module")
case "$kind" in
    'Mach-O 64-bit bundle arm64')
        echo "$module is a $kind." ;;
    *)
        fail "$module is a $kind, not a Mach-O 64-bit bundle for arm64." \
            "Fix: link it with -bundle in place of -shared (sq_module, engine/bazel/module.bzl)" ;;
esac

minimum=$(otool -l "$module" | sed -n 's/^ *minos //p')
if [ "$minimum" = "27.0" ]; then
    echo "$module is built for macOS $minimum."
else
    fail "$module is built for macOS '${minimum}', not 27.0 (ADR 0062)." \
        "Fix: the toolchain's -mmacosx-version-min (engine/bazel/toolchain/BUILD.bazel) reaches the link"
fi

# The libraries it loads, one a line, without the line naming the file.
loads=$(otool -L "$module" | sed -n 's/^[[:space:]]*\([^ ]*\) (compatibility.*/\1/p' | sort)
wanted=$(printf '%s\n' \
    /System/Library/Frameworks/Accelerate.framework/Versions/A/Accelerate \
    /usr/lib/libSystem.B.dylib \
    /usr/lib/libc++.1.dylib | sort)
if [ "$loads" = "$wanted" ]; then
    echo "$module loads Accelerate, libc++ and libSystem alone."
else
    fail "$module loads:" "$(printf '%s\n' "$loads" | sed 's/^/  /')" \
        "not Accelerate, libc++ and libSystem alone." \
        "Fix: link every library of ours statically (sq_module, engine/bazel/module.bzl)"
fi

exported=$("$nm" -g -U "$module")
for entry in _PyInit__duckdb _PyInit__native; do
    if printf '%s\n' "$exported" | grep -qE " $entry\$"; then
        echo "$module exports $entry."
    else
        fail "$module does not export $entry." \
            "Fix: link duckdb-python's objects and the bindings whole (alwayslink)"
    fi
done

# One function each test build alone declares: crash/handler.hpp's hook
# under SQ_CRASH_TEST_HOOKS, raw/lapack.hpp's variant under
# SQ_LINALG_VARIANTS. Looked for in the map alone: the binary's own symbol
# table could never show them, our symbols being hidden and its local
# symbols dropped (-Wl,-x, engine/bazel/module.bzl), so a search of `nm`'s
# list would pass whatever the link took.
for test_only in fault_in_report syevr_workspace; do
    if grep -qF -- "$test_only" "$map"; then
        fail "$map names $test_only, of a test build:" \
            "$(grep -F -- "$test_only" "$map" | sed 's/^/  /')" \
            "Fix: link the groups' module copies alone (:<group>_module, engine/bazel/group.bzl), which carry no test-only definition"
    else
        echo "$map names no $test_only."
    fi
done

for object in \
    engine/src/core/ \
    engine/src/crash/ \
    engine/src/gram/ \
    engine/src/linalg/ \
    engine/src/raw/ \
    engine/extension/ \
    libduckdb_static.a; do
    if grep -qF -- "$object" "$map"; then
        echo "$map names an object of $object."
    else
        fail "$map names no object of $object." \
            "Fix: give the module its library (//engine/module:_duckdb's deps)"
    fi
done
exit $failed
