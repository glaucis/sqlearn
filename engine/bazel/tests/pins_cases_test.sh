#!/bin/sh
# The pins test's own cases (//engine/bazel/tests:pins_cases_test): pins_test.sh
# run on a scratch checkout of stand-in submodules, each a repository of one
# commit at the path the real one has, its parent's index recording it as a
# gitlink (DuckDB's in duckdb-python's, as the real one does), and a copy of
# engine/cmake/pins.cmake pinning each:
#
#   pins_cases_test.sh <git> <pins_test.sh> <pins.cmake> <the justfiles ...>
#
# Every submodule at its pin passes. Each of these fails, naming the
# submodule and its fix: a submodule not checked out; one at another commit,
# DuckDB nested in duckdb-python among them; one with a tracked file edited;
# one with a new file, inside DuckDB named at DuckDB's folder and never at
# duckdb-python's; a pin that is no full commit hash; a gitlink that
# records another commit than the pin; a submodule no pin names. The fix of a
# missing or moved one is the two commands `just setup` runs
# (just/setup.just).
set -u

git=$PWD/$1
script=$PWD/$2
pins=$PWD/$3
shift 3
setup=
for file in "$@"; do
    case $file in
    */setup.just | setup.just) setup=$PWD/$file ;;
    esac
done
if [ -z "$setup" ]; then
    echo "No just/setup.just among the justfiles given." >&2
    echo "Fix: pins_cases_test.sh <git> <pins_test.sh> <pins.cmake> \$(rootpaths //:justfiles)" >&2
    exit 2
fi

# A git of its own: no user's or system's settings, a name to commit with.
HOME=${TEST_TMPDIR:?}
GIT_CONFIG_NOSYSTEM=1
GIT_AUTHOR_NAME=t
GIT_AUTHOR_EMAIL=t@t
GIT_COMMITTER_NAME=t
GIT_COMMITTER_EMAIL=t@t
export HOME GIT_CONFIG_NOSYSTEM GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
g() {
    "$git" -c init.defaultBranch=main "$@"
}

failed=0
fail() {
    echo "FAIL $case_name: $1" >&2
    printf '%s\n' "$output" | sed 's/^/  | /' >&2
    failed=1
}

# The pin's name of each stand-in, deepest first: duckdb-python records
# DuckDB's commit as a gitlink, so DuckDB's commit is made first.
SUBMODULES="duckdb-python/external/duckdb:SQ_DUCKDB_COMMIT
duckdb-python:SQ_DUCKDB_PYTHON_COMMIT
third_party/catch2:SQ_CATCH2_COMMIT
third_party/rapidcheck:SQ_RAPIDCHECK_COMMIT
third_party/nanobench:SQ_NANOBENCH_COMMIT
third_party/cpptrace:SQ_CPPTRACE_COMMIT
third_party/openblas:SQ_OPENBLAS_COMMIT
third_party/boost_math:SQ_BOOST_MATH_COMMIT
third_party/boost_multiprecision:SQ_BOOST_MULTIPRECISION_COMMIT
third_party/boost_config:SQ_BOOST_CONFIG_COMMIT"

# repin <root> <name> <commit>: set the copy's pin <name> to <commit>.
repin() {
    sed "s/^set($2 \"[^\"]*\")$/set($2 \"$3\")/" "$1/engine/cmake/pins.cmake" >"$1/pins.new"
    mv "$1/pins.new" "$1/engine/cmake/pins.cmake"
}

# scratch <case>: a checkout whose every stand-in is at its pin; echo its root.
scratch() {
    root=$TEST_TMPDIR/$1
    rm -rf "$root"
    mkdir -p "$root/engine/cmake"
    cp "$pins" "$root/engine/cmake/pins.cmake"
    g init -q "$root"
    printf '%s\n' "$SUBMODULES" | while IFS=: read -r dir name; do
        sub=$root/engine/$dir
        mkdir -p "$sub"
        g init -q "$sub"
        # A text of its own, so no two stand-ins share a commit.
        printf 'int answer() { return 42; } // %s\n' "$dir" >"$sub/source.cpp"
        g -C "$sub" add source.cpp
        if [ "$dir" = duckdb-python ]; then
            nested=$(g -C "$sub/external/duckdb" rev-parse HEAD)
            g -C "$sub" update-index --add --cacheinfo "160000,$nested,external/duckdb"
        fi
        g -C "$sub" commit -q -m one
        commit=$(g -C "$sub" rev-parse HEAD)
        case $dir in
        duckdb-python/*) ;;
        *) g -C "$root" update-index --add --cacheinfo "160000,$commit,engine/$dir" ;;
        esac
        repin "$root" "$name" "$commit"
    done
    echo "$root"
}

# run <root>: pins_test.sh on the scratch checkout; sets output and code.
run() {
    output=$(sh "$script" "$git" "$1/engine/cmake/pins.cmake" "$1" 2>&1)
    code=$?
}

# expect_failure <line ...>: the run failed, each line in its output.
expect_failure() {
    if [ "$code" -eq 0 ]; then
        fail "pins_test.sh passed"
        return
    fi
    for line in "$@"; do
        if ! printf '%s\n' "$output" | grep -q -F -e "$line"; then
            fail "no \"$line\" in its output"
        fi
    done
}

# expect_fetch: the fix of a missing or moved submodule is just setup's.
expect_fetch() {
    for command in \
        "git submodule update --init" \
        "git -C engine/duckdb-python submodule update --init external/duckdb"; do
        if ! grep -q -F -e "$command" "$setup"; then
            fail "just/setup.just no longer runs \"$command\": the pins' fix and setup differ"
        fi
    done
    expect_failure "Fix: run these two commands" \
        "  git submodule update --init" \
        "  git -C engine/duckdb-python submodule update --init external/duckdb"
}

case_name=every_pin_matched
root=$(scratch "$case_name")
run "$root"
if [ "$code" -ne 0 ]; then
    fail "pins_test.sh failed ($code) on every submodule at its pin"
fi

case_name=not_checked_out
root=$(scratch "$case_name")
rm -rf "$root/engine/third_party/catch2/.git"
run "$root"
expect_failure "engine/third_party/catch2 is not checked out."
expect_fetch

case_name=another_commit
root=$(scratch "$case_name")
g -C "$root/engine/third_party/catch2" commit -q --allow-empty -m moved
run "$root"
expect_failure "engine/third_party/catch2 is at " "SQ_CATCH2_COMMIT"
expect_fetch

case_name=duckdb_off_its_pin
root=$(scratch "$case_name")
g -C "$root/engine/duckdb-python/external/duckdb" commit -q --allow-empty -m moved
run "$root"
expect_failure "engine/duckdb-python/external/duckdb is at " "SQ_DUCKDB_COMMIT"
expect_fetch

case_name=tracked_edit
root=$(scratch "$case_name")
printf 'int answer() { return 43; }\n' >"$root/engine/third_party/catch2/source.cpp"
run "$root"
expect_failure "engine/third_party/catch2 has local edits" "source.cpp" \
    "Fix: keep any edit you need elsewhere" "git -C engine/third_party/catch2 checkout -- ."

case_name=new_file_inside_duckdb
root=$(scratch "$case_name")
printf '// a forgotten printf\n' >"$root/engine/duckdb-python/external/duckdb/debug.cpp"
run "$root"
expect_failure "engine/duckdb-python/external/duckdb has local edits" "debug.cpp" \
    "git -C engine/duckdb-python/external/duckdb clean -fd"
if printf '%s\n' "$output" | grep -q -F -e "engine/duckdb-python has local edits"; then
    fail "DuckDB's new file named at duckdb-python, whose fix would not discard it"
fi

case_name=pin_not_a_hash
root=$(scratch "$case_name")
repin "$root" SQ_CATCH2_COMMIT v3.8.1
run "$root"
expect_failure "SQ_CATCH2_COMMIT is \"v3.8.1\", not a full commit hash" "Fix:"

case_name=gitlink_off_the_pin
root=$(scratch "$case_name")
other=$(g -C "$root/engine/third_party/rapidcheck" rev-parse HEAD)
g -C "$root" update-index --cacheinfo "160000,$other,engine/third_party/catch2"
run "$root"
expect_failure "engine/third_party/catch2's gitlink records $other" "SQ_CATCH2_COMMIT" "Fix:"

case_name=a_submodule_no_pin_names
root=$(scratch "$case_name")
other=$(g -C "$root/engine/third_party/rapidcheck" rev-parse HEAD)
g -C "$root" update-index --add --cacheinfo "160000,$other,engine/third_party/extra"
run "$root"
expect_failure "engine/third_party/extra is a submodule no pin names" "Fix:"

if [ "$failed" -ne 0 ]; then
    echo "Fix: pins_test.sh must pass the matched checkout and fail each other case naming the submodule and its fix (engine/bazel/tests/pins_test.sh)" >&2
    exit 1
fi
echo "pins_test.sh passed every submodule at its pin and failed each of the eight other cases, each named with its fix"
