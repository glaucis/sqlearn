#!/bin/sh
# The describe test (//engine/extension:describe_test): the describe file
# Bazel renders from DuckDB's template extension_describe.c.in
# (engine/bazel/duckdb/static_extensions.bzl) names sqlearn's describe
# function, the extension, DuckDB's tag (engine/cmake/pins.cmake's
# SQ_DUCKDB_TAG, read by the pins' one reader, //engine/bazel:pin_reader),
# sqlearn's version (the flag //engine:version's, from
# //engine:version_file) and the C++ entry, and
# leaves no @WORD@ of the template unfilled. A template DuckDB changed, with
# a word our rule does not fill, fails here rather than at the module's
# compile or, worse, at its load.
#
#   describe_test.sh <sqlearn_describe.c> <the version file> <pins.cmake>
#       <the pin reader>
set -u

file=$1
version=$(cat "$2")
pins=$3
# shellcheck source=/dev/null
. "$4"
tag=$(pin SQ_DUCKDB_TAG)
if [ -z "$tag" ]; then
    echo "$pins has no line set(SQ_DUCKDB_TAG \"<tag>\")." >&2
    echo "Fix: keep DuckDB's tag as one set(SQ_DUCKDB_TAG \"value\") line" >&2
    exit 1
fi
failed=0
missing=0

for word in \
    'duckdb_extension_sqlearn_describe' \
    '"sqlearn"' \
    "\"$tag\"" \
    "\"$version\"" \
    'sqlearn_duckdb_cpp_init'; do
    if grep -qF -- "$word" "$file"; then
        echo "$file names $word."
    else
        echo "$file does not name $word." >&2
        missing=1
        failed=1
    fi
done
if [ "$missing" -ne 0 ]; then
    echo "Fix: see what sq_extension_describe fills (engine/bazel/duckdb/static_extensions.bzl)" >&2
fi

left=$(grep -nE '@[A-Za-z_][A-Za-z0-9_]*@' "$file")
if [ -n "$left" ]; then
    echo "$file leaves words of DuckDB's template unfilled:" >&2
    printf '%s\n' "$left" | sed 's/^/  /' >&2
    echo "Fix: fill each in sq_extension_describe (engine/bazel/duckdb/static_extensions.bzl), as DuckDB's duckdb_add_extension_describe does" >&2
    failed=1
fi
exit $failed
