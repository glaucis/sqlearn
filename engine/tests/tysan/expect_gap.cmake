# The hook's gap check: cmake -P expect_gap.cmake <program>
#
# Runs <program>, exception_reuse.cpp built without the hook
# (aligned_alloc_hook.cpp), and passes only while TypeSanitizer fails it with
# its report: the gap the hook closes is still there. The day the program
# passes, TypeSanitizer clears the types of aligned_alloc's memory itself, and
# this check fails so that the hook is deleted, not kept for nothing. A
# failure without the report says nothing about the gap, so it fails too.
math(EXPR last "${CMAKE_ARGC} - 1")
set(program "${CMAKE_ARGV${last}}")
if(NOT EXISTS "${program}")
  message(FATAL_ERROR "No program to check.\n" "Fix: cmake -P expect_gap.cmake <program>")
endif()

execute_process(COMMAND "${program}" RESULT_VARIABLE code OUTPUT_VARIABLE out ERROR_VARIABLE err)
message("${out}${err}")
if("${code}" STREQUAL "0")
  message(
    FATAL_ERROR
    "${program} exited 0: TypeSanitizer no longer reports an exception that "
    "reuses freed memory, so its runtime hooks aligned_alloc itself.\n"
    "Fix: delete the hook (engine/tests/tysan/, its targets and tests in "
    "engine/tests/CMakeLists.txt, and its link in sq_target_flavor, "
    "engine/cmake/hardening.cmake)"
  )
endif()
if(NOT "${out}${err}" MATCHES "ERROR: TypeSanitizer: type-aliasing-violation")
  message(
    FATAL_ERROR
    "${program} failed (${code}) without TypeSanitizer's report: something "
    "else failed it, which says nothing about the hook.\n"
    "Fix: read its output above; the program must only throw one exception "
    "type after another"
  )
endif()
