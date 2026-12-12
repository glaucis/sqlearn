# The plain commands: each does one fixed thing, so it has no place, type or
# depth to choose. `setup` and `doctor` are in setup.just, `stores` in
# stores.just, `pre-commit` in verify.just, `loop` in loop.just.
#
#   compilers     which C++26 features each compiler on this machine has
#   crash-report  reads a crash report
#   upgrade       upgrades the locked dependencies, then verifies
#
# They remember nothing and read no option.

# Print which C++26 features each compiler on this machine has, by its __cpp_*
# macros (spec §3.8's table); rerun after each Xcode or compiler update
# Print which C++26 features each compiler on this machine has
[group('plain')]
compilers:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    cat > "$tmp/probe.cpp" <<'CPP'
    #include <cstdio>
    #include <version>
    #define SQ_STR2(x) #x
    #define SQ_STR(x) SQ_STR2(x)
    int main() {
        std::printf("%ld\n", static_cast<long>(__cplusplus));
    #if defined(__cpp_reflection)
        std::puts("__cpp_reflection " SQ_STR(__cpp_reflection));
    #elif defined(__cpp_impl_reflection)
        std::puts("__cpp_impl_reflection " SQ_STR(__cpp_impl_reflection));
    #else
        std::puts("no");
    #endif
    #if defined(__cpp_contracts)
        std::puts(SQ_STR(__cpp_contracts));
    #else
        std::puts("no");
    #endif
    #if defined(__cpp_lib_linalg)
        std::puts(SQ_STR(__cpp_lib_linalg));
    #else
        std::puts("no");
    #endif
    }
    CPP
    sdk=$(xcrun --show-sdk-path)
    names=() ; columns=()
    probe() { # name, compiler, flags...
        local name=$1 cxx=$2
        shift 2
        if ! command -v "$cxx" > /dev/null 2>&1; then return; fi
        local version
        version=$("$cxx" --version | head -n 1)
        if "$cxx" -std=c++26 "$@" "$tmp/probe.cpp" -o "$tmp/probe" 2> "$tmp/err"; then
            names+=("$name ($version)")
            columns+=("$("$tmp/probe" | paste -sd '|' -)")
        else
            names+=("$name ($version)")
            columns+=("compile failed: $(head -n 1 "$tmp/err" | tr '|' '/')|||")
        fi
    }
    probe "Apple clang" "$(xcrun --find clang++)"
    probe "LLVM" "{{ llvm }}/clang++" -isysroot "$sdk"
    for gcc in g++-16 gcc-16; do
        if command -v "$gcc" > /dev/null 2>&1; then
            [ "$gcc" = gcc-16 ] && set -- -lstdc++ || set --
            probe "GCC" "$gcc" "$@"
            probe "GCC, -freflection -fcontracts" "$gcc" -freflection -fcontracts "$@"
            break
        fi
    done
    row() { # label, field
        printf '| %s |' "$1"
        for c in "${columns[@]}"; do printf ' %s |' "$(cut -d '|' -f "$2" <<<"$c")"; done
        printf '\n'
    }
    printf '| |'; for n in "${names[@]}"; do printf ' %s |' "$n"; done; printf '\n'
    printf '|---|'; for n in "${names[@]}"; do printf -- '---|'; done; printf '\n'
    row "__cplusplus (-std=c++26)" 1
    row "Reflection" 2
    row "Contracts" 3
    row "std::linalg" 4

# Read a crash report (~/Library/Logs/sqlearn/ on macOS, ~/.local/state/sqlearn/
# on Linux): each frame named, from the module's linker map for sqlearn's and
# DuckDB's and atos (macOS) or addr2line (Linux) for the rest, with whose code
# it is, and which code most likely crashed (validation/_crash_report.py); with
# the build that wrote it, or --map <the release's map> (its .build file beside
# it)
# Read a crash report, naming each frame and the code that most likely crashed
[group('plain')]
[positional-arguments]
crash-report file *flags:
    uv run --locked python -m validation._crash_report "$@"

# Upgrade the locked dependencies, then verify
[group('plain')]
upgrade: _tools-build
    uv lock --upgrade
    just fetch local inventories deep
    just verify local
