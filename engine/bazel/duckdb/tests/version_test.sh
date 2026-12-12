#!/bin/sh
# The version test (//engine/bazel/duckdb/tests:duckdb_version_test): the
# header of DuckDB's version group (sq_duckdb_version,
# engine/bazel/third_party/duckdb_targets.bzl) is exactly the pins'
# DUCKDB_SOURCE_ID, the commit's first ten characters in lower case as
# DuckDB's CMakeLists.txt cuts it, and DUCKDB_VERSION, the tag, read here
# from engine/cmake/pins.cmake by the pins' one reader
# (//engine/bazel:pin_reader).
#
#   version_test.sh <sq_duckdb_version.hpp> <pins.cmake> <the pin reader>
set -u

header=$1
pins=$2
# shellcheck source=/dev/null
. "$3"
tag=$(pin SQ_DUCKDB_TAG)
commit=$(pin SQ_DUCKDB_COMMIT)
if [ -z "$tag" ] || [ -z "$commit" ]; then
    echo "$pins has no SQ_DUCKDB_TAG or SQ_DUCKDB_COMMIT line of the form set(NAME \"value\")." >&2
    echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
    exit 1
fi
source_id=$(printf '%s' "$commit" | cut -c1-10 | tr 'ABCDEF' 'abcdef')
expected=$(printf '#define DUCKDB_SOURCE_ID "%s"\n#define DUCKDB_VERSION "%s"' "$source_id" "$tag")
found=$(cat "$header")
if [ "$found" != "$expected" ]; then
    echo "DuckDB's version header is not the pins'." >&2
    echo "Expected:" >&2
    echo "$expected" >&2
    echo "Found ($header):" >&2
    echo "$found" >&2
    echo "Fix: read sq_duckdb_version in engine/bazel/third_party/duckdb_targets.bzl" >&2
    exit 1
fi
echo "DuckDB's version header is the pins': $source_id, $tag"
