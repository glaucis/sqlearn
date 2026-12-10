#!/usr/bin/env bash
# Write <workspace>/.bazelrc.cache, which .bazelrc imports: Bazel's three stores
# in the cache root (tools/cache_root.sh), one folder a machine, and the root
# itself as SQ_CACHE for the repository rules (engine/bazel/toolchain/repos.bzl
# puts DuckDB's ccache stores there), so a bare tools/bin/bazel and a just
# command give them the same value and nothing is fetched again at a switch.
#
#   bash tools/bazel_cache_rc.sh <workspace>
#
# The file is rewritten only when its text changes, so its modification time
# stays and Bazel's server does not restart. tools/bin/bazel calls it before
# every Bazel command; Windows, which has no wrapper yet, has its jobs call it.
# A refusal of cache_root.sh stops it with that message.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

if [ $# -ne 1 ] || ! [ -d "$1" ]; then
    echo "tools/bazel_cache_rc.sh takes one folder, the workspace." >&2
    echo "Fix: bash tools/bazel_cache_rc.sh <the folder holding MODULE.bazel>" >&2
    exit 1
fi
workspace=$1

root=$(bash "$here/cache_root.sh")

# Bazel's rc files read a quoted value whole: a root with a space is quoted.
quoted() { # path
    case "$1" in
    *[[:space:]\"\'\\]*) printf '"%s"' "$1" ;;
    *) printf '%s' "$1" ;;
    esac
}

new=$(
    printf 'startup --output_user_root=%s\n' "$(quoted "$root/bazel")"
    printf 'common --disk_cache=%s\n' "$(quoted "$root/bazel-disk")"
    printf 'common --repository_cache=%s\n' "$(quoted "$root/bazel-repo")"
    printf 'common --repo_env=SQ_CACHE=%s\n' "$(quoted "$root")"
)

file=$workspace/.bazelrc.cache
if [ -f "$file" ] && [ "$(cat "$file")" = "$new" ]; then
    exit 0
fi
temporary=$(mktemp "$workspace/.bazelrc.cache.XXXXXX")
printf '%s\n' "$new" > "$temporary"
mv -f "$temporary" "$file"
