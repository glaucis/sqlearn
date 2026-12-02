# The C++ tests that are not a group's own program (those come from
# sq_add_group, engine/cmake/groups.cmake).

# Must-not-compile: each file breaks one rule of sqlearn's warnings and
# nothing else. Its target, built with a group's options (outside raw/),
# must fail; its control, the same file with only that warning turned off,
# must build, so the failure is the warning's and not the file's. An entry
# is the case's name, then each flag its control adds.
set(sq_must_not_compile "conversion|-Wno-conversion" "fallthrough|-Wno-implicit-fallthrough")
# MSVC refuses the narrowing as C4244 (a 64-bit integer into 32 bits); it has
# no warning for an implicit fallthrough outside /analyze, so that case is
# left out there (docs/questions/windows-what-works-and-what-fails.md).
if(MSVC)
  set(sq_must_not_compile "conversion|/wd4244")
endif()
# -Wunsafe-buffer-usage is Clang's alone (warnings.cmake), so on another
# compiler buffer.cpp builds and its test would fail for the compiler, not
# the code.
# [[clang::lifetimebound]] on Buffer::span() (raw/buffer.hpp) is Clang's alone
# too, so is the -Wdangling it gives. LLVM 23's -Wlifetime-safety refuses the
# same dangling span (Apple clang 21 accepts the flag and finds nothing), so
# the control turns off both, where the compiler took -Wlifetime-safety
# (SQ_TAKES_LIFETIME_SAFETY, warnings.cmake): an earlier Apple clang 21
# build refuses the flag, and its -Wno- form too.
if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  set(sq_dangling_off "-Wno-dangling")
  if(SQ_TAKES_LIFETIME_SAFETY)
    string(APPEND sq_dangling_off "|-Wno-lifetime-safety")
  endif()
  list(APPEND sq_must_not_compile "buffer|-Wno-unsafe-buffer-usage" "dangling|${sq_dangling_off}")
endif()

foreach(entry IN LISTS sq_must_not_compile)
  string(REPLACE "|" ";" parts "${entry}")
  list(GET parts 0 name)
  list(SUBLIST parts 1 -1 off)
  set(source "${CMAKE_CURRENT_SOURCE_DIR}/must_not_compile/${name}.cpp")

  add_library(sq_must_not_compile_${name} OBJECT EXCLUDE_FROM_ALL "${source}")
  sq_target_options(sq_must_not_compile_${name})
  add_library(sq_must_not_compile_${name}_control OBJECT EXCLUDE_FROM_ALL "${source}")
  sq_target_options(sq_must_not_compile_${name}_control)
  target_compile_options(sq_must_not_compile_${name}_control PRIVATE ${off})

  add_test(
    NAME must_not_compile.${name}
    COMMAND "${CMAKE_COMMAND}" --build "${CMAKE_BINARY_DIR}" --target sq_must_not_compile_${name}
  )
  add_test(
    NAME must_not_compile.${name}.control
    COMMAND
      "${CMAKE_COMMAND}" --build "${CMAKE_BINARY_DIR}" --target sq_must_not_compile_${name}_control
  )
  # One build at a time in the build directory: two ninjas there clash.
  set_tests_properties(must_not_compile.${name} PROPERTIES WILL_FAIL TRUE)
  set_tests_properties(
    must_not_compile.${name}
    must_not_compile.${name}.control
    PROPERTIES LABELS must_not_compile RESOURCE_LOCK sq_build_directory
  )
  sq_test_timeout(must_not_compile.${name} must_not_compile.${name}.control)
endforeach()

# The canaries (sq_add_canary, engine/cmake/hardening.cmake): one program
# per sanitizer the flavour carries.
if(SQ_FLAVOR STREQUAL "dev" AND MSVC)
  # MSVC's dev has AddressSanitizer alone, where it links it
  # (engine/cmake/hardening.cmake).
  if(SQ_MSVC_HAS_ASAN)
    sq_add_canary(asan "ERROR: AddressSanitizer: heap-buffer-overflow")
  endif()
elseif(SQ_FLAVOR STREQUAL "dev")
  sq_add_canary(asan "ERROR: AddressSanitizer: heap-buffer-overflow")
  sq_add_canary(ubsan "runtime error: signed integer overflow")
  # AddressSanitizer's leak check, on with the locked LLVM (llvm-dev) alone.
  if(SQ_TEST_ENVIRONMENT MATCHES "detect_leaks=1")
    sq_add_canary(lsan "ERROR: LeakSanitizer: detected memory leaks")
  endif()
elseif(SQ_FLAVOR STREQUAL "debug" AND MSVC)
  # The debug heap's leak check (tests/msvc/leak_check.cpp) must fail a
  # program that leaks, with its report.
  add_executable(canary_msvc_leak msvc/leak_canary.cpp msvc/leak_check.cpp)
  sq_target_options(canary_msvc_leak)
  target_link_libraries(canary_msvc_leak PRIVATE Catch2::Catch2WithMain)
  add_test(
    NAME canary.msvc_leak
    COMMAND
      "${CMAKE_COMMAND}" "-DREPORT=sqlearn: the debug heap found blocks never freed" -P
      "${CMAKE_CURRENT_SOURCE_DIR}/canary/expect_finding.cmake" $<TARGET_FILE:canary_msvc_leak>
  )
  set_tests_properties(canary.msvc_leak PROPERTIES LABELS canary)
  sq_test_timeout(canary.msvc_leak)
elseif(SQ_FLAVOR STREQUAL "tsan")
  sq_add_canary(tsan "WARNING: ThreadSanitizer: data race")
elseif(SQ_FLAVOR STREQUAL "lsan")
  sq_add_canary(lsan "ERROR: LeakSanitizer: detected memory leaks")
elseif(SQ_FLAVOR STREQUAL "tysan")
  sq_add_canary(tysan "ERROR: TypeSanitizer: type-aliasing-violation")
endif()

# TypeSanitizer's hook for aligned_alloc on macOS (SQ_TYSAN_HOOK,
# engine/cmake/hardening.cmake, which says why): the library every program of
# the tysan flavour loads, and its two tests on one program that throws one
# exception type after another. With the hook the program must pass; without
# it TypeSanitizer must still fail it (tysan/expect_gap.cmake), and the day
# it does not, that test says to delete the hook.
if(SQ_TYSAN_HOOK)
  add_library(${SQ_TYSAN_HOOK} SHARED tysan/aligned_alloc_hook.cpp)
  sq_target_options(${SQ_TYSAN_HOOK})

  foreach(program tysan_exception_reuse tysan_exception_reuse_unhooked)
    add_executable(${program} tysan/exception_reuse.cpp)
    sq_stable_link(${program})
  endforeach()
  sq_target_options(tysan_exception_reuse)
  sq_target_options(tysan_exception_reuse_unhooked UNHOOKED)

  add_test(NAME tysan_hook.exceptions COMMAND tysan_exception_reuse)
  add_test(
    NAME tysan_hook.needed
    COMMAND
      "${CMAKE_COMMAND}" -P "${CMAKE_CURRENT_SOURCE_DIR}/tysan/expect_gap.cmake"
      $<TARGET_FILE:tysan_exception_reuse_unhooked>
  )
  foreach(test tysan_hook.exceptions tysan_hook.needed)
    set_tests_properties(${test} PROPERTIES LABELS tysan_hook)
    sq_test_timeout(${test})
    sq_test_environment(${test})
  endforeach()
endif()
