#!/bin/sh
# The tests' tools test (//engine/bazel/tests:test_tools_test): @sq_test_tools
# (engine/bazel/toolchain/test_tools.bzl) gives just and uv, whose versions
# are the two lines of `versions`; an `identity` of 64 hexadecimal digits;
# and `tools_bin`, the checkout's tools/bin with the locked tools in it.
#
#   test_tools_test.sh <bin/just and bin/uv> <versions> <identity> <tools_bin>
set -u

failed=0
fail() {
    echo "FAIL: $*" >&2
    failed=1
}

just=
uv=
while [ $# -gt 3 ]; do
    case $1 in
    */bin/just) just=$1 ;;
    */bin/uv) uv=$1 ;;
    *) fail "an unexpected file of :bin: $1" ;;
    esac
    shift
done
versions=$1
identity=$2
tools_bin=$3

[ -n "$just" ] || fail "no bin/just among :bin"
[ -n "$uv" ] || fail "no bin/uv among :bin"

if [ -n "$just" ] && [ -n "$uv" ]; then
    seen=$("$just" --version && "$uv" --version) || fail "bin/just or bin/uv did not run"
    written=$(cat "$versions")
    if [ "$seen" != "$written" ]; then
        fail "versions holds
$written
but the programs print
$seen"
    fi
fi

lines=$(wc -l <"$identity" | tr -d ' ')
[ "$lines" = 1 ] || fail "identity has $lines lines, not one"
if ! grep -Eqx '[0-9a-f]{64}' "$identity"; then
    fail "identity is not 64 hexadecimal digits: $(cat "$identity")"
fi

if [ ! -d "$tools_bin" ]; then
    fail "tools_bin leads to no folder: $tools_bin"
fi
for tool in cmake ccache gitleaks; do
    [ -x "$tools_bin/$tool" ] || fail "tools_bin holds no $tool"
done

[ "$failed" = 0 ] && echo "PASS"
exit "$failed"
