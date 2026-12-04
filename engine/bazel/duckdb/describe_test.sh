#!/bin/sh
# The describe test (//engine/extension:describe_test): the describe file
# Bazel renders from DuckDB's template extension_describe.c.in
# (engine/bazel/duckdb/static_extensions.bzl) names sqlearn's describe
# function, the extension, DuckDB's tag, sqlearn's version (the flag
# //engine:version's, from //engine:version_file) and the C++ entry, and
# leaves no @WORD@ of the template unfilled. A template DuckDB changed, with
# a word our rule does not fill, fails here rather than at the module's
# compile or, worse, at its load.
#
#   describe_test.sh <sqlearn_describe.c> <the version file>
set -u

file=$1
version=$(cat "$2")
failed=0
missing=0

for word in \
    'duckdb_extension_sqlearn_describe' \
    '"sqlearn"' \
    '"v2.0.1"' \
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
    echo "Fix: if DuckDB's tag moved, change \"v2.0.1\" here with engine/cmake/pins.cmake; otherwise see what sq_extension_describe fills" >&2
fi

left=$(grep -nE '@[A-Za-z_][A-Za-z0-9_]*@' "$file")
if [ -n "$left" ]; then
    echo "$file leaves words of DuckDB's template unfilled:" >&2
    printf '%s\n' "$left" | sed 's/^/  /' >&2
    echo "Fix: fill each in sq_extension_describe (engine/bazel/duckdb/static_extensions.bzl), as DuckDB's duckdb_add_extension_describe does" >&2
    failed=1
fi
exit $failed
