#!/usr/bin/env bash
# Runs its arguments, a command, with Bazel's own answers in its environment:
# SQ_OUTPUT_BASE (bazel info output_base) and SQ_REPOSITORY_CACHE (bazel info
# repository_cache), what the Windows probe
# (//engine/bazel/toolchain/probe/windows:shell_test) reads. bazel.yml's step
# "Where Bazel keeps its files on Windows" writes them on GitHub's runners;
# the Windows machine (validation/_windows_vm.py) runs just under this script,
# in the same ssh command, since no variable crosses from one ssh command to
# the next. Run in the checkout, after tools/fetch.sh and
# tools/bazel_cache_rc.sh:
#   bash tools/bazel_info_env.sh just test local engine
set -u

answer() { # what: bazel info's answer, Windows' line end taken off
    local said
    said=$(tools/bin/bazel info "$1") || return 1
    printf '%s' "${said%$'\r'}"
}

base=$(answer output_base) || base=
repository=$(answer repository_cache) || repository=
if [ -z "$base" ] || [ -z "$repository" ]; then
    printf '%s\n' "bazel info gave no output base ('$base') or no repository cache ('$repository'), so the command was not run." >&2
    echo "Fix: run bash tools/fetch.sh and bash tools/bazel_cache_rc.sh . in the checkout, read Bazel's message above, then the same command again" >&2
    exit 1
fi
export SQ_OUTPUT_BASE="$base" SQ_REPOSITORY_CACHE="$repository"
exec "$@"
