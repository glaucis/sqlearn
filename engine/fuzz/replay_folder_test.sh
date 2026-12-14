#!/bin/sh
# A replay given a folder runs every file in it, and fails on a folder that
# holds no file (replay_inputs.hpp; the replays' tests name their corpus by
# its folder, engine/bazel/compile_test.bzl's sq_fuzz_target):
#
#   replay_folder_test.sh <replay> <corpus folder>
set -u

if [ "$#" -ne 2 ]; then
    echo "replay_folder_test.sh: wants a replay and a corpus folder." >&2
    echo "Fix: replay_folder_test.sh <replay> <corpus folder>" >&2
    exit 2
fi
replay=$1
corpus=$2
work=${TEST_TMPDIR:-${TMPDIR:-/tmp}}/replay_folder
rm -rf "$work"
mkdir -p "$work/two" "$work/empty"
failed=0

fail() {
    echo "replay_folder_test: $1" >&2
    failed=1
}

# The corpus folder: every file of it, counted.
count=$(find "$corpus/" -type f -o -type l | wc -l | tr -d ' ')
out=$("$replay" "$corpus") || fail "the replay failed on $corpus: $out"
case $out in
    *": $count files replayed"*) ;;
    *) fail "on $corpus ($count files) it said: $out" ;;
esac

# Two of its files copied into a folder of their own.
find "$corpus/" -type f -o -type l | head -n 2 | while read -r file; do
    cp "$file" "$work/two/"
done
out=$("$replay" "$work/two") || fail "the replay failed on two files: $out"
case $out in
    *": 2 files replayed"*) ;;
    *) fail "on a folder of two files it said: $out" ;;
esac

# A folder and a file together: the folder's files, then the file.
out=$("$replay" "$work/two" "$work/two/$(ls "$work/two" | head -n 1)") ||
    fail "the replay failed on a folder and a file: $out"
case $out in
    *": 3 files replayed"*) ;;
    *) fail "on a folder of two files and one file it said: $out" ;;
esac

# A folder holding no file fails, saying so.
if err=$("$replay" "$work/empty" 2>&1); then
    fail "an empty folder passed: $err"
fi
case $err in
    *"holds no file"*) ;;
    *) fail "an empty folder's failure did not say so: $err" ;;
esac

if [ "$failed" -ne 0 ]; then
    exit 1
fi
echo "replay_folder_test: every case held"
