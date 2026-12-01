# A build folder goes on with the tools it was made with, or not at all (ADR 0084).

# Refuse a build folder that another CMake configured first. CMake finds Ninja,
# ccache, the archiver and the rest once, and keeps them: a folder made with
# Homebrew's tools, then configured by the locked CMake, would go on with
# Homebrew's and say nothing. Called before project(), which finds the first of
# them. The LLVM is checked by the toolchain file.
function(sq_check_tools)
  # The same CMake may be called through a link.
  get_filename_component(now "${CMAKE_COMMAND}" REALPATH)
  set(before "${now}")
  if(DEFINED CACHE{SQ_CONFIGURED_WITH})
    set(before "$CACHE{SQ_CONFIGURED_WITH}")
  elseif(DEFINED CACHE{CMAKE_PROJECT_NAME})
    # Configured once, before a folder said with what.
    set(before "a CMake it does not name")
  endif()
  if(NOT before STREQUAL now)
    message(
      FATAL_ERROR
      "${CMAKE_BINARY_DIR} was made with other tools (${before}) than these "
      "(${now}), and remembers them.\n"
      "Fix: run it through just, which takes the locked tools; if it was, remove "
      "that folder, or every one: just clean local builds"
    )
  endif()
  set(SQ_CONFIGURED_WITH "${now}" CACHE INTERNAL "The CMake this folder was made with")
endfunction()

# Refuse Ninja or ccache from anywhere but beside the locked CMake. CMake looks in
# more places than the PATH (CMAKE_PREFIX_PATH, CMAKE_PROGRAM_PATH, its system's),
# and it may be called by its own path, with other tools first. Called when both
# are known. Another CMake's folder is its own: nothing is asked of it.
function(sq_check_found)
  get_filename_component(here "${CMAKE_COMMAND}" REALPATH)
  if(NOT here MATCHES "/tools/\\.pixi/envs/default/bin/cmake$")
    return()
  endif()
  get_filename_component(here "${here}" DIRECTORY)
  foreach(found IN ITEMS "${CMAKE_MAKE_PROGRAM}" "${SQ_CCACHE}")
    if(found AND NOT found MATCHES "NOTFOUND$")
      get_filename_component(real "${found}" REALPATH)
      get_filename_component(where "${real}" DIRECTORY)
      if(NOT where STREQUAL here)
        message(
          FATAL_ERROR
          "The locked CMake found ${found}, which is not in ${here}.\n"
          "Fix: run it through just, and with no CMAKE_PREFIX_PATH or "
          "CMAKE_PROGRAM_PATH that names another; then remove ${CMAKE_BINARY_DIR}"
        )
      endif()
    endif()
  endforeach()
endfunction()

# Compile with the locked Clang on Linux (ADR 0085), whatever preset or build reads
# the engine's CMake. The release's container keeps GCC until the two wheels' speed is
# compared, and says so: SQ_LINUX_GCC (pyproject.toml, [tool.cibuildwheel.linux]). A
# macro, since project() reads the variable where it is called, and called before
# it, since that finds the compiler.
set(sq_tools_cmake_dir "${CMAKE_CURRENT_LIST_DIR}")
macro(sq_choose_compiler)
  if(CMAKE_HOST_SYSTEM_NAME STREQUAL "Linux" AND NOT CMAKE_TOOLCHAIN_FILE)
    if(SQ_LINUX_GCC)
      set(sq_linux_compiler "GCC")
    else()
      set(CMAKE_TOOLCHAIN_FILE "${sq_tools_cmake_dir}/toolchain-llvm.cmake")
      set(sq_linux_compiler "${CMAKE_TOOLCHAIN_FILE}")
    endif()
    # Told of another compiler, CMake drops its cache and the settings in it, or
    # goes on with the first without a word.
    if(
      DEFINED CACHE{SQ_LINUX_COMPILER}
      AND NOT "$CACHE{SQ_LINUX_COMPILER}" STREQUAL sq_linux_compiler
    )
      message(
        FATAL_ERROR
        "${CMAKE_BINARY_DIR} was made with another compiler "
        "($CACHE{SQ_LINUX_COMPILER}) than this one (${sq_linux_compiler}).\n"
        "Fix: remove that folder, or every one: just clean local builds"
      )
    endif()
    set(SQ_LINUX_COMPILER "${sq_linux_compiler}" CACHE INTERNAL "What this folder compiles with")
  endif()
endmacro()
