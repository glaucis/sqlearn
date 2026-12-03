# sqlearn's C++ benchmarks, with nanobench (header-only, test-only: it never
# ships). They are built only in the optimised flavours, release and
# profile: a timing of the sanitized or -O0 build measures the build, not
# the code. `just bench local all deep` builds release and runs them.

# The hardening benchmark's operations, one translation unit for each of
# libc++'s modes none, fast and extensive (hardening_ops.hpp), in every
# flavour: the raw group's test of them (tests/raw/test_hardening_modes.cpp)
# runs in dev, where the benchmarks are not built. Each file sets
# _LIBCPP_HARDENING_MODE itself, before any header, so the flavour's
# (SQ_HARDENING, sq_target_flavor and, in a preset's build, every target of
# the directory) is taken out of the target's definitions: the file's own is
# then the only one, and a second would fail the build as a redefinition.
# Only where the standard library is libc++ (SQ_STDLIB_IS_LIBCXX,
# engine/cmake/hardening.cmake): its ABI tags keep the three modes' copies of
# an inline function apart. libstdc++ has none, so copies compiled with and
# without _GLIBCXX_ASSERTIONS would be one symbol, the linker keeping either,
# and a mode per file would not measure what it says; MSVC's STL is not
# measured either (docs/benchmarks/hardened-library.md).
#
# In a preset's build the mode is also this directory's (sq_flavor_everywhere),
# which no target property can take away: it is taken off the directory here.
# Every other target of the directory is ours and takes the flavour's mode
# from sq_target_options all the same.
if(SQ_STDLIB_IS_LIBCXX)
  get_directory_property(sq_definitions COMPILE_DEFINITIONS)
  list(REMOVE_ITEM sq_definitions ${SQ_HARDENING})
  set_directory_properties(PROPERTIES COMPILE_DEFINITIONS "${sq_definitions}")
  add_library(
    sq_hardening_modes
    STATIC
    hardening_none.cpp
    hardening_fast.cpp
    hardening_extensive.cpp
  )
  sq_target_options(sq_hardening_modes)
  get_target_property(sq_definitions sq_hardening_modes COMPILE_DEFINITIONS)
  if(sq_definitions)
    list(REMOVE_ITEM sq_definitions ${SQ_HARDENING})
    set_property(TARGET sq_hardening_modes PROPERTY COMPILE_DEFINITIONS ${sq_definitions})
  endif()
  target_include_directories(sq_hardening_modes PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
  if(TARGET test_raw)
    target_link_libraries(test_raw PRIVATE sq_hardening_modes)
  endif()
endif()

if(NOT SQ_FLAVOR MATCHES "^(release|profile)$")
  return()
endif()

add_library(sq_nanobench INTERFACE)
target_include_directories(
  sq_nanobench
  SYSTEM
  INTERFACE "${SQ_ENGINE_DIR}/third_party/nanobench/src/include"
)

add_executable(bench_buffer bench_buffer.cpp)
sq_target_options(bench_buffer)
target_link_libraries(bench_buffer PRIVATE sq_raw sq_core sq_nanobench)

# What libc++'s hardening modes cost (docs/benchmarks/hardened-library.md):
# where the modes' library is built, libc++ alone.
if(TARGET sq_hardening_modes)
  add_executable(bench_hardening bench_hardening.cpp)
  sq_target_options(bench_hardening)
  target_link_libraries(bench_hardening PRIVATE sq_hardening_modes sq_nanobench)
endif()

# The linear algebra's variants, the choices spec §4.2 leaves to measurement
# (docs/benchmarks/linalg.md): dsyevd against dsyevr, dgesvx against dgesv
# and dgecon, Accelerate's threads on and off for one large matrix (macOS
# alone: OpenBLAS has no threads of its own). Where the linalg group is built
# (macOS and Linux), from its preset objects, which carry SQ_LINALG_VARIANTS.
if(TARGET sq_linalg)
  add_executable(bench_linalg bench_linalg.cpp)
  sq_target_options(bench_linalg)
  target_link_libraries(bench_linalg PRIVATE sq_linalg sq_raw sq_core sq_nanobench)
endif()
