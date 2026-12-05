#!/bin/sh
# Mull's paths test (//engine/bazel/tests:mull_paths_test): in mutate, Mull's
# plugin found engine/mull.yml through MULL_CONFIG (the toolchain's
# mull_config) and its paths matched what Bazel compiles: core's objects hold
# mutants (the section .mull_mutants), each named by a path under
# engine/src/core/, and the bindings', which includePaths take and
# excludePaths leave, hold none. Without the config the plugin mutates every
# file, the bindings' too; with paths that match nothing, none.
#
#   mull_paths_test.sh <llvm-objdump> --core <object ...> --bindings <object ...>
set -u

objdump=$1
shift
core=
bindings=
side=
for argument do
    case $argument in
    --core | --bindings) side=$argument ;;
    *.o) if [ "$side" = --core ]; then core="$core $argument"; else bindings="$bindings $argument"; fi ;;
    esac
done
if [ -z "$core" ] || [ -z "$bindings" ]; then
    echo "No objects of core ($core) or of the bindings ($bindings) were given." >&2
    echo "Fix: give each side's compilation_outputs (engine/bazel/tests/BUILD.bazel)" >&2
    exit 1
fi

holds() { # object: whether it has Mull's section
    "$objdump" --section-headers "$1" | grep -q '\.mull_mutants'
}

failed=0
mutated=0
for object in $core; do
    if holds "$object"; then
        mutated=$((mutated + 1))
        # Each mutant's id is <mutator>:<path>:<line>:<column>:<line>:<column>.
        ids=$(LC_ALL=C grep -a -o -E 'cxx_[a-z_]+:[^:[:cntrl:]]+:[0-9]+:[0-9]+' "$object")
        if [ -z "$ids" ]; then
            echo "$object has Mull's section but no mutant's id could be read in it." >&2
            failed=1
        fi
        stray=$(printf '%s\n' "$ids" | grep -v -E '^cxx_[a-z_]+:([^:]*/)?engine/src/core/[^:]+:' | head -n 1)
        if [ -n "$stray" ]; then
            echo "$object holds a mutant of no path under engine/src/core/: $stray" >&2
            failed=1
        fi
    fi
done
if [ "$mutated" -eq 0 ]; then
    echo "No object of core holds a mutant:$core" >&2
    echo "Fix: engine/mull.yml's includePaths must match the path Mull's plugin reads (the source's real path)," >&2
    echo "and MULL_CONFIG must name it on each compile (engine/bazel/toolchain/BUILD.bazel, mull_config)" >&2
    failed=1
fi
for object in $bindings; do
    if holds "$object"; then
        echo "$object, of the bindings, holds mutants: engine/mull.yml's excludePaths did not take it." >&2
        echo "Fix: MULL_CONFIG must name engine/mull.yml on each compile (engine/bazel/toolchain/BUILD.bazel, mull_config)," >&2
        echo "and excludePaths must match the bindings' paths" >&2
        failed=1
    fi
done
[ "$failed" -eq 0 ] && echo "core: $mutated object(s) with mutants; the bindings: none"
exit "$failed"
