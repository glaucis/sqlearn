# LLVM's clang (spec §3.8: the sanitizer, fuzzing and tooling builds), from
# the prefix the environment's SQ_LLVM_ROOT names, else the locked one (ADR 0084): the
# environment beside the tools SQ_TOOLS names, this checkout's when nothing does.
# On Linux it compiles everything (ADR 0085). On macOS, Apple's
# SDK is the system root: without -isysroot its clang finds no system
# headers. The SDK path is xcrun's, asked once at configure.
if(DEFINED ENV{SQ_TOOLS} AND NOT "$ENV{SQ_TOOLS}" STREQUAL "")
  set(sq_tools "$ENV{SQ_TOOLS}")
else()
  get_filename_component(sq_tools "${CMAKE_CURRENT_LIST_DIR}/../../tools/bin" ABSOLUTE)
endif()
get_filename_component(sq_tools "${sq_tools}" DIRECTORY)
set(sq_llvm_default "${sq_tools}/.pixi/envs/default")
if(DEFINED ENV{SQ_LLVM_ROOT} AND NOT "$ENV{SQ_LLVM_ROOT}" STREQUAL "")
  set(sq_llvm_default "$ENV{SQ_LLVM_ROOT}")
endif()
# A folder keeps the archiver, the linker flags and what else it found of its first
# LLVM, so it goes on with that one or not at all.
if(DEFINED CACHE{SQ_LLVM_ROOT} AND NOT "$CACHE{SQ_LLVM_ROOT}" STREQUAL sq_llvm_default)
  message(
    FATAL_ERROR
    "${CMAKE_BINARY_DIR} was made with the LLVM at $CACHE{SQ_LLVM_ROOT}, and this one "
    "is at ${sq_llvm_default}.\n"
    "Fix: remove that folder, or every one: just clean local builds"
  )
endif()
set(SQ_LLVM_ROOT "${sq_llvm_default}" CACHE PATH "LLVM's prefix, the directory holding bin/clang++")

if(NOT EXISTS "${SQ_LLVM_ROOT}/bin/clang++")
  message(
    FATAL_ERROR
    "LLVM is not at ${SQ_LLVM_ROOT}.\n"
    "Fix: bash tools/fetch.sh, or set SQ_LLVM_ROOT to LLVM's prefix"
  )
endif()

set(CMAKE_C_COMPILER "${SQ_LLVM_ROOT}/bin/clang")
set(CMAKE_CXX_COMPILER "${SQ_LLVM_ROOT}/bin/clang++")

# On macOS, link LLVM's own libc++, the library its headers are from, not the system's:
# a header newer than the library it links can call a function the library
# lacks, and libc++ is what the hardening modes are written for
# (hardening.cmake). Its libc++ finds its libc++abi and libunwind through its
# own rpaths.
if(APPLE)
  execute_process(
    COMMAND xcrun --show-sdk-path
    OUTPUT_VARIABLE SQ_SDK_PATH
    OUTPUT_STRIP_TRAILING_WHITESPACE
    RESULT_VARIABLE sq_xcrun_result
  )
  if(NOT sq_xcrun_result EQUAL 0 OR SQ_SDK_PATH STREQUAL "")
    message(
      FATAL_ERROR
      "xcrun --show-sdk-path found no macOS SDK.\n"
      "Fix: install an Xcode of a build tools/expected.toml accepts, then sudo xcode-select --switch to it"
    )
  endif()
  set(CMAKE_OSX_SYSROOT "${SQ_SDK_PATH}")
  # Homebrew keeps it in lib/c++, conda-forge in lib.
  set(SQ_LLVM_LIBCXX_DIR "${SQ_LLVM_ROOT}/lib")
  if(IS_DIRECTORY "${SQ_LLVM_ROOT}/lib/c++")
    set(SQ_LLVM_LIBCXX_DIR "${SQ_LLVM_ROOT}/lib/c++")
  endif()
  # Quoted: the LLVM is inside the checkout, whose path may hold a space.
  set(SQ_LLVM_LIBCXX_FLAGS "\"-L${SQ_LLVM_LIBCXX_DIR}\" \"-Wl,-rpath,${SQ_LLVM_LIBCXX_DIR}\"")
  set(CMAKE_EXE_LINKER_FLAGS_INIT "${SQ_LLVM_LIBCXX_FLAGS}")
  set(CMAKE_SHARED_LINKER_FLAGS_INIT "${SQ_LLVM_LIBCXX_FLAGS}")
  set(CMAKE_MODULE_LINKER_FLAGS_INIT "${SQ_LLVM_LIBCXX_FLAGS}")
else()
  # On Linux it is libstdc++, the lock's own, which Clang takes by itself: its
  # settings file there names that library and glibc 2.28's files. glibc 2.28 keeps
  # threads in a library of their own. A program loads the lock's libstdc++; the
  # module holds it (engine/CMakeLists.txt), so it is told of no folder.
  set(CMAKE_EXE_LINKER_FLAGS_INIT "-pthread \"-Wl,-rpath,${SQ_LLVM_ROOT}/lib\"")
  set(CMAKE_SHARED_LINKER_FLAGS_INIT "${CMAKE_EXE_LINKER_FLAGS_INIT}")
  set(CMAKE_MODULE_LINKER_FLAGS_INIT "-pthread")
endif()
