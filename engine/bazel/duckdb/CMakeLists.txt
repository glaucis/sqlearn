# DuckDB's step (engine/bazel/duckdb/step.bzl, docs/specs/bazel.md §6.5): the
# small CMake project the rule sq_duckdb_step runs over the submodules. It
# configures duckdb-python's whole tree as the wheel's build does
# (engine/CMakeLists.txt, pyproject.toml's [tool.scikit-build]): CMake's
# Release defaults and DuckDB's own flags, none of ours. Bazel builds only the
# targets behind the archives it hands over (step.sh): never the module
# _duckdb, never DuckDB's unittest program, never sqlearn's extension, which
# Bazel compiles itself. No file of a submodule is edited.
#
# step.sh gives every path: the submodules (SQ_DUCKDB_PYTHON_DIR), engine/cmake
# (SQ_ENGINE_CMAKE_DIR), the locked tools (SQ_BUILD_TOOLS_DIR), Bazel's Python,
# numpy and nanobind (Python_EXECUTABLE, Python_INCLUDE_DIR,
# Python_NumPy_INCLUDE_DIR, nanobind_ROOT) and the toolchain's compilers and SDK.
#
# Under MSVC (Windows, part 8b's task 8, #89) it takes today's answers of the
# Windows build (docs/questions/windows-what-works-and-what-fails.md, §4):
# the static C runtime and no debug information in Release (below); no
# DuckDB unittest (step.sh), so no runner archive.
cmake_minimum_required(VERSION 3.29)

foreach(
  name
  IN
  ITEMS SQ_DUCKDB_PYTHON_DIR SQ_ENGINE_CMAKE_DIR SQ_BUILD_TOOLS_DIR Python_EXECUTABLE nanobind_ROOT
)
  if(NOT DEFINED ${name})
    message(
      FATAL_ERROR
      "${name} is not set: this project is DuckDB's step, run by Bazel.\n"
      "Fix: tools/bin/bazel build //engine/bazel/duckdb:step"
    )
  endif()
endforeach()

# Ninja and ccache beside the locked CMake, never another (ADR 0084).
include("${SQ_ENGINE_CMAKE_DIR}/tools.cmake")
sq_check_tools()

# Nothing is installed (step.sh copies the archives); the default prefix
# would name /usr/local.
set(
  CMAKE_INSTALL_PREFIX
  "${CMAKE_BINARY_DIR}/install"
  CACHE PATH
  "Nothing is installed: step.sh copies the archives"
)
# DuckDB's own CMake asks for Python3, duckdb-python's for Python: Bazel's
# interpreter for both, as scikit-build-core gives the wheel's build both.
# Left to search, CMake looks in Homebrew's prefix whatever the PATH
# (step_paths_test holds that nothing of it is read).
set(Python3_EXECUTABLE "${Python_EXECUTABLE}" CACHE FILEPATH "Bazel's Python, as Python_EXECUTABLE")

project(sqlearn_duckdb LANGUAGES C CXX)

if(MSVC)
  # The static C runtime, as DuckDB and duckdb-python set for their own
  # targets and the wheel's build gives every target (hardening.cmake's
  # sq_msvc_flavor): nanobind's too, so one module never mixes it with the
  # DLL runtime (LNK2038, the Windows log's §4.2).
  set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded)
  # No debug information in DuckDB's Release objects, as on Linux and macOS:
  # with it the Windows build's cache was 2 GB (the Windows log's §4.7).
  set(CMAKE_MSVC_DEBUG_INFORMATION_FORMAT "")
  # CMake names the object of a source outside the tree by the source's whole
  # path, so the longest path under the build folder (step.bzl's _duckdb)
  # came near cl.exe's 260: an object whose path passes 240 is named by a
  # hash instead, and the longest is 238 (runs 47706575546, 47706581596).
  set(CMAKE_OBJECT_PATH_MAX 240)
endif()

# compile_commands.json for the step's tests and the licence check: set at the
# top, or the submodules' targets are left out of it.
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include("${SQ_ENGINE_CMAKE_DIR}/pins.cmake")
include("${SQ_ENGINE_CMAKE_DIR}/ccache.cmake")
# The two submodules this step builds from, at their pins with no local edit:
# duckdb-python and its DuckDB, read through the execution root's link into
# the checkout's git. The other five (catch2, rapidcheck, nanobench, cpptrace,
# openblas) are no input of this step, so a moved one never reruns or fails
# it; //engine/bazel/tests:pins_test holds all seven every time.
get_filename_component(sq_engine "${SQ_ENGINE_CMAKE_DIR}/.." ABSOLUTE)
sq_check_submodule("${sq_engine}/duckdb-python" "engine/duckdb-python" "${SQ_DUCKDB_PYTHON_COMMIT}")
sq_check_submodule(
  "${sq_engine}/duckdb-python/external/duckdb"
  "engine/duckdb-python/external/duckdb"
  "${SQ_DUCKDB_COMMIT}"
)
# ccache with engine/cmake/ccache.cmake's compiler check, so an object of one
# compiler never serves another; set before duckdb-python looks for a bare one.
sq_ccache("${SQ_BUILD_TOOLS_DIR}")
if(NOT SQ_CCACHE)
  message(
    FATAL_ERROR
    "The locked ccache is not in ${SQ_BUILD_TOOLS_DIR}.\nFix: bash tools/fetch.sh"
  )
endif()
sq_check_found()

# The version and commit DuckDB is built as, from the pins, not from git
# describe, as the wheel's build gives them.
set(OVERRIDE_GIT_DESCRIBE "${SQ_DUCKDB_TAG}")
set(GIT_COMMIT_HASH "${SQ_DUCKDB_COMMIT}")

add_subdirectory("${SQ_DUCKDB_PYTHON_DIR}" duckdb-python)

# duckdb-python's binding objects, its eleven object libraries, as one archive
# Bazel links into the module.
set(sq_python_objects "")
foreach(
  part
  IN
  ITEMS src arrow engine common functional jupyter native numpy pandas connection type
)
  list(APPEND sq_python_objects "$<TARGET_OBJECTS:python_${part}>")
endforeach()
add_library(sq_duckdb_python STATIC ${sq_python_objects})
set_target_properties(sq_duckdb_python PROPERTIES LINKER_LANGUAGE CXX)

# The archives the step hands over, each written by its target into one list
# (step.sh copies them); the module's are those _duckdb would link.
set(
  sq_handed_over
  duckdb_static
  duckdb_zstd
  duckdb_httplib
  duckdb_loadable_extensions
  core_functions_extension
  json_extension
  parquet_extension
  icu_extension
  nanobind-static-abi3
  sq_duckdb_python
)

# DuckDB's test runner, but for its link: every object its unittest target
# links, read from the target, so a DuckDB that adds one brings it along. The
# object libraries it lists among its sources (test_sqlite, the test
# extension) are taken whole; its own sources (unittest.cpp) are taken as the
# objects its own compile writes, by path: $<TARGET_OBJECTS:unittest> would
# make the archive wait for the program's link, and with it DuckDB's shared
# library. Bazel links them with sqlearn's extension into the SQL tests'
# program.
# Built where unittest is (BUILD_UNITTESTS, step.sh: not on Windows).
if(BUILD_UNITTESTS)
  get_target_property(sq_unittest_sources unittest SOURCES)
  get_target_property(sq_unittest_dir unittest BINARY_DIR)
  set(sq_runner_objects "")
  foreach(source IN LISTS sq_unittest_sources)
    if(source MATCHES "^\\$<TARGET_OBJECTS:")
      list(APPEND sq_runner_objects "${source}")
    elseif(source MATCHES "^[A-Za-z0-9_]+\\.cpp$")
      set(object "${sq_unittest_dir}/CMakeFiles/unittest.dir/${source}.o")
      set_source_files_properties("${object}" PROPERTIES EXTERNAL_OBJECT TRUE GENERATED TRUE)
      list(APPEND sq_runner_objects "${object}")
    else()
      message(
        FATAL_ERROR
        "DuckDB's unittest has a source this step cannot take as an object: ${source}.\n"
        "Fix: teach engine/bazel/duckdb/CMakeLists.txt where its object is written"
      )
    endif()
  endforeach()
  add_library(sq_duckdb_runner STATIC ${sq_runner_objects})
  set_target_properties(sq_duckdb_runner PROPERTIES LINKER_LANGUAGE CXX)
  list(APPEND sq_handed_over sq_duckdb_runner test_helpers)
endif()

set(sq_archive_lines "")
foreach(target IN LISTS sq_handed_over)
  string(APPEND sq_archive_lines "$<TARGET_FILE:${target}>\n")
endforeach()
file(GENERATE OUTPUT "${CMAKE_BINARY_DIR}/sq_archives.txt" CONTENT "${sq_archive_lines}")
add_custom_target(sq_step)
add_dependencies(sq_step ${sq_handed_over})
