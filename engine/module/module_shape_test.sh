#!/bin/sh
# The module's shape on macOS (//engine/module:module_shape_test): the one
# binary Bazel links (engine/bazel/module.bzl) is what today's CMake build
# makes, a Mach-O bundle for arm64, built for macOS 27.0 (ADR 0062), loading
# Accelerate, libc++ and libSystem alone, with the entries of DuckDB's
# _duckdb and sqlearn's _native. What the linker's map names is
# module_map_test's, on every place.
#
#   module_shape_test.sh <llvm-nm> <_duckdb.abi3.so>
#
# The symbols are read by the locked llvm-nm (@sq_locked_llvm//:nm), given
# options Apple's nm and llvm-nm both take.
set -u

nm=$1
module=$2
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

exit $failed
