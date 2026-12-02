# The C++ tools of GitHub's runners, one recipe a system: what `just runner
# tools` picks from, and no one types. They are shell alone, since the setup
# runs them before uv's environment exists. Versions are the images' or
# the lock's, but where a checksum is written: there the file is the one chosen.

# Fetch the locked tools (ADR 0084) on GitHub's xcode-27 runner (macOS 27, the
# floor: ADR 0062), and put them on the job's PATH for the steps that are no
# recipe; then give every later step the Xcode tools/expected.toml names for the
# runner (DEVELOPER_DIR), since the image's default is another
# Install the macOS runner's tools
[private]
_tools-macos:
    #!/usr/bin/env bash
    set -euo pipefail
    bash tools/fetch.sh
    echo "{{ tools }}" >> "$GITHUB_PATH"
    developer=$(sed -n 's/^runner = "\(.*\)"$/\1/p' tools/expected.toml)
    if [ -z "$developer" ]; then
        echo "tools/expected.toml names no runner folder: no line runner = \"<folder>\"." >&2
        echo "Fix: write it as one line of [xcode], double-quoted, with nothing after it" >&2
        exit 1
    fi
    if [ ! -d "$developer" ]; then
        echo "This runner has no Xcode at '$developer', tools/expected.toml's runner." >&2
        echo "Fix: read the Xcode table of the image the job's log links, then write the build and its folder in tools/expected.toml" >&2
        exit 1
    fi
    echo "DEVELOPER_DIR=$developer" >> "$GITHUB_ENV"

# Install what GitHub's Windows runners lack for the release workflow
# (docs/specs/windows.md §4.4): ccache 4.14.3, the official zip for the runner's
# processor (`arch`, GitHub's X64 or ARM64), checked against its pinned SHA-256,
# unpacked into the runner's tool cache and put on the job's PATH; MSVC, CMake
# and Ninja are on the image
# Install what GitHub's Windows runners lack
[private]
[positional-arguments]
_tools-windows arch:
    #!/usr/bin/env bash
    set -euo pipefail
    version=4.14.3
    case "$1" in
        X64) build=windows-x86_64; sha=c845c3d65be81954c75659145a522a793a27586bf940c5dcfe18af33fa1a67dd ;;
        ARM64) build=windows-aarch64; sha=4c12ee652936c83b7730ff16f93c86e9e905a91aed9549ce1304185f33c8b3e4 ;;
        *)
            printf '%s\n' "runner tools knows the processors X64 and ARM64, not '$1'."
            echo "Fix: add its ccache build and checksum here"
            exit 1
            ;;
    esac
    name="ccache-$version-$build"
    dest="$(cygpath -u "$RUNNER_TOOL_CACHE")/ccache/$version-$build"
    zip="$(cygpath -u "$RUNNER_TEMP")/$name.zip"
    curl --fail --location --silent --show-error --output "$zip" "https://github.com/ccache/ccache/releases/download/v$version/$name.zip"
    echo "$sha  $zip" | sha256sum --check --status || { echo "$name.zip is not the pinned ccache $version."; echo "Fix: check the release's checksum and pin it here"; exit 1; }
    rm -rf "$dest"
    mkdir -p "$dest"
    unzip -q "$zip" -d "$dest"
    bin=$(dirname "$(find "$dest" -name ccache.exe -print -quit)")
    cygpath -w "$bin" >> "$GITHUB_PATH"
    "$bin/ccache.exe" --version | head -n 1
    echo "bash: $(command -v bash), $(bash --version | head -n 1)"
    # A program that crashes leaves a minidump in the runner's scratch space
    # (Windows Error Reporting's LocalDumps), which a failed job keeps with
    # the programs and their symbols, to debug afterwards.
    dumps="$(cygpath -w "$RUNNER_TEMP")\\dumps"
    mkdir -p "$(cygpath -u "$dumps")"
    key='HKLM\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps'
    reg add "$key" //v DumpFolder //t REG_EXPAND_SZ //d "$dumps" //f > /dev/null
    reg add "$key" //v DumpType //t REG_DWORD //d 1 //f > /dev/null
    reg add "$key" //v DumpCount //t REG_DWORD //d 100 //f > /dev/null
    echo "crash dumps: $dumps"

# Fetch the locked tools (ADR 0084) on GitHub's Linux runners, Clang and the library
# it compiles with among them (ADR 0085), and put them on the job's PATH for the
# steps that are no recipe
# Install the Linux runners' tools
[private]
_tools-linux:
    bash tools/fetch.sh
    echo "{{ tools }}" >> "$GITHUB_PATH"
