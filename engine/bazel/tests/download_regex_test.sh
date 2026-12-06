#!/bin/sh
# The fetch of every program's debug information
# (//engine/bazel/tests:download_regex_test): .bazelrc's
# --remote_download_regex names the .dSYM's files (macOS) and the .pdb
# (Windows, part 8a's task 6), so a link served from the disk cache brings
# them beside the program. Only the full tier proves the fetch itself, its
# tests running afresh beside cached links (pdb_test.bzl); this holds the line
# by change, at every commit:
#
#   download_regex_test.sh <.bazelrc>
set -u

bazelrc=${1:-}
if [ ! -f "$bazelrc" ]; then
    echo "No .bazelrc to read." >&2
    echo "Fix: download_regex_test.sh <.bazelrc>" >&2
    exit 2
fi
line=$(grep -E '^common --remote_download_regex=' "$bazelrc")
status=0
for pattern in '.*\.dSYM/.*' '.*\.pdb'; do
    if ! printf '%s\n' "${line#*=}" | tr '|' '\n' | grep -qxF "$pattern"; then
        echo "$bazelrc's --remote_download_regex lacks $pattern: '$line'." >&2
        status=1
    fi
done
if [ "$status" -ne 0 ]; then
    echo "Fix: common --remote_download_regex=.*\\.dSYM/.*|.*\\.pdb in .bazelrc" >&2
    exit 1
fi
echo "ok: $line"
