#!/bin/sh
# The locked check tools as labels (//engine/bazel/toolchain/tests:check_tools_test):
# each runs, prints the lock's version whole, and lies under the lock's environment
# (tools/.pixi/envs/default), or for a pinned release binary (buildifier) under
# tools/.pixi-bin under its own name, never a copy or another install; the
# include-what-you-use mappings shipped with it are there too.
#
#   check_tools_test.sh <name> <version text> <file> ... -- <mapping> ...
set -u

failed=0
fail() {
    echo "FAIL: $*" >&2
    failed=1
}

# The lock's environment, as the real path of what it holds names it.
ENV=/tools/.pixi/envs/default/
# Where tools/fetch.sh puts the release binaries tools/checksums.txt pins.
PINNED=/tools/.pixi-bin/

# Whether the text $1 holds the version text $2 whole: neither preceded nor
# followed by a digit or a dot, so 1.7.1 is not taken for 1.7.12, nor 1.7.12
# for 11.7.12.
holds_whole() {
    text=$1
    while :; do
        case $text in
        *"$2"*) ;;
        *) return 1 ;;
        esac
        before=${text%%"$2"*}
        after=${text#*"$2"}
        whole=1
        case $before in *[0-9.]) whole=0 ;; esac
        case $after in [0-9.]*) whole=0 ;; esac
        [ "$whole" = 1 ] && return 0
        text=$after
    done
}

checked=0
while [ $# -gt 0 ] && [ "$1" != "--" ]; do
    if [ $# -lt 3 ]; then
        fail "a tool is given without its version text and file: $*"
        break
    fi
    name=$1 version=$2 file=$3
    shift 3
    checked=$((checked + 1))
    real=$(realpath "$file") || {
        fail "$name: $file leads nowhere"
        continue
    }
    case $real in
    *"$ENV"bin/* | *"$PINNED$name") ;;
    *) fail "$name: $file is $real, not a program of the lock's environment ($ENV) or the pinned $PINNED$name" ;;
    esac
    seen=$("$file" --version 2>&1) || fail "$name: $file --version failed: $seen"
    if holds_whole "$seen" "$version"; then
        echo "$name: $version ($real)"
    else
        fail "$name prints
$seen
not the lock's $version"
    fi
done
[ "$checked" -gt 0 ] || fail "no tool was given"

[ "${1:-}" = "--" ] && shift
mappings=0
for mapping in "$@"; do
    mappings=$((mappings + 1))
    real=$(realpath "$mapping") || {
        fail "$mapping leads nowhere"
        continue
    }
    case $real in
    *"$ENV"share/include-what-you-use/*.imp) ;;
    *) fail "the mapping $mapping is $real, not one the lock's include-what-you-use ships" ;;
    esac
done
[ "$mappings" -gt 0 ] || fail "no include-what-you-use mapping was given"

[ "$failed" = 0 ] && echo "PASS: $checked tools, $mappings mappings"
exit "$failed"
