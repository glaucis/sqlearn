# MathJax 4 and its font package (released together, one version), from the npm registry, with sha512 integrities
mathjax_version := "4.1.3"
mathjax_integrity := "sha512-BN/8Pkgn7G1pIDYJqd9md+JHsE/jydSYbyOZnSdSA0WziuVO8mRxdYiWFumkVVly/8U+hm9DpIIoWuvySverzw=="
font_integrity := "sha512-gzAB3dFHilHX1l5x2xUqRL+1jDQt3Fyza1DkEMVXWC4E8SvsGdlgEza47HYi2WhVcgfkvf4zgUGzuhbq3Pjlew=="

# Mull (mutation testing, development only), from its GitHub release for macOS arm64: the runner, and the frontend plugin for LLVM 23, with their sha256 digests
mull_version := "0.39.1"
mull_runner_sha256 := "2ffeb4d0d91199c4c7588b26f018e70a057b2fd784f01421bcbdea0592106e3b"
mull_plugin_sha256 := "73521db507f6483b01cb72a263f7c3079164b34c77a771fbc873d87df7ba04bd"

# Fetch Mull's runner and its LLVM 23 plugin into engine/build/mull/<version>/, checking their digests; skipped when they are there; marks engine/build/mull used either way
[group('setup')]
fetch-mull:
    #!/usr/bin/env bash
    set -euo pipefail
    dest="engine/build/mull/{{ mull_version }}"
    if [ -x "$dest/bin/mull-runner" ] && [ -f "$dest/lib/mull-ir-frontend-23" ]; then
        touch engine/build/mull/.sq-last-used
        exit 0
    fi
    if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
        echo "fetch-mull fetches Mull's macOS arm64 release; this is $(uname -s) $(uname -m)." >&2
        echo "Fix: install Mull {{ mull_version }} for LLVM 23 from https://github.com/mull-project/mull/releases into engine/build/mull/{{ mull_version }}/" >&2
        exit 1
    fi
    mkdir -p engine/build/mull
    tmp=$(mktemp -d engine/build/mull/.fetch.XXXXXX)
    trap 'rm -rf "$tmp"' EXIT
    release="https://github.com/mull-project/mull/releases/download/{{ mull_version }}"
    fetch() { # name, sha256
        curl --fail --location --silent --show-error --output "$tmp/$1" "$release/$1"
        actual=$(shasum -a 256 "$tmp/$1" | cut -d ' ' -f 1)
        if [ "$actual" != "$2" ]; then
            echo "$1: sha256 $actual does not match $2" >&2
            exit 1
        fi
        unzip -q -o "$tmp/$1" -d "$tmp/out"
    }
    fetch "Mull-{{ mull_version }}-macOS-aarch64-26.7.2.zip" "{{ mull_runner_sha256 }}"
    fetch "Mull-23-{{ mull_version }}-LLVM-23.1.4-macOS-aarch64-26.7.2.zip" "{{ mull_plugin_sha256 }}"
    rm -rf "$dest" && mv "$tmp/out" "$dest"
    touch engine/build/mull/.sq-last-used

# Download Python's and DuckDB's intersphinx inventories into docs/_inventories
[group('docs')]
fetch-inventories:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p docs/_inventories
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    fetch() {
        curl --fail --location --silent --show-error --output "$tmp/$1.inv" "$2"
        uv run --locked python -m sphinx.ext.intersphinx "$tmp/$1.inv" >/dev/null
        mv "$tmp/$1.inv" "docs/_inventories/$1.inv"
    }
    fetch python https://docs.python.org/3/objects.inv
    fetch duckdb https://duckdb.org/docs/2.0/clients/python/reference/objects.inv

# Copy MathJax's CHTML output and its fonts into docs/_static/mathjax
[group('docs')]
fetch-mathjax:
    #!/usr/bin/env bash
    set -euo pipefail
    dest=docs/_static/mathjax
    stamp=$(printf '%s\n' "{{ mathjax_version }}" "{{ mathjax_integrity }}" "{{ font_integrity }}")
    if [ -f "$dest/.pinned" ] && [ "$(cat "$dest/.pinned")" = "$stamp" ]; then
        echo "MathJax {{ mathjax_version }} is already in $dest, skipped"
        exit 0
    fi
    # Inside docs/_static, so the final move stays on one filesystem.
    tmp=$(mktemp -d docs/_static/.mathjax.XXXXXX)
    trap 'rm -rf "$tmp"' EXIT
    fetch() {
        curl --fail --location --silent --show-error --output "$tmp/$1.tgz" \
            "https://registry.npmjs.org/$2/-/$3-{{ mathjax_version }}.tgz"
        actual=sha512-$(openssl dgst -sha512 -binary "$tmp/$1.tgz" | base64 | tr -d '\n')
        if [ "$actual" != "$4" ]; then
            echo "$2: integrity $actual does not match $4" >&2
            exit 1
        fi
        mkdir "$tmp/$1"
        tar -xzf "$tmp/$1.tgz" -C "$tmp/$1" --strip-components=1
    }
    fetch mathjax mathjax mathjax "{{ mathjax_integrity }}"
    fetch font @mathjax/mathjax-newcm-font mathjax-newcm-font "{{ font_integrity }}"
    test -f "$tmp/mathjax/tex-chtml.js"
    test -d "$tmp/font/chtml/woff2"
    out="$tmp/out"
    mkdir -p "$out/fonts/mathjax-newcm-font"
    cp "$tmp/mathjax/tex-chtml.js" "$tmp/mathjax/LICENSE" "$out/"
    cp -R "$tmp/mathjax/input" "$tmp/mathjax/ui" "$tmp/mathjax/a11y" "$out/"
    cp -R "$tmp/font/chtml" "$out/fonts/mathjax-newcm-font/"
    printf '%s\n' "$stamp" > "$out/.pinned"
    rm -rf "$dest" && mv "$out" "$dest"
