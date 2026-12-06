#!/bin/sh
# The build identity's compiler (//engine/bazel/tests:identity_compiler_test):
# build_identity.hpp's SQ_COMPILER names the compiler as CMake does
# (engine/CMakeLists.txt, sq_build_identity: "${CMAKE_CXX_COMPILER_ID}
# ${CMAKE_CXX_COMPILER_VERSION}"), by the form expected of the toolchain in
# force (engine/bazel/identity.bzl):
#
#   identity_compiler_test.sh <build_identity.hpp> <the compiler's id> <an extended regex of its version>
set -u

header=${1:-}
id=${2:-}
version=${3:-}
if [ ! -f "$header" ] || [ -z "$id" ] || [ -z "$version" ]; then
    echo "No header, compiler or version form to check." >&2
    echo "Fix: identity_compiler_test.sh <build_identity.hpp> <the compiler's id> <an extended regex of its version>" >&2
    exit 2
fi
form="$id $version"
line=$(grep '^#define SQ_COMPILER ' "$header")
if printf '%s\n' "$line" | grep -qE "^#define SQ_COMPILER \"$form\"\$"; then
    echo "ok: $line"
    exit 0
fi
echo "$header names the compiler as '$line', not as CMake would ($form)." >&2
echo "Fix: see the compiler's case in engine/bazel/identity.bzl" >&2
exit 1
