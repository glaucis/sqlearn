# The warnings sqlearn's own sources compile with, as errors, and the
# floating-point rule they keep. DuckDB's, duckdb-python's, nanobind's and
# the test libraries' sources keep their own flags; their headers reach ours
# as system headers, so these cover our code only.

# Spec §3.2 and §3.9. -Wunsafe-buffer-usage is kept apart: it is on
# everywhere but engine/src/raw/, the one layer for raw memory (ADR 0065).
set(
  SQ_WARNINGS
  -Wall
  -Wextra
  -Wconversion
  -Wsign-conversion
  -Wshadow
  -Wold-style-cast
  -Wnon-virtual-dtor
  -Wimplicit-fallthrough
  -Wswitch-enum
  -Wdouble-promotion
  -Werror
)
set(SQ_BUFFER_WARNING "")

# MSVC's nearest (docs/specs/windows.md §4.6): /W4 and, raised to level 4, the
# warnings it leaves off that -Wconversion and -Wsign-conversion give (C4242,
# C4254, C4365, C4388), -Wswitch-enum's (C4061, C4062) and
# -Wnon-virtual-dtor's (C4265, C5204); /W4 has -Wshadow's (C4456 to C4459).
# It has no -Wold-style-cast, -Wdouble-promotion or -Wimplicit-fallthrough
# (C26819 is /analyze's alone). /permissive- for the standard's rules,
# /utf-8 for the sources' encoding, /Zc:__cplusplus for the macro's true
# value.
if(MSVC)
  set(
    SQ_WARNINGS
    /W4
    /w44242
    /w44254
    /w44365
    /w44388
    /w44061
    /w44062
    /w44265
    /w45204
    /permissive-
    /utf-8
    /Zc:__cplusplus
    /WX
  )
endif()

if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  list(APPEND SQ_WARNINGS -Wdocumentation -Wthread-safety)
  set(SQ_BUFFER_WARNING -Wunsafe-buffer-usage)
  # -Wlifetime-safety (experimental, spec §3.9), kept after a trial on
  # 2026-11-23: the core, bindings and extension sources build clean with
  # it under Apple clang 21 and Homebrew LLVM 23. Only LLVM 23 acts on it
  # (a returned view of a local string is found); Apple clang 21 accepts it
  # and reports nothing, so the llvm-dev build is where it bites. Tried again
  # on 2026-11-23 with the version parser and the raw layer's Buffer: no
  # finding, true or false, under LLVM 23. It misses a returned span of a
  # local Buffer and a view of a local Version's `pre`, so it is a net, not
  # a proof.
  #
  # Added only where the compiler knows it: GitHub's macos-26 runner has an
  # earlier Apple clang 21 build (21.0.0.21000101) that refuses it, and on
  # Apple clang it reports nothing anyway. Clang takes an unknown warning
  # option with a warning, so the check makes that an error.
  include(CheckCXXCompilerFlag)
  include(CMakePushCheckState)
  cmake_push_check_state()
  set(CMAKE_REQUIRED_FLAGS -Werror=unknown-warning-option)
  check_cxx_compiler_flag(-Wlifetime-safety SQ_TAKES_LIFETIME_SAFETY)
  cmake_pop_check_state()
  if(SQ_TAKES_LIFETIME_SAFETY)
    list(APPEND SQ_WARNINGS -Wlifetime-safety)
  endif()
endif()

# Never -ffast-math (ADR 0063). FMA contraction off, so every compiler and
# platform gives the same bits; a kernel that wants FMA calls std::fma,
# validated (ADR 0071). Contraction is turned on only for one target or
# kernel whose benchmark shows a gain and whose validation passes, with the
# reason and the benchmark written here.
set(SQ_FP_OPTIONS -ffp-contract=off)
# MSVC contracts only under /fp:fast or /fp:contract: /fp:precise, its
# default, keeps every operation as written.
if(MSVC)
  set(SQ_FP_OPTIONS /fp:precise)
endif()

# Give `target` sqlearn's warnings and floating-point rule. RAW marks the
# raw memory layer, which alone goes without -Wunsafe-buffer-usage.
function(sq_target_warnings target)
  cmake_parse_arguments(PARSE_ARGV 1 arg "RAW" "" "")
  target_compile_options(${target} PRIVATE ${SQ_WARNINGS} ${SQ_FP_OPTIONS})
  if(NOT arg_RAW)
    target_compile_options(${target} PRIVATE ${SQ_BUFFER_WARNING})
  endif()
endfunction()
