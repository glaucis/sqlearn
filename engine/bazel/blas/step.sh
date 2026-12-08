#!/bin/sh
# OpenBLAS's step (engine/bazel/blas/step.bzl): configure OpenBLAS's own CMake
# over its submodule with the arguments below, build its
# static library alone, install it, and copy the archive, the installed
# headers and CMake's cache to their outputs.
#
# Run by Bazel outside its sandbox, in the execution root: every path it is
# given is relative to it, or absolute. The build folder is made afresh at
# each run, and removed when the step passes; kept when it fails, for its
# logs.
set -eu

headers=
while [ $# -gt 0 ]; do
    case $1 in
    --ar) ar=$2 ;;
    --archive) archive=$2 ;;
    --build) build=$2 ;;
    --c) c=$2 ;;
    --cmake) cmake=$2 ;;
    --header) headers="$headers $2" ;;
    --include) include=$2 ;;
    --ninja) ninja=$2 ;;
    --pins) pins=$2 ;;
    --ranlib) ranlib=$2 ;;
    --record) record=$2 ;;
    --source) source=$2 ;;
    --target) target=$2 ;;
    *)
        echo "step.sh: unknown argument $1" >&2
        echo "Fix: give step.sh the arguments its rule passes, each read above (engine/bazel/blas/step.bzl)" >&2
        exit 2
        ;;
    esac
    shift 2
done

root=$(pwd -P)

# Every core of this machine, counted here, not given: a count on the command
# line would key the action on the machine (step.bzl).
cores=$(getconf _NPROCESSORS_ONLN) || cores=
case $cores in
'' | *[!0-9]* | 0)
    echo "This machine's cores could not be counted (getconf _NPROCESSORS_ONLN gave '$cores')." >&2
    echo "Fix: run the step where /usr/bin/getconf is, as Bazel's PATH for it names (step.bzl)" >&2
    exit 1
    ;;
esac

# absolute PATH: PATH under the execution root, unless it is absolute.
absolute() {
    case $1 in
    /*) printf '%s' "$1" ;;
    *) printf '%s/%s' "$root" "$1" ;;
    esac
}

# The pin, an argument of its own that OpenBLAS ignores, as CMake's
# ExternalProject gave it: read from engine/cmake/pins.cmake, the one home of the pins.
commit=$(sed -n 's/^set(SQ_OPENBLAS_COMMIT "\([0-9a-f]*\)")$/\1/p' "$pins")
if [ -z "$commit" ]; then
    echo "$pins names no SQ_OPENBLAS_COMMIT." >&2
    echo "Fix: pin OpenBLAS there as set(SQ_OPENBLAS_COMMIT \"<commit>\")" >&2
    exit 1
fi

build=$(absolute "$build")
rm -rf "$build"
mkdir -p "$build"
prefix=$build/install

# The locked LLVM's binary tools first, as beside the locked Clang outside
# Bazel: the folder of the archiver Bazel gives (@sq_build_tools).
PATH=$(absolute "$(dirname "$ar")"):$PATH
export PATH

# The arguments CMake's ExternalProject gave OpenBLAS, each as it gave
# them, but the launcher: OpenBLAS's outputs are cached whole, by Bazel, so it has no
# ccache. The compiler's defaults and OpenBLAS's own flags, none of ours.
"$(absolute "$cmake")" -G Ninja -S "$(absolute "$source")" -B "$build/build" \
    "-DSQ_OPENBLAS_COMMIT=$commit" \
    -DCMAKE_C_COMPILER="$(absolute "$c")" \
    -DCMAKE_AR="$(absolute "$ar")" \
    -DCMAKE_RANLIB="$(absolute "$ranlib")" \
    -DCMAKE_MAKE_PROGRAM="$(absolute "$ninja")" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_STATIC_LIBS=ON -DBUILD_SHARED_LIBS=OFF \
    -DDYNAMIC_ARCH=ON "-DTARGET=$target" -DUSE_THREAD=0 -DUSE_LOCKING=ON -DNUM_THREADS=256 \
    -DUSE_OPENMP=0 -DNOFORTRAN=1 -DC_LAPACK=ON -DBUILD_WITHOUT_LAPACKE=ON \
    -DBUILD_LAPACK_DEPRECATED=OFF -DBUILD_TESTING=OFF -DBUILD_BENCHMARKS=OFF -DBUILD_DOUBLE=ON \
    >"$build/configure.log" 2>&1 || {
    tail -n 40 "$build/configure.log" >&2
    echo "Fix: read $build/configure.log" >&2
    exit 1
}

# The static library alone, then its install: without ONLY_CBLAS its CMake
# adds its C tests to the default target, which nothing here runs.
"$(absolute "$ninja")" -C "$build/build" -j "$cores" openblas_static >"$build/build.log" 2>&1 || {
    tail -n 60 "$build/build.log" >&2
    echo "Fix: read $build/build.log" >&2
    exit 1
}
"$(absolute "$cmake")" --install "$build/build" >"$build/install.log" 2>&1 || {
    tail -n 40 "$build/install.log" >&2
    echo "Fix: read $build/install.log" >&2
    exit 1
}

# The headers installed and the headers declared: the two lists must be the
# same, so a header OpenBLAS adds is handed over too, or the step fails.
(cd "$prefix/include/openblas" && find . -type f | sed 's|^\./||' | LC_ALL=C sort) >"$build/installed_headers.txt"
printf '%s\n' $headers | LC_ALL=C sort >"$build/declared_headers.txt"
if ! cmp -s "$build/installed_headers.txt" "$build/declared_headers.txt"; then
    echo "OpenBLAS installs other headers than its step declares:" >&2
    diff "$build/declared_headers.txt" "$build/installed_headers.txt" >&2 || true
    echo "Fix: name each header it installs as include/openblas/<header> in the step's outs, and no other (engine/bazel/blas/BUILD.bazel)" >&2
    exit 1
fi

include=$(absolute "$include")
mkdir -p "$include" "$(dirname "$(absolute "$archive")")" "$(dirname "$(absolute "$record")")"
for name in $headers; do
    cp "$prefix/include/openblas/$name" "$include/$name"
done
cp "$prefix/lib/libopenblas.a" "$(absolute "$archive")"
cp "$build/build/CMakeCache.txt" "$(absolute "$record")"

rm -rf "$build"
