#!/usr/bin/env bash
# The Windows probe (//engine/bazel/toolchain/probe/windows:shell_test, part
# 8a of the move to Bazel, rulings 5 and 6): Bazel on a Windows runner, as
# bazel.yml sets it up, compiling nothing. Each check fails with its Fix:
# line, and every one runs however another ended:
#
# - the shell is bash, and Git for Windows' (BAZEL_SH), not WSL's under
#   System32;
# - this test's runfiles are a tree of links (build:windows --enable_runfiles
#   in .bazelrc, startup --windows_enable_symlinks in the runner's home
#   .bazelrc), not a manifest alone, nor copies;
# - Bazel's output base (bazel info output_base, given as SQ_OUTPUT_BASE) is
#   under the short root C:/sqb (engine/bazel/windows_runner.bazelrc), for
#   MSVC's 260-character paths, or under the root SQ_BAZEL_OUTPUT_ROOT names
#   when set: the Windows machine's D:/sqb (validation/_windows_vm.py), which
#   GitHub's runners never set;
# - the stores bazel.yml saves are in the cache root (SQ_CACHE, which
#   bazel.yml sets and tools/bazel_cache_rc.sh writes into .bazelrc.cache):
#   the root is of Windows' spelling, C:/Users/..., since Bazel, ccache
#   (DuckDB's, which engine/bazel/toolchain/repos.bzl puts in the root) and
#   actions/cache all read it, where Git's /c/Users/... would put the stores
#   where no native program and no save finds them, and every run would be
#   cold while green; the repository cache (bazel info repository_cache,
#   SQ_REPOSITORY_CACHE) is the root's bazel-repo, and the disk cache, made
#   by Bazel at each command's start, its bazel-disk;
# - this script's bytes hold no carriage return (.gitattributes: eol=lf);
#
# and it prints the longest path under the output base so far.
set -u

failed=0
fail() { # what, fix
    printf 'FAIL: %s\n' "$1" >&2
    printf 'Fix: %s\n' "$2" >&2
    failed=1
}
# A Windows path with its separators forward and its letters small, to
# compare: Windows' paths are the same whatever their case.
plain() {
    printf '%s' "$1" | tr '\\' '/' | tr '[:upper:]' '[:lower:]'
}
# Whether the path $1 is the folder $2 or under it.
under() {
    case "$(plain "$1")" in
        "$(plain "$2")" | "$(plain "$2")"/*) return 0 ;;
    esac
    return 1
}
have_cygpath=
if command -v cygpath > /dev/null 2>&1; then have_cygpath=yes; fi

# The shell.
if [ -z "${BASH_VERSION:-}" ]; then
    fail "this script does not run under bash" \
        "set BAZEL_SH to C:\\Program Files\\Git\\bin\\bash.exe (bazel.yml)"
elif [ -z "$have_cygpath" ]; then
    fail "bash $BASH_VERSION at $BASH has no cygpath: it is not Git for Windows' bash" \
        "set BAZEL_SH to C:\\Program Files\\Git\\bin\\bash.exe (bazel.yml)"
else
    shell=$(cygpath -m "$BASH")
    echo "bash $BASH_VERSION, $shell"
    case "$(plain "$shell")" in
        */system32/*)
            fail "bash is WSL's ($shell), not Git for Windows'" \
                "set BAZEL_SH to C:\\Program Files\\Git\\bin\\bash.exe (bazel.yml)"
            ;;
        */git/*) ;;
        *)
            fail "bash at $shell is not under Git for Windows' folder" \
                "set BAZEL_SH to C:\\Program Files\\Git\\bin\\bash.exe (bazel.yml)"
            ;;
    esac
fi

# The runfiles.
own=${TEST_SRCDIR:-}/_main/engine/bazel/toolchain/probe/windows/shell_test.sh
if [ "${RUNFILES_MANIFEST_ONLY:-0}" = 1 ]; then
    fail "the runfiles are a manifest alone (RUNFILES_MANIFEST_ONLY=1)" \
        "keep build:windows --enable_runfiles in .bazelrc"
elif [ -z "${TEST_SRCDIR:-}" ] || ! [ -d "$TEST_SRCDIR" ]; then
    fail "no runfiles tree: TEST_SRCDIR is '${TEST_SRCDIR:-}'" \
        "keep build:windows --enable_runfiles in .bazelrc"
elif ! [ -L "$own" ]; then
    fail "$own is no link: the runfiles are copies" \
        "copy engine/bazel/windows_runner.bazelrc (startup --windows_enable_symlinks) to the runner's home .bazelrc (bazel.yml)"
else
    echo "runfiles: a tree of links, $own -> $(readlink "$own")"
fi

# The output base.
base=${SQ_OUTPUT_BASE:-}
root=${SQ_BAZEL_OUTPUT_ROOT:-C:/sqb}
if [ -z "$base" ]; then
    fail "SQ_OUTPUT_BASE is not set" \
        "bazel.yml writes it from bazel info output_base before the tests, and the Windows machine's tools/bazel_info_env.sh"
elif ! under "$base" "$root"; then
    fail "the output base $base is not under $root" \
        "copy engine/bazel/windows_runner.bazelrc to the runner's home .bazelrc (bazel.yml), or, in the Windows machine, check that its home .bazelrc names SQ_BAZEL_OUTPUT_ROOT's root"
else
    echo "output base: $base"
fi

# The stores, where actions/cache saves them: in the cache root.
stores=${SQ_CACHE:-}
case "$stores" in
    [A-Za-z]:[\\/]*) ;;
    *) stores= ;;
esac
if [ -z "$stores" ]; then
    fail "the cache root SQ_CACHE is '${SQ_CACHE:-}', not a path of Windows' spelling, so DuckDB's ccache and the saves would not find the stores" \
        "let bazel.yml's step 'The cache root, SQ_CACHE' write it from cygpath -m \"\$USERPROFILE\""
else
    echo "the cache root: $stores"
    repository=${SQ_REPOSITORY_CACHE:-}
    if [ "$(plain "$repository")" != "$(plain "$stores/bazel-repo")" ]; then
        fail "the repository cache is '$repository', not $stores/bazel-repo" \
            "run bash tools/bazel_cache_rc.sh \"\$PWD\" before Bazel first starts (bazel.yml), and keep bazel.yml giving bazel info repository_cache as SQ_REPOSITORY_CACHE"
    else
        echo "repository cache: $repository"
    fi
    disk=$stores/bazel-disk
    if [ -n "$have_cygpath" ] && [ -d "$(cygpath -u "$disk")" ]; then
        echo "disk cache: $disk"
    else
        fail "no disk cache at $disk, which Bazel makes at each command's start" \
            "run bash tools/bazel_cache_rc.sh \"\$PWD\" before Bazel first starts (bazel.yml), which writes --disk_cache into .bazelrc.cache"
    fi
fi

# Line ends.
script=$0
if [ -f "$own" ]; then script=$own; fi
returns=$(tr -cd '\r' < "$script" | wc -c | tr -d ' ')
if [ "$returns" != 0 ]; then
    fail "$script holds $returns carriage returns: the checkout converted its line ends" \
        "keep .gitattributes' eol=lf, and core.autocrlf from overriding it"
else
    echo "line ends: none of Windows' in $script"
fi

# The longest path so far, the 260-character limit in mind: a report, no
# check. The walk is bounded, since the output base grows with each row of the
# full tier: unbounded it took 14 s in dev, 23 s in debug and past the test's
# 60 s in release (windows-arm64, run 48113505927).
if [ -n "$base" ] && [ -n "$have_cygpath" ] && [ -d "$(cygpath -u "$base")" ]; then
    paths=${TEST_TMPDIR:-/tmp}/paths.txt
    timeout 15 find "$(cygpath -u "$base")" > "$paths" 2> /dev/null
    if [ $? != 124 ]; then
        longest=$(awk '{ if (length($0) > n) { n = length($0); p = $0 } } END { print n " " p }' "$paths")
        echo "the longest path under the output base so far: ${longest%% *} characters, $(cygpath -m "${longest#* }")"
    else
        echo "the longest path under the output base: not measured, the walk took over 15 s"
    fi
fi

exit "$failed"
