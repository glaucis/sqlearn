# The C++ tools of GitHub's runners, one recipe a system: what `just runner
# tools` picks from, and no one types. They are shell alone, since the setup
# runs them before uv's environment exists. Versions are the images' or
# Homebrew's, but where a checksum is written: there the file is the one chosen.

# Install the release workflow's macOS tools (GitHub's xcode-27 runner, macOS
# 27, the floor: ADR 0062): the brew line of just doctor
# Install the macOS runner's tools
[private]
_tools-macos:
    brew install llvm cmake ninja ccache include-what-you-use gitleaks actionlint zizmor commitlint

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

# Install the release workflow's Linux tools (GitHub's Ubuntu 24.04 runners):
# GCC 14, LLVM 23 with its libc++ and runtimes from apt.llvm.org's
# signed repository (SQ_LLVM_ROOT=/usr/lib/llvm-23), ccache pinned, and CMake and Ninja from
# PyPI, since Ubuntu's CMake is older than 3.29
# Install the Linux runners' C++ tools
[private]
_tools-linux:
    #!/usr/bin/env bash
    set -euo pipefail
    codename=$(. /etc/os-release && echo "$VERSION_CODENAME")
    curl --fail --location --silent --show-error https://apt.llvm.org/llvm-snapshot.gpg.key | sudo gpg --dearmor --yes -o /usr/share/keyrings/apt.llvm.org.gpg
    echo "deb [signed-by=/usr/share/keyrings/apt.llvm.org.gpg] https://apt.llvm.org/$codename/ llvm-toolchain-$codename-23 main" | sudo tee /etc/apt/sources.list.d/llvm-23.list > /dev/null
    sudo apt-get update
    sudo apt-get install --yes --no-install-recommends gcc-14 g++-14 binutils clang-23 clang-tidy-23 clang-format-23 lld-23 llvm-23 libc++-23-dev libc++abi-23-dev libclang-rt-23-dev
    bash validation/linux_ccache.sh "$RUNNER_TEMP/ccache-bin"
    echo "$RUNNER_TEMP/ccache-bin" >> "$GITHUB_PATH"
    uv tool install cmake
    uv tool install ninja
