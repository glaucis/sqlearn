#!/bin/sh
# MathJax's pins test (//engine/bazel/tests:mathjax_pins_test): Bazel's
# MathJax (engine/bazel/toolchain/mathjax.bzl) is the release just/fetch.just
# pins, until part 7 deletes that recipe: the version and each tarball's
# integrity alike, so the two never fetch two MathJaxes.
#
#   mathjax_pins_test.sh <mathjax.bzl> <the justfiles ...>
#
# just/fetch.just is found among the justfiles (//:justfiles).
set -u

bzl=$1
shift
just=
for file do
    case $file in */just/fetch.just | just/fetch.just) just=$file ;; esac
done
if [ -z "$just" ]; then
    echo "just/fetch.just is not among $*." >&2
    echo "Fix: keep MathJax's pins in just/fetch.just, or point this test at their new home" >&2
    exit 1
fi
failed=0
check() {
    recipe=$1 rule=$2
    pinned=$(sed -n "s/^$recipe := \"\(.*\)\"$/\1/p" "$just")
    ours=$(sed -n "s/^$rule = \"\(.*\)\"$/\1/p" "$bzl")
    if [ -z "$pinned" ] || [ -z "$ours" ]; then
        echo "$recipe or $rule is missing: $just gives '$pinned', $bzl '$ours'." >&2
        echo "Fix: keep each pin as one line, $recipe := \"value\" and $rule = \"value\"" >&2
        failed=1
    elif [ "$pinned" != "$ours" ]; then
        echo "$rule is $ours in $bzl, but $recipe is $pinned in $just." >&2
        echo "Fix: move both to the same release, in one commit" >&2
        failed=1
    fi
}
check mathjax_version MATHJAX_VERSION
check mathjax_integrity MATHJAX_INTEGRITY
check font_integrity FONT_INTEGRITY
exit "$failed"
