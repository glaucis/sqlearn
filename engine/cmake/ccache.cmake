# ccache for every build: the presets' and the wheel's (duckdb-python would
# otherwise pick a bare ccache for its own and DuckDB's sources).
#
# ccache knows a compiler by its file's size and modification time by
# default. On macOS the compiler CMake finds is /usr/bin/c++, xcrun's shim,
# which an Xcode or Command Line Tools update leaves as it was, so objects of
# the old compiler would serve the new one; and `content` would hash the
# shim alone. The compiler's --version, run through the shim, names the real
# compiler's build, so ccache is launched with CCACHE_COMPILERCHECK set to it.

# The locked clang (ADR 0084) is a starter: what compiles is a library beside it, and
# a package built again (the same version) need move neither its --version nor its
# bytes. Its environment's records name each package with its build, so there the
# check is theirs, and being in the launcher it is in each command Ninja keeps: a
# compiler that moved compiles everything again, in every folder. What compiles
# nothing is left out; a package that is not known counts. The stamp leaves out the
# same (just/setup.just).
function(sq_compiler_packages result)
  set(names "")
  set(meta "")
  if(CMAKE_CXX_COMPILER)
    # The compiler may be reached by a link, whose folder says nothing.
    get_filename_component(real "${CMAKE_CXX_COMPILER}" REALPATH)
    foreach(compiler IN ITEMS "${real}" "${CMAKE_CXX_COMPILER}")
      get_filename_component(prefix "${compiler}" DIRECTORY)
      get_filename_component(prefix "${prefix}" DIRECTORY)
      if(IS_DIRECTORY "${prefix}/conda-meta")
        set(meta "${prefix}/conda-meta")
      endif()
    endforeach()
  endif()
  if(meta)
    # Letters that file(GLOB) reads as a pattern, in the checkout's own path.
    string(REGEX REPLACE "([][*?])" "[\\1]" pattern "${meta}")
    file(GLOB found "${pattern}/*.json")
    if(NOT found)
      message(
        FATAL_ERROR
        "${meta} names no package, so nothing would say when the compiler moved.\n"
        "Fix: bash tools/fetch.sh deep"
      )
    endif()
    foreach(file IN LISTS found)
      get_filename_component(name "${file}" NAME)
      list(APPEND names "${name}")
    endforeach()
    list(
      FILTER names
      EXCLUDE
      REGEX "^(actionlint|ccache|cmake|commitlint|include-what-you-use|ninja|nodejs|zizmor)-"
    )
    list(SORT names)
  endif()
  set(found "")
  if(names)
    string(SHA256 found "${names}")
  endif()
  set(${result} "${found}" PARENT_SCOPE)
endfunction()

# Set the C and C++ launchers to ccache with the compiler check, found on
# PATH or in the directories `ARGN` names first. A launcher already set to
# something other than ccache (distcc, sccache) is left as it is, and so is
# a build without ccache.
#
# The mutate flavour goes without it: Mull's plugin reads engine/mull.yml
# while it compiles, and ccache, which hashes a source's preprocessed text
# and not its defines, would serve an object built under an older config.
function(sq_ccache)
  sq_compiler_packages(packages)
  if(SQ_FLAVOR STREQUAL "mutate")
    set(launcher "")
    if(packages)
      set(launcher "${CMAKE_COMMAND}" -E env "SQ_COMPILER_PACKAGES=${packages}")
    endif()
    foreach(language IN ITEMS C CXX)
      set(before "${CMAKE_${language}_COMPILER_LAUNCHER}")
      if("${before}" MATCHES "(^$|(^|/)ccache$|;SQ_COMPILER_PACKAGES=)")
        set(CMAKE_${language}_COMPILER_LAUNCHER "${launcher}" CACHE STRING "" FORCE)
        set(CMAKE_${language}_COMPILER_LAUNCHER "${launcher}" PARENT_SCOPE)
      endif()
    endforeach()
    return()
  endif()
  find_program(SQ_CCACHE NAMES ccache HINTS ${ARGN})
  if(NOT SQ_CCACHE)
    return()
  endif()
  # MSVC's cl takes no --version, and is the real compiler, not a shim:
  # ccache knows it by its file's content.
  set(check "%compiler% --version")
  if(MSVC)
    set(check "content")
  elseif(packages)
    set(check "string:${packages}")
  endif()
  set(
    launcher
    "${CMAKE_COMMAND}"
    -E
    env
    "CCACHE_COMPILERCHECK=${check}"
    "${SQ_CCACHE}"
  )
  foreach(language IN ITEMS C CXX)
    set(before "${CMAKE_${language}_COMPILER_LAUNCHER}")
    if(before STREQUAL "" OR before MATCHES "(^|/)ccache$")
      set(
        CMAKE_${language}_COMPILER_LAUNCHER
        "${launcher}"
        CACHE STRING
        "ccache, checking what compiles (engine/cmake/ccache.cmake)"
        FORCE
      )
      # In this scope too, should a normal variable of the old value hide
      # the cache's.
      set(CMAKE_${language}_COMPILER_LAUNCHER "${launcher}" PARENT_SCOPE)
    endif()
  endforeach()
endfunction()
