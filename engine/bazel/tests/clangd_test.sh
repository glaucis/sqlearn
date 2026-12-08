#!/bin/sh
# clangd's settings (//engine/bazel/tests:clangd_test): the root's .clangd
# points clangd at the root's compile_commands.json, Bazel's, which `just
# build local database` writes (bazel run //engine/bazel:compile_commands),
# by one CompilationDatabase line, and at no other database (ruling 13 of
# part 7a's plan).
#
#   clangd_test.sh <.clangd>
set -u

file=${1:-}
if [ ! -f "$file" ]; then
    echo "No .clangd at \"$file\"." >&2
    echo "Fix: clangd_test.sh <.clangd>" >&2
    exit 2
fi
found=$(sed -n 's/^[[:space:]]*CompilationDatabase:[[:space:]]*\([^[:space:]]*\)[[:space:]]*$/\1/p' "$file")
if [ "$found" != "." ]; then
    echo ".clangd's CompilationDatabase lines give \"$(printf '%s' "$found" | tr '\n' ' ')\", not the root's one: clangd would read another database than Bazel's." >&2
    echo "Fix: keep one line, CompilationDatabase: ., under CompileFlags in .clangd" >&2
    exit 1
fi
echo ".clangd reads the root's compile_commands.json, Bazel's"
