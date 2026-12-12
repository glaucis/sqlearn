#!/bin/sh
# The CMake files test (//engine/bazel/tests:cmake_files_test): the first line
# of part 7's pass mark (docs/plans/archived/2026-12-03-bazel.md), "no CMake
# file of ours left but DuckDB's step's project and OpenBLAS's build", and
# since part 5 of the build loop, which removed DuckDB's step, none but the
# pins. Of what git lists outside the submodules (a submodule is one gitlink
# in the listing, so OpenBLAS's own CMake is never seen), the files named
# CMakeLists.txt, CMakePresets.json or *.cmake are exactly
# engine/cmake/pins.cmake, which the build identity, the pins test and
# OpenBLAS's step read; any other, tracked or only staged, fails, named.
#
#   cmake_files_test.sh <git> <pins.cmake> [<repository root>]
#
# git is the one found on the client's PATH (@sq_test_tools//:git). The root
# defaults to the one pins.cmake lies in, followed through Bazel's runfiles
# links to the source tree: git's listing is no input Bazel declares, so the
# test is tagged external and runs every time.
set -u

git=$1
pins=$2
if [ $# -ge 3 ]; then
    root=$3
else
    root=$(cd "$(dirname "$(realpath "$pins")")/../.." && pwd -P)
fi

# Never write git's index while reading it: the test only looks.
GIT_OPTIONAL_LOCKS=0
export GIT_OPTIONAL_LOCKS

expected="engine/cmake/pins.cmake"

if ! listed=$("$git" -C "$root" ls-files -- ':(glob)**/CMakeLists.txt' ':(glob)**/CMakePresets.json' ':(glob)**/*.cmake'); then
    echo "git ls-files failed in $root." >&2
    echo "Fix: run the test from a checkout of the repository" >&2
    exit 1
fi
listed=$(printf '%s\n' "$listed" | sed '/^$/d' | LC_ALL=C sort)

failed=0
for file in $listed; do
    if ! printf '%s\n' "$expected" | grep -q -x -F -e "$file"; then
        echo "$file is a CMake file of ours: CMake builds nothing of ours." >&2
        echo "Fix: build it with Bazel and git rm $file, or, if it must stay, name it in engine/bazel/tests/cmake_files_test.sh with its reason" >&2
        failed=1
    fi
done
for file in $expected; do
    if ! printf '%s\n' "$listed" | grep -q -x -F -e "$file"; then
        echo "$file, the pins, is not in git's listing." >&2
        echo "Fix: restore it (git checkout -- $file), or take it out of engine/bazel/tests/cmake_files_test.sh in the commit that moves the pins" >&2
        failed=1
    fi
done
if [ "$failed" -eq 0 ]; then
    echo "The one CMake file of ours is the pins:"
    printf '%s\n' "$listed" | sed 's/^/  /'
fi
exit "$failed"
