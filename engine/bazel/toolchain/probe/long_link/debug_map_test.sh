#!/bin/sh
# The long link probe's test (BUILD.bazel): the program's debug map names each
# of its objects (N_OSO) relative to the execution root, none by an absolute
# path. Arguments: the locked llvm-nm (@sq_locked_llvm//:nm), the program,
# and how many objects it has at least.
set -eu
nm=$1
program=$2
least=$3
entries=$("$nm" -ap "$program" | grep ' OSO ' || true)
count=$(printf '%s\n' "$entries" | grep -c . || true)
if [ "$count" -lt "$least" ]; then
    echo "The debug map of $program names $count objects, fewer than $least." >&2
    exit 1
fi
absolute=$(printf '%s\n' "$entries" | grep ' OSO /' || true)
if [ -n "$absolute" ]; then
    echo "The debug map of $program names objects by absolute paths:" >&2
    printf '%s\n' "$absolute" | head -3 >&2
    exit 1
fi
echo "$count objects, each relative to the execution root."
