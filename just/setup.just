# setup and doctor: this machine, made ready and checked; and the two steps that
# other recipes start with. Neither takes a word or an option, and neither
# remembers anything.
#
#   setup   the git hooks, the tools, the submodules, the locked environment
#   doctor  each tool with its version, and the brew line for a missing one
#
# What differs by system is what Homebrew has; a compiler is asked through CXX.

# Check the C++ toolchain: each tool, its version, and the brew line for a missing one
# Check this machine's tools: each version, and the brew line for a missing one
[group('setup')]
doctor:
    #!/usr/bin/env bash
    set -euo pipefail
    missing=0
    check() { # formula, command, version argument
        local found
        if [ "$1" = llvm ]; then
            found="{{ llvm }}/clang"
            [ -x "$found" ] || found=
        else
            found=$(command -v "$2" 2>/dev/null || true)
        fi
        if [ -z "$found" ]; then
            echo "missing $1"
            echo "Fix: brew install $1"
            missing=1
        else
            echo "$1: $("$found" $3 2>&1 | head -n 1)"
        fi
    }
    check cmake cmake --version
    check ninja ninja --version
    check ccache ccache --version
    check llvm clang --version
    check include-what-you-use include-what-you-use --version
    check gitleaks gitleaks version
    check actionlint actionlint --version
    check zizmor zizmor --version
    check commitlint commitlint --version
    # samply profiles the benchmarks (just profile=yes bench): optional, never failing
    if command -v samply > /dev/null; then
        echo "samply: $(samply --version 2>&1 | head -n 1)"
    else
        echo "samply (optional): missing"
        echo "Fix: brew install samply"
    fi
    exit "$missing"

# Write engine/.compiler-stamp, the C++ compiler's --version (CXX, else c++) and
# the SDK's, when it changed: one of uv's cache keys (pyproject.toml), so the
# next uv run rebuilds the module after a compiler update; rewritten only on a
# change, since uv keys a file on its modification time
# Write the compiler's identity, one of uv's cache keys, when it changed
[private]
_compiler-stamp:
    #!/usr/bin/env bash
    set -euo pipefail
    stamp=engine/.compiler-stamp
    mkdir -p engine
    new=$(mktemp)
    trap 'rm -f "$new"' EXIT
    case "${CXX:-c++}" in
        # MSVC's cl takes no --version: alone, it prints its banner (version
        # and target) to standard error and exits with an error.
        cl|cl.exe|*/cl|*/cl.exe|*\\cl.exe)
            { "${CXX}" 2>&1 >/dev/null || true; } | head -n 1 > "$new"
            [ -s "$new" ] || echo "no compiler: ${CXX}" > "$new"
            ;;
        *) ${CXX:-c++} --version > "$new" 2>&1 || echo "no compiler: ${CXX:-c++}" > "$new" ;;
    esac
    if command -v xcrun > /dev/null; then
        echo "sdk $(xcrun --show-sdk-version 2>/dev/null || echo none)" >> "$new"
    fi
    if ! cmp -s "$new" "$stamp"; then
        mv "$new" "$stamp"
    fi

# Point git at .githooks, check the toolchain (a missing tool is reported, and
# the rest still runs), fetch the submodules and build the locked environment;
# exits 1 when a tool is missing
# Make a fresh checkout ready: the hooks, the tools, the submodules, the environment
[group('setup')]
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    "{{ just_executable() }}" --justfile "{{ justfile() }}" _compiler-stamp
    git config core.hooksPath .githooks
    doctor=0
    "{{ just_executable() }}" --justfile "{{ justfile() }}" doctor || doctor=$?
    git submodule update --init
    git -C engine/duckdb-python submodule update --init external/duckdb
    uv sync --locked
    exit "$doctor"

# Install the build group into the project's environment from uv.lock, keeping
# everything else: locking reads sqlearn's version from its build backend, which
# builds there, not in isolation
# Install the build group into the project's environment
[private]
_tools-build:
    uv sync --frozen --inexact --only-group build
