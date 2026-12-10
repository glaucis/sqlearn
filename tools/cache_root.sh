#!/usr/bin/env bash
# Print the cache root, one folder a machine, creating it if it is missing:
#
#   SQ_CACHE            the root, when set: a whole path (in Git for Windows'
#                       bash also one from a drive, C:/... or C:\..., the
#                       spelling Bazel, ccache and actions/cache read there)
#   otherwise           sqlearn_cache beside the main checkout, whichever
#                       worktree asks (the parent of git's common directory)
#
# Quiet but for the path on stdout; a refusal goes to stderr with a Fix: line.
set -euo pipefail

fail() { # what, fix
    echo "$1" >&2
    echo "Fix: $2" >&2
    exit 1
}

root=${SQ_CACHE:-}
if [ -n "$root" ]; then
    whole=no
    case "$root" in
    /*) whole=yes ;;
    [A-Za-z]:[/\\]*)
        case "$(uname -s)" in
        MINGW* | MSYS* | CYGWIN*) whole=yes ;;
        esac
        ;;
    esac
    if [ "$whole" = no ]; then
        fail "SQ_CACHE must be a whole path, and is '$root'." "unset it, or name the folder from / (on Windows, from its drive, as C:/...)"
    fi
else
    common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) ||
        fail "No git checkout here, so there is no place for the cache root." "run it inside the sqlearn checkout, or set SQ_CACHE to a whole path"
    main=$(dirname "$common")
    root=$(dirname "$main")/sqlearn_cache
fi

mkdir -p "$root"
printf '%s\n' "$root"
