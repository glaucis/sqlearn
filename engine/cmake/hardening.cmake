# The build flavours of sqlearn's own sources (spec §3.9's presets): the
# optimisation and debug-information levels, the hardened libc++ mode, how
# uninitialised locals start, the CPU target, the release hardening and the
# sanitizers. A preset sets SQ_FLAVOR; the wheel (scikit-build-core, no
# preset) is `release`.
#
# libc++'s hardening mode is chosen per translation unit, so ours can differ
# from DuckDB's (theirs are built without the macro, libc++'s default
# `none`): libc++ tags every function hidden from its ABI with a signature
# whose first character is the mode (_LIBCPP_ODR_SIGNATURE, `__config`), so
# copies inlined under two modes are distinct symbols, never an ODR clash,
# and a mode does not change the ABI (libc++'s Hardening documentation:
# "ABI tags allow translation units built with different hardening modes to
# interact"). The prebuilt libc++ dylib keeps the mode Apple built it with.
# The macro must come before any header: it is a compile definition.

set(
  SQ_FLAVOR
  "release"
  CACHE STRING
  "The flavour of sqlearn's own sources: dev, debug, release, profile, tsan, lsan, tysan, fuzzing, coverage or mutate"
)
set_property(
  CACHE SQ_FLAVOR
  PROPERTY STRINGS dev debug release profile tsan lsan tysan fuzzing coverage mutate
)

set(SQ_HARDENING_EXTENSIVE "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE")
set(SQ_HARDENING_FAST "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST")

# CPU targets as ADR 0062: Apple silicon gets apple-m1; elsewhere the
# compiler's safe default.
set(SQ_CPU_OPTIONS "")
if(APPLE AND CMAKE_SYSTEM_PROCESSOR MATCHES "arm64|aarch64")
  set(SQ_CPU_OPTIONS -mcpu=apple-m1)
endif()

# The release's debug information is line tables alone, for crash reports'
# file and line. Clang names that -gline-tables-only; GCC has no such level
# and refuses it, and its nearest, -g1, keeps line tables without locals.
set(SQ_LINE_TABLES -gline-tables-only)
if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
  set(SQ_LINE_TABLES -g1)
endif()

# The release hardening of OpenSSF's compiler options guide, for the
# optimised flavours: _FORTIFY_SOURCE needs optimisation, and is undefined
# first in case the compiler or a caller set another level. macOS's SDK
# reads any level above 1 as its level 2 (secure/_common.h). Stack clash
# protection only where the compiler takes it: Apple clang 21 and LLVM 23
# ignore it on arm64 macOS ("argument unused"), so it is left out there.
# Branch protection (pointer authentication, branch targets) on arm64.
include(CheckCXXCompilerFlag)
include(CheckCXXSourceCompiles)
include(CMakePushCheckState)
set(SQ_RELEASE_HARDENING -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 -fstack-protector-strong)
# The check compiles and links, where Clang's unused argument is only a
# warning, so Clang is asked to make it an error; GCC refuses that option,
# and says itself when it does not take a flag.
# MSVC takes none of these: its own are in sq_msvc_flavor (below). cl only
# warns about an option it does not know, so the check would pass there.
if(NOT MSVC)
  cmake_push_check_state()
  if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    set(CMAKE_REQUIRED_FLAGS -Werror=unused-command-line-argument)
  endif()
  check_cxx_compiler_flag(-fstack-clash-protection SQ_TAKES_STACK_CLASH_PROTECTION)
  cmake_pop_check_state()
  if(SQ_TAKES_STACK_CLASH_PROTECTION)
    list(APPEND SQ_RELEASE_HARDENING -fstack-clash-protection)
  endif()
  # Branch protection signs return addresses. On macOS it holds the floor at
  # macOS 27: macOS 26's unwinder cannot step through a signed return
  # address, so every C++ exception ended the process there (ADR 0062's
  # amendment).
  if(CMAKE_SYSTEM_PROCESSOR MATCHES "arm64|aarch64")
    list(APPEND SQ_RELEASE_HARDENING -mbranch-protection=standard)
  endif()
endif()

# MSVC's flavours (docs/specs/windows.md §4.6): release and profile optimise
# with the buffer security check (/GS) and Control Flow Guard (/guard:cf, at
# the compile and the link); debug is /Od with the run-time checks (/RTC1)
# and the debug runtime; dev is debug with AddressSanitizer in place of the
# run-time checks, which it refuses beside it, where this MSVC links it for
# this processor. MSVC has no UndefinedBehaviorSanitizer, ThreadSanitizer,
# LeakSanitizer or TypeSanitizer, and no -ftrivial-auto-var-init. Debug
# information is in each object (CMAKE_MSVC_DEBUG_INFORMATION_FORMAT,
# engine/CMakeLists.txt). The C runtime is linked statically, release or
# debug, in every build: DuckDB and duckdb-python set that for their
# targets (their CMakeLists.txt), and one module cannot mix it with the DLL
# runtime (LNK2038, run 46342328143); the presets' programs match the wheel.
macro(sq_msvc_flavor)
  set(SQ_SANITIZERS "")
  # /DEBUG writes the program's .pdb, which names a crash's frames; /OPT:REF
  # and /OPT:ICF keep the release's link as it is without it.
  if(SQ_FLAVOR STREQUAL "release")
    set(SQ_FLAVOR_OPTIONS /O2 /GS /guard:cf)
    set(SQ_FLAVOR_LINK_OPTIONS /guard:cf /DEBUG /OPT:REF /OPT:ICF)
    set(sq_runtime MultiThreaded)
  elseif(SQ_FLAVOR STREQUAL "profile")
    set(SQ_FLAVOR_OPTIONS /O2 /Oy- /GS /guard:cf)
    set(SQ_FLAVOR_LINK_OPTIONS /guard:cf /DEBUG /OPT:REF /OPT:ICF)
    set(sq_runtime MultiThreaded)
  elseif(SQ_FLAVOR STREQUAL "debug")
    set(SQ_FLAVOR_OPTIONS /Od /RTC1)
    set(sq_runtime MultiThreadedDebug)
  elseif(SQ_FLAVOR STREQUAL "dev")
    set(SQ_FLAVOR_OPTIONS /Od)
    set(sq_runtime MultiThreadedDebug)
    cmake_push_check_state()
    set(CMAKE_REQUIRED_FLAGS /fsanitize=address)
    check_cxx_source_compiles("int main() { return 0; }" SQ_MSVC_HAS_ASAN)
    cmake_pop_check_state()
    if(SQ_MSVC_HAS_ASAN)
      set(SQ_SANITIZERS /fsanitize=address)
      # /RTC1, in CMake's Debug flags, refuses /fsanitize=address beside it:
      # out of every target's flags, the third-party libraries' included.
      foreach(sq_lang C CXX)
        string(
          REGEX REPLACE "/RTC[1csu]+"
          ""
          CMAKE_${sq_lang}_FLAGS_DEBUG
          "${CMAKE_${sq_lang}_FLAGS_DEBUG}"
        )
      endforeach()
    else()
      message(
        WARNING
        "MSVC ${CMAKE_CXX_COMPILER_VERSION} does not link AddressSanitizer for "
        "${CMAKE_SYSTEM_PROCESSOR}: the dev flavour builds without it, as debug "
        "does (docs/questions/windows-what-works-and-what-fails.md)."
      )
      list(APPEND SQ_FLAVOR_OPTIONS /RTC1)
    endif()
  else()
    message(
      FATAL_ERROR
      "SQ_FLAVOR ${SQ_FLAVOR} needs Clang; MSVC builds dev, debug, release and profile.\n"
      "Fix: cmake --preset release (or dev, debug, profile) on Windows"
    )
  endif()
  set(CMAKE_MSVC_RUNTIME_LIBRARY ${sq_runtime})
  # The STL's hardened checks (bounds and preconditions), the MSVC form of
  # libc++'s and libstdc++'s.
  set(SQ_HARDENING _MSVC_STL_HARDENING=1)
endmacro()

# The sanitizer flavours build as dev does, for the debugger's sake, with
# their one sanitizer. A finding fails the program, so a test cannot pass
# over one: -fno-sanitize-recover=all, and halt_on_error in each test's
# environment (SQ_TEST_ENVIRONMENT) for ThreadSanitizer and for
# TypeSanitizer, which reports and goes on whatever that flag says. Most
# stop at the fault; LeakSanitizer looks at exit, and fails the program
# then.
set(SQ_DEBUG_OPTIONS -O1 -g -fno-omit-frame-pointer -ftrivial-auto-var-init=pattern)
set(SQ_SANITIZERS "")
set(SQ_FLAVOR_LINK_OPTIONS "")
set(SQ_TEST_ENVIRONMENT "")
if(
  SQ_FLAVOR MATCHES "^(lsan|tysan|fuzzing|coverage|mutate)$"
  AND NOT CMAKE_CXX_COMPILER_ID STREQUAL "Clang"
)
  # Apple clang has no LeakSanitizer on Apple silicon, no TypeSanitizer and no
  # libFuzzer runtime. Coverage is measured with the locked LLVM's llvm-profdata
  # and llvm-cov, which read the profile format of their own clang; Mull's
  # plugin is built for LLVM 23.
  message(
    FATAL_ERROR
    "SQ_FLAVOR ${SQ_FLAVOR} needs the locked LLVM's clang, not ${CMAKE_CXX_COMPILER_ID}.\n"
    "Fix: cmake --preset ${SQ_FLAVOR} (it builds with engine/cmake/toolchain-llvm.cmake)"
  )
endif()
if(MSVC)
  sq_msvc_flavor()
elseif(SQ_FLAVOR STREQUAL "dev")
  set(SQ_FLAVOR_OPTIONS ${SQ_DEBUG_OPTIONS})
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
  set(SQ_SANITIZERS -fsanitize=address,undefined -fno-sanitize-recover=all)
  # AddressSanitizer's leak check: LLVM's own runtime has it on Apple
  # silicon, Apple's refuses detect_leaks=1 there.
  if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
    set(SQ_TEST_ENVIRONMENT ASAN_OPTIONS=detect_leaks=1)
  endif()
elseif(SQ_FLAVOR STREQUAL "tsan")
  set(SQ_FLAVOR_OPTIONS ${SQ_DEBUG_OPTIONS})
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
  set(SQ_SANITIZERS -fsanitize=thread -fno-sanitize-recover=all)
  set(SQ_TEST_ENVIRONMENT TSAN_OPTIONS=halt_on_error=1)
elseif(SQ_FLAVOR STREQUAL "lsan")
  set(SQ_FLAVOR_OPTIONS ${SQ_DEBUG_OPTIONS})
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
  set(SQ_SANITIZERS -fsanitize=leak -fno-sanitize-recover=all)
elseif(SQ_FLAVOR STREQUAL "tysan")
  set(SQ_FLAVOR_OPTIONS ${SQ_DEBUG_OPTIONS})
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
  set(SQ_SANITIZERS -fsanitize=type -fno-sanitize-recover=all)
  set(SQ_TEST_ENVIRONMENT TYSAN_OPTIONS=halt_on_error=1)
  # On macOS TypeSanitizer's runtime (LLVM 23.1.6) clears a block's
  # types when malloc, calloc, realloc, valloc or posix_memalign hands it
  # out, but does not hook aligned_alloc, which libc++abi takes every
  # exception's memory from. A thrown object built where a freed object of
  # another type was is then reported as an aliasing violation, which it is
  # not (#87: test_core failed 1 run in 6). SQ_TYSAN_HOOK names the library
  # that hooks aligned_alloc (engine/tests/tysan/aligned_alloc_hook.cpp);
  # sq_target_flavor links it into every program of this flavour. Its tests
  # (engine/tests/CMakeLists.txt) say when LLVM closes the gap.
  if(APPLE AND SQ_BUILD_TESTS)
    set(SQ_TYSAN_HOOK sq_tysan_hook)
  endif()
elseif(SQ_FLAVOR STREQUAL "fuzzing")
  # libFuzzer's target (engine/fuzz): dev's sanitizers, the coverage
  # instrumentation on every object (fuzzer-no-link: the target alone links
  # libFuzzer's main), and a finding stops the program so libFuzzer keeps
  # the input. The leak check is off: libFuzzer's own thread, started in its
  # main, is reported as a leak at exit (LLVM 23), and no exit of
  # the target's would pass.
  set(SQ_FLAVOR_OPTIONS ${SQ_DEBUG_OPTIONS})
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
  set(SQ_SANITIZERS -fsanitize=address,undefined,fuzzer-no-link -fno-sanitize-recover=all)
elseif(SQ_FLAVOR STREQUAL "coverage")
  # Clang's source-based coverage (`just test local coverage`,
  # validation/_coverage.py), at -O0 so every line keeps its own counter.
  # A program writes its counts at exit to LLVM_PROFILE_FILE.
  set(
    SQ_FLAVOR_OPTIONS
    -O0
    -g
    -ftrivial-auto-var-init=pattern
    -fprofile-instr-generate
    -fcoverage-mapping
  )
  set(SQ_FLAVOR_LINK_OPTIONS -fprofile-instr-generate)
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
elseif(SQ_FLAVOR STREQUAL "mutate")
  # Mull's frontend (`just test local mutate`, validation/_mutate.py) compiles
  # every mutant of engine/mull.yml's paths into the program, each off until
  # mull-runner turns it on; its junk detection reads the command line from
  # the debug information. `just fetch local mull` puts the plugin where the
  # preset says.
  set(SQ_MULL_PLUGIN "" CACHE FILEPATH "Mull's frontend plugin for LLVM 23 (mull-ir-frontend-23)")
  if(NOT EXISTS "${SQ_MULL_PLUGIN}")
    message(
      FATAL_ERROR
      "Mull's plugin is not at \"${SQ_MULL_PLUGIN}\".\n"
      "Fix: just fetch local mull (or just test local mutate, which fetches it)"
    )
  endif()
  # The plugin reads engine/mull.yml while it compiles, which Ninja does not
  # know: its digest goes into every command, and an edit configures again,
  # so a changed config recompiles everything (ccache is off in this
  # flavour, ccache.cmake).
  set(SQ_MULL_CONFIG "${CMAKE_CURRENT_LIST_DIR}/../mull.yml")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${SQ_MULL_CONFIG}")
  file(SHA256 "${SQ_MULL_CONFIG}" SQ_MULL_CONFIG_SHA256)
  set(
    SQ_FLAVOR_OPTIONS
    -O0
    -g
    -grecord-command-line
    -ftrivial-auto-var-init=pattern
    -fpass-plugin=${SQ_MULL_PLUGIN}
    -DSQ_MULL_CONFIG_SHA256=${SQ_MULL_CONFIG_SHA256}
  )
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
elseif(SQ_FLAVOR STREQUAL "debug")
  set(SQ_FLAVOR_OPTIONS -O0 -g -ftrivial-auto-var-init=pattern)
  set(SQ_HARDENING ${SQ_HARDENING_EXTENSIVE})
elseif(SQ_FLAVOR STREQUAL "release")
  # ThinLTO is left out: our objects link into _duckdb with DuckDB's, which
  # are built without it, and no build with it has been measured; spec
  # §3.9's tune recipe tries LTO.
  set(
    SQ_FLAVOR_OPTIONS
    -O2
    ${SQ_LINE_TABLES}
    -ftrivial-auto-var-init=zero
    ${SQ_CPU_OPTIONS}
    ${SQ_RELEASE_HARDENING}
  )
  set(SQ_HARDENING ${SQ_HARDENING_FAST})
elseif(SQ_FLAVOR STREQUAL "profile")
  set(
    SQ_FLAVOR_OPTIONS
    -O2
    -g
    -fno-omit-frame-pointer
    -ftrivial-auto-var-init=zero
    ${SQ_CPU_OPTIONS}
    ${SQ_RELEASE_HARDENING}
  )
  set(SQ_HARDENING ${SQ_HARDENING_FAST})
else()
  message(
    FATAL_ERROR
    "SQ_FLAVOR is \"${SQ_FLAVOR}\".\n"
    "Fix: configure with a preset (cmake --preset dev), or set SQ_FLAVOR to dev, debug, release, profile, tsan, lsan, tysan, fuzzing, coverage or mutate"
  )
endif()

# The _LIBCPP_ macros do nothing on libstdc++ (Linux's, spec §3.8), so a build
# on it takes libstdc++'s own checks instead: _GLIBCXX_ASSERTIONS, its bounds and precondition checks,
# for every flavour (ADR 0065). _GLIBCXX_DEBUG is never used: it changes the
# ABI. The choice keys on the standard library the compiler gives, not on
# the compiler's name, since clang can use either.
if(NOT MSVC)
  check_cxx_source_compiles(
    "#include <version>\n#if !defined(_LIBCPP_VERSION)\n#error not libc++\n#endif\nint main() {}\n"
    SQ_STDLIB_IS_LIBCXX
  )
  if(NOT SQ_STDLIB_IS_LIBCXX)
    set(SQ_HARDENING _GLIBCXX_ASSERTIONS)
  endif()
endif()

# What the sanitizers need at the link: their flags, for GCC and Clang, which
# link through the compiler; nothing for MSVC, whose cl names
# AddressSanitizer's libraries in the objects for link.exe, which knows no
# /fsanitize.
set(SQ_SANITIZER_LINK_OPTIONS ${SQ_SANITIZERS})
if(MSVC)
  set(SQ_SANITIZER_LINK_OPTIONS "")
endif()

# Give the test `test` the flavour's sanitizer options (SQ_TEST_ENVIRONMENT),
# before any the user exported: each NAME=options becomes NAME=options:<the
# user's>, and the sanitizers read their options left to right, so the
# user's win. The checks hash the test's properties and the user's variables
# both (validation/_ctest.py), so a group's identity is what it runs with.
function(sq_test_environment test)
  set(changes "")
  foreach(entry IN LISTS SQ_TEST_ENVIRONMENT)
    string(FIND "${entry}" "=" split)
    if(split LESS 1)
      message(
        FATAL_ERROR
        "SQ_TEST_ENVIRONMENT has the entry \"${entry}\", which is not NAME=options.\n"
        "Fix: write each entry as a variable's name, then =, then its options (TSAN_OPTIONS=halt_on_error=1)"
      )
    endif()
    string(SUBSTRING "${entry}" 0 ${split} name)
    math(EXPR start "${split} + 1")
    string(SUBSTRING "${entry}" ${start} -1 options)
    list(APPEND changes "${name}=string_prepend:${options}:")
  endforeach()
  if(changes)
    set_property(TEST ${test} APPEND PROPERTY ENVIRONMENT_MODIFICATION ${changes})
  endif()
endfunction()

# The canaries (engine/tests/canary): one program per sanitizer, holding the
# one fault it finds, built in that sanitizer's flavour, by the groups' tests
# (engine/tests) and the SQL tests' sanitized build (engine/sqllogic). Its
# test passes only when the sanitizer failed it with its report
# (canary/expect_finding.cmake), so a preset whose sanitizer is off, or lets
# a finding pass, fails. They break sqlearn's rules on purpose, as the
# must-not-compile cases do: they get the flavour (its sanitizers, hardening,
# optimisation), not the warnings, and clang-tidy leaves them out
# (validation/_tidy.py).
get_filename_component(SQ_CANARY_DIR "${CMAKE_CURRENT_LIST_DIR}/../tests/canary" ABSOLUTE)
function(sq_add_canary name report)
  set(program canary_${name})
  add_executable(${program} "${SQ_CANARY_DIR}/${name}.cpp")
  set_target_properties(
    ${program}
    PROPERTIES CXX_STANDARD ${SQ_CXX_STANDARD} CXX_STANDARD_REQUIRED ON CXX_EXTENSIONS OFF
  )
  sq_target_flavor(${program})
  sq_stable_link(${program})
  # The program is the command's last argument, so the checks hash its
  # bytes and libraries into the label's identity (validation/_ctest.py).
  add_test(
    NAME canary.${name}
    COMMAND
      "${CMAKE_COMMAND}" "-DREPORT=${report}" -P "${SQ_CANARY_DIR}/expect_finding.cmake"
      $<TARGET_FILE:${program}>
  )
  set_tests_properties(canary.${name} PROPERTIES LABELS canary)
  sq_test_timeout(canary.${name})
  sq_test_environment(canary.${name})
endfunction()

# Take the optimisation and debug levels out of CMake's build-type defaults
# (CMAKE_<LANG>_FLAGS_<CONFIG>: Release's -O3, Debug's -g) in the calling
# directory, so our targets there get the flavour's levels alone, not two of
# each on one line. Everything else stays, -DNDEBUG above all: DuckDB's
# headers, inlined into our objects, then turn their asserts off exactly as
# in DuckDB's own objects. A macro, so it sets the caller's directory scope;
# a subdirectory added after it inherits the result, one added before keeps
# CMake's defaults (DuckDB, duckdb-python, the third-party libraries).
macro(sq_flavor_levels_only)
  foreach(sq_lang C CXX)
    foreach(sq_config DEBUG RELEASE RELWITHDEBINFO MINSIZEREL)
      set(sq_var CMAKE_${sq_lang}_FLAGS_${sq_config})
      separate_arguments(sq_flags UNIX_COMMAND "${${sq_var}}")
      # MSVC's levels too: /O1, /O2, /Ob1, /Od, and the run-time checks /RTC1.
      list(FILTER sq_flags EXCLUDE REGEX "^(-(O|g)|/(O|Ob|RTC))")
      list(JOIN sq_flags " " ${sq_var})
    endforeach()
  endforeach()
endmacro()

# Give `target` the flavour: its compile options, the hardening mode and,
# for a program, the sanitizers' runtime at the link, the coverage runtime
# in the coverage flavour, and TypeSanitizer's hook where the flavour has
# one (SQ_TYSAN_HOOK). UNHOOKED leaves the hook out: the one program that
# shows what TypeSanitizer reports without it.
function(sq_target_flavor target)
  cmake_parse_arguments(PARSE_ARGV 1 arg "UNHOOKED" "" "")
  target_compile_options(${target} PRIVATE ${SQ_FLAVOR_OPTIONS} ${SQ_SANITIZERS})
  # On Linux each function in its own section: GNU ld's map, which names a
  # crash report's frames (validation/_crash_report.py), lists no function of
  # internal linkage, and its section's name is the reader's only name for it.
  if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    target_compile_options(${target} PRIVATE -ffunction-sections)
  endif()
  target_compile_definitions(${target} PRIVATE ${SQ_HARDENING})
  # Link options mean something only to a target that links: a program, a
  # shared library or a module. A static or object library is archived, not
  # linked, and an interface library has no sources.
  get_target_property(type ${target} TYPE)
  if(type MATCHES "^(EXECUTABLE|SHARED_LIBRARY|MODULE_LIBRARY)$")
    target_link_options(${target} PRIVATE ${SQ_SANITIZER_LINK_OPTIONS} ${SQ_FLAVOR_LINK_OPTIONS})
  endif()
  if(SQ_TYSAN_HOOK AND type STREQUAL "EXECUTABLE" AND NOT arg_UNHOOKED)
    target_link_libraries(${target} PRIVATE ${SQ_TYSAN_HOOK})
  endif()
endfunction()

# In a build of our groups alone (SQ_ENGINE_ONLY), the sanitizers and the
# hardening mode cover every target, the test libraries included: a
# sanitizer that sees half a program misses errors and reports false ones
# (spec §3.2).
function(sq_flavor_everywhere)
  add_compile_options(${SQ_SANITIZERS})
  add_link_options(${SQ_SANITIZER_LINK_OPTIONS})
  add_compile_definitions(${SQ_HARDENING})
endfunction()
