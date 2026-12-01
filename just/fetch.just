# fetch: the pinned downloads, for what is not in uv.lock and not a submodule.
#
#   just fetch local <mathjax | inventories | mull | all> [deep]
#
#   mathjax      MathJax and its fonts, for the docs
#   inventories  Python's and DuckDB's docs indexes, for the links in the docs
#   mull         Mull and its LLVM plugin, for mutation testing
#
# fast skips what is there; deep downloads it again. MathJax and Mull are
# checked against the digests below, so what is fetched is what was chosen;
# the inventories change with the sites they index and have none. No option is
# read. mull exists on macOS alone: the release pinned here is macOS's.
#
# A piece that skips says so only when it is the piece the command named
# (SQ_PIECE): run before another recipe, its skip is not that recipe's.

# Fetch what is named: mathjax, inventories, mull
[group('tasks')]
[positional-arguments]
fetch *words:
    @{{ command }} fetch "$@"

# MathJax 4 and its font package (released together, one version), from the npm registry, with sha512 integrities
mathjax_version := "4.1.3"
mathjax_integrity := "sha512-BN/8Pkgn7G1pIDYJqd9md+JHsE/jydSYbyOZnSdSA0WziuVO8mRxdYiWFumkVVly/8U+hm9DpIIoWuvySverzw=="
font_integrity := "sha512-gzAB3dFHilHX1l5x2xUqRL+1jDQt3Fyza1DkEMVXWC4E8SvsGdlgEza47HYi2WhVcgfkvf4zgUGzuhbq3Pjlew=="

# Mull (mutation testing, development only), from its GitHub release for macOS arm64: the runner, and the frontend plugin for LLVM 23, with their sha256 digests
mull_version := "0.39.1"
mull_runner_sha256 := "2ffeb4d0d91199c4c7588b26f018e70a057b2fd784f01421bcbdea0592106e3b"
mull_plugin_sha256 := "73521db507f6483b01cb72a263f7c3079164b34c77a771fbc873d87df7ba04bd"

# Copy MathJax's CHTML output and its fonts into docs/_static/mathjax
[private]
_fetch-mathjax depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    dest=docs/_static/mathjax
    stamp=$(printf '%s\n' "{{ mathjax_version }}" "{{ mathjax_integrity }}" "{{ font_integrity }}")
    if [ {{ depth }} = fast ] && [ -f "$dest/.pinned" ] && [ "$(cat "$dest/.pinned")" = "$stamp" ]; then
        echo "MathJax {{ mathjax_version }} is already in $dest, skipped"
        if [ "${SQ_PIECE:-}" = fetch-mathjax ]; then echo "MathJax {{ mathjax_version }} is there" > "$SQ_REPORT"; fi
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

# Download Python's and DuckDB's intersphinx inventories into docs/_inventories
[private]
_fetch-inventories depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ {{ depth }} = fast ] && [ -f docs/_inventories/python.inv ] && [ -f docs/_inventories/duckdb.inv ]; then
        if [ "${SQ_PIECE:-}" = fetch-inventories ]; then echo "both inventories are there" > "$SQ_REPORT"; fi
        exit 0
    fi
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

# Marks engine/build/mull used either way, so cleaning leaves it. The plugin is led
# to the LLVM in use, whose path stands in llvm-root: another is fetched again.
# Fetch Mull's runner and its LLVM 23 plugin into engine/build/mull/<version>/, checking their digests
[private]
[metadata('systems=macos')]
_fetch-mull depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    dest="engine/build/mull/{{ mull_version }}"
    if [ {{ depth }} = fast ] && [ -x "$dest/bin/mull-runner" ] && [ -f "$dest/lib/mull-ir-frontend-23" ] &&
        [ "$(cat "$dest/llvm-root" 2> /dev/null)" = "{{ llvm_root }}" ]; then
        touch engine/build/mull/.sq-last-used
        if [ "${SQ_PIECE:-}" = fetch-mull ]; then echo "Mull {{ mull_version }} is there" > "$SQ_REPORT"; fi
        exit 0
    fi
    if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
        echo "fetch mull takes Mull's macOS arm64 release; this is $(uname -s) $(uname -m)." >&2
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
    # The plugin names Homebrew's LLVM by its path. Led to the one it runs in: two
    # LLVMs in one clang would not work. A changed file is signed again.
    plugin="$tmp/out/lib/mull-ir-frontend-23"
    for library in libLLVM libclang-cpp; do
        install_name_tool -change "/opt/homebrew/opt/llvm/lib/$library.23.1.dylib" "{{ llvm_root }}/lib/$library.23.1.dylib" "$plugin"
    done
    codesign --force --sign - "$plugin"
    for library in libLLVM libclang-cpp; do
        if ! otool -L "$plugin" | grep -qF "{{ llvm_root }}/lib/$library.23.1.dylib "; then
            echo "Mull's plugin does not name {{ llvm_root }}/lib/$library.23.1.dylib." >&2
            echo "Fix: see with otool -L what it names, and lead that here" >&2
            exit 1
        fi
    done
    echo "{{ llvm_root }}" > "$tmp/out/llvm-root"
    rm -rf "$dest" && mv "$tmp/out" "$dest"
    touch engine/build/mull/.sq-last-used
