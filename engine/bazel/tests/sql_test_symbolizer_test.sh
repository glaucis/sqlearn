#!/usr/bin/env bash
# sql_test.sh (engine/bazel/sql_test.sh) hands the runner each sanitizer's
# symbolizer by an absolute path: DuckDB's runner works in its test directory,
# where a path relative to the runfiles leads nowhere. And it refuses a file
# without the line `require sqlearn`, which would hold the extension to
# nothing, before the runner starts.
#
#   sql_test_symbolizer_test.sh <sql_test.sh>
#
# Each *_SYMBOLIZER_PATH is set to a path relative to the runfiles, as
# sq_launched_test's $(rootpath) gives it; a fake runner goes into --test-dir
# as the real one does and fails unless each is absolute and runnable there.
set -euo pipefail

script=$1
variables="ASAN_SYMBOLIZER_PATH LSAN_SYMBOLIZER_PATH UBSAN_SYMBOLIZER_PATH TSAN_SYMBOLIZER_PATH TYSAN_SYMBOLIZER_PATH"

runner=$TEST_TMPDIR/runner
cat >"$runner" <<EOF
#!/usr/bin/env bash
set -eu
while [ \$# -gt 0 ]; do
    case \$1 in
    --test-dir) cd "\$2"; shift 2 ;;
    *) shift ;;
    esac
done
for variable in $variables; do
    value=\${!variable:-}
    case \$value in
    /*) ;;
    *) echo "\$variable is not absolute: '\$value'"; exit 1 ;;
    esac
    if [ ! -x "\$value" ]; then
        echo "\$variable leads to nothing runnable from \$PWD: \$value"
        exit 1
    fi
done
echo "All tests passed (1 assertion in 1 test case)"
EOF
chmod +x "$runner"

directory=$TEST_TMPDIR/tests
mkdir -p "$directory/test/sql"
# A file of the extension's tests, as sql_test.sh asks of every one.
echo "require sqlearn" >"$directory/test/sql/probe.test"

# Relative to the runfiles, as $(rootpath) names it: the script itself is a
# runnable file there.
for variable in $variables; do
    export "$variable=$script"
done

# sql_test.sh reads the folder under the working directory: up to / by as
# many ../ as the working directory has parts, then the folder.
up=$(printf '%s' "$PWD" | sed -e 's|[^/][^/]*|..|g' -e 's|^/||')
if ! output=$("$script" "$runner" "$up$directory" test/sql/probe.test 2>&1); then
    echo "$output" >&2
    echo "sql_test.sh handed the runner a symbolizer path it cannot use from its test directory." >&2
    echo "Fix: make each *_SYMBOLIZER_PATH absolute in engine/bazel/sql_test.sh before the runner starts" >&2
    exit 1
fi
echo "Each symbolizer path reached the runner absolute and runnable."

# A file of the extension's tests without its `require sqlearn`: refused with
# its Fix: line, and the runner never asked.
echo "require core_functions" >"$directory/test/sql/unrequired.test"
asked=$TEST_TMPDIR/asked_runner
printf '%s\n' '#!/usr/bin/env bash' 'touch "$TEST_TMPDIR/runner_ran"' \
    'echo "All tests passed (1 assertion in 1 test case)"' >"$asked"
chmod +x "$asked"
rm -f "$TEST_TMPDIR/runner_ran"
if output=$("$script" "$asked" "$up$directory" test/sql/unrequired.test 2>&1); then
    echo "$output" >&2
    echo "sql_test.sh passed a file without the line \"require sqlearn\"." >&2
    echo "Fix: keep sql_test.sh's refusal of such a file (engine/bazel/sql_test.sh)" >&2
    exit 1
fi
if [ -e "$TEST_TMPDIR/runner_ran" ] ||
    ! printf '%s\n' "$output" | grep -q -F 'Fix: begin test/sql/unrequired.test with require sqlearn'; then
    echo "$output" >&2
    echo "sql_test.sh refused the file without its Fix: line, or after starting the runner." >&2
    echo "Fix: refuse it before the runner starts, with its Fix: line (engine/bazel/sql_test.sh)" >&2
    exit 1
fi
echo "A file without \"require sqlearn\" is refused with its Fix: line, the runner never asked."
