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

# Ready GitHub's Windows runners (`arch`, GitHub's X64 or ARM64): MSVC, CMake
# and Ninja are on the image, and Bazel's toolchain finds them; this names the
# shell and keeps a crashed program's minidump. ccache 4.14.3, which DuckDB's
# CMake step compiled through, left with the step (part 5 of the build loop)
# Ready the Windows runners
[private]
[positional-arguments]
_tools-windows arch:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$1" in
        X64 | ARM64) ;;
        *)
            printf '%s\n' "runner tools knows the processors X64 and ARM64, not '$1'."
            echo "Fix: run it on GitHub's Windows x64 or arm64 runner"
            exit 1
            ;;
    esac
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
