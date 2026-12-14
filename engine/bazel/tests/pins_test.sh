#!/bin/sh
# The pins test (//engine/bazel/tests:pins_test): fails when a submodule is
# missing, at a commit other than the one engine/cmake/pins.cmake names, or
# has local edits, as CMake's sq_check_pins does at configure; when a pin is
# no full commit hash, a tag or a branch that can move; when the gitlink its
# parent's index records is another commit than its pin; and when a
# submodule under engine/ has no pin. The build reads the submodules in place
# (MODULE.bazel), so a moved one would be built unseen. Its cases:
# pins_cases_test.sh.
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

# On Windows the checkout's line ends follow core.autocrlf, true in the
# runner's system configuration, which the tests' git (a link to Git's
# cmd/git.exe, run from the runfiles) does not read: every file of every
# submodule read as edited (runs 47688926407, 47688929437). Its status reads
# them as the checkout wrote them; an LF file is never read as edited so.
crlf=
case $(uname -s) in
MINGW* | MSYS*) crlf="-c core.autocrlf=true" ;;
esac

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
    if [ "${#pinned}" -ne 40 ] || [ -n "$(printf '%s' "$pinned" | tr -d 0-9a-f)" ]; then
        echo "$name is \"$pinned\", not a full commit hash: a tag or a branch can move." >&2
        echo "Fix: pin engine/$dir by its commit, git -C engine/$dir rev-parse HEAD" >&2
        failed=1
        return
    fi
    case $dir in
    duckdb-python/external/duckdb) parent=$root/engine/duckdb-python link_path=external/duckdb ;;
    *) parent=$root link_path=engine/$dir ;;
    esac
    linked=$("$git" -C "$parent" ls-files -s -- "$link_path" 2>/dev/null | sed -n 's/^160000 \([0-9a-f]*\) .*/\1/p')
    if [ -n "$linked" ] && [ "$linked" != "$pinned" ]; then
        echo "engine/$dir's gitlink records $linked, pinned to $pinned ($name in engine/cmake/pins.cmake)." >&2
        echo "Fix: move the pin and the submodule in one commit: set $name to the commit engine/$dir is meant to be at, and git add engine/$dir at it" >&2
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
    edits=$("$git" -C "$root/engine/$dir" $crlf status --porcelain --ignore-submodules=all)
    if [ -n "$edits" ]; then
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
check third_party/boost_math SQ_BOOST_MATH_COMMIT
check third_party/boost_multiprecision SQ_BOOST_MULTIPRECISION_COMMIT
check third_party/boost_config SQ_BOOST_CONFIG_COMMIT

# And no submodule under engine/ is left out of the list above: each gitlink
# of the checkout's index, and of duckdb-python's when it is checked out.
pinned_paths="engine/duckdb-python
engine/third_party/catch2
engine/third_party/rapidcheck
engine/third_party/nanobench
engine/third_party/cpptrace
engine/third_party/openblas
engine/third_party/boost_math
engine/third_party/boost_multiprecision
engine/third_party/boost_config
engine/duckdb-python/external/duckdb"
links=$("$git" -C "$root" ls-files -s -- engine | sed -n 's/^160000 [0-9a-f]* [0-9]*	//p')
if [ -e "$root/engine/duckdb-python/.git" ]; then
    links="$links
$("$git" -C "$root/engine/duckdb-python" ls-files -s | sed -n 's/^160000 [0-9a-f]* [0-9]*	/engine\/duckdb-python\//p')"
fi
for link in $links; do
    if ! printf '%s\n' "$pinned_paths" | grep -q -x -F -e "$link"; then
        echo "$link is a submodule no pin names: the build could read it unchecked." >&2
        echo "Fix: pin it in engine/cmake/pins.cmake, set(SQ_<NAME>_COMMIT \"<commit>\"), and check it here (engine/bazel/tests/pins_test.sh)" >&2
        failed=1
    fi
done
exit $failed
