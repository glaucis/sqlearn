# runner: what only a GitHub runner needs, called by the workflows' setup.
#
#   just runner tools                 install this runner's C++ tools
#   just runner check <os> <arch>     refuse unless the machine is the one asked for
#   just runner msvc <arch>           put MSVC's environment into a Windows job
#   just runner cache-hash            print the build cache's hash
#
# One word says whose they are and none holds a system: `tools` picks its own by
# the machine. They are shell alone, since the setup runs them before uv's
# environment exists. They remember nothing and read no option.

# What a GitHub runner needs: tools, check, msvc, cache-hash
[group('runner')]
[positional-arguments]
runner what *args:
    @what=$1; shift; just --justfile '{{ justfile() }}' --working-directory "$PWD" "_runner-$what" "$@"

# `arch` is GitHub's word, which Windows alone needs.
# Install this runner's C++ tools
[private]
_runner-tools arch="":
    @just --justfile '{{ justfile() }}' _tools-{{ os() }} {{ if os() == "windows" { arch } else { "" } }}

# Refuse to go on unless this machine is the runner a job asked for: `os` and `arch` are GitHub's names for it (runner.os, runner.arch), compared with what uname says here, so another processor served under a runner's name stops the job before it builds; on macOS a process Rosetta translates is refused too, since its build would not be the processor's own. The setup action runs it in every job
[private]
[positional-arguments]
_runner-check os arch:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$1" in
        macOS) system=Darwin ;;
        Linux) system=Linux ;;
        Windows) system=Windows ;;
        *)
            printf '%s\n' "runner check knows the runners macOS, Linux and Windows, not '$1'."
            echo "Fix: add its row here when the release workflow gains the runner"
            exit 1
            ;;
    esac
    # Windows: Git's bash names the system MINGW64_NT-… or MSYS_NT-…. It is
    # an x64 program, which Windows emulates on an arm64 machine, so its own
    # uname -m and PROCESSOR_ARCHITECTURE say x64 there: the machine's
    # processor is the registry's. The shell may be emulated (it only starts
    # the tools); the build is MSVC's for the machine, which runner msvc
    # checks.
    if [ "$system" = Windows ]; then
        case "$(uname -s)" in
            MINGW*|MSYS*) here_system=Windows ;;
            *) here_system=$(uname -s) ;;
        esac
        case "$2" in
            X64) want=AMD64 ;;
            ARM64) want=ARM64 ;;
            *)
                printf '%s\n' "runner check knows the processors X64 and ARM64, not '$2'."
                echo "Fix: add its row here when the release workflow gains the runner"
                exit 1
                ;;
        esac
        machine=$(reg query 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' //v PROCESSOR_ARCHITECTURE 2>/dev/null | tr -d '\r' | awk '$1 == "PROCESSOR_ARCHITECTURE" { print $3 }')
        here="$here_system ${machine:-unknown}"
        if [ "$here" != "Windows $want" ]; then
            printf '%s\n' "This machine is $here, but the $1 $2 runner is Windows $want."
            echo "Why: a build here would be another platform's under this runner's name."
            echo "Fix: start the job again; if it repeats, GitHub serves another machine under this label: name a runner of the right platform in the workflow's runs-on"
            exit 1
        fi
        shell="${PROCESSOR_ARCHITECTURE:-unknown}"
        if [ "$shell" != "$machine" ]; then
            echo "runner check: $here, the $1 $2 runner; the shell runs emulated, as $shell"
        else
            echo "runner check: $here, the $1 $2 runner"
        fi
        exit 0
    fi
    case "$2-$system" in
        X64-*) processor=x86_64 ;;
        ARM64-Darwin) processor=arm64 ;;
        ARM64-Linux) processor=aarch64 ;;
        *)
            printf '%s\n' "runner check knows the processors X64 and ARM64, not '$2'."
            echo "Fix: add its row here when the release workflow gains the runner"
            exit 1
            ;;
    esac
    here="$(uname -s) $(uname -m)"
    if [ "$here" != "$system $processor" ]; then
        printf '%s\n' "This machine is $here, but the $1 $2 runner is $system $processor."
        echo "Why: a build here would be another platform's under this runner's name."
        echo "Fix: start the job again; if it repeats, GitHub serves another machine under this label: name a runner of the right platform in the workflow's runs-on"
        exit 1
    fi
    if [ "$system" = Darwin ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = 1 ]; then
        echo "This process is translated by Rosetta: it runs as $processor on another processor."
        echo "Why: what it builds and tests would not be this machine's own."
        echo "Fix: run it natively (no arch -x86_64, an arm64 shell and tools)"
        exit 1
    fi
    echo "runner check: $here, the $1 $2 runner"

# Print the build cache's hash (40 hex, docs/specs/archived/actions-and-caches.md §4.3): git hash-object over what the build tools cannot see change, the compiler stamp, LLVM's clang++ --version (SQ_LLVM_ROOT, else Homebrew's llvm, else "no llvm"), .gitmodules, the submodules' commits, and pyproject.toml's [tool.scikit-build] tables without their comments, since a define removed there stays in CMakeCache.txt, and engine/CMakePresets.json, since a full cache is saved once for its key and never refreshed, so a preset that rebuilds its folder needs a new key (docs/architecture/stores.md). Pure shell: the setup action runs it before the environment exists
[private]
_runner-cache-hash: _compiler-stamp
    #!/usr/bin/env bash
    set -euo pipefail
    llvm=""
    if [ -n "${SQ_LLVM_ROOT:-}" ]; then
        llvm="$SQ_LLVM_ROOT/bin/clang++"
    elif command -v brew > /dev/null && [ -x "$(brew --prefix llvm)/bin/clang++" ]; then
        llvm="$(brew --prefix llvm)/bin/clang++"
    fi
    # The text is gathered first and hashed only when every part succeeded: a
    # hash of part of it would name a cache it does not describe.
    input=$(mktemp)
    trap 'rm -f "$input"' EXIT
    {
        cat engine/.compiler-stamp
        if [ -n "$llvm" ]; then "$llvm" --version 2>&1 || echo "no llvm: $llvm"; else echo "no llvm"; fi
        cat .gitmodules
        # The state, the commit and the path: git's describe name after them
        # changes with upstream's tags and branches at clone time.
        git submodule status --recursive | awk '{ print $1, $2 }'
        # The [tool.scikit-build*] tables without comment or blank lines. Its
        # limit: a line starting with `[` inside a multi-line array or string
        # of such a table ends the selection early.
        awk '/^[[:space:]]*\[/ { on = ($0 ~ /^[[:space:]]*\[\[?tool\.scikit-build[].]/) } on && !/^[[:space:]]*(#|$)/' pyproject.toml
        # The presets: a full cache is never saved again, so a preset that
        # rebuilds its folder must change the key for the rebuild to be kept.
        cat engine/CMakePresets.json
        # A generator named in the environment (the Windows jobs' Ninja): a
        # build folder of another generator cannot be built by this one
        # (run 46342328143). Written only when set, so the other jobs' keys
        # stay as they were.
        if [ -n "${CMAKE_GENERATOR:-}" ]; then echo "generator: $CMAKE_GENERATOR"; fi
    } > "$input"
    git hash-object --stdin < "$input"

# Install the release workflow's macOS tools (GitHub's xcode-27 runner, macOS 27, the floor: ADR 0062): the brew line of just doctor
[private]
_tools-macos:
    brew install llvm cmake ninja ccache include-what-you-use gitleaks actionlint zizmor commitlint

# Install what GitHub's Windows runners lack for the release workflow (docs/specs/windows.md §4.4): ccache 4.14.3, the official zip for the runner's processor (`arch`, GitHub's X64 or ARM64), checked against its pinned SHA-256, unpacked into the runner's tool cache and put on the job's PATH; MSVC, CMake and Ninja are on the image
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

# Put MSVC's environment for this runner's processor (`arch`, GitHub's X64 or ARM64) into the job's (docs/specs/windows.md §4.1): run Visual Studio's vcvarsall.bat, found by vswhere, under cmd, and append to $GITHUB_ENV each variable it set or changed, so the later steps' just, CMake and uv find cl.exe
[private]
[positional-arguments]
_runner-msvc arch:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$1" in
        X64) target=x64 ;;
        ARM64) target=arm64 ;;
        *)
            printf '%s\n' "runner msvc knows the processors X64 and ARM64, not '$1'."
            echo "Fix: add vcvarsall's name for it here"
            exit 1
            ;;
    esac
    # Its fixed place (Microsoft's vswhere documentation); bash cannot name
    # the variable ProgramFiles(x86).
    vswhere="/c/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"
    install=$("$vswhere" -latest -products '*' -property installationPath | tr -d '\r')
    if [ -z "$install" ]; then
        echo "vswhere finds no Visual Studio on this runner."
        echo "Fix: name a runner image with Visual Studio in the workflow's runs-on"
        exit 1
    fi
    "$vswhere" -latest -products '*' -property catalog_productDisplayVersion | tr -d '\r' | sed 's/^/Visual Studio /'
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    printf '@call "%s\\VC\\Auxiliary\\Build\\vcvarsall.bat" %s > nul\r\n@if errorlevel 1 exit /b 1\r\n@set\r\n' "$install" "$target" > "$work/env.bat"
    cmd //d //c set | tr -d '\r' | sort > "$work/before"
    cmd //d //c "$(cygpath -w "$work/env.bat")" | tr -d '\r' | sort > "$work/after"
    comm -13 "$work/before" "$work/after" > "$work/changed"
    if ! grep -qi '^INCLUDE=' "$work/changed"; then
        echo "vcvarsall.bat $target set no INCLUDE: MSVC's environment is not there."
        echo "Fix: check the image has MSVC's $target tools (runner-images' Visual Studio components)"
        exit 1
    fi
    # cl's banner names the processor it compiles for: the machine's own, x64
    # or ARM64, never a cross compiler.
    printf '@call "%s\\VC\\Auxiliary\\Build\\vcvarsall.bat" %s > nul\r\n@cl\r\n' "$install" "$target" > "$work/cl.bat"
    banner=$(cmd //d //c "$(cygpath -w "$work/cl.bat")" 2>&1 | tr -d '\r' | grep -m 1 'Compiler Version' || true)
    echo "$banner"
    case "$target-$banner" in
        x64-*" for x64") ;;
        arm64-*" for ARM64") ;;
        *)
            echo "cl does not compile for this runner's $target: '$banner'."
            echo "Fix: check vcvarsall.bat's argument and the image's MSVC tools for $target"
            exit 1
            ;;
    esac
    cat "$work/changed" >> "$GITHUB_ENV"
    echo "runner msvc: $(wc -l < "$work/changed") variables set for $target"

# Install the release workflow's Linux tools (GitHub's Ubuntu 24.04 runners): GCC 14, ccache, LLVM 23 with its libc++ and runtimes from apt.llvm.org's signed repository (SQ_LLVM_ROOT=/usr/lib/llvm-23), and CMake and Ninja from PyPI, since Ubuntu's CMake is older than 3.29
[private]
_tools-linux:
    #!/usr/bin/env bash
    set -euo pipefail
    codename=$(. /etc/os-release && echo "$VERSION_CODENAME")
    curl --fail --location --silent --show-error https://apt.llvm.org/llvm-snapshot.gpg.key | sudo gpg --dearmor --yes -o /usr/share/keyrings/apt.llvm.org.gpg
    echo "deb [signed-by=/usr/share/keyrings/apt.llvm.org.gpg] https://apt.llvm.org/$codename/ llvm-toolchain-$codename-23 main" | sudo tee /etc/apt/sources.list.d/llvm-23.list > /dev/null
    sudo apt-get update
    sudo apt-get install --yes --no-install-recommends gcc-14 g++-14 ccache binutils clang-23 clang-tidy-23 clang-format-23 lld-23 llvm-23 libc++-23-dev libc++abi-23-dev libclang-rt-23-dev
    uv tool install cmake
    uv tool install ninja
