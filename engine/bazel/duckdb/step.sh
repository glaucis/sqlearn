#!/bin/sh
# DuckDB's step (engine/bazel/duckdb/step.bzl): configure the CMake project
# beside this file over the submodules, build the targets behind the archives
# Bazel declared, and copy them and CMake's records to their outputs.
#
# Run by Bazel outside its sandbox, in the execution root: every path it is
# given is relative to it, or absolute. The build folder is made afresh at
# each run, in one place, so ccache's records (its store, the one thing kept
# between runs) name the same paths every time and answer a rerun. It is
# removed when the step passes, and kept when it fails, for its logs.
#
# On Windows (part 8b's task 8, #89) Bazel runs it through Git's bash
# (step.bzl's run_shell), in MSVC's environment: every path CMake is given is
# Windows' with `/` (C:/...), never Git's /c/..., which a native program
# cannot read; DuckDB's unittest is not built (no SQL test runs there).
set -eu

archives=
modules=
flags=
while [ $# -gt 0 ]; do
    case $1 in
    --ar) ar=$2 ;;
    --archive) archives="$archives $2" ;;
    --module-archive) modules="$modules $2" ;;
    --build) build=$2 ;;
    --c) c=$2 ;;
    --ccache) ccache=$2 ;;
    --cmake) cmake=$2 ;;
    --cxx) cxx=$2 ;;
    --deployment-target) deployment_target=$2 ;;
    --duckdb-python) duckdb_python=$2 ;;
    --engine-cmake) engine_cmake=$2 ;;
    --flag) flags="${flags:+$flags }$2" ;;
    --lib) lib=$2 ;;
    --nanobind) nanobind=$2 ;;
    --ninja) ninja=$2 ;;
    --numpy-include) numpy_include=$2 ;;
    --project) project=$2 ;;
    --python) python=$2 ;;
    --python-include) python_include=$2 ;;
    --python-library) python_library=$2 ;;
    --python-sabi-library) python_sabi_library=$2 ;;
    --ranlib) ranlib=$2 ;;
    --report) report=$2 ;;
    --sdk) sdk=$2 ;;
    --store) store=$2 ;;
    *)
        echo "step.sh: unknown argument $1" >&2
        echo "Fix: give step.sh the arguments its rule passes, each read above (engine/bazel/duckdb/step.bzl)" >&2
        exit 2
        ;;
    esac
    shift 2
done

system=$(uname -s)
# Every core of this machine, counted here, not given: a count on the command
# line would key the action on the machine (step.bzl). Git's bash on Windows
# counts them with nproc, which Git for Windows ships beside it.
case $system in
MINGW* | MSYS*)
    root=$(pwd -W)
    count="nproc"
    ;;
*)
    root=$(pwd -P)
    count="getconf _NPROCESSORS_ONLN"
    ;;
esac
cores=$($count) || cores=
case $cores in
'' | *[!0-9]* | 0)
    echo "This machine's cores could not be counted ($count gave '$cores')." >&2
    echo "Fix: run the step where ${count%% *} is, as Bazel's PATH for it names (step.bzl: the system's /usr/bin, or Git's usr/bin on Windows)" >&2
    exit 1
    ;;
esac

# absolute PATH: PATH under the execution root, unless it is absolute (on
# Windows a drive's, C:/...).
absolute() {
    case $1 in
    /* | [A-Za-z]:/*) printf '%s' "$1" ;;
    *) printf '%s/%s' "$root" "$1" ;;
    esac
}

# The store of DuckDB's ccache (docs/architecture/stores.md), bounded by ccache
# itself: the bound is written into the store's own settings, so `ccache
# --show-stats` on it says it too. Its compiler check is set by the launcher
# (engine/cmake/ccache.cmake): Xcode's clang by its --version, the locked
# LLVM (Linux's step, and the sanitized DuckDB's on macOS) by the lock's
# packages, whose records sit beside its wrappers (the conda-meta link of
# engine/bazel/toolchain/repos.bzl).
CCACHE_DIR=$store
# Apple's archiver writes each member's time unless told not to: the same
# objects then give the same archive, which Bazel's cache keeps once.
ZERO_AR_DATE=1
export CCACHE_DIR ZERO_AR_DATE
mkdir -p "$CCACHE_DIR"
"$(absolute "$ccache")" --set-config max_size=2GiB
# This run's statistics alone, printed when the build ends.
"$(absolute "$ccache")" --zero-stats >/dev/null

# What this system's build is given beyond what all are, as the positional
# arguments (the loop above has used them).
unittests=ON
case $system in
Darwin)
    # Xcode's own archiver and linker, the toolchain's (DEVELOPER_DIR, given
    # by the rule), never xcrun's shims in /usr/bin, which follow
    # xcode-select's.
    if [ -z "${DEVELOPER_DIR:-}" ] || [ -z "${sdk:-}" ]; then
        echo "DuckDB's step was given no DEVELOPER_DIR or no SDK on macOS, so its archiver would be xcode-select's." >&2
        echo "Fix: run it through Bazel (engine/bazel/duckdb/step.bzl)" >&2
        exit 1
    fi
    xcode_tool() {
        /usr/bin/xcrun --find "$1" || {
            echo "Xcode at $DEVELOPER_DIR has no $1." >&2
            echo "Fix: install the Xcode tools/expected.toml names, its command line tools with it" >&2
            exit 1
        }
    }
    ar=$(xcode_tool ar)
    ranlib=$(xcode_tool ranlib)
    ld=$(xcode_tool ld)
    set -- \
        -DCMAKE_AR="$ar" \
        -DCMAKE_RANLIB="$ranlib" \
        -DCMAKE_LINKER="$ld" \
        -DCMAKE_OSX_SYSROOT="$sdk" \
        -DCMAKE_OSX_DEPLOYMENT_TARGET="$deployment_target" \
        -DCMAKE_OSX_ARCHITECTURES=arm64
    ;;
Linux)
    # The locked LLVM's archiver and its index, as CMake finds them beside the
    # locked Clang outside Bazel; its other binary tools come first on the
    # PATH (below). The system root is the lock's, which conda's settings
    # file gives the compiler: no SDK, no deployment target.
    if [ -n "${sdk:-}" ] || [ -z "${ar:-}" ] || [ -z "${ranlib:-}" ]; then
        echo "DuckDB's step on Linux takes the locked archiver and no SDK; it was given another system's arguments." >&2
        echo "Fix: run it through Bazel (engine/bazel/duckdb/step.bzl)" >&2
        exit 1
    fi
    set -- \
        -DCMAKE_AR="$(absolute "$ar")" \
        -DCMAKE_RANLIB="$(absolute "$ranlib")"
    ;;
MINGW* | MSYS*)
    # MSVC's cl, the toolchain's, with Ninja (Visual Studio's generator
    # ignores ccache's launcher) and Python's two import libraries, which
    # FindPython needs on Windows; the static runtime and Release's lack of
    # debug information are the project's (CMakeLists.txt). No unittest: no
    # SQL test runs on Windows (part 8a's ruling 10).
    if [ -n "${sdk:-}" ] || [ -n "${ar:-}" ] || [ -z "${python_library:-}" ] || [ -z "${python_sabi_library:-}" ]; then
        echo "DuckDB's step on Windows takes Python's import libraries and no SDK or archiver; it was given another system's arguments." >&2
        echo "Fix: run it through Bazel (engine/bazel/duckdb/step.bzl)" >&2
        exit 1
    fi
    set -- \
        -DPython_LIBRARY="$(absolute "$python_library")" \
        -DPython_SABI_LIBRARY="$(absolute "$python_sabi_library")"
    unittests=OFF
    ;;
*)
    echo "DuckDB's step is built on macOS, Linux and Windows, not $system." >&2
    echo "Fix: build on macOS arm64, Linux or Windows" >&2
    exit 1
    ;;
esac

build=$(absolute "$build")
rm -rf "$build"
mkdir -p "$build"
# On Windows the folder is given above the execution root (step.bzl): its
# path without the ../, for cl.exe counts a path's characters as written.
case $system in
MINGW* | MSYS*) build=$(cd "$build" && pwd -W) ;;
esac
# nanobind's package, copied into the build folder. Bazel's repository
# contents cache keeps it under a folder named by a random UUID, made afresh
# on each runner (the Actions entry keeps content_addressable/ alone), and
# CMake reads it by its real path: every compile that reads nanobind (its 11
# sources, duckdb-python's 40) named a new -I path and missed ccache (runs
# 47484805677, 47484807962). The copy's path is the build folder's, the same
# at every run. The sandbox's inputs are links: the copy follows them (-L),
# for nanobind-config.cmake reads its own REALPATH, and a link would lead it
# back to the UUID folder. -p keeps the mtimes; the modes it keeps are
# read-only, so the copy is made writable for the next rm -rf.
nanobind_package=$(cd "$(absolute "$nanobind")/.." && pwd -P)
cp -RLp "$nanobind_package" "$build/nanobind"
chmod -R u+w "$build/nanobind"
if [ -L "$build/nanobind/cmake/nanobind-config.cmake" ]; then
    echo "nanobind's copy in DuckDB's step is a link, not a file: ccache would miss." >&2
    echo "Fix: copy it with cp -RL in engine/bazel/duckdb/step.sh" >&2
    exit 1
fi
tools=$(absolute "$(dirname "$ccache")")
case $system in
MINGW* | MSYS*) PATH=$(cygpath -u "$tools"):$PATH ;;
*) PATH=$tools:$PATH ;;
esac
export PATH

# The flavour's flags on every compile of the step's, beyond Release's
# defaults: none for the release's DuckDB, dev's sanitizers for the sanitized
# one (step.bzl). Given only when there are some, so the release's configure
# is CMake's own.
if [ -n "$flags" ]; then
    set -- "$@" "-DCMAKE_C_FLAGS=$flags" "-DCMAKE_CXX_FLAGS=$flags"
fi

"$(absolute "$cmake")" -G Ninja -S "$(absolute "$project")" -B "$build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_MAKE_PROGRAM="$(absolute "$ninja")" \
    -DCMAKE_C_COMPILER="$(absolute "$c")" \
    -DCMAKE_CXX_COMPILER="$(absolute "$cxx")" \
    "$@" \
    "-DBUILD_EXTENSIONS=core_functions;json;parquet;icu" \
    -DBUILD_UNITTESTS=$unittests \
    -DENABLE_UNITTEST_CPP_TESTS=OFF \
    -DBUILD_SHELL=OFF \
    -DBUILD_BENCHMARKS=OFF \
    -DENABLE_SANITIZER=OFF \
    -DENABLE_UBSAN=OFF \
    -DSKBUILD_SABI_COMPONENT=Development.SABIModule \
    -DPython_EXECUTABLE="$(absolute "$python")" \
    -DPython_INCLUDE_DIR="$(absolute "$python_include")" \
    -DPython_NumPy_INCLUDE_DIR="$(absolute "$numpy_include")" \
    -Dnanobind_ROOT="$build/nanobind/cmake" \
    -DSQ_DUCKDB_PYTHON_DIR="$(absolute "$duckdb_python")" \
    -DSQ_ENGINE_CMAKE_DIR="$(absolute "$engine_cmake")" \
    -DSQ_BUILD_TOOLS_DIR="$tools" \
    >"$build/configure.log" 2>&1 || {
    tail -n 40 "$build/configure.log" >&2
    echo "Fix: read $build/configure.log" >&2
    exit 1
}

# The archives CMake's own _duckdb would link, read from its link line, which
# is printed, not run: a DuckDB that links one more (or one fewer) must be
# handed to Bazel the same way before it is built. On Windows the link reads
# its inputs from a response file, written only when it runs, so they are
# read from the module's build statement in build.ninja (LINK_LIBRARIES):
# the archives of the build folder, by a relative path, not a system's
# library (a bare name) or Python's (by its absolute path).
case $system in
MINGW* | MSYS*)
    awk '/^build .*_duckdb[^ ]*\.pyd[ :]/ { on = 1; next }
        on && /^  LINK_LIBRARIES = / { sub(/^  LINK_LIBRARIES = /, ""); print; exit }
        on && !/^  / { on = 0 }' "$build/build.ninja" >"$build/module_commands.txt"
    tr ' ' '\n' <"$build/module_commands.txt" | tr '\\' '/' |
        sed -n 's|^[^:]*/\([^/]*\.lib\)$|\1|p' | LC_ALL=C sort -u >"$build/module_archives.txt"
    ;;
*)
    "$(absolute "$ninja")" -C "$build" -t commands _duckdb >"$build/module_commands.txt" || {
        echo "Ninja could not print the commands of CMake's _duckdb, whose link names the module's archives." >&2
        echo "Fix: read $build/build.ninja; duckdb-python may have renamed its module's target" >&2
        exit 1
    }
    tail -n 1 "$build/module_commands.txt" | tr ' ' '\n' |
        sed -n 's|.*/\([^/]*\.a\)$|\1|p' | LC_ALL=C sort -u >"$build/module_archives.txt"
    ;;
esac
if [ ! -s "$build/module_archives.txt" ]; then
    echo "The module's link, as read, links no archive: it is not the module's link." >&2
    echo "Fix: read $build/module_commands.txt (and on Windows the _duckdb statement of $build/build.ninja)" >&2
    exit 1
fi
printf '%s\n' $modules | LC_ALL=C sort -u >"$build/declared_archives.txt"
if ! cmp -s "$build/module_archives.txt" "$build/declared_archives.txt"; then
    echo "CMake's _duckdb links other archives than DuckDB's step declares for the module:" >&2
    diff "$build/declared_archives.txt" "$build/module_archives.txt" >&2 || true
    echo "Fix: name each archive _duckdb links among the step's outputs and the module's archives (engine/bazel/duckdb/BUILD.bazel), and give it a target of its own" >&2
    exit 1
fi

"$(absolute "$ninja")" -C "$build" -j "$cores" sq_step >"$build/build.log" 2>&1 || {
    tail -n 60 "$build/build.log" >&2
    echo "Fix: read $build/build.log" >&2
    exit 1
}

# Each archive the project hands over, to the output Bazel declared for it:
# the two lists must be the same.
# On Windows CMake's file(GENERATE) may end the list's lines with CR LF.
case $system in
MINGW* | MSYS*)
    tr -d '\r' <"$build/sq_archives.txt" >"$build/sq_archives.lf"
    mv "$build/sq_archives.lf" "$build/sq_archives.txt"
    ;;
esac
lib=$(absolute "$lib")
mkdir -p "$lib"
for name in $archives; do
    found=$(grep "/$name\$" "$build/sq_archives.txt" || true)
    if [ -z "$found" ]; then
        echo "DuckDB's step declares $name, which its CMake project does not hand over." >&2
        echo "Fix: add its target to sq_handed_over (engine/bazel/duckdb/CMakeLists.txt), or take it out of the step's outputs" >&2
        exit 1
    fi
    cp "$found" "$lib/$name"
done
while IFS= read -r found; do
    case " $archives " in
    *" $(basename "$found") "*) ;;
    *)
        echo "DuckDB's CMake project hands over $found, which the step does not declare." >&2
        echo "Fix: add lib/$(basename "$found") to its outputs (engine/bazel/duckdb/BUILD.bazel)" >&2
        exit 1
        ;;
    esac
done <"$build/sq_archives.txt"

# How much of the build ccache answered (a rerun after a change of the
# project or its flags answers nearly every object), in the step's log.
echo "DuckDB's step: ccache's statistics of this run"
"$(absolute "$ccache")" --show-stats

# On Windows, the longest path under the build folder, which cl.exe and
# link.exe must keep under 260 characters (review focus 5 of part 8a's plan).
case $system in
MINGW* | MSYS*)
    find "$build" -print | awk '{ if (length($0) > n) { n = length($0); p = $0 } } END { print "DuckDB'"'"'s step: the longest path under its build folder, " n " characters: " p }'
    ;;
esac

report=$(absolute "$report")
mkdir -p "$report"
cp "$build/compile_commands.json" "$build/CMakeCache.txt" "$report/"

rm -rf "$build"
