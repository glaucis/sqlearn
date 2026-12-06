#!/usr/bin/env bash
# A relink is repeatable (//engine/bazel/toolchain/probe/windows:relink_test,
# part 8a's ruling 4): hello's objects, archived once, linked into two
# programs of two names by MSVC's toolchain, give the same bytes. /Brepro, on
# the compile, the archive and the link, writes a hash of the content where
# a timestamp would be; a link that recorded its time, or its output's name,
# would differ.
#
#     relink_test.sh <first.exe> <second.exe>
set -u

first=$1
second=$2
for program in "$first" "$second"; do
    if [ ! -f "$program" ]; then
        echo "FAIL: $program is not there." >&2
        echo "Fix: give relink_test the two programs (their \$(rootpath))" >&2
        exit 1
    fi
done
if [ "$(basename "$first")" = "$(basename "$second")" ]; then
    echo "FAIL: $first and $second have one name: the test compares two links of two names." >&2
    echo "Fix: give it two cc_binary targets of different names over one library" >&2
    exit 1
fi
size=$(wc -c < "$first" | tr -d ' ')
if cmp -s "$first" "$second"; then
    echo "$(basename "$first") and $(basename "$second"): the same $size bytes"
    exit 0
fi
echo "FAIL: two links of the same objects differ: $(cmp "$first" "$second" 2>&1 | head -n 1)" >&2
echo "Fix: give the toolchain's compile, archive and link /Brepro, and nothing that records a time or a name (engine/bazel/toolchain/msvc.bzl)" >&2
exit 1
