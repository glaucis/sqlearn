#!/usr/bin/env bash
# Put ccache 4.14.3 into a folder: `bash linux_ccache.sh <folder>`. The project's
# own static build for this processor, refused unless it is the file whose
# SHA-256 stands here (docs/specs/archived/github-actions.md §6.6). Linux's runners run it,
# and so does the container that builds the wheels, whose own ccache is too old.
set -euo pipefail
version=4.14.3
case "$(uname -m)" in
    x86_64) build=x86_64 sha=d553fac006ed93a37342cee9228cf4e13dd66690fa1a8075c54c7bace9b72ae6 ;;
    aarch64) build=aarch64 sha=f13e56bdb02f62b6f08f54ac527a0a7674dff22ea607167f33621fe2f2ded37b ;;
    *)
        echo "There is no pinned ccache for $(uname -m)."
        echo "Fix: add its build and SHA-256 here"
        exit 1
        ;;
esac
name="ccache-$version-linux-$build-musl-static"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --fail --location --silent --show-error --output "$tmp/ccache.tar.xz" "https://github.com/ccache/ccache/releases/download/v$version/$name.tar.xz"
if [ "$(sha256sum "$tmp/ccache.tar.xz" | cut -d " " -f 1)" != "$sha" ]; then
    echo "$name.tar.xz is not the pinned ccache $version."
    echo "Fix: check the release's checksum and pin it here"
    exit 1
fi
tar -xJf "$tmp/ccache.tar.xz" -C "$tmp"
mkdir -p "$1"
install -m 755 "$tmp/$name/ccache" "$1/ccache"
"$1/ccache" --version | head -n 1
