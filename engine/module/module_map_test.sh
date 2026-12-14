#!/bin/sh
# The module's linker map (//engine/module:module_map_test), on every place:
# Apple's ld map on macOS (-Wl,-map), the linker's -Map on Linux
# (engine/bazel/module.bzl). Nothing of the test builds is in it: no function
# that only SQ_CRASH_TEST_HOOKS or SQ_LINALG_VARIANTS declares, and nothing
# of Boost.Multiprecision, anywhere in the map, which names the objects the
# link took (on macOS the dead-stripped ones too; on Linux the sections
# --gc-sections kept, so there the analysis test module_copies_test, that
# only the module copies are linked, is the stronger half). And the map names an object of each group, of the
# extension and of DuckDB, so the link took all of them: both maps name an
# archive's member by the archive's path. DuckDB is the one Bazel builds
# (@duckdb_python//:duckdb_core, engine/bazel/third_party/duckdb_targets.bzl),
# and no archive of DuckDB's CMake step's is in the map: two DuckDBs, or two
# zstds, would link.
#
#   module_map_test.sh <_duckdb.map>
set -u

map=$1
failed=0

fail() {
    printf '%s\n' "$@" >&2
    failed=1
}

if [ ! -s "$map" ]; then
    echo "$map is missing or empty." >&2
    echo "Fix: give the module's link its map option (_macos_options, _linux_options in engine/bazel/module.bzl)" >&2
    exit 1
fi

# One function each test build alone declares: crash/handler.hpp's hook
# under SQ_CRASH_TEST_HOOKS, raw/lapack.hpp's variant under
# SQ_LINALG_VARIANTS. Looked for in the map alone: the binary's own symbol
# table could never show them, our symbols being hidden and its local
# symbols dropped (-Wl,-x on macOS, -Wl,-s on Linux; engine/bazel/module.bzl),
# so a search of `nm`'s list would pass whatever the link took.
for test_only in fault_in_report syevr_workspace; do
    if grep -qF -- "$test_only" "$map"; then
        fail "$map names $test_only, of a test build:" \
            "$(grep -F -- "$test_only" "$map" | sed 's/^/  /')" \
            "Fix: link the groups' module copies alone (:<group>_module, engine/bazel/group.bzl), which carry no test-only definition"
    else
        echo "$map names no $test_only."
    fi
done

# Boost.Multiprecision, and the Boost.Config it needs, are the dist group's
# exact references' alone (//engine/tests/dist:test_reference, spec §4.4 of
# docs/specs/native-engine-phase-3b.md): no function of theirs is in the
# map, each named in the namespace boost::multiprecision (mangled
# 14multiprecision; Boost.Config is macros alone, and so has no function to
# find).
if grep -qF -- multiprecision "$map"; then
    fail "$map names boost::multiprecision, the exact references' alone:" \
        "$(grep -F -- multiprecision "$map" | head -3 | sed 's/^/  /')" \
        "Fix: compute in double in the groups; Boost.Multiprecision is for //engine/tests/dist alone (engine/bazel/third_party/boost_multiprecision.BUILD)"
else
    echo "$map names nothing of boost::multiprecision."
fi

for object in \
    engine/src/core/ \
    engine/src/crash/ \
    engine/src/dist/ \
    engine/src/gram/ \
    engine/src/linalg/ \
    engine/src/raw/ \
    engine/extension/ \
    duckdb_python/libduckdb_core. \
    duckdb_python/libduckdb_zstd. \
    duckdb_python/libduckdb_python_objects.; do
    if grep -qF -- "$object" "$map"; then
        echo "$map names an object of $object."
    else
        fail "$map names no object of $object." \
            "Fix: give the module its library (//engine/module:_duckdb's deps)"
    fi
done
# The step's archives, each one CMake's name (engine/bazel/duckdb/BUILD.bazel,
# _MODULE): none may reach the module.
for step in \
    libduckdb_static.a \
    libduckdb_zstd.a \
    libduckdb_httplib.a \
    libduckdb_loadable_extensions.a \
    libcore_functions_extension.a \
    libjson_extension.a \
    libparquet_extension.a \
    libicu_extension.a \
    libnanobind-static-abi3.a \
    libsq_duckdb_python.a; do
    if grep -qF -- "engine/bazel/duckdb/lib/$step" "$map"; then
        fail "$map names $step, an archive of DuckDB's CMake step's:" \
            "$(grep -F -- "engine/bazel/duckdb/lib/$step" "$map" | head -3 | sed 's/^/  /')" \
            "Fix: link the DuckDB Bazel builds (engine/bazel/duckdb/BUILD.bazel's libraries, sq_duckdb_library)"
    else
        echo "$map names no $step of DuckDB's step."
    fi
done
exit $failed
