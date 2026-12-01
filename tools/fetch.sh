#!/usr/bin/env bash
# Fetch the developer tools the repository locks (ADR 0084): `bash tools/fetch.sh`.
#
#   .pixi-bin/          pixi and gitleaks, each the file whose SHA-256 stands in
#                       checksums.txt
#   .pixi/envs/default  what pixi.lock names, LLVM among it, by pixi install
#                       --locked, which refuses a lock that left pixi.toml
#   bin/                the chosen tools alone, for the front of the PATH: never
#                       the environment's whole bin, which holds a linker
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

case "$(uname -s) $(uname -m)" in
    "Darwin arm64") pixi=aarch64-apple-darwin gitleaks=darwin_arm64 ;;
    "Linux x86_64") pixi=x86_64-unknown-linux-musl gitleaks=linux_x64 ;;
    "Linux aarch64") pixi=aarch64-unknown-linux-musl gitleaks=linux_arm64 ;;
    *)
        fail "No tools are locked for $(uname -s) $(uname -m)." \
            "run it on macOS arm64, or on Linux x86_64 or aarch64"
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
for name in pixi gitleaks; do
    if [ -d "$top/.pixi-bin/$name" ]; then
        fail "tools/.pixi-bin/$name is a folder, where a program goes." \
            "remove it, then $again"
    fi
done
export PIXI_NO_CONFIG=true

# One fetch at a time. The lock of one that was killed is taken: its process is
# gone, or it was killed before it wrote which it was.
lock=$top/.fetch-lock
if ! mkdir "$lock" 2> /dev/null; then
    [ -f "$lock/pid" ] || sleep 1
    other=$(cat "$lock/pid" 2> /dev/null || true)
    if [ -n "$other" ] && kill -0 "$other" 2> /dev/null; then
        fail "Another fetch of the tools is running (process $other)." \
            "wait for it, then $again"
    fi
    rm -f -- "$lock/pid"
    if ! rmdir "$lock" || ! mkdir "$lock"; then
        fail "tools/.fetch-lock could not be taken." "remove it, then $again"
    fi
fi
echo "$$" > "$lock/pid"
work=
# shellcheck disable=SC2329  # the trap calls it
clean_up() {
    if [ -n "$work" ]; then rm -rf -- "$work"; fi
    rm -f -- "$lock/pid"
    rmdir "$lock"
}
trap clean_up EXIT

# What an earlier fetch left when it was killed, and what this one makes.
for old in "$top"/.fetch.*; do
    if [ -d "$old" ] && ! [ -L "$old" ]; then rm -rf -- "$old"; fi
done
work=$(mktemp -d "$top/.fetch.XXXXXX")

digest() { # file
    if command -v sha256sum > /dev/null; then
        sha256sum < "$1" | cut -d ' ' -f 1
    else
        shasum -a 256 < "$1" | cut -d ' ' -f 1
    fi
}

# The line of checksums.txt for an archive, as `<sha256> <url>`.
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

pixi_line=$(pinned pixi- "$pixi.tar.gz")
gitleaks_line=$(pinned gitleaks_ "_$gitleaks.tar.gz")

# Make one program ready, unless it is in place already: the note beside it names
# its archive's SHA-256 and its own. The note spares a download and proves
# nothing: whoever replaces the program can replace it too.
ready=()
program() { # name, sha256 and url
    local name=$1 sha=${2%% *} url=${2#* }
    local note=$top/.pixi-bin/$name.sha256 archive=$work/$name.tar.gz actual
    if [ -x "$top/.pixi-bin/$name" ] && [ -f "$note" ] &&
        [ "$(cat "$note")" = "$sha $(digest "$top/.pixi-bin/$name")" ]; then
        return
    fi
    # -q first: no .curlrc, which may name other files to write.
    curl -q --fail --location --proto =https --silent --show-error \
        --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
        --output "$archive" "$url" ||
        fail "$name could not be downloaded from $url." "check the network, then $again"
    actual=$(digest "$archive")
    [ "$actual" = "$sha" ] ||
        fail "$url is not the pinned $name: its SHA-256 is $actual, not $sha." \
            "find out why it changed before pinning it in tools/checksums.txt"
    mkdir "$work/$name.d"
    tar -xz --no-same-owner -f "$archive" -C "$work/$name.d" "$name"
    chmod 755 "$work/$name.d/$name"
    actual=$(digest "$work/$name.d/$name")
    ready+=("$name $sha $actual")
}
program pixi "$pixi_line"
program gitleaks "$gitleaks_line"

# Both are whole before either is put in place. The note goes last: without it,
# what a kill left is fetched again.
mkdir -p "$top/.pixi-bin"
for one in ${ready[@]+"${ready[@]}"}; do
    name=${one%% *}
    rm -f -- "$top/.pixi-bin/$name.sha256"
    mv -f "$work/$name.d/$name" "$top/.pixi-bin/$name"
    echo "${one#* }" > "$work/note"
    mv "$work/note" "$top/.pixi-bin/$name.sha256"
done

"$top/.pixi-bin/pixi" install --locked ||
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
# commitlint's own script looks for node on the PATH and for its files under
# CONDA_PREFIX, which an activated environment alone sets.
cat > "$work/bin/commitlint" << 'EOF'
#!/bin/sh
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
env=$here/../.pixi/envs/default
exec "$env/bin/node" "$env/lib/node_modules/@commitlint/cli/cli.js" "$@"
EOF
chmod 755 "$work/bin/commitlint"

listed() { # folder: each link's target, each file's digest and whether it runs
    local entry
    for entry in "$1"/* "$1"/.[!.]* "$1"/..?*; do
        if [ -L "$entry" ]; then
            echo "${entry##*/} $(readlink "$entry")"
        elif [ -d "$entry" ]; then
            echo "${entry##*/} folder"
        elif [ -x "$entry" ]; then
            echo "${entry##*/} $(digest "$entry") runs"
        elif [ -e "$entry" ]; then
            echo "${entry##*/} $(digest "$entry")"
        fi
    done
}

if [ -L "$top/bin" ] || ! [ -d "$top/bin" ] ||
    [ "$(listed "$top/bin")" != "$(listed "$work/bin")" ]; then
    if [ -e "$top/bin" ] || [ -L "$top/bin" ]; then mv "$top/bin" "$work/old"; fi
    mv "$work/bin" "$top/bin"
fi
