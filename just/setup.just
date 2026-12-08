# setup and doctor: this machine, made ready and checked; and the two steps that
# other recipes start with. Neither takes a word or an option, and neither
# remembers anything.
#
#   setup   the git hooks, the tools, the submodules, the locked environment
#   doctor  the proof of the tools (not on Windows), and each tool with its version
#
# What differs by system is where the tools come from; a compiler is asked through
# CXX.

# Check the C++ toolchain: but on Windows, the proof that the tools are the locked ones
# (ADR 0084), then each tool with its version
# Check this machine's tools: the proof that they are the locked ones, each version
[group('setup')]
doctor:
    #!/usr/bin/env bash
    set -euo pipefail
    missing=0
    if [ "{{ os() }}" != windows ]; then
        uv run --no-project python -m validation._tools || missing=1
        fix="bash tools/fetch.sh"
    else
        fix="install it"
    fi
    check() { # name, command, version argument
        local found
        if [ "$1" = llvm ]; then
            found="{{ llvm }}/clang"
            [ -x "$found" ] || found=
        else
            found=$(command -v "$2" 2>/dev/null || true)
        fi
        if [ -z "$found" ]; then
            echo "missing $1"
            echo "Fix: $fix"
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

# Point git at .githooks, fetch the locked tools (not on Windows), check the
# toolchain (a missing tool is reported, and the rest still runs), fetch the
# submodules, then what Bazel builds with (tools/bin/bazel fetch //...: after it
# a build needs no network, docs/architecture/setup.md), the locked environment,
# which compiles nothing, and last the module, Bazel's, into it; exits 1 when a
# tool is missing
# Make a fresh checkout ready: the hooks, the tools, the submodules, the environment
[group('setup')]
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    git config core.hooksPath .githooks
    doctor=0
    # Nothing is built with other tools: the folder would be refused ever after.
    if [ "{{ os() }}" != windows ]; then
        bash tools/fetch.sh
        uv run --no-project python -m validation._tools
    fi
    "{{ just_executable() }}" --justfile "{{ justfile() }}" doctor || doctor=$?
    git submodule update --init
    git -C engine/duckdb-python submodule update --init external/duckdb
    tools/bin/bazel fetch //...
    uv sync --locked
    "{{ just_executable() }}" --justfile "{{ justfile() }}" build local module
    exit "$doctor"

# Install the build group into the project's environment from uv.lock, keeping
# everything else: locking reads sqlearn's version from its build backend, which
# builds there, not in isolation
# Install the build group into the project's environment
[private]
_tools-build:
    uv sync --frozen --inexact --only-group build
