#!/bin/sh
# The pins test (//engine/bazel/tests:pins_test): fails when a submodule is
# missing, at a commit other than the one engine/cmake/pins.cmake names, or
# has local edits, as CMake's sq_check_pins does at configure. The build reads
# the submodules in place (MODULE.bazel), so a moved one would be built unseen.
#
#   pins_test.sh <git> <pins.cmake> [<repository root>]
#
# git is the one found on the client's PATH (@sq_test_tools//:git).
# The root defaults to the one pins.cmake lies in, followed through Bazel's
# runfiles links to the source tree: git's state is no input Bazel declares,
# so the test is tagged external and runs every time.
set -u

git=$1
shift
pins=$1
if [ $# -ge 2 ]; then
    root=$2
else
    root=$(cd "$(dirname "$(realpath "$pins")")/../.." && pwd -P)
fi

# Never write git's index while reading it: the test only looks.
GIT_OPTIONAL_LOCKS=0
export GIT_OPTIONAL_LOCKS

fix="Fix: run these two commands
  git submodule update --init
  git -C engine/duckdb-python submodule update --init external/duckdb"

failed=0
check() {
    dir=$1 name=$2
    pinned=$(sed -n "s/^set($name \"\(.*\)\")$/\1/p" "$pins")
    if [ -z "$pinned" ]; then
        echo "$pins has no line set($name \"<commit>\")." >&2
        echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
        failed=1
        return
    fi
    found=$("$git" -C "$root/engine/$dir" rev-parse HEAD 2>/dev/null)
    if [ ! -e "$root/engine/$dir/.git" ] || [ -z "$found" ]; then
        echo "engine/$dir is not checked out." >&2
        echo "$fix" >&2
        failed=1
        return
    fi
    if [ "$found" != "$pinned" ]; then
        echo "engine/$dir is at $found, pinned to $pinned ($name in engine/cmake/pins.cmake)." >&2
        echo "$fix" >&2
        failed=1
        return
    fi
    edits=$("$git" -C "$root/engine/$dir" status --porcelain --ignore-submodules=all)
    if [ -n "$edits" ]; then
        echo "[DEBUG-pins] autocrlf: $("$git" -C "$root/engine/$dir" config --show-origin --get-all core.autocrlf 2>&1 | tr '\n' ' ')" >&2
        echo "[DEBUG-pins] filemode: $("$git" -C "$root/engine/$dir" config --show-origin --get-all core.filemode 2>&1 | tr '\n' ' ')" >&2
        echo "[DEBUG-pins] HOME=${HOME:-unset} USERPROFILE=${USERPROFILE:-unset} git=$git" >&2
        "$git" -C "$root/engine/$dir" diff --stat 2>&1 | tail -2 | sed 's/^/[DEBUG-pins] /' >&2
        "$git" -C "$root/engine/$dir" -c core.autocrlf=true status --porcelain --ignore-submodules=all 2>&1 | wc -l | sed 's/^/[DEBUG-pins] with autocrlf=true: /' >&2
        echo "engine/$dir has local edits, at its pinned commit:" >&2
        printf '%s\n' "$edits" | head -10 | sed 's/^/  /' >&2
        echo "Submodules are never edited: the build would carry the edits unseen." >&2
        echo "Fix: keep any edit you need elsewhere, then discard them with" >&2
        echo "  git -C engine/$dir checkout -- ." >&2
        echo "  git -C engine/$dir clean -fd" >&2
        failed=1
        return
    fi
    echo "engine/$dir is at $pinned, its pin."
}

# Every submodule the builds use, as sq_check_pins lists them.
check duckdb-python SQ_DUCKDB_PYTHON_COMMIT
check duckdb-python/external/duckdb SQ_DUCKDB_COMMIT
check third_party/catch2 SQ_CATCH2_COMMIT
check third_party/rapidcheck SQ_RAPIDCHECK_COMMIT
check third_party/nanobench SQ_NANOBENCH_COMMIT
check third_party/cpptrace SQ_CPPTRACE_COMMIT
check third_party/openblas SQ_OPENBLAS_COMMIT
exit $failed
