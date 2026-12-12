#!/bin/sh
# The extensions' version test
# (//engine/bazel/duckdb/tests:extension_version_test): each of DuckDB's four
# built-in extensions' EXT_VERSION_<NAME> header and describe file
# (engine/bazel/third_party/duckdb_targets.bzl) carry DuckDB's normalized
# version, as its CMake gives both (DUCKDB_NORMALIZED_VERSION): the tag, or
# for a -dev<N> tag the commit's first ten characters in lower case, read
# here from engine/cmake/pins.cmake by the pins' one reader
# (//engine/bazel:pin_reader). The header is exactly one #define; the
# describe file names its function, the extension, its C++ entry and the
# version twice (the extension's and the API's), and leaves no @WORD@ of
# DuckDB's template unfilled.
#
#   extension_version_test.sh <pins.cmake> <the pin reader> <file>...
set -u

pins=$1
# shellcheck source=/dev/null
. "$2"
shift 2
tag=$(pin SQ_DUCKDB_TAG)
commit=$(pin SQ_DUCKDB_COMMIT)
if [ -z "$tag" ] || [ -z "$commit" ]; then
    echo "$pins has no SQ_DUCKDB_TAG or SQ_DUCKDB_COMMIT line of the form set(NAME \"value\")." >&2
    echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
    exit 1
fi
version=$tag
case "$tag" in
    *-dev[0-9]*)
        if [ -z "$(printf '%s' "${tag##*-dev}" | tr -d '0-9')" ]; then
            version=$(printf '%s' "$commit" | cut -c1-10 | tr 'ABCDEF' 'abcdef')
        fi
        ;;
esac

failed=0
headers=0
describes=0
for file in "$@"; do
    name=$(basename "$file")
    case "$name" in
        *_ext_version.hpp)
            headers=$((headers + 1))
            extension=${name%_ext_version.hpp}
            upper=$(printf '%s' "$extension" | tr 'abcdefghijklmnopqrstuvwxyz' 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')
            expected="#define EXT_VERSION_$upper \"$version\""
            found=$(cat "$file")
            if [ "$found" = "$expected" ]; then
                echo "$name is the pins': $expected"
            else
                echo "$name is not the pins'." >&2
                echo "Expected: $expected" >&2
                echo "Found: $found" >&2
                failed=1
            fi
            ;;
        *_describe.c)
            describes=$((describes + 1))
            extension=${name%_describe.c}
            for word in \
                "int32_t duckdb_extension_${extension}_describe(" \
                "descriptor->name = \"$extension\";" \
                "descriptor->extension_version = \"$version\";" \
                "descriptor->api_version = \"$version\";" \
                "descriptor->entry_cpp = (void (*)(void))${extension}_duckdb_cpp_init;" \
                "void ${extension}_duckdb_cpp_init(void *loader);"; do
                if ! grep -qF -- "$word" "$file"; then
                    echo "$name does not name: $word" >&2
                    failed=1
                fi
            done
            left=$(grep -nE '@[A-Za-z_][A-Za-z0-9_]*@' "$file")
            if [ -n "$left" ]; then
                echo "$name leaves words of DuckDB's template unfilled:" >&2
                printf '%s\n' "$left" | sed 's/^/  /' >&2
                failed=1
            fi
            [ "$failed" -eq 0 ] && echo "$name names the $extension extension, its entry and $version"
            ;;
        *)
            echo "$file is no extension's version header or describe file." >&2
            failed=1
            ;;
    esac
done
if [ "$headers" -ne 4 ] || [ "$describes" -ne 4 ]; then
    echo "Given $headers version headers and $describes describe files, not 4 of each." >&2
    failed=1
fi
if [ "$failed" -ne 0 ]; then
    echo "Fix: read sq_duckdb_extension in engine/bazel/third_party/duckdb_targets.bzl" >&2
fi
exit $failed
