#!/usr/bin/env bash
# Fetch the developer tools the repository locks (ADR 0084):
#
#   bash tools/fetch.sh         what is missing, or is not the locked one's version
#   bash tools/fetch.sh deep    the environment afresh, with nothing of pixi's
#                               cache: what `python -m validation._tools` asks for
#
#   .pixi-bin/          also the fetch's work folder and lock (.fetch.*,
#                       .fetch-lock), so that in the Linux build machine, where
#                       it is the machine's own volume and tools/ is the Mac's,
#                       a fetch writes nothing into the shared folder.
#                       pixi, gitleaks, bazel and buildifier: checksums.txt has
#                       the SHA-256 of pixi's and gitleaks' archives and of the
#                       program in each, and of Bazel's and buildifier's release
#                       binaries, each its own program
#   .pixi/envs/default  what pixi.lock names, LLVM among it, by pixi install
#                       --locked, which refuses a lock that left pixi.toml
#   bin/                the chosen tools alone, for the front of the PATH: never
#                       the environment's whole bin, which holds a linker
#
# On Windows (Git's bash) it fetches Bazel alone, bazel.exe, copied into bin/:
# pixi.lock has no Windows platform, and no check runs there (ADR 0084). The
# processor is the registry's, as `just runner check` reads it: Git's bash is
# an x64 program, emulated on arm64, so its uname -m says x86_64 there.
#
# What is there already is kept, so it costs a second when nothing changed. It
# needs bash, curl and tar, and no Python: it runs before anything else does.
set -euo pipefail

fail() { # what, fix
    echo "$1" >&2
    echo "Fix: $2" >&2
    exit 1
}

# With CDPATH set, cd may lead to another checkout's folder of the same name.
unset CDPATH
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
top=$PWD
# Every removal below is under this folder, so it must be the one it says it is.
[ -f "$top/fetch.sh" ] && [ -f "$top/pixi.toml" ] ||
    fail "$top is not the repository's tools folder." "run the script from a whole checkout"
environment=$top/.pixi/envs/default
again="bash tools/fetch.sh"
depth=${1:-fast}
case "$depth" in
    fast | deep) ;;
    *) fail "tools/fetch.sh takes nothing, or deep, and not '$depth'." "$again" ;;
esac

# Git's bash names the system MINGW64_NT-<version> or MSYS_NT-<version>. exe is
# the suffix of Bazel's release binary and of the program in place, Windows'
# alone.
windows=
exe=
case "$(uname -s) $(uname -m)" in
    MINGW* | MSYS*)
        windows=yes exe=.exe
        processor=$(reg query 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' //v PROCESSOR_ARCHITECTURE 2> /dev/null |
            tr -d '\r' | awk '$1 == "PROCESSOR_ARCHITECTURE" { print $3 }') || processor=
        case "$processor" in
            AMD64) bazel=windows-x86_64 ;;
            ARM64) bazel=windows-arm64 ;;
            *)
                fail "No tools are locked for $(uname -s) $(uname -m), whose processor the registry names '${processor:-nothing}'." \
                    "run it on Windows x64 or arm64, whose registry names AMD64 or ARM64"
                ;;
        esac
        ;;
    "Darwin arm64")
        pixi=aarch64-apple-darwin gitleaks=darwin_arm64 bazel=darwin-arm64
        buildifier=darwin-arm64
        ;;
    "Linux x86_64")
        pixi=x86_64-unknown-linux-musl gitleaks=linux_x64 bazel=linux-x86_64
        buildifier=linux-amd64
        ;;
    "Linux aarch64")
        pixi=aarch64-unknown-linux-musl gitleaks=linux_arm64 bazel=linux-arm64
        buildifier=linux-arm64
        ;;
    *)
        fail "No tools are locked for $(uname -s) $(uname -m)." \
            "run it on macOS arm64, or on Linux x86_64 or aarch64, or on Windows x64 or arm64"
        ;;
esac

# Nothing is written through a link, and pixi reads no settings but its lock's:
# the user's may move the environment, and these it reads whatever it is told.
for place in .pixi-bin .pixi .pixi/envs .pixi/envs/default; do
    if [ -L "$top/$place" ]; then
        fail "tools/$place is a link, and what it leads to is not this checkout's." \
            "remove the link, then $again"
    fi
done
if [ -e "$top/.pixi/config.toml" ]; then
    fail "tools/.pixi/config.toml holds settings that change what pixi installs." \
        "remove it, then $again"
fi
for name in pixi gitleaks "bazel$exe" buildifier; do
    if [ -d "$top/.pixi-bin/$name" ]; then
        fail "tools/.pixi-bin/$name is a folder, where a program goes." \
            "remove it, then $again"
    fi
done
# Of pixi's variables only where its cache is stays: others change what it
# installs, or stop it.
for variable in $(compgen -e); do
    case "$variable" in
        PIXI_CACHE_DIR | RATTLER_CACHE_DIR) ;;
        PIXI_* | CONDA_* | RATTLER_*) unset "$variable" ;;
    esac
done
export PIXI_NO_CONFIG=true

# pixi's packages go to <root>/pixi, the cache root always tools/cache_root.sh's
# (this script runs outside just too), which refuses an SQ_CACHE that is no
# whole path. A cache the caller named stays; with no SQ_CACHE and no checkout
# to find a root by, pixi keeps its own default.
if [ -z "${PIXI_CACHE_DIR:-}${RATTLER_CACHE_DIR:-}" ] && [ -f "$top/cache_root.sh" ]; then
    if [ -n "${SQ_CACHE:-}" ]; then
        root=$(bash "$top/cache_root.sh") || exit 1 # its refusal says why, and its Fix:
    else
        root=$(bash "$top/cache_root.sh" 2> /dev/null) || root=
    fi
    if [ -n "$root" ]; then
        mkdir -p "$root/pixi"
        export PIXI_CACHE_DIR=$root/pixi RATTLER_CACHE_DIR=$root/pixi
    fi
fi

# One fetch at a time. The lock of one that was killed is taken by one alone, when
# its process is gone, or was killed before it wrote which it was, and when no
# pixi of its still writes.
hold=$top/.pixi-bin
mkdir -p "$hold"
lock=$hold/.fetch-lock
take=$hold/.fetch-take
alive() { # a file that names a process
    local process
    process=$(cat "$1" 2> /dev/null || true)
    [ -n "$process" ] && kill -0 "$process" 2> /dev/null && echo "$process"
}
refuse() { # the process
    fail "Another fetch of the tools is running (process $1)." \
        "wait for it, then $again; if that process is no fetch, remove tools/.pixi-bin/.fetch-lock"
}
if ! mkdir "$lock" 2> /dev/null; then
    [ -d "$lock" ] || fail "tools/.pixi-bin/.fetch-lock is no folder." "remove it, then $again"
    [ -f "$lock/pid" ] || sleep 1
    if other=$(alive "$lock/pid") || other=$(alive "$lock/pixi"); then refuse "$other"; fi
    mkdir "$take" 2> /dev/null ||
        fail "Another fetch takes a killed one's lock (tools/.pixi-bin/.fetch-take)." \
            "wait for it, then $again; if no fetch is running, remove that folder"
    if other=$(alive "$lock/pid") || other=$(alive "$lock/pixi"); then
        rmdir "$take"
        refuse "$other"
    fi
    echo "$$" > "$lock/pid"
    rm -f -- "$lock/pixi"
    rmdir "$take"
fi
echo "$$" > "$lock/pid"

# Put back the environment that a deep fetch put aside and did not replace.
give_back() { # the folder it is in
    if [ -d "$1/environment" ]; then
        if [ -e "$environment" ]; then mv "$environment" "$1/failed"; fi
        mkdir -p "${environment%/*}"
        mv "$1/environment" "$environment"
    fi
}
work=
child=
starting=
# shellcheck disable=SC2329  # the trap calls it
clean_up() {
    # A signal that comes between pixi's start and `child=$!` finds child
    # empty, and pixi would live on: $! names it then (seen on a Linux
    # runner, where the test's pixi signalled the script before that). One
    # just before the start finds $! unset, which set -u would refuse.
    if [ -n "$starting" ]; then
        set +u
        child=$!
        set -u
    fi
    if [ -n "$child" ]; then
        kill "$child" 2> /dev/null || true
        wait "$child" 2> /dev/null || true
    fi
    if [ -n "$work" ]; then
        give_back "$work"
        discard "$work"
    fi
    # Another's lock, taken while this fetch was held up, is left to it.
    if [ "$(cat "$lock/pid" 2> /dev/null)" = "$$" ]; then
        rm -f -- "$lock/pid" "$lock/pixi"
        rmdir "$lock"
    fi
}
discard() { # a folder of this script's, some of whose folders may be read-only
    chmod -R u+w "$1"
    rm -rf -- "$1"
}
trap clean_up EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# What an earlier fetch left when it was killed, and what this one makes. (Before
# the work moved into .pixi-bin it lay in tools/ as .fetch.*, git-ignored: such a
# folder may be removed.)
aside=
for old in "$hold"/.fetch.*; do
    if [ -d "$old" ] && ! [ -L "$old" ] && [ -d "$old/environment" ]; then
        [ -z "$aside" ] ||
            fail "Two environments were put aside, in $aside and in ${old##*/}." \
                "remove one of the two folders of tools/, then $again"
        aside=${old##*/}
    fi
done
for old in "$hold"/.fetch.*; do
    if [ -d "$old" ] && ! [ -L "$old" ]; then
        give_back "$old"
        discard "$old"
    fi
done
work=$(mktemp -d "$hold/.fetch.XXXXXX")

digest() { # file
    if command -v sha256sum > /dev/null; then
        sha256sum < "$1" | cut -d ' ' -f 1
    else
        shasum -a 256 < "$1" | cut -d ' ' -f 1
    fi
}

# The line of checksums.txt for an archive, as `<sha256> <url>`, or for the program
# in one, as `<sha256> <archive>:<program>`.
pinned() { # how the archive's name starts, and how it ends
    local found='' sha='' url=''
    if grep -q $'\r' checksums.txt; then
        fail "tools/checksums.txt has Windows line ends." "write it with plain ones"
    fi
    while read -r sha url || [ -n "$sha" ]; do
        case "${url##*/}" in
            "$1"*"$2")
                [ -z "$found" ] || fail "tools/checksums.txt has two lines for $1*$2." \
                    "keep the one that is meant"
                found="$sha $url"
                ;;
        esac
    done < checksums.txt
    [ -n "$found" ] || fail "tools/checksums.txt names no $1 for this machine ($2)." \
        "add its line, the SHA-256 and the address"
    echo "$found"
}

bazel_line=$(pinned bazel- "-$bazel$exe")
# Which binary this place takes, said: on Windows the registry chose it.
echo "Bazel: ${bazel_line#* }"
if [ -z "$windows" ]; then
    pixi_line=$(pinned pixi- "$pixi.tar.gz")
    pixi_own=$(pinned pixi- "$pixi.tar.gz:pixi")
    gitleaks_line=$(pinned gitleaks_ "_$gitleaks.tar.gz")
    gitleaks_own=$(pinned gitleaks_ "_$gitleaks.tar.gz:gitleaks")
    buildifier_line=$(pinned buildifier "-$buildifier")
fi

# Make one program ready, unless the pinned one is in place already.
ready=()
in_place() { # name, its program's SHA-256
    [ -x "$top/.pixi-bin/$1" ] && ! [ -L "$top/.pixi-bin/$1" ] &&
        [ "$(digest "$top/.pixi-bin/$1")" = "$2" ]
}
download() { # name, address, file
    # -q first: no .curlrc, which may name other files to write.
    curl -q --fail --location --proto =https --silent --show-error \
        --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
        --retry 4 --retry-all-errors \
        --output "$3" "$2" ||
        fail "$1 could not be downloaded from $2." "check the network, then $again"
}
program() { # name, its archive's line, its own line
    local name=$1 sha=${2%% *} url=${2#* } own=${3%% *}
    local archive=$work/$name.tar.gz actual
    if in_place "$name" "$own"; then return; fi
    download "$name" "$url" "$archive"
    actual=$(digest "$archive")
    [ "$actual" = "$sha" ] ||
        fail "$url is not the pinned $name: its SHA-256 is $actual, not $sha." \
            "find out why it changed before pinning it in tools/checksums.txt"
    mkdir "$work/$name.d"
    tar -xz --no-same-owner -f "$archive" -C "$work/$name.d" "$name"
    chmod 755 "$work/$name.d/$name"
    actual=$(digest "$work/$name.d/$name")
    [ "$actual" = "$own" ] ||
        fail "$name in $url has the SHA-256 $actual, not $own." \
            "find out why before pinning it in tools/checksums.txt"
    ready+=("$name")
}
# A program served as itself, with no archive: Bazel's and buildifier's release
# binaries.
binary() { # name, its line
    local name=$1 sha=${2%% *} url=${2#* } actual
    if in_place "$name" "$sha"; then return; fi
    mkdir "$work/$name.d"
    download "$name" "$url" "$work/$name.d/$name"
    actual=$(digest "$work/$name.d/$name")
    [ "$actual" = "$sha" ] ||
        fail "$url is not the pinned $name: its SHA-256 is $actual, not $sha." \
            "find out why it changed before pinning it in tools/checksums.txt"
    chmod 755 "$work/$name.d/$name"
    ready+=("$name")
}
if [ -n "$windows" ]; then
    echo "pixi, gitleaks and buildifier are not fetched on Windows: tools/pixi.lock has no Windows platform, and no check runs there (ADR 0084)."
else
    program pixi "$pixi_line" "$pixi_own"
    program gitleaks "$gitleaks_line" "$gitleaks_own"
fi
binary "bazel$exe" "$bazel_line"
[ -n "$windows" ] || binary buildifier "$buildifier_line"

# Each is whole before any is put in place.
mkdir -p "$top/.pixi-bin"
for name in ${ready[@]+"${ready[@]}"}; do
    mv -f "$work/$name.d/$name" "$top/.pixi-bin/$name"
done

mode_of() { # file: its permission bits, as GNU stat or BSD stat says them
    stat -c %a "$1" 2> /dev/null || stat -f %Lp "$1"
}
device_of() { # path: the device it is on
    stat -c %d "$1" 2> /dev/null || stat -f %d "$1"
}
listed() { # folder: each link's target, each file's digest and mode
    local entry
    for entry in "$1"/* "$1"/.[!.]* "$1"/..?*; do
        if [ -L "$entry" ]; then
            echo "${entry##*/} $(readlink "$entry")"
        elif [ -d "$entry" ]; then
            echo "${entry##*/} folder"
        elif [ -x "$entry" ]; then
            echo "${entry##*/} $(digest "$entry") runs $(mode_of "$entry")"
        elif [ -e "$entry" ]; then
            echo "${entry##*/} $(digest "$entry") $(mode_of "$entry")"
        fi
    done
}
# bin/ is put in place whole, unless it holds what it should already.
place_bin() {
    if [ -L "$top/bin" ] || ! [ -d "$top/bin" ] ||
        [ "$(listed "$top/bin")" != "$(listed "$work/bin")" ]; then
        # Across devices mv copies, and not atomically: in the Linux machine
        # tools/bin is the Mac's, shared, and is left as it is.
        if [ "$(device_of "$work")" != "$(device_of "$top")" ]; then
            fail "tools/bin is shared, and differs from what this fetch would place." \
                "run bash tools/fetch.sh on the Mac first, then $again"
        fi
        if [ -e "$top/bin" ] || [ -L "$top/bin" ]; then mv "$top/bin" "$work/old"; fi
        mv "$work/bin" "$top/bin"
    fi
}

# Windows' bin/ holds Bazel alone, a copy: a link made by Git's bash is a
# copy, or nothing, unless Windows lets the user make links.
if [ -n "$windows" ]; then
    mkdir "$work/bin"
    cp "$top/.pixi-bin/bazel.exe" "$work/bin/bazel.exe"
    place_bin
    exit 0
fi

# Afresh: the old environment is put aside, and put back unless the new one is
# whole.
# The cache is an empty one, since an installed file may share its bytes with the
# cache's, so that the damage to the one is the other's.
if [ "$depth" = deep ]; then
    # A volume of its own (the Linux build machine's): the environment would be
    # moved out of it, into the shared folder.
    if [ -d "$top/.pixi" ] &&
        { { command -v mountpoint > /dev/null && mountpoint -q "$top/.pixi"; } ||
            [ "$(device_of "$top/.pixi")" != "$(device_of "$top")" ]; }; then
        fail "tools/.pixi is a mount point, a volume of its own, and deep would move its environment out of it." \
            "recreate the machine's tools/.pixi volume to start afresh, then $again"
    fi
    export PIXI_CACHE_DIR=$work/cache RATTLER_CACHE_DIR=$work/cache
    mkdir "$work/cache"
    if [ -d "$environment" ]; then mv "$environment" "$work/environment"; fi
fi
# Behind, and waited for, so that a signal ends both.
starting=yes
"$top/.pixi-bin/pixi" install --locked &
child=$!
starting=
echo "$child" > "$lock/pixi"
if wait "$child"; then installed=yes; else installed=; fi
child=
[ -n "$installed" ] ||
    fail "pixi did not install what tools/pixi.lock names." \
        "read its message above; after an edit of tools/pixi.toml: cd tools && .pixi-bin/pixi lock"

for part in bin/node lib/node_modules/@commitlint/cli/cli.js; do
    [ -e "$environment/$part" ] ||
        fail "The environment holds no $part." "remove tools/.pixi, then $again"
done
mkdir "$work/bin"
for tool in cmake ctest ninja ccache actionlint zizmor include-what-you-use iwyu_tool.py; do
    [ -x "$environment/bin/$tool" ] ||
        fail "The environment holds no $tool." "remove tools/.pixi, then $again"
    ln -s "../.pixi/envs/default/bin/$tool" "$work/bin/$tool"
done
ln -s ../.pixi-bin/gitleaks "$work/bin/gitleaks"
# Bazel is a script, not a link: it writes .bazelrc.cache, Bazel's three stores
# in the cache root (tools/cache_root.sh, through tools/bazel_cache_rc.sh), then
# runs the pinned binary with its arguments as given. The workspace is the
# folder holding MODULE.bazel found upward from the caller's, as Bazel finds it;
# with none, it writes nothing.
cat > "$work/bin/bazel" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
workspace=$PWD
while [ ! -f "$workspace/MODULE.bazel" ] && [ "$workspace" != / ]; do
    workspace=$(dirname -- "$workspace")
done
if [ -f "$workspace/MODULE.bazel" ]; then
    bash "$here/../bazel_cache_rc.sh" "$workspace" # names cache_root.sh's root
fi
exec "$here/../.pixi-bin/bazel" "$@"
WRAPPER
chmod 755 "$work/bin/bazel"
ln -s ../.pixi-bin/buildifier "$work/bin/buildifier"
ln -s ../commitlint "$work/bin/commitlint"

place_bin

# Whole: what was put aside is not put back.
if [ -d "$work/environment" ]; then mv "$work/environment" "$work/replaced"; fi
