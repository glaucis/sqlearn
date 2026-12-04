#!/bin/sh
# The module on Linux (//engine/module:module_linux_test): the one binary
# Bazel links (engine/bazel/module.bzl) holds libstdc++ and libgcc inside
# it (ADR 0085), so a user's machine needs neither, and keeps them, and
# OpenBLAS, to itself. tests/engine/test_build.py's two Linux rows, as they
# are, read by the locked LLVM's readers:
#
# - its dynamic section needs libc.so and no libstdc++, libgcc_s or libc++,
#   and names no folder of this checkout's tools (tools/.pixi);
# - its defined dynamic symbols hold PyInit__duckdb and none of the C++
#   runtime's (seen from outside, its libstdc++ could take the place of
#   another module's), nor any of OpenBLAS's.
#
#   module_linux_test.sh <_duckdb.abi3.so> <llvm-readelf> <llvm-nm>
set -u

module=$1
readelf=$2
nm=$3
failed=0

fail() {
    printf '%s\n' "$@" >&2
    failed=1
}

if ! dynamic=$("$readelf" -d "$module"); then
    echo "$readelf -d could not read $module." >&2
    exit 1
fi
# The record, for setting it beside today's module: its size in bytes and
# its dynamic section.
echo "$module is $(wc -c < "$module" | tr -d ' ') bytes; its dynamic section:"
printf '%s\n' "$dynamic" | sed 's/^/  /'

needed=$(printf '%s\n' "$dynamic" | sed -n 's/.*(NEEDED).*\[\(.*\)\].*/\1/p')
if printf '%s\n' "$needed" | grep -q '^libc\.so'; then
    echo "$module needs libc.so."
else
    fail "$module needs no libc.so:" "$(printf '%s\n' "$dynamic" | sed 's/^/  /')" \
        "Fix: link it as a shared object of glibc (sq_module, engine/bazel/module.bzl)"
fi

runtime_needed=$(printf '%s\n' "$needed" | grep -E '^lib(stdc\+\+|gcc_s|c\+\+)' || true)
if [ -z "$runtime_needed" ]; then
    echo "$module needs no libstdc++, libgcc_s or libc++."
else
    fail "$module needs the C++ runtime from the system:" \
        "$(printf '%s\n' "$runtime_needed" | sed 's/^/  NEEDED /')" \
        "Fix: link it with -static-libstdc++ and -static-libgcc (_linux_options, engine/bazel/module.bzl)"
fi

if printf '%s\n' "$dynamic" | grep -qF 'tools/.pixi'; then
    fail "$module's dynamic section names this checkout's tools:" \
        "$(printf '%s\n' "$dynamic" | grep -F 'tools/.pixi' | sed 's/^/  /')" \
        "Fix: turn the toolchain's run path off on its link (sq_standard_library_run_path, _UNSUPPORTED_ON_LINUX in engine/bazel/module.bzl)"
else
    echo "$module's dynamic section names no tools/.pixi."
fi

if ! defined=$("$nm" -D --defined-only "$module"); then
    echo "$nm -D --defined-only could not read $module." >&2
    exit 1
fi
# The last field of each line, its symbol version (@...) cut.
names=$(printf '%s\n' "$defined" | awk 'NF { print $NF }' | sed 's/@.*//' | sort -u)
echo "$module defines $(printf '%s\n' "$names" | grep -c .) dynamic symbols."
printf '%s\n' "$names" | sed 's/^/  defined: /'

if printf '%s\n' "$names" | grep -qx 'PyInit__duckdb'; then
    echo "$module exports PyInit__duckdb."
else
    fail "$module does not export PyInit__duckdb." \
        "Fix: link duckdb-python's objects whole (alwayslink)"
fi

runtime=$(printf '%s\n' "$names" | grep -E '^(__cxa_|__gxx_|_Unwind_|_ZNSt6locale|_ZNSt8ios_baseC|_ZSt4cout)' || true)
if [ -z "$runtime" ]; then
    echo "$module exports nothing of the C++ runtime."
else
    fail "$module exports the C++ runtime's symbols:" \
        "$(printf '%s\n' "$runtime" | head -20 | sed 's/^/  /')" \
        "Fix: link it with -Wl,--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a (_linux_options, engine/bazel/module.bzl)"
fi

blas=$(printf '%s\n' "$names" | grep -E '^(cblas_|dgemm_|openblas_)' || true)
if [ -z "$blas" ]; then
    echo "$module exports nothing of OpenBLAS's."
else
    fail "$module exports OpenBLAS's symbols:" \
        "$(printf '%s\n' "$blas" | head -20 | sed 's/^/  /')" \
        "Fix: link it with -Wl,--exclude-libs,libopenblas.a (_linux_options, engine/bazel/module.bzl)"
fi
exit $failed
