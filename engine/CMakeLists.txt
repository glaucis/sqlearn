# sqlearn's engine: DuckDB's Python module built from the submodules, with
# sqlearn's C++ compiled into the same binary. scikit-build-core runs this
# (pyproject.toml, [tool.scikit-build]), and so do the presets, for our
# groups alone (below); nothing is fetched at configure time.
cmake_minimum_required(VERSION 3.29)

# MSVC writes debug information into each object (/Z7), not into one .pdb
# that every object of a target shares (/Zi): ccache can cache an object
# only when it is the compiler's whole output. CMP0141, NEW under 3.29, makes
# CMake take it from here rather than from its flags. Ignored elsewhere.
# Every target's debug configurations take it; a Release build of DuckDB
# and the libraries takes none, as on Linux and macOS: with it, the Windows
# module's build cache was 2 GB, five times Linux's (run 46355408635).
# sqlearn's own targets take it in every configuration (sq_target_options,
# engine/cmake/groups.cmake), for the release's line tables and its .pdb.
set(
  CMAKE_MSVC_DEBUG_INFORMATION_FORMAT
  "$<$<CONFIG:Debug,RelWithDebInfo>:Embedded>"
  CACHE STRING
  "MSVC's debug information inside each object, for ccache (engine/CMakeLists.txt)"
)

include(cmake/tools.cmake)
sq_check_tools()
sq_choose_compiler()

project(sqlearn LANGUAGES C CXX)

# Our targets are C++23 (spec §3.8); duckdb-python sets C++17 for its own and
# DuckDB's, inside its directory.
set(SQ_CXX_STANDARD 23)

# No source of ours, nor of what we build, is a C++ module. Left on, CMake scans each
# C++23 source for them, and where Clang has its library's (std.cppm, std.cc) it
# compiles those beside ours.
if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
  set(CMAKE_CXX_SCAN_FOR_MODULES OFF)
endif()

# compile_commands.json for clang-tidy and the editors: it must be set at the
# top level, or the submodules' targets are left out of it.
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Two builds read this file. The wheel's (scikit-build-core, pyproject.toml)
# compiles DuckDB, duckdb-python and our groups into the _duckdb module. A
# preset's (CMakePresets.json, `just build local engine`) sets SQ_ENGINE_ONLY and
# compiles our groups alone, with their test programs: no group of step 2
# needs DuckDB, so the sanitizer builds do not rebuild it.
option(
  SQ_ENGINE_ONLY
  "Build sqlearn's C++ groups and their tests, without DuckDB or the module"
  OFF
)
option(SQ_BUILD_TESTS "Build the C++ test programs (CTest)" ${SQ_ENGINE_ONLY})

include(cmake/pins.cmake)
include(cmake/ccache.cmake)
include(cmake/duckdb_package.cmake)
include(cmake/warnings.cmake)
include(cmake/hardening.cmake)
include(cmake/groups.cmake)
include(cmake/headers_alone.cmake)
include(cmake/cpptrace.cmake)
sq_check_pins()
sq_ccache()
sq_check_found()

set(SQ_ENGINE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")

# What the build is, compiled into core/version.cpp and the extension's
# version: sqlearn's version as scikit-build-core has it, DuckDB's from the
# pins, the compiler and the build type.
if(DEFINED SKBUILD_PROJECT_VERSION_FULL)
  set(SQ_SQLEARN_VERSION "${SKBUILD_PROJECT_VERSION_FULL}")
else()
  set(SQ_SQLEARN_VERSION "0+unknown")
endif()
string(REGEX REPLACE "^v" "" SQ_DUCKDB_VERSION "${SQ_DUCKDB_TAG}")

# The core group's sources: the groups' build (below) and the SQL tests'
# (engine/sqllogic) compile them alike.
set(SQ_CORE_SOURCES src/core/error.cpp src/core/parse_version.cpp src/core/version.cpp)

# Give `source`, core/version.cpp, the build identity: a header written into
# this build directory (from cmake/build_identity.hpp.in), on its include
# path alone. configure_file rewrites it only when a value changes, so a new
# version recompiles only that file. A header rather than definitions on the
# command line, which Mull cannot parse when a value has a space (the
# compiler's). A source file's properties hold in the directory that sets
# them, so each directory compiling it calls this.
function(sq_build_identity source)
  set(SQ_COMPILER "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}")
  set(SQ_BUILD_TYPE "${CMAKE_BUILD_TYPE}")
  # The system and processor built for: two platforms' wheels of one release
  # share every other field, and a crash report read with another
  # platform's map must not pass the reader's check (just crash-report).
  set(SQ_TARGET "${CMAKE_SYSTEM_NAME} ${CMAKE_SYSTEM_PROCESSOR}")
  foreach(
    name
    IN
    ITEMS SQ_SQLEARN_VERSION SQ_DUCKDB_VERSION SQ_DUCKDB_COMMIT SQ_COMPILER SQ_BUILD_TYPE SQ_TARGET
  )
    if("${${name}}" MATCHES "[\"\\\\\n]")
      message(
        FATAL_ERROR
        "${name} is \"${${name}}\", which a C++ string literal cannot "
        "hold as it is.\nFix: give it no quote, backslash or new line"
      )
    endif()
  endforeach()
  set(dir "${CMAKE_BINARY_DIR}/generated")
  configure_file("${SQ_ENGINE_DIR}/cmake/build_identity.hpp.in" "${dir}/build_identity.hpp" @ONLY)
  set_source_files_properties(${source} PROPERTIES INCLUDE_DIRECTORIES "${dir}")
endfunction()

# BLAS, the matrix products the gram group calls (raw/blas.cpp): Apple's
# Accelerate, the system's, on macOS; OpenBLAS on Linux (Phase 2,
# docs/specs/archived/native-engine-phase-2.md §4.3). Off on Windows until its port
# resumes (#89): neither raw/blas.cpp nor the gram group is built there, and
# the checks know those sources as another platform's (validation/_groups.py,
# BLAS_ONLY). Set before the sqllogic preset and duckdb-python are added: the
# extension's sqlearn_gram is built where it is (engine/extension/CMakeLists.txt,
# engine/sqllogic/CMakeLists.txt).
set(sq_blas_default OFF)
if(APPLE OR CMAKE_SYSTEM_NAME STREQUAL "Linux")
  set(sq_blas_default ON)
endif()
option(SQ_BLAS "Build BLAS (raw/blas.cpp) and the gram group" ${sq_blas_default})
if(SQ_BLAS AND NOT (APPLE OR CMAKE_SYSTEM_NAME STREQUAL "Linux"))
  message(
    FATAL_ERROR
    "SQ_BLAS is on, but BLAS is built on macOS (Accelerate) and Linux (OpenBLAS) "
    "alone so far.\n"
    "Fix: leave SQ_BLAS off here until the Windows port resumes (#89)"
  )
endif()
include(cmake/blas.cmake)
if(SQ_BLAS)
  sq_add_blas()
endif()
# LAPACK (raw/lapack.cpp), the linalg group and the extension's linear
# algebra are Accelerate's alone until Linux's OpenBLAS is built with its
# LAPACK (Phase 3a's Task 5, docs/plans/2026-12-03-native-engine-phase-3a.md);
# the checks know those sources as another platform's elsewhere
# (validation/_groups.py, LAPACK_ONLY). Set before the sqllogic preset and
# duckdb-python are added, as SQ_BLAS is: the extension's functions are built
# where it is (engine/extension/CMakeLists.txt, engine/sqllogic/CMakeLists.txt).
set(SQ_LAPACK OFF)
if(SQ_BLAS AND APPLE)
  set(SQ_LAPACK ON)
endif()

# The sqllogic preset builds the SQL tests alone: DuckDB's own tree with its
# sqllogictest runner and the sqlearn extension (engine/sqllogic), without
# duckdb-python or our groups' test programs.
option(SQ_SQLLOGIC "Build DuckDB's unittest with the sqlearn extension, and nothing else" OFF)
if(SQ_SQLLOGIC)
  # At the top level, so `ctest --test-dir engine/build/sqllogic` finds the test.
  enable_testing()
  add_subdirectory(sqllogic)
  return()
endif()

if(SQ_ENGINE_ONLY)
  sq_flavor_everywhere()
else()
  # The sqlearn extension, configured by DuckDB's own extension build and
  # linked into _duckdb beside the official four. LINK_EXTENSIONS replaces
  # duckdb-python's default list, so pyproject.toml repeats the four.
  set(DUCKDB_EXTENSION_CONFIGS "${CMAKE_CURRENT_SOURCE_DIR}/extension/sqlearn_config.cmake")
  if(NOT "sqlearn" IN_LIST LINK_EXTENSIONS)
    message(
      FATAL_ERROR
      "LINK_EXTENSIONS is \"${LINK_EXTENSIONS}\", without sqlearn: the module "
      "would have no sqlearn_version() and would download extensions.\n"
      "Fix: set LINK_EXTENSIONS to \"core_functions;json;parquet;icu;sqlearn\" "
      "in pyproject.toml's [tool.scikit-build.cmake.define]"
    )
  endif()

  # The version and commit DuckDB is built as, from the pins, not from git
  # describe: _duckdb.__version__ and _duckdb.__git_revision__.
  set(OVERRIDE_GIT_DESCRIBE "${SQ_DUCKDB_TAG}")
  set(GIT_COMMIT_HASH "${SQ_DUCKDB_COMMIT}")

  add_subdirectory(duckdb-python)

  # The flavour's link options reach the module our objects are compiled
  # into: in the coverage wheel (just test local python sweep), the coverage runtime
  # that writes their counts. The release flavour has none.
  target_link_options(_duckdb PRIVATE ${SQ_FLAVOR_LINK_OPTIONS})

  # On Linux the module holds libstdc++ and libgcc (ADR 0085): the locked ones are
  # newer than a user's machine has.
  if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
      # To itself: seen from outside, its library could take the place of the one
      # another module loaded, or the other way round.
      target_link_options(
        _duckdb
        PRIVATE
          -static-libstdc++
          -static-libgcc
          "LINKER:--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a"
      )
    endif()
  endif()

  # The linker's map of the module: each symbol's address and the object it
  # came from. nanobind links the module with -x -S, which drops every local
  # symbol (all of ours: they are hidden) and the debug map, so the map is
  # what names a crash report's frames and tells sqlearn's from DuckDB's
  # (just crash-report, validation/_crash_report.py). Beside the build, never
  # in the wheel; the release workflow attaches it to the release. ld64 takes
  # -map, GNU ld (Linux's) -Map=, in its own format,
  # which the reader takes too.
  if(APPLE)
    target_link_options(_duckdb PRIVATE "LINKER:-map,${CMAKE_BINARY_DIR}/_duckdb.map")
  elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    target_link_options(_duckdb PRIVATE "LINKER:-Map=${CMAKE_BINARY_DIR}/_duckdb.map")
  elseif(MSVC)
    # MSVC's link.exe writes its own format (docs/specs/windows.md §4.9).
    target_link_options(_duckdb PRIVATE "/MAP:${CMAKE_BINARY_DIR}/_duckdb.map")
  endif()

  # Their headers are system headers to our targets, so our warnings (as
  # errors) cover our code and not theirs. Setting a property of their
  # targets edits none of their files.
  foreach(
    theirs
    IN
    ITEMS _duckdb_dependencies duckdb_target duckdb_static nanobind-static-abi3 nanobind-static
  )
    if(TARGET ${theirs})
      set_property(TARGET ${theirs} PROPERTY SYSTEM TRUE)
    endif()
  endforeach()

  # Compile the objects of one of our libraries (a group's static library,
  # the bindings' object library) into _duckdb, beside duckdb-python's own
  # objects (the spike's mechanism): all of them, used or not. sq_add_group
  # calls it for each group.
  function(sq_add_to_module target)
    target_sources(_duckdb PRIVATE $<TARGET_OBJECTS:${target}>)
  endfunction()
endif()

# cpptrace, for the crash group's stack traces (engine/cmake/cpptrace.cmake):
# after the flavour, so a preset's sanitizers reach it as they reach Catch2.
sq_add_cpptrace()
if(NOT SQ_ENGINE_ONLY)
  target_link_libraries(_duckdb PRIVATE cpptrace::cpptrace)
endif()

if(SQ_BUILD_TESTS)
  enable_testing()
  set(CATCH_INSTALL_DOCS OFF CACHE BOOL "" FORCE)
  set(CATCH_INSTALL_EXTRAS OFF CACHE BOOL "" FORCE)
  add_subdirectory(third_party/catch2 EXCLUDE_FROM_ALL)
  # As system headers to our tests, so our warnings cover our code only.
  set_property(TARGET Catch2 Catch2WithMain PROPERTY SYSTEM TRUE)

  # RapidCheck's library from its own CMake, with no tests, examples or
  # extras: its extras' CMake would add ext/catch, a nested submodule we do
  # not fetch. Its Catch2 header (extras/catch/include) is all the
  # integration there is, so sq_rapidcheck_catch carries it beside the
  # library. It keeps its own flags; the flavour's sanitizers and hardening
  # reach it through sq_flavor_everywhere, as they reach Catch2.
  set(RC_ENABLE_TESTS OFF CACHE BOOL "" FORCE)
  set(RC_ENABLE_EXAMPLES OFF CACHE BOOL "" FORCE)
  set(RC_INSTALL_ALL_EXTRAS OFF CACHE BOOL "" FORCE)
  set(RC_ENABLE_CATCH OFF CACHE BOOL "" FORCE)
  add_subdirectory(third_party/rapidcheck EXCLUDE_FROM_ALL)
  set_property(TARGET rapidcheck PROPERTY SYSTEM TRUE)
  add_library(sq_rapidcheck_catch INTERFACE)
  target_include_directories(
    sq_rapidcheck_catch
    SYSTEM
    INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/third_party/rapidcheck/extras/catch/include"
  )
  target_link_libraries(sq_rapidcheck_catch INTERFACE rapidcheck)
endif()

# From here on, this directory's targets (the groups, the bindings, the
# headers-alone units) and the subdirectories below (tests, fuzz, bench)
# are ours: they take the flavour's levels alone. Everything added above
# keeps CMake's defaults.
sq_flavor_levels_only()

sq_add_group(
  core
  SOURCES ${SQ_CORE_SOURCES}
  TESTS tests/core/test_version.cpp tests/core/test_parse_version.cpp tests/core/test_error.cpp
)
# The one layer allowed raw memory (ADR 0065); its SQ_EXPECTS throws core's
# PreconditionError. The alternate signal stack is POSIX's alone: Windows
# has no signals (docs/specs/windows.md §4.5).
set(sq_raw_platform_sources src/raw/signal_stack.cpp)
if(WIN32)
  set(sq_raw_platform_sources src/raw/stack_walk_windows.cpp)
endif()
# The hardening modes' test and benchmark are only where the standard library
# is libc++: their three modes, one a translation unit, are sound under
# libc++'s ABI tags and not under libstdc++ or MSVC's STL
# (engine/bench/CMakeLists.txt).
set(
  sq_raw_tests
  tests/raw/test_borrowed.cpp
  tests/raw/test_buffer.cpp
  tests/raw/test_demangle.cpp
  tests/raw/test_signal_safe.cpp
)
set(sq_raw_bench buffer)
set(sq_raw_blas_sources "")
if(SQ_BLAS)
  set(sq_raw_blas_sources src/raw/blas.cpp)
  list(APPEND sq_raw_tests tests/raw/test_blas.cpp)
endif()
# LAPACK where it is built (SQ_LAPACK, above).
if(SQ_LAPACK)
  list(APPEND sq_raw_blas_sources src/raw/lapack.cpp)
  list(APPEND sq_raw_tests tests/raw/test_lapack.cpp)
endif()
if(SQ_STDLIB_IS_LIBCXX)
  list(APPEND sq_raw_tests tests/raw/test_hardening_modes.cpp)
  list(APPEND sq_raw_bench hardening)
endif()
sq_add_group(
  raw
  SOURCES
    src/raw/buffer.cpp
    src/raw/demangle.cpp
    src/raw/fd_writer.cpp
    src/raw/fixed_text.cpp
    src/raw/images.cpp
    ${sq_raw_platform_sources}
    ${sq_raw_blas_sources}
  DEPENDS core
  TESTS ${sq_raw_tests}
  BENCH ${sq_raw_bench}
)
# BLAS (sq_blas, engine/cmake/blas.cmake) is linked by whatever links raw: its
# test programs, and the module, which takes raw's objects and not its link
# (sq_add_to_module). On Linux OpenBLAS's symbols stay inside the module, as
# libstdc++'s do: seen from outside, they could take the place of another
# module's BLAS, or the other way round.
if(SQ_BLAS)
  target_link_libraries(sq_raw PUBLIC sq_blas)
  if(NOT SQ_ENGINE_ONLY)
    target_link_libraries(_duckdb PRIVATE sq_blas)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
      target_link_options(_duckdb PRIVATE "LINKER:--exclude-libs,libopenblas.a")
    endif()
  endif()
endif()
# The loaded modules' table reads them with psapi on Windows.
if(WIN32)
  target_link_libraries(sq_raw PUBLIC psapi)
endif()
# The crash report: a handler for the fatal signals, written to a local file
# with cpptrace's signal-safe stack trace, never sent anywhere (ADR 0006).
# ThreadSanitizer intercepts signals and delivers them late, so the cases
# tagged [signals], which test how the handler chains a signal (delivery,
# masks, SA_NODEFER, SA_RESETHAND, re-entry), cannot be trusted under it:
# the tsan flavour runs the rest of the group (docs/architecture/testing.md).
set(sq_crash_args "")
if(SQ_FLAVOR STREQUAL "tsan")
  set(sq_crash_args "~[signals]")
endif()
# MSVC's AddressSanitizer takes a fault before any exception filter, reports
# it and ends the process: the cases that crash on purpose ([dies]) would
# test its runtime, not sqlearn's handler (run 46335977014).
if(MSVC AND SQ_MSVC_HAS_ASAN AND SQ_FLAVOR STREQUAL "dev")
  set(sq_crash_args "~[dies]")
endif()
# TypeSanitizer cannot see the kernel's writes of siginfo and ucontext, and
# every crash case reads them, so its findings there are the tool's limit,
# not our code's: the tysan flavour builds the group without its tests.
# They run under dev, tsan (without [signals]), lsan, llvm-dev and the
# other presets (tests/engine/test_sanitizers.py pins that crash alone is
# left out).
# Windows has its own handler and tests (docs/specs/windows.md §4.5): an
# unhandled exception filter and SIGABRT, each crash a child process the
# test program starts again, since Windows has no fork.
set(sq_crash_handler src/crash/handler.cpp)
set(sq_crash_tests tests/crash/test_report_directory.cpp tests/crash/test_handler.cpp)
if(WIN32)
  set(sq_crash_handler src/crash/handler_windows.cpp)
  set(sq_crash_tests tests/crash/test_report_directory.cpp tests/crash/test_handler_windows.cpp)
endif()
if(SQ_FLAVOR STREQUAL "tysan")
  set(sq_crash_tests "")
endif()
sq_add_group(
  crash
  SOURCES src/crash/report_directory.cpp ${sq_crash_handler}
  DEPENDS core raw
  TESTS ${sq_crash_tests}
  ARGS ${sq_crash_args}
)
target_link_libraries(sq_crash PUBLIC cpptrace::cpptrace)
# The tests' hook into the report (crash/handler.hpp), in a preset's build
# alone: the wheel's module never has it.
if(SQ_ENGINE_ONLY)
  target_compile_definitions(sq_crash PUBLIC SQ_CRASH_TEST_HOOKS)
endif()
# Its tests crash forked children, which die before the coverage runtime
# writes their profile at exit: in the coverage flavour they write it first
# (tests/crash/test_handler.cpp).
if(TARGET test_crash AND SQ_FLAVOR STREQUAL "coverage")
  target_compile_definitions(test_crash PRIVATE SQ_COVERAGE)
endif()
# The moments of centred columns (count, means, XᵀX), merged by Chan's
# formula: the pure core of sqlearn_gram, which knows nothing of DuckDB.
# Where raw has BLAS alone (SQ_BLAS, above). Its runner,
# validation/sqlearn/gram/validate_gram.py, compares the functions with exact
# values.
if(SQ_BLAS)
  sq_add_group(
    gram
    SOURCES src/gram/moments.cpp
    DEPENDS core raw
    TESTS tests/gram/test_moments.cpp
    VALIDATION validate_gram
  )
endif()
# The linear algebra over LAPACK (eigh, cholesky, solve, inv), the pure core
# of the sqlearn_* linear algebra: a matrix's checks and its decompositions
# on memory the caller owns, knowing nothing of DuckDB (docs/specs/native-engine-phase-3a.md). Where raw has
# LAPACK alone (SQ_LAPACK, above). Its runner,
# validation/sqlearn/linalg/validate_linalg.py, compares the functions with
# mpmath at 50 digits.
if(SQ_LAPACK)
  sq_add_group(
    linalg
    SOURCES src/linalg/matrix.cpp src/linalg/eigh.cpp src/linalg/cholesky.cpp src/linalg/solve.cpp
    DEPENDS core raw
    TESTS tests/linalg/test_eigh.cpp tests/linalg/test_cholesky.cpp tests/linalg/test_solve.cpp
    VALIDATION validate_linalg
    BENCH linalg
  )
  # The benchmark's variants (dsyevr beside dsyevd, dgesv and dgecon beside
  # dgesvx; docs/benchmarks/linalg.md), in a preset's build alone: the
  # module users get takes these objects compiled without them, so no
  # caller there can reach one (spec §4.2, as SQ_CRASH_TEST_HOOKS).
  if(SQ_ENGINE_ONLY)
    target_compile_definitions(sq_raw PUBLIC SQ_LINALG_VARIANTS)
    target_compile_definitions(sq_linalg PUBLIC SQ_LINALG_VARIANTS)
  endif()
endif()
sq_build_identity(src/core/version.cpp)
sq_write_groups_manifest()

sq_add_headers_alone()

if(NOT SQ_ENGINE_ONLY)
  # The bindings: sqlearn._native, built against DuckDB's and nanobind's
  # headers through duckdb-python's interface target (which carries
  # NB_DOMAIN=duckdb). They need the module, so they are no group of their
  # own in a preset's build.
  add_library(sq_bindings OBJECT src/bindings/module.cpp src/bindings/connection.cpp)
  sq_target_options(sq_bindings)
  target_link_libraries(sq_bindings PRIVATE _duckdb_dependencies)
  # DuckDB's headers call std::atomic_load and atomic_store on shared_ptr,
  # which MSVC's STL deprecates under C++20 (STL4029, C4996) from inside
  # <memory>, where the system-header rule does not reach: its warning,
  # not ours, so it is silenced for the bindings alone (run 46338800539).
  if(MSVC)
    target_compile_definitions(
      sq_bindings
      PRIVATE _SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING
    )
  endif()
  sq_add_to_module(sq_bindings)

  sq_install_duckdb_package("${CMAKE_CURRENT_SOURCE_DIR}/duckdb-python")
endif()

if(SQ_BUILD_TESTS)
  add_subdirectory(tests)
  add_subdirectory(fuzz)
  add_subdirectory(bench)
endif()
