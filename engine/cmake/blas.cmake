# BLAS and LAPACK, the libraries under raw/blas.cpp and raw/lapack.cpp (spec
# §4.3 of docs/specs/archived/native-engine-phase-2.md and of
# docs/specs/native-engine-phase-3a.md): sq_add_blas() makes sq_blas, the one
# target that whatever calls or links BLAS or LAPACK links. Its headers come with it, and
# where the library is built here, the order: nothing that includes them
# compiles before they are there.
#
# - macOS: Accelerate, the system's framework; nothing is built.
# - Linux: OpenBLAS, from its submodule (engine/third_party/openblas, pinned in
#   pins.cmake), built static by its own CMake in a build of its own inside this
#   one (<build>/third_party/openblas), and linked into whatever links sq_blas.
#   Nothing is fetched: ExternalProject is given the submodule's folder, and
#   configures and builds it at build time.
#
# OpenBLAS is built:
#
# - without threads of its own (USE_THREAD=0): DuckDB's threads are the only
#   parallelism (ADR 0063), so raw::single_threaded_blas() has nothing to set;
# - with its locks (USE_LOCKING): a build without threads is not safe to call
#   from several threads at once without them, and DuckDB's threads call it so;
# - for 256 threads (NUM_THREADS): its memory buffers, one per thread inside a
#   call, number twice that (512), and past them it warns on stderr and takes
#   512 more; a build without threads still has them;
# - with every processor's kernels (DYNAMIC_ARCH), the one for the machine
#   chosen when it loads (Tomas, 2026-12-02: "a");
# - with the rest, its common code (the drivers' blocking, the buffers' size),
#   for the oldest processor of each architecture (TARGET: PRESCOTT on x86-64,
#   ARMV8 on arm64, as numpy's OpenBLAS is), as its README advises: left out,
#   OpenBLAS probes the machine that builds it, and the wheel's common code
#   would be that runner's (ZEN, COOPERLAKE, NEOVERSEN2 in the first runs);
# - in double precision alone (BUILD_DOUBLE), with CBLAS and LAPACK: sqlearn
#   calls cblas_dsyrk, cblas_dsyr and cblas_dgemv, and LAPACK's dsyevd,
#   dpotrf, dgesvx, dgetrf, dgetri, dgecon and dlange (dsyevr and dgetrs in
#   the benchmark's variants);
# - with LAPACK from C (C_LAPACK; NOFORTRAN would choose it too): reference
#   LAPACK in the C translation OpenBLAS ships (the translations of LAPACK
#   3.7.0's routines, 3.7.1's dsyevr, though its Fortran is 3.12.0's), its own
#   (dpotrf, dgetrf, dgetrs, dlaswp, dtrtri, dlauum, among others) where it
#   has them, so no Fortran compiler or libgfortran is needed; without LAPACKE
#   (raw/lapack.cpp declares the few routines it calls), the deprecated
#   routines (BUILD_LAPACK_DEPRECATED), or any tests (BUILD_TESTING for
#   LAPACK's; the build's one target for OpenBLAS's own, below): they would
#   only lengthen the build;
# - position-independent, Release, by the compiler and ccache of this build;
#   with the compiler's defaults, not this build's flavour: its kernels are
#   largely assembly, and its numerics its own (spec §4.3). LAPACK's C
#   takes the compiler's default contraction with them, as a library's code,
#   not sqlearn's (ADR 0071). The sanitizers still see every call into it
#   from our code.
function(sq_add_blas)
  add_library(sq_blas INTERFACE)
  if(APPLE)
    target_link_libraries(sq_blas INTERFACE "-framework Accelerate")
    return()
  endif()
  if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(
      FATAL_ERROR
      "BLAS is Accelerate on macOS and OpenBLAS on Linux; ${CMAKE_SYSTEM_NAME} has none.\n"
      "Fix: leave SQ_BLAS off here (engine/CMakeLists.txt)"
    )
  endif()
  if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
    set(target PRESCOTT)
  elseif(CMAKE_SYSTEM_PROCESSOR MATCHES "^(aarch64|arm64)$")
    set(target ARMV8)
  else()
    message(
      FATAL_ERROR
      "OpenBLAS is built for x86-64 and arm64, not ${CMAKE_SYSTEM_PROCESSOR}.\n"
      "Fix: leave SQ_BLAS off here (engine/CMakeLists.txt)"
    )
  endif()
  include(ExternalProject)
  set(source "${SQ_ENGINE_DIR}/third_party/openblas")
  set(prefix "${CMAKE_BINARY_DIR}/third_party/openblas")
  set(archive "${prefix}/lib/libopenblas.a")
  set(include "${prefix}/include/openblas")
  # The launcher is a list (ccache.cmake): passed with another separator, so
  # ExternalProject does not split it into arguments of its own.
  set(compiler -DCMAKE_C_COMPILER=${CMAKE_C_COMPILER})
  if(CMAKE_TOOLCHAIN_FILE)
    set(compiler -DCMAKE_TOOLCHAIN_FILE=${CMAKE_TOOLCHAIN_FILE})
  endif()
  string(REPLACE ";" "|" launcher "${CMAKE_C_COMPILER_LAUNCHER}")
  ExternalProject_Add(
    sq_openblas_build
    SOURCE_DIR "${source}"
    PREFIX "${prefix}"
    BINARY_DIR "${prefix}/build"
    INSTALL_DIR "${prefix}"
    LIST_SEPARATOR |
    DOWNLOAD_COMMAND ""
    UPDATE_COMMAND ""
    # The pin is an argument of its own, which OpenBLAS ignores: a moved pin
    # changes the arguments, and ExternalProject configures and builds it
    # again in a build folder that is kept (it has no download step to see it).
    CMAKE_ARGS
      -DSQ_OPENBLAS_COMMIT=${SQ_OPENBLAS_COMMIT} ${compiler}
      -DCMAKE_MAKE_PROGRAM=${CMAKE_MAKE_PROGRAM} -DCMAKE_C_COMPILER_LAUNCHER=${launcher}
      -DCMAKE_ASM_COMPILER_LAUNCHER=${launcher} -DCMAKE_BUILD_TYPE=Release
      -DCMAKE_INSTALL_PREFIX=<INSTALL_DIR> -DCMAKE_INSTALL_LIBDIR=lib
      -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_STATIC_LIBS=ON -DBUILD_SHARED_LIBS=OFF
      -DDYNAMIC_ARCH=ON -DTARGET=${target} -DUSE_THREAD=0 -DUSE_LOCKING=ON -DNUM_THREADS=256
      -DUSE_OPENMP=0 -DNOFORTRAN=1 -DC_LAPACK=ON -DBUILD_WITHOUT_LAPACKE=ON
      -DBUILD_LAPACK_DEPRECATED=OFF -DBUILD_TESTING=OFF -DBUILD_BENCHMARKS=OFF -DBUILD_DOUBLE=ON
    # The static library alone, then its install: without ONLY_CBLAS its
    # CMake adds its C tests (ctest, utest) to the default target, which
    # nothing here runs.
    BUILD_COMMAND ${CMAKE_COMMAND} --build <BINARY_DIR> --target openblas_static
    INSTALL_COMMAND ${CMAKE_COMMAND} --install <BINARY_DIR>
    BUILD_BYPRODUCTS "${archive}"
  )
  # An imported target's folders must exist when CMake generates.
  file(MAKE_DIRECTORY "${include}")
  # As system headers, so our warnings (as errors) cover our code alone.
  target_include_directories(sq_blas SYSTEM INTERFACE "${include}")
  target_link_libraries(sq_blas INTERFACE "${archive}" m)
  add_dependencies(sq_blas sq_openblas_build)
endfunction()
