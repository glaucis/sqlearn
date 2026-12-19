"""The one place sqlearn's compile and link flags are written for Bazel
(docs/specs/bazel.md, §6.3), taken over line by line from CMake's build of
our code, which Bazel replaced (docs/specs/bazel-inventory.md, §1.3). The
toolchains (engine/bazel/toolchain/) add none of these.

A flavour is the output folder's suffix, `--platform_suffix`, read by
//engine:flavor_<name> (engine/BUILD.bazel) and set by --config=<flavour>
(.bazelrc; dev the default), or by the transition to release
(engine/bazel/release.bzl). The ten flavours are filled
in on Apple silicon's macOS; dev, release, debug, profile, tsan and lsan on
Linux on x86-64 or arm64; dev, debug, release and profile on Windows on
x86-64 or arm64, MSVC's (part 8a's ruling 8). An eleventh, sanitize, the
sanitized DuckDB's, is macOS's alone and
has no --config: the transition of engine/bazel/sanitize.bzl alone reaches
it. Any other flavour, the exec configuration's `exec` among them, or any
other place, fails the build with _NOT_BUILT; on macOS a flavour of
SQ_NEEDS_LLVM under Xcode's clang fails with its own
`Fix: --config=llvm --config=<flavour>` (sanitize's names its transition),
and on Windows any flavour but MSVC's four with "needs Clang; MSVC builds
dev, debug, release and profile" (sq_flavor_guard, which every toolchain
reaches).

A target of ours takes:

    copts = SQ_COPTS,            # SQ_RAW_COPTS for engine/src/raw/ alone
    local_defines = SQ_DEFINES,  # SQ_DEFINES_OWN_HARDENING for engine/bench's
                                 # hardening modes alone
    linkopts = SQ_LINKOPTS,      # on a program; a library passes it on

and third-party code takes `copts = SQ_THIRD_PARTY_COPTS` beside its own.
The extension (engine/extension) takes SQ_EXTENSION_COPTS after SQ_COPTS.
A sanitizer's canary takes `copts = SQ_CANARY_COPTS` (the flavour without
our warnings), and a must-not-compile case's control adds
`sq_warning_off(<warning>)` to SQ_COPTS (engine/bazel/compile_test.bzl).
A group's test program adds SQ_TEST_PROGRAM_COPTS to its SQ_COPTS and
links SQ_TEST_PROGRAM_DEPS (engine/bazel/group.bzl).

DuckDB's own code, built by Bazel in unity groups (part 5 of the build loop,
engine/bazel/third_party/duckdb_targets.bzl), takes its own family,
`SQ_DUCKDB_*`, below: the flags DuckDB's CMake gives it, never ours. It is
compiled in release alone, and in sanitize on macOS (the sanitized DuckDB):
any other flavour reaching it fails with `_NOT_DUCKDB`'s Fix: line, so it is
never compiled a second time.

MSVC's flags on Windows (`_MSVC_*`, below) are read line by line from
CMake's build of our code under MSVC, and from the lines that build gave
on GitHub's two Windows runners (run 47638261902 on
windows-2025, 47638264887 on windows-11-arm; Visual Studio 18, MSVC
14.52.37025, CMake's own flags among them): the same on both processors.
What CMake writes for its own machinery is left out: `/TP` (cl reads a
.cpp as C++), the modules' `@<object>.modmap`, `/Fd` and `/FS` (a .pdb
that objects compiled with /Z7 never write), and at the link `/machine:`
(read from the objects), `/INCREMENTAL` and `/INCREMENTAL:NO` (link's own
default either way: incremental under /debug, not under /OPT:REF) and the
Windows libraries CMake names on every link (CMAKE_CXX_STANDARD_LIBRARIES:
the C runtime names those it needs).
"""

load("@sq_msvc//:defs.bzl", "ASAN_RUNTIME_DIR")
load(":platforms.bzl", "sq_by_compiler", "sq_by_place", "sq_not_built")

# The language: C++23 without extensions, hidden
# symbols and hidden inline functions (the module exports DuckDB's alone),
# position-independent code. The include root engine/src is not a flag: each
# group's headers are given with `strip_include_prefix = "/engine/src"`
# (engine/bazel/group.bzl).
_STANDARD = ["-std=c++23"]
_LANGUAGE = _STANDARD + [
    "-fPIC",
    "-fvisibility=hidden",
    "-fvisibility-inlines-hidden",
]

# Our warnings, then Clang's additions: both toolchains are Clang.
#
# -Wlifetime-safety was a probe in CMake: added where a compile
# with -Werror=unknown-warning-option accepts it. Asked again on 2026-12-03,
# compiling a one-line file: Apple clang 21.0.0 (clang-2100.4.1.1) accepts it,
# and the locked LLVM 23.1.6 accepts it (the same LLVM on Linux). So both
# toolchains get it; a compiler that refuses it fails every compile of ours.
_WARNINGS = [
    "-Wall",
    "-Wextra",
    "-Wconversion",
    "-Wsign-conversion",
    "-Wshadow",
    "-Wold-style-cast",
    "-Wnon-virtual-dtor",
    "-Wimplicit-fallthrough",
    "-Wswitch-enum",
    "-Wdouble-promotion",
    "-Werror",
    "-Wdocumentation",
    "-Wthread-safety",
    "-Wlifetime-safety",
]

# Everywhere but engine/src/raw/, the one layer for raw memory (ADR 0065).
_BUFFER_WARNING = ["-Wunsafe-buffer-usage"]

# Never -ffast-math (ADR 0063). FMA contraction off, so every compiler and
# platform gives the same bits; a kernel that wants FMA calls std::fma,
# validated (ADR 0071). Contraction is turned on only for one target or
# kernel whose benchmark shows a gain and whose validation passes, with the
# reason and the benchmark written here.
_FP_OPTIONS = ["-ffp-contract=off"]

# The debug flavours, then dev's sanitizers. A finding fails the program: -fno-sanitize-recover=all.
_DEBUG_OPTIONS = [
    "-O1",
    "-g",
    "-fno-omit-frame-pointer",
    "-ftrivial-auto-var-init=pattern",
]
_DEV_SANITIZERS = [
    "-fsanitize=address,undefined",
    "-fno-sanitize-recover=all",
]

# What every compile of the sanitized DuckDB carries after its Release's
# flags (sanitize, engine/bazel/sanitize.bzl): dev's sanitizers, as CMake's
# sqllogic-sanitize preset gave every object (_duckdb_flags' branch of
# sanitize on macOS).
_DUCKDB_SANITIZERS = _DEV_SANITIZERS

# The other sanitizer flavours': each its one sanitizer, a
# finding failing the program. fuzzing takes dev's with libFuzzer's coverage
# instrumentation on every object (fuzzer-no-link: the fuzz targets alone
# link libFuzzer's main).
_NO_RECOVER = ["-fno-sanitize-recover=all"]
_TSAN = ["-fsanitize=thread"] + _NO_RECOVER
_LSAN = ["-fsanitize=leak"] + _NO_RECOVER
_TYSAN = ["-fsanitize=type"] + _NO_RECOVER
_FUZZING = ["-fsanitize=address,undefined,fuzzer-no-link"] + _NO_RECOVER

# debug: no optimisation at all, for the debugger.
_DEBUG_LEVELS = [
    "-O0",
    "-g",
    "-ftrivial-auto-var-init=pattern",
]

# coverage: Clang's source-based coverage at -O0, so every
# line keeps its own counter; a program writes its counts at exit, so the
# link takes the runtime.
_COVERAGE_LEVELS = [
    "-O0",
    "-g",
    "-ftrivial-auto-var-init=pattern",
    "-fprofile-instr-generate",
    "-fcoverage-mapping",
]
_COVERAGE_LINK = ["-fprofile-instr-generate"]

# mutate: at -O0, and the command line in the debug
# information, which Mull's junk detection reads. Mull's plugin
# (-fpass-plugin) is _MULL_PLUGIN, below.
_MUTATE_LEVELS = [
    "-O0",
    "-g",
    "-grecord-command-line",
    "-ftrivial-auto-var-init=pattern",
]

# profile: the release's, with full debug information and
# frame pointers for the profiler's stacks.
_PROFILE_LEVELS = [
    "-O2",
    "-g",
    "-fno-omit-frame-pointer",
    "-ftrivial-auto-var-init=zero",
]

# The release's levels: line tables alone for crash reports'
# file and line (GCC's -g1 is never needed: both toolchains are Clang), and
# uninitialised locals zeroed. No ThinLTO: no build with it has been measured.
_RELEASE_LEVELS = [
    "-O2",
    "-gline-tables-only",
    "-ftrivial-auto-var-init=zero",
]

# The release hardening of OpenSSF's compiler options guide:
# _FORTIFY_SOURCE needs optimisation, and is undefined first in case another
# level was set.
#
# -fstack-clash-protection was a probe in CMake: added where a compile and
# link with -Werror=unused-command-line-argument accepts it. Asked again on
# 2026-12-03: on Apple silicon's macOS Apple clang 21.0.0 and the locked LLVM
# 23.1.6 both refuse it ("argument unused during compilation"), so macOS goes
# without; on Linux the locked LLVM takes it, as
# //engine/bazel/tests:release_flavour_ours and :release_flavour_ours_program
# hold on GitHub's runners (the Mac builds macOS only, ADR 0083).
#
# Branch protection signs return addresses on arm64; on macOS it holds the
# floor at macOS 27 (ADR 0062's amendment).
_FORTIFY = [
    "-U_FORTIFY_SOURCE",
    "-D_FORTIFY_SOURCE=3",
    "-fstack-protector-strong",
]
_BRANCH_PROTECTION = ["-mbranch-protection=standard"]
_STACK_CLASH = ["-fstack-clash-protection"]

# CPU targets as ADR 0062: Apple silicon gets apple-m1;
# elsewhere the compiler's safe default.
_APPLE_CPU = ["-mcpu=apple-m1"]

# On Linux each function in its own section, every flavour:
# GNU ld's map names a crash report's frames by them.
_LINUX_SECTIONS = ["-ffunction-sections"]

# On Linux the extension's data in sections of their own too: CMake compiles
# the extension in DuckDB's directory, whose flags give it
# `-ffunction-sections -fdata-sections` (the wheel's compile line of
# engine/extension/src/*.cpp on Linux, read 2026-12-04), and the module's
# link drops the sections nothing reaches (--gc-sections,
# engine/bazel/module.bzl). On macOS the link drops what nothing reaches
# without sections (-dead_strip), and Bazel's extension goes without both
# (docs/plans/2026-12-03-bazel.md, the compile lines of part 2).
_EXTENSION_DATA_SECTIONS = ["-fdata-sections"]

# The hardened standard library, a definition before
# any header. On macOS libc++: extensive everywhere but release and profile,
# which take fast. On Linux the locked LLVM compiles against the lock's
# libstdc++, whose own checks are _GLIBCXX_ASSERTIONS in every flavour
# (_GLIBCXX_DEBUG never: it changes the ABI). CMake asks the compiler which
# library it gives; here the place says it.
_LIBCXX_EXTENSIVE = "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE"
_LIBCXX_FAST = "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST"
_LIBSTDCXX = "_GLIBCXX_ASSERTIONS"

# CMake's build types' defaults, which our flavours keep: release is Release
# (`-O3 -DNDEBUG`), profile RelWithDebInfo (`-O2 -g -DNDEBUG`), and every
# other flavour Debug (`-g`, assert on). Ours take the flavour's levels in
# place of the build type's, keeping -DNDEBUG; third-party code keeps all of
# them.
_DEBUG_BUILD_TYPE = ["-g"]
_RELEASE_BUILD_TYPE = ["-O3", "-DNDEBUG"]
_RELWITHDEBINFO_BUILD_TYPE = ["-O2", "-g", "-DNDEBUG"]

# MSVC's language (as CMake wrote it for MSVC 14.52): C++23; visibility and position-independent code mean nothing to
# cl. /EHsc is CMake's own (CMAKE_CXX_FLAGS: `/DWIN32 /D_WINDOWS /EHsc`, its
# definitions in _MSVC_DEFINES), on every compile, ours and third-party, a
# canary's too.
_MSVC_EXCEPTIONS = ["/EHsc"]
_MSVC_STANDARD = ["-std:c++23"]

# MSVC's warnings: /W4 and the warnings it leaves off raised to
# level 4, the standard's rules, the sources' encoding, the macro's value,
# all as errors.
_MSVC_WARNINGS = [
    "/W4",
    "/w44242",
    "/w44254",
    "/w44365",
    "/w44388",
    "/w44061",
    "/w44062",
    "/w44265",
    "/w45204",
    "/permissive-",
    "/utf-8",
    "/Zc:__cplusplus",
    "/WX",
]

# MSVC contracts only under /fp:fast or
# /fp:contract; /fp:precise keeps every operation as written.
_MSVC_FP_OPTIONS = ["/fp:precise"]

# CMake's own definitions on every MSVC compile (CMAKE_CXX_FLAGS), and
# windows.h without min and max and its rarely used half, on ours.
_MSVC_CMAKE_DEFINES = ["WIN32", "_WINDOWS"]
_MSVC_WINDOWS_H = ["NOMINMAX", "WIN32_LEAN_AND_MEAN"]

# The STL's hardened checks, in every flavour.
_MSVC_HARDENING = "_MSVC_STL_HARDENING=1"

# The C runtime, static in every build: the release's, or the debug one;
# and debug information in each object, /Z7, which ours take in every
# flavour and third-party code in CMake's Debug and RelWithDebInfo alone.
_MSVC_RUNTIME = ["-MT"]
_MSVC_DEBUG_RUNTIME = ["-MTd"]
_MSVC_DEBUG_INFORMATION = ["-Z7"]

# Each flavour's levels: release and profile
# optimise with the buffer security check and Control Flow Guard, profile
# keeping frame pointers; debug at /Od with the run-time checks; dev at /Od
# with AddressSanitizer, which refuses /RTC1 beside it (no probe: ruling 8;
# the asan canary fails a runner whose MSVC stops linking it).
_MSVC_RELEASE_LEVELS = ["/O2", "/GS", "/guard:cf"]
_MSVC_PROFILE_LEVELS = ["/O2", "/Oy-", "/GS", "/guard:cf"]
_MSVC_DEBUG_LEVELS = ["/Od", "/RTC1"]
_MSVC_DEV_LEVELS = ["/Od"]
_MSVC_ASAN = ["/fsanitize=address"]

# The links: release and profile write the
# program's .pdb (/DEBUG), keep the link as it is without it (/OPT:REF,
# /OPT:ICF) and guard its control flow. dev and debug take CMake's Debug
# default, /debug, the .pdb a report's file and line are read from. Every
# program takes CMake's /subsystem:console, which link.exe cannot infer when
# main comes from a library (Catch2's: LNK1561, run 47641031067). No
# sanitizer option: cl names AddressSanitizer's libraries in the objects
# for link.exe.
_MSVC_CONSOLE = ["/subsystem:console"]

# The release flavour's link options but the console's: what CMake gives the
# module's link on MSVC (the wheel being built in release), a DLL, to which
# CMake gave
# /subsystem:console no more than to any library (engine/bazel/module.bzl).
SQ_MSVC_MODULE_LINK = ["/guard:cf", "/DEBUG", "/OPT:REF", "/OPT:ICF"]
_MSVC_RELEASE_LINK = _MSVC_CONSOLE + SQ_MSVC_MODULE_LINK
_MSVC_DEBUG_LINK = ["/debug"] + _MSVC_CONSOLE

# CMake's build types' defaults on MSVC, which third-party code keeps (ours
# take the flavour's levels in their place, sq_flavor_levels_only, keeping
# /DNDEBUG): Debug's `/Ob0 /Od /RTC1`, without /RTC1 in dev, Release's
# `/O2 /Ob2 /DNDEBUG`, RelWithDebInfo's `/O2 /Ob1 /DNDEBUG`; CMake's own
# flags before them.
_MSVC_CMAKE_FLAGS = ["/D" + d for d in _MSVC_CMAKE_DEFINES] + _MSVC_EXCEPTIONS
_MSVC_DEBUG_BUILD_TYPE = ["/Ob0", "/Od", "/RTC1"]
_MSVC_DEV_BUILD_TYPE = ["/Ob0", "/Od"]
_MSVC_RELEASE_BUILD_TYPE = ["/O2", "/Ob2", "/DNDEBUG"]
_MSVC_RELWITHDEBINFO_BUILD_TYPE = ["/O2", "/Ob1", "/DNDEBUG"]

def _flavor(copts, defines, linkopts, third_party, hardening):
    """One flavour at one place: what ours and third-party code get.

    `defines` ends with the hardening define, `hardening`; the hardening
    modes' library alone takes them without it (SQ_DEFINES_OWN_HARDENING).
    """
    return struct(
        copts = copts,
        defines = defines,
        own_hardening = [d for d in defines if d != hardening],
        linkopts = linkopts,
        third_party = third_party,
        # RapidCheck's (engine/third_party/rapidcheck/CMakeLists.txt, lines
        # 20-22): its own /O2 on Random.cpp refuses MSVC's run-time checks,
        # which it takes out of its every compile; nothing to take on Clang.
        third_party_without_run_time_checks = [o for o in third_party if not o.startswith("/RTC")],
    )

def _debug_like(copts, sanitizers, hardening, extra, linkopts = None):
    """A flavour of CMake's Debug build type: assert on, Debug's -g on third-party code.

    The flavour's sanitizers reach the link (or `linkopts` when given), and
    third-party code with the hardening define (sq_flavor_everywhere, lines
    430-438): a sanitizer that sees half a program misses errors and
    reports false ones. Other instrumentation (coverage's, Mull's) is ours
    alone, as sq_target_flavor gives it.
    """
    return _flavor(
        copts = copts + sanitizers + extra,
        defines = [hardening],
        linkopts = sanitizers if linkopts == None else linkopts,
        third_party = _DEBUG_BUILD_TYPE + sanitizers + ["-D" + hardening],
        hardening = hardening,
    )

def _dev(hardening, extra):
    return _debug_like(_DEBUG_OPTIONS, _DEV_SANITIZERS, hardening, extra)

def _release(hardening, extra):
    # The hardening define reaches third-party code in release too, as in
    # every flavour; the wheel's DuckDB is not
    # compiled with these flags (a later part's step).
    return _flavor(
        copts = _RELEASE_LEVELS + extra,
        defines = ["NDEBUG", hardening],
        linkopts = [],
        third_party = _RELEASE_BUILD_TYPE + ["-D" + hardening],
        hardening = hardening,
    )

def _profile(hardening, extra):
    # The release's hardening and CPU target, RelWithDebInfo on third-party
    # code.
    return _flavor(
        copts = _PROFILE_LEVELS + extra,
        defines = ["NDEBUG", hardening],
        linkopts = [],
        third_party = _RELWITHDEBINFO_BUILD_TYPE + ["-D" + hardening],
        hardening = hardening,
    )

def _place(hardening, release_hardening, sections, release_extra):
    """The flavours every place builds.

    `hardening` is the standard library's define in the debug flavours,
    `release_hardening` in release and profile; `sections` goes on every
    flavour of ours (Linux's -ffunction-sections), `release_extra` on
    release and profile (the CPU target and the release hardening).
    """
    return {
        "dev": _dev(hardening, sections),
        "release": _release(release_hardening, release_extra + sections),
        "debug": _debug_like(_DEBUG_LEVELS, [], hardening, sections),
        "profile": _profile(release_hardening, release_extra + sections),
        "tsan": _debug_like(_DEBUG_OPTIONS, _TSAN, hardening, sections),
        "lsan": _debug_like(_DEBUG_OPTIONS, _LSAN, hardening, sections),
    }

# The flavours built with the locked LLVM alone:
# Apple clang has no LeakSanitizer on Apple silicon, no TypeSanitizer and no
# libFuzzer runtime; coverage is read by the locked llvm-profdata and
# llvm-cov, which read their own clang's profiles; Mull's plugin is built for
# LLVM 23; and the sanitized DuckDB's toolchain is the locked LLVM's. On macOS each needs --config=llvm
# (sq_flavor_guard); sanitize's transition sets it itself.
SQ_NEEDS_LLVM = [
    "lsan",
    "tysan",
    "fuzzing",
    "coverage",
    "mutate",
    "sanitize",
]

# sanitize, the sanitized DuckDB's (engine/bazel/sanitize.bzl): dev's
# options and sanitizers on ours, with the -DNDEBUG of its Release build
# type (sq_flavor_levels_only keeps it, so DuckDB's headers
# inlined into ours turn their asserts off as in DuckDB's own objects);
# Release's levels and the sanitizers on third-party code (and on every
# compile of DuckDB's, _DUCKDB_SANITIZERS through _duckdb_flags), every
# object; the sanitizers' runtime at the link.
def _sanitize(hardening):
    return _flavor(
        copts = _DEBUG_OPTIONS + _DEV_SANITIZERS,
        defines = ["NDEBUG", hardening],
        linkopts = _DEV_SANITIZERS,
        third_party = _RELEASE_BUILD_TYPE + _DEV_SANITIZERS + ["-D" + hardening],
        hardening = hardening,
    )

def _msvc(copts, defines, linkopts, third_party):
    """One of MSVC's flavours: CMake's definitions and windows.h's on ours, the hardening define last."""
    return _flavor(
        copts = copts,
        defines = _MSVC_CMAKE_DEFINES + _MSVC_WINDOWS_H + defines + [_MSVC_HARDENING],
        linkopts = linkopts,
        third_party = _MSVC_CMAKE_FLAGS + third_party + ["/D" + _MSVC_HARDENING],
        hardening = _MSVC_HARDENING,
    )

# MSVC's four flavours, the same on both
# processors: ours take the runtime, their debug information and the
# flavour's levels; third-party code CMake's build type, the runtime, its
# debug information where the build type has it, and dev's
# AddressSanitizer (sq_flavor_everywhere).
_MSVC_FLAVORS = {
    "dev": _msvc(
        copts = _MSVC_DEBUG_RUNTIME + _MSVC_DEBUG_INFORMATION + _MSVC_ASAN + _MSVC_DEV_LEVELS,
        defines = [],
        linkopts = _MSVC_DEBUG_LINK,
        third_party = _MSVC_DEV_BUILD_TYPE + _MSVC_DEBUG_RUNTIME + _MSVC_DEBUG_INFORMATION + _MSVC_ASAN,
    ),
    "debug": _msvc(
        copts = _MSVC_DEBUG_RUNTIME + _MSVC_DEBUG_INFORMATION + _MSVC_DEBUG_LEVELS,
        defines = [],
        linkopts = _MSVC_DEBUG_LINK,
        third_party = _MSVC_DEBUG_BUILD_TYPE + _MSVC_DEBUG_RUNTIME + _MSVC_DEBUG_INFORMATION,
    ),
    "release": _msvc(
        copts = _MSVC_RUNTIME + _MSVC_DEBUG_INFORMATION + _MSVC_RELEASE_LEVELS,
        defines = ["NDEBUG"],
        linkopts = _MSVC_RELEASE_LINK,
        third_party = _MSVC_RELEASE_BUILD_TYPE + _MSVC_RUNTIME,
    ),
    # Not configured on the runners (task 4's run read release, debug and
    # dev): CMake's RelWithDebInfo defaults, with our levels.
    "profile": _msvc(
        copts = _MSVC_RUNTIME + _MSVC_DEBUG_INFORMATION + _MSVC_PROFILE_LEVELS,
        defines = ["NDEBUG"],
        linkopts = _MSVC_RELEASE_LINK,
        third_party = _MSVC_RELWITHDEBINFO_BUILD_TYPE + _MSVC_RUNTIME + _MSVC_DEBUG_INFORMATION,
    ),
}

# The flavours MSVC builds: any other fails on Windows (SQ_FLAVOR_REFUSAL).
SQ_MSVC_FLAVORS = sorted(_MSVC_FLAVORS)

# Each place, each flavour that is built.
#
# Linux builds dev, release, debug, profile, tsan and lsan, as today's
# places (validation/_places.py); TypeSanitizer, fuzzing, coverage and Mull
# are macOS's alone. libstdc++'s define in every Linux flavour; on macOS
# libc++'s extensive mode but in release and profile, which take fast.
# Windows builds MSVC's four.
_FLAVORS = {
    "linux_aarch64": _place(_LIBSTDCXX, _LIBSTDCXX, _LINUX_SECTIONS, _FORTIFY + _STACK_CLASH + _BRANCH_PROTECTION),
    "linux_x86_64": _place(_LIBSTDCXX, _LIBSTDCXX, _LINUX_SECTIONS, _FORTIFY + _STACK_CLASH),
    "macos_arm64": _place(_LIBCXX_EXTENSIVE, _LIBCXX_FAST, [], _APPLE_CPU + _FORTIFY + _BRANCH_PROTECTION) | {
        "tysan": _debug_like(_DEBUG_OPTIONS, _TYSAN, _LIBCXX_EXTENSIVE, []),
        "fuzzing": _debug_like(_DEBUG_OPTIONS, _FUZZING, _LIBCXX_EXTENSIVE, []),
        "coverage": _debug_like(_COVERAGE_LEVELS, [], _LIBCXX_EXTENSIVE, [], linkopts = _COVERAGE_LINK),
        "mutate": _debug_like(_MUTATE_LEVELS, [], _LIBCXX_EXTENSIVE, []),
        "sanitize": _sanitize(_LIBCXX_EXTENSIVE),
    },
    "windows_aarch64": _MSVC_FLAVORS,
    "windows_x86_64": _MSVC_FLAVORS,
}

# The ten flavours, each a
# --config of .bazelrc and a setting of engine/BUILD.bazel, and sanitize,
# the sanitized DuckDB's, a setting with no --config: its transition alone
# reaches it (engine/bazel/sanitize.bzl).
SQ_FLAVORS = [
    "dev",
    "release",
    "debug",
    "profile",
    "tsan",
    "lsan",
    "tysan",
    "fuzzing",
    "coverage",
    "mutate",
    "sanitize",
]

# A flavour is the output folder's suffix (engine/BUILD.bazel). The exec
# configuration, where a target is built as a tool another action runs, has
# the suffix `exec`: no target of ours is a tool yet, so it has no flavour.
_NOT_BUILT = sq_not_built(
    "this flavour at this place (Linux builds dev, release, debug, profile, " +
    "tsan and lsan; Windows dev, debug, release and profile; " +
    "TypeSanitizer, fuzzing, coverage and Mull are macOS's), " +
    "or the exec configuration's flavour, exec, where a target of ours is " +
    "built as a tool (none is yet)",
    "Fix: --config=<flavour>, one of .bazelrc's ten, and no other " +
    "--platform_suffix; for a tool of ours, write the flavour exec in " +
    "engine/bazel/flags.bzl and its setting in engine/BUILD.bazel",
    built = "macOS arm64 (all eleven), Linux x86-64 and aarch64 (six) and Windows x86-64 and arm64 (four)",
)

def _by_flavor(field):
    """A select of one field of _FLAVORS, keyed on //engine:<flavour>_on_<place>."""
    return select(
        {
            Label("//engine:{}_on_{}".format(flavor, place)): getattr(entry, field)
            for place, flavors in _FLAVORS.items()
            for flavor, entry in flavors.items()
        },
        no_match_error = _NOT_BUILT,
    )

# Mull's frontend plugin, on ours in mutate:
# @sq_mull's, led to the locked LLVM (engine/bazel/toolchain/mull.bzl). It
# compiles every mutant of engine/mull.yml's paths into the object, each off
# until mull-runner turns it on (validation/_mutate.py). The plugin and
# engine/mull.yml are inputs of each such compile, SQ_COMPILER_INPUTS: an
# edit of either recompiles every object of ours in mutate, and Bazel's
# caches never serve a mutant of an older config. That takes the place of
# CMake's -DSQ_MULL_CONFIG_SHA256, a digest on the line because Ninja and
# ccache did not know the file. The plugin finds the file through
# MULL_CONFIG, which the locked LLVM's toolchain sets on each compile in
# mutate (engine/bazel/toolchain/BUILD.bazel, mull_config): it would look
# for mull.yml from the execution root upwards, where there is none.
_IN_MUTATE = Label("//engine:flavor_mutate")

_MULL_PLUGIN = select({
    _IN_MUTATE: ["-fpass-plugin=$(execpath @sq_mull//:plugin)"],
    "//conditions:default": [],
})

# What every compile of ours takes beside its sources, for
# `additional_compiler_inputs`, beside SQ_COPTS, SQ_RAW_COPTS or
# SQ_CANARY_COPTS: in mutate, Mull's plugin (whose path -fpass-plugin names)
# and engine/mull.yml; nothing in any other flavour.
SQ_COMPILER_INPUTS = select({
    _IN_MUTATE: [
        Label("@sq_mull//:plugin"),
        Label("//engine:mull.yml"),
    ],
    "//conditions:default": [],
})

# The flavour's own compile options of ours, Mull's plugin among them.
_FLAVOR_COPTS = _by_flavor("copts") + _MULL_PLUGIN

# The fix of a flavour with no --config of .bazelrc: sanitize, which its
# transition alone reaches (engine/bazel/sanitize.bzl).
_FIX_BY_TRANSITION = {
    "sanitize": "reach it through its transition alone (//engine/extension:sql_sanitized), never a --config",
}

def _needs_llvm(flavor, why):
    return (
        "The flavour {} needs the locked LLVM on macOS: {}.\n" +
        "Fix: {}"
    ).format(flavor, why, _FIX_BY_TRANSITION.get(flavor, "--config=llvm --config=" + flavor))

# What a flavour of SQ_NEEDS_LLVM under Xcode's clang on macOS fails with,
# read by sq_flavor_guard; empty elsewhere. The keys are engine/BUILD.bazel's <flavour>_under_apple_clang.
_WHY_LLVM = {
    "lsan": "Apple clang has no LeakSanitizer on Apple silicon",
    "tysan": "Apple clang has no TypeSanitizer",
    "fuzzing": "Apple clang has no libFuzzer runtime",
    "coverage": "the locked llvm-profdata and llvm-cov read their own clang's profiles alone",
    "mutate": "Mull's plugin is built for LLVM 23",
    "sanitize": "the sanitized DuckDB is built by the locked LLVM, whose AddressSanitizer runs its leak check on Apple silicon",
}

# One reason a flavour of SQ_NEEDS_LLVM, and no other: a flavour added to one
# and not the other would build under Xcode's clang unrefused, or refuse
# a flavour that needs nothing.
_REASONS_DIFFER = sorted(_WHY_LLVM) != sorted(SQ_NEEDS_LLVM)

# A .bzl file has no top-level if: the expression is the check, its value unused.
# buildifier: disable=no-effect
_REASONS_DIFFER and fail(
    "engine/bazel/flags.bzl: _WHY_LLVM names {}, SQ_NEEDS_LLVM {}.\n".format(sorted(_WHY_LLVM), sorted(SQ_NEEDS_LLVM)) +
    "Fix: give each flavour of SQ_NEEDS_LLVM its reason in _WHY_LLVM, and no other",
)

# What a flavour MSVC does not build fails with on Windows: CMake's message,
# its Fix: line Bazel's.
def _needs_clang(flavor):
    return (
        "The flavour {} needs Clang; MSVC builds dev, debug, release and profile.\n" +
        "Fix: --config=release (or dev, debug, profile) on Windows"
    ).format(flavor)

SQ_FLAVOR_REFUSAL = select(
    {
        Label("//engine:{}_under_apple_clang".format(flavor)): _needs_llvm(flavor, why)
        for flavor, why in _WHY_LLVM.items()
    } | {
        Label("//engine:{}_on_windows".format(flavor)): _needs_clang(flavor)
        for flavor in SQ_FLAVORS
        if flavor not in SQ_MSVC_FLAVORS
    } | {"//conditions:default": ""},
)

def _guard_impl(ctx):
    if ctx.attr.refusal:
        fail(ctx.attr.refusal)
    return [DefaultInfo()]

sq_flavor_guard = rule(
    implementation = _guard_impl,
    doc = "Fail analysis with `refusal` when it is not empty: SQ_FLAVOR_REFUSAL, " +
          "reached through every toolchain (engine/bazel/toolchain/BUILD.bazel), so " +
          "every C++ target fails, ours and third-party, and an analysis test can " +
          "catch the failure (a select's no_match_error it cannot).",
    attrs = {"refusal": attr.string(doc = "The message to fail with, or empty.")},
)

# Our sources' compile options: the language, the warnings, the floating-point
# rule, then the flavour's own. MSVC has no -Wunsafe-buffer-usage, so the
# raw layer's are the same there.
SQ_COPTS = sq_by_compiler(
    "our compile options",
    apple = _LANGUAGE + _WARNINGS + _BUFFER_WARNING + _FP_OPTIONS,
    llvm = _LANGUAGE + _WARNINGS + _BUFFER_WARNING + _FP_OPTIONS,
    msvc = _MSVC_EXCEPTIONS + _MSVC_STANDARD + _MSVC_WARNINGS + _MSVC_FP_OPTIONS,
) + _FLAVOR_COPTS

# The raw memory layer's: SQ_COPTS without -Wunsafe-buffer-usage.
SQ_RAW_COPTS = sq_by_compiler(
    "the raw layer's compile options",
    apple = _LANGUAGE + _WARNINGS + _FP_OPTIONS,
    llvm = _LANGUAGE + _WARNINGS + _FP_OPTIONS,
    msvc = _MSVC_EXCEPTIONS + _MSVC_STANDARD + _MSVC_WARNINGS + _MSVC_FP_OPTIONS,
) + _FLAVOR_COPTS

# A canary's (engine/tests/canary): the
# language standard and the flavour (its sanitizers, optimisation and debug
# levels), never our warnings: a canary breaks them on purpose, as it holds
# the one fault its sanitizer finds. It takes SQ_DEFINES and SQ_LINKOPTS as
# any program of ours. On MSVC CMake's /EHsc comes with the standard.
SQ_CANARY_COPTS = sq_by_compiler(
    "a canary's language",
    apple = _STANDARD,
    llvm = _STANDARD,
    msvc = _MSVC_EXCEPTIONS + _MSVC_STANDARD,
) + _FLAVOR_COPTS

# The extra options of a group's test program:
# MSVC's C4702, unreachable code, fires on the line after a Catch2 FAIL or a
# child's ExitProcess, which other compilers need; nothing elsewhere.
SQ_TEST_PROGRAM_COPTS = sq_by_compiler(
    "a test program's own compile options",
    apple = [],
    llvm = [],
    msvc = ["/wd4702"],
)

# What a group's test program links beside its libraries: in MSVC's debug
# flavour, the debug heap's leak check
# (engine/tests/msvc/leak_check.cpp), which fails a program that leaks;
# nothing elsewhere. Its canary, //engine/tests/canary:msvc_leak, is built
# where this holds it (engine/bazel/compile_test.bzl).
SQ_LEAK_CHECK = Label("//engine/tests/msvc:leak_check")

SQ_TEST_PROGRAM_DEPS = select({
    Label("//engine:debug_on_windows"): [SQ_LEAK_CHECK],
    "//conditions:default": [],
})

def sq_warning_off(warning, msvc = None):
    """Return the options that turn one of our warnings off, as `-Wno-<warning>`.

    For a must-not-compile case's control alone (engine/bazel/compile_test.bzl):
    the same source and SQ_COPTS, with the one warning the case breaks off.

    Args:
        warning: The warning's name without `-W` ("conversion").
        msvc: MSVC's options that turn its nearest warning off (`/wd4244`),
            or None where MSVC has none: no Windows branch, so the select
            fails there (the case is not built on Windows).

    Returns:
        A select of the options, by the compiler.
    """
    return sq_by_compiler(
        "the options that turn {} off".format(warning),
        apple = ["-Wno-" + warning],
        llvm = ["-Wno-" + warning],
        msvc = msvc,
    )

# The extension's, after SQ_COPTS: its data sections on Linux, as its
# compile in DuckDB's directory has them today; on Windows the same, MSVC's
# /Gw, which DuckDB's directory gives its Release compiles beside /Gy
# (its CMakeLists.txt, CMAKE_CXX_FLAGS_RELEASE; /O2, ours, implies /Gy);
# nothing more on macOS.
_MSVC_EXTENSION_DATA_SECTIONS = ["/Gw"]

SQ_EXTENSION_COPTS = sq_by_place(
    "the extension's own compile options",
    macos_arm64 = [],
    linux_x86_64 = _EXTENSION_DATA_SECTIONS,
    linux_aarch64 = _EXTENSION_DATA_SECTIONS,
    windows_x86_64 = _MSVC_EXTENSION_DATA_SECTIONS,
    windows_aarch64 = _MSVC_EXTENSION_DATA_SECTIONS,
)

# The bindings' own definitions: under
# MSVC the one that silences the deprecation of std::atomic_load and
# atomic_store on shared_ptr, which DuckDB's headers call and MSVC's STL
# reports from inside <memory> under C++20 (STL4029, C4996), where the
# external-header rule does not reach (run 46338800539); none elsewhere.
SQ_BINDINGS_DEFINES = sq_by_compiler(
    "the bindings' own definitions",
    apple = [],
    llvm = [],
    msvc = ["_SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING"],
)

# Our sources' definitions, for `local_defines`: the hardened standard
# library, and NDEBUG where the build type turns assert off.
SQ_DEFINES = _by_flavor("defines")

# SQ_DEFINES without the hardened standard library's define, for one target
# alone: engine/bench's hardening modes, three files each of which sets
# libc++'s mode itself before any header (a second definition would fail it
# as a redefinition). Everything else of ours takes SQ_DEFINES
# (//engine/bench:hardening_modes_flags_* hold both).
SQ_DEFINES_OWN_HARDENING = _by_flavor("own_hardening")

# What a program of ours links with: the flavour's sanitizers' runtime.
SQ_LINKOPTS = _by_flavor("linkopts")

# What a test program linking DuckDB (//engine/tests/compose, step, steps)
# adds in mutate: the sanitizers' runtime of the DuckDB it links. In mutate
# DuckDB's libraries come from the sanitized DuckDB's configuration
# (engine/bazel/duckdb/library.bzl), the one DuckDB the locked LLVM builds,
# while our objects carry Mull's mutants and no sanitizer: the link needs
# DuckDB's sanitizers' runtime, and validation/_mutate.py runs the programs
# with AddressSanitizer's container-overflow check off (a container our
# uninstrumented objects grow is never annotated). Nothing in any other
# flavour.
SQ_MUTATE_DUCKDB_LINKOPTS = select({
    _IN_MUTATE: _DUCKDB_SANITIZERS,
    "//conditions:default": [],
})

# Third-party code's: its build type's defaults as CMake's, and the
# flavour's sanitizers and hardening define; never our warnings, -Werror,
# language standard or floating-point rule (its own standard stays its own).
SQ_THIRD_PARTY_COPTS = _by_flavor("third_party")

# SQ_THIRD_PARTY_COPTS without MSVC's run-time checks (/RTC1, debug's), for
# RapidCheck alone, whose CMakeLists.txt takes them out of its every compile
# (lines 20-22): the same as SQ_THIRD_PARTY_COPTS on Clang.
SQ_THIRD_PARTY_COPTS_WITHOUT_RUN_TIME_CHECKS = _by_flavor("third_party_without_run_time_checks")

# The sanitizers' options each test program and canary of the flavour runs
# with: a finding
# stops ThreadSanitizer and TypeSanitizer, which otherwise report and go
# on; AddressSanitizer's leak check is on in dev wherever the compiler is
# the locked LLVM (//engine:dev_with_leak_check: macOS under --config=llvm,
# Linux always, where it restates the runtime's default, so both systems
# ask the same). Each entry is NAME=options. They go before the user's,
# who wins: engine/bazel/sanitizer_env.sh puts NAME=options:<the user's>
# (sq_sanitizer_env, below). A Bazel `env` alone would not: the target's
# value takes the place of a --test_env one (part 5, task 5: the index plan,
# docs/plans/2026-12-03-bazel.md, "Part 5a, as built").
_ASAN_LEAKS = ["ASAN_OPTIONS=detect_leaks=1"]

# On macOS a leak check (lsan's LeakSanitizer, dev's under the locked LLVM)
# also wants malloc's nano zone off: the blocks Accelerate's dispatch
# threads hold are reached only from memory in that zone, which the leak
# check does not scan, so with it on every program that calls LAPACK fails
# with a leak of libdispatch's (gram's and linalg's tests, 1.4 KB in 22
# blocks; task 5 of part 5). A variable of the test's own, not an option before the user's.
_NO_NANO_ZONE = {"MallocNanoZone": "0"}

# On Windows dev's programs load MSVC's AddressSanitizer runtime,
# clang_rt.asan_dynamic-<processor>.dll, which no folder on a test's PATH
# holds: its folder (@sq_msvc's ASAN_RUNTIME_DIR, empty when no folder of
# MSVC's holds it) goes first on the PATH, as Git's bash spells a folder
# (/c/...), through SQ_PATH_FIRST, which engine/bazel/sanitizer_env.sh reads.
# A variable of the test's own, not an option.
def _posix_folder(folder):
    """Return a Windows folder (C:\\x\\y) as Git's bash spells it (/c/x/y), or empty."""
    if len(folder) < 2 or folder[1] != ":":
        return ""
    return "/" + folder[0].lower() + folder[2:].replace("\\", "/")

_ASAN_RUNTIME = {"SQ_PATH_FIRST": _posix_folder(ASAN_RUNTIME_DIR)}

# The sanitized DuckDB's tests' (dev's leak check under the locked LLVM),
# with the nano zone off as every leak check on macOS: a test of the
# command's own configuration that runs a sanitized program takes it by
# sq_sanitized_env, since its own flavour is the command's.
_SANITIZE_ENVIRONMENT = struct(options = _ASAN_LEAKS, variables = _NO_NANO_ZONE)

# Each setting's entries, the settings never two at once: `options` of
# SQ_TEST_ENVIRONMENT, `variables` the test's own.
_TEST_ENVIRONMENT = {
    Label("//engine:dev_under_locked_llvm_on_mac"): struct(options = _ASAN_LEAKS, variables = _NO_NANO_ZONE),
    Label("//engine:dev_on_linux_x86_64"): struct(options = _ASAN_LEAKS, variables = {}),
    Label("//engine:dev_on_linux_aarch64"): struct(options = _ASAN_LEAKS, variables = {}),
    Label("//engine:dev_on_windows"): struct(options = [], variables = _ASAN_RUNTIME),
    Label("//engine:lsan_on_macos_arm64"): struct(options = [], variables = _NO_NANO_ZONE),
    Label("//engine:sanitize_on_macos_arm64"): _SANITIZE_ENVIRONMENT,
    Label("//engine:flavor_tsan"): struct(options = ["TSAN_OPTIONS=halt_on_error=1"], variables = {}),
    Label("//engine:flavor_tysan"): struct(options = ["TYSAN_OPTIONS=halt_on_error=1"], variables = {}),
    "//conditions:default": struct(options = [], variables = {}),
}

SQ_TEST_ENVIRONMENT = select({key: entry.options for key, entry in _TEST_ENVIRONMENT.items()})

def sq_sanitizer_env(env = {}):
    """Return a test's `env`: `env`, the flavour's variables and SQ_SANITIZER_ENV, its entries of SQ_TEST_ENVIRONMENT.

    The test runs its program through engine/bazel/sanitizer_env.sh, which
    reads SQ_SANITIZER_ENV, one NAME=options a word, and puts each before
    what the environment had (sq_launched_test, engine/bazel/compile_test.bzl).

    Args:
        env: The test's other variables.

    Returns:
        A select of the test's whole `env`.
    """
    return select({
        key: env | entry.variables | {"SQ_SANITIZER_ENV": " ".join(entry.options)}
        for key, entry in _TEST_ENVIRONMENT.items()
    })

def sq_sanitized_env(env = {}):
    """Return the `env` of a test that runs a program of the sanitized DuckDB's configuration.

    As sq_sanitizer_env, for the flavour sanitize whatever flavour the
    command names: the test is of the command's configuration, its program
    of sanitize's (engine/bazel/sanitize.bzl, sq_in_sanitize).

    Args:
        env: The test's other variables.

    Returns:
        The test's whole `env`, a dict.
    """
    return env | _SANITIZE_ENVIRONMENT.variables | {"SQ_SANITIZER_ENV": " ".join(_SANITIZE_ENVIRONMENT.options)}

# TypeSanitizer's hook for aligned_alloc on macOS (engine/tests/tysan/
# aligned_alloc_hook.cpp says why): a shared library
# (//engine/tests/tysan:aligned_alloc_hook) every program of the tysan
# flavour links, but the
# one program that shows the gap without it
# (//engine/tests/tysan:tysan_exception_reuse_unhooked). A program's `deps`.
SQ_PROGRAM_DEPS = select({
    Label("//engine:tysan_on_macos_arm64"): [Label("//engine/tests/tysan:aligned_alloc_hook")],
    "//conditions:default": [],
})

# What the hook puts on a program's link, as rules_cc links a shared library
# (allowed on the args tests' lists, engine/bazel/group.bzl): its name, and
# the folder Bazel keeps it in as the link's -L and the program's two run
# paths (beside the program, and in its runfiles), each folder Bazel's
# mangled name of the hook's label.
_HOOK_FOLDER = "_Caligned_Ualloc_Uhook___Uengine_Stests_Stysan"

SQ_PROGRAM_DEPS_LINK = select({
    Label("//engine:tysan_on_macos_arm64"): [
        "-lsq_tysan_hook",
        "-L*" + _HOOK_FOLDER,
        "-Xlinker",
        "-rpath",
        "@loader_path/*" + _HOOK_FOLDER,
    ],
    "//conditions:default": [],
})

# DuckDB's own flags, as its CMake gives them in Release (part 5 of the build
# loop; the reference at each place is the compile database DuckDB's CMake
# step wrote there, its report/compile_commands.json (msvc/report/ on
# Windows), read 2026-12-11 on macOS, Linux arm64 and Windows arm64, before
# part 5 removed the step; Linux x86-64's is Linux arm64's with its own
# profile, written from DuckDB's scripts/architecture_flags.cmake, as no
# machine here builds it). Never ours: no warning of ours, no -Werror, no
# C++23, no floating-point rule, no hardening.
#
# Release's levels (CMAKE_CXX_FLAGS_RELEASE: `-O3 -DNDEBUG`, and DuckDB's
# `-ffunction-sections -fdata-sections` beside them, GNU and Clang),
# position-independent code (CMAKE_POSITION_INDEPENDENT_CODE), and on C++
# C++17 (CMAKE_CXX_STANDARD, no extensions) and Clang's thread-safety
# warning (DuckDB's CMakeLists.txt gives every Clang compile of C++ it).
_DUCKDB_RELEASE = _RELEASE_BUILD_TYPE + [
    "-ffunction-sections",
    "-fdata-sections",
]
_DUCKDB_PIC = ["-fPIC"]
_DUCKDB_CXX = [
    "-std=c++17",
    "-Wthread-safety",
]

# C's standard where a target asks for C99 (jemalloc's C_STANDARD 99, CMake's
# extensions on): gnu99.
_DUCKDB_C = ["-std=gnu99"]

# DuckDB's architecture profile, CLI (scripts/architecture_flags.cmake): on
# Apple silicon apple-m1; on Linux arm64 armv8-a and on Linux x86-64
# x86-64-v3, each tuned generic (Tomas's open question beside ADR 0062's
# safe build); under MSVC none.
_DUCKDB_ARCH = {
    "linux_aarch64": [
        "-march=armv8-a",
        "-mtune=generic",
    ],
    "linux_x86_64": [
        "-march=x86-64-v3",
        "-mtune=generic",
    ],
    "macos_arm64": _APPLE_CPU,
}

# The same, public, for the check of DuckDB's lists at a version bump
# (//engine/bazel/duckdb/tests:duckdb_lists, validation/_duckdb_lists.py): each place's
# flags must be a set scripts/architecture_flags.cmake gives.
SQ_DUCKDB_ARCHITECTURE = _DUCKDB_ARCH

# MSVC's: CMake's own flags and Release's levels, DuckDB's sections (`/Gy
# /Gw`), the static C runtime (CMAKE_MSVC_RUNTIME_LIBRARY), no debug
# information (DuckDB's step's CMAKE_MSVC_DEBUG_INFORMATION_FORMAT), the
# warnings DuckDB turns off with its definitions (CMAKE_CXX_WINDOWS_FLAGS),
# the deprecation define (WIN32's add_definitions), C++17 as CMake writes
# it for MSVC, and /bigobj, which duckdb-python's CMakeLists.txt gives every
# compile of the tree (add_compile_options), third-party code and the
# extensions too (the reference on Windows arm64: the compile database
# DuckDB's CMake step wrote there, msvc/report/compile_commands.json, read
# 2026-12-11 before part 5 removed the step).
_DUCKDB_MSVC_BIGOBJ = ["/bigobj"]

_DUCKDB_MSVC = _MSVC_CMAKE_FLAGS + _MSVC_RELEASE_BUILD_TYPE + [
    "/Gy",
    "/Gw",
] + _MSVC_RUNTIME + [
    "/wd4244",
    "/wd4267",
    "/wd4200",
    "/wd26451",
    "/wd26495",
    "/D_CRT_SECURE_NO_WARNINGS",
    "/utf-8",
    "/D_SILENCE_ALL_MS_EXT_DEPRECATION_WARNINGS=1",
    "-std:c++17",
] + _DUCKDB_MSVC_BIGOBJ

# What DuckDB compiles in fails with in any other flavour: it is built in
# release, and in sanitize on macOS, through their transitions alone.
_NOT_DUCKDB = (
    "DuckDB is compiled in release alone (and in sanitize, the sanitized " +
    "DuckDB, on macOS), never in this flavour, so it is never compiled a " +
    "second time.\nFix: reach it through the transition to release " +
    "(engine/bazel/release.bzl, sq_in_release) or to sanitize " +
    "(engine/bazel/sanitize.bzl), never directly from a target of the " +
    "command's flavour"
)

def _duckdb_flags(macos_arm64, linux_x86_64, linux_aarch64, windows):
    """A select of DuckDB's flags in release by place, and in sanitize on macOS.

    In sanitize, macOS's release flags with dev's sanitizers after them
    (_DUCKDB_SANITIZERS), as CMake's sqllogic-sanitize preset gave every
    compile of the sanitized DuckDB.
    """
    return select(
        {
            Label("//engine:release_on_macos_arm64"): macos_arm64,
            Label("//engine:release_on_linux_x86_64"): linux_x86_64,
            Label("//engine:release_on_linux_aarch64"): linux_aarch64,
            Label("//engine:release_on_windows_x86_64"): windows,
            Label("//engine:release_on_windows_aarch64"): windows,
            Label("//engine:sanitize_on_macos_arm64"): macos_arm64 + _DUCKDB_SANITIZERS,
        },
        no_match_error = _NOT_DUCKDB,
    )

def _duckdb_cxx(place):
    """DuckDB's C++ flags with Clang at a place: Release's, PIC, C++17, the profile."""
    return _DUCKDB_RELEASE + _DUCKDB_CXX + _DUCKDB_PIC + _DUCKDB_ARCH[place]

def _duckdb_c(place):
    """DuckDB's C flags with Clang at a place: Release's, PIC, C99, the profile."""
    return _DUCKDB_RELEASE + _DUCKDB_C + _DUCKDB_PIC + _DUCKDB_ARCH[place]

# DuckDB's src/ (@duckdb_python//:duckdb_core, :httplib and
# :loadable_extensions, src/'s own archives) and every unity group, its
# extensions' too (add_library_unity's /bigobj under MSVC), for `copts`.
SQ_DUCKDB_COPTS = _duckdb_flags(
    macos_arm64 = _duckdb_cxx("macos_arm64"),
    linux_x86_64 = _duckdb_cxx("linux_x86_64"),
    linux_aarch64 = _duckdb_cxx("linux_aarch64"),
    windows = _DUCKDB_MSVC,
)

# DuckDB's third-party C++ libraries (zstd, re2, ...), for `copts`: src/'s
# own, one value under two names, as DuckDB's CMake gives both the same
# flags; each library adds SQ_DUCKDB_NO_WARNINGS where its CMakeLists.txt
# turns its warnings off (disable_target_warnings), and SQ_DUCKDB_HIDDEN
# where it hides its symbols.
SQ_DUCKDB_THIRD_PARTY_COPTS = SQ_DUCKDB_COPTS

# DuckDB's third-party C (jemalloc, Linux's alone), for `copts`: Release's,
# PIC, C99 and the profile, its warnings off. No Windows branch: no C of
# DuckDB's is compiled there.
SQ_DUCKDB_C_COPTS = _duckdb_flags(
    macos_arm64 = _duckdb_c("macos_arm64") + ["-w"],
    linux_x86_64 = _duckdb_c("linux_x86_64") + ["-w"],
    linux_aarch64 = _duckdb_c("linux_aarch64") + ["-w"],
    windows = [],
)

# A third-party library's warnings off (disable_target_warnings): -w, MSVC's
# /W0.
SQ_DUCKDB_NO_WARNINGS = sq_by_compiler(
    "DuckDB's third-party warnings off",
    apple = ["-w"],
    llvm = ["-w"],
    msvc = ["/W0"],
)

# A third-party library's symbols hidden (CMAKE_CXX_VISIBILITY_PRESET
# hidden: fsst, mbedtls, re2); nothing under MSVC.
SQ_DUCKDB_HIDDEN = sq_by_compiler(
    "DuckDB's third-party hidden symbols",
    apple = ["-fvisibility=hidden"],
    llvm = ["-fvisibility=hidden"],
    msvc = [],
)

# DuckDB's extensions (core_functions, json, parquet, icu), for `copts`:
# each source an extension's archive compiles itself (build_extension_library
# in extension/extension_build_tools.cmake), its symbols hidden
# (CXX_VISIBILITY_PRESET hidden), no /bigobj: third-party code's flags and
# SQ_DUCKDB_HIDDEN. Its unity groups take SQ_DUCKDB_COPTS (add_library_unity's
# OBJECT libraries: no visibility preset), and icu adds
# SQ_DUCKDB_NO_WARNINGS (NO_WARNINGS).
SQ_DUCKDB_EXTENSION_COPTS = SQ_DUCKDB_THIRD_PARTY_COPTS + SQ_DUCKDB_HIDDEN

# An extension's describe file, C (duckdb_add_extension_describe's
# codegen/link/<name>_describe.c), for `copts`: Release's levels, PIC and the
# profile, no C standard (the extension asks for none) and no C++ flag: the
# visibility preset is C++'s alone. Under MSVC CMake's C flags (no /EHsc),
# Release's levels with DuckDB's sections (CMAKE_C_FLAGS_RELEASE is its C++
# one), the static runtime, the tree's /bigobj and DuckDB's deprecation
# definition (add_definitions reaches C too).
SQ_DUCKDB_DESCRIBE_COPTS = _duckdb_flags(
    macos_arm64 = _DUCKDB_RELEASE + _DUCKDB_PIC + _DUCKDB_ARCH["macos_arm64"],
    linux_x86_64 = _DUCKDB_RELEASE + _DUCKDB_PIC + _DUCKDB_ARCH["linux_x86_64"],
    linux_aarch64 = _DUCKDB_RELEASE + _DUCKDB_PIC + _DUCKDB_ARCH["linux_aarch64"],
    windows = ["/D" + d for d in _MSVC_CMAKE_DEFINES] + _MSVC_RELEASE_BUILD_TYPE + [
        "/Gy",
        "/Gw",
    ] + _MSVC_RUNTIME + _DUCKDB_MSVC_BIGOBJ + ["/D_SILENCE_ALL_MS_EXT_DEPRECATION_WARNINGS=1"],
)

# re2's own (third_party/re2/CMakeLists.txt): C++17 again with GNU and
# Clang; under MSVC its warnings off and UTF-8 sources.
SQ_DUCKDB_RE2_COPTS = sq_by_compiler(
    "re2's own compile options",
    apple = ["-std=c++17"],
    llvm = ["-std=c++17"],
    msvc = [
        "/wd4100",
        "/wd4201",
        "/wd4456",
        "/wd4457",
        "/wd4702",
        "/wd4815",
        "/utf-8",
    ],
)

# DuckDB's definitions on Linux: fdatasync, which its CMakeLists.txt finds in
# unistd.h there (check_cxx_symbol_exists) and gives every compile of the
# tree, C's too (add_definitions), and nowhere else (macOS has none, and
# Windows no unistd.h); and jemalloc, its allocator there alone (DuckDB's
# CMakeLists.txt adds the define to CMAKE_CXX_FLAGS once jemalloc is enabled,
# so to every C++ compile configured after: src/, its third-party libraries
# and the test runner, not its extensions, configured before; the reference
# on Linux arm64, the compile database DuckDB's CMake step wrote there, read
# 2026-12-11 before part 5 removed the step).
_DUCKDB_FDATASYNC = sq_by_place(
    "DuckDB's fdatasync definition",
    macos_arm64 = [],
    linux_x86_64 = ["DUCKDB_HAVE_FDATASYNC=1"],
    linux_aarch64 = ["DUCKDB_HAVE_FDATASYNC=1"],
    windows_x86_64 = [],
    windows_aarch64 = [],
)

_DUCKDB_JEMALLOC = sq_by_place(
    "DuckDB's jemalloc definition",
    macos_arm64 = [],
    linux_x86_64 = ["DUCKDB_ENABLE_JEMALLOC"],
    linux_aarch64 = ["DUCKDB_ENABLE_JEMALLOC"],
    windows_x86_64 = [],
    windows_aarch64 = [],
)

# src/'s definitions on every place: DuckDB's src/CMakeLists.txt's and
# extension_build_tools.cmake's DUCKDB_BUILD_LIBRARY; public for the check of
# DuckDB's lists at a version bump (validation/_duckdb_lists.py).
SQ_DUCKDB_SRC_DEFINES = [
    "DUCKDB",
    "DUCKDB_BUILD_LIBRARY",
    "DUCKDB_MAIN_LIBRARY",
]

# src/'s definitions, for `local_defines`: those, and Linux's.
SQ_DUCKDB_DEFINES = SQ_DUCKDB_SRC_DEFINES + _DUCKDB_FDATASYNC + _DUCKDB_JEMALLOC

# Its third-party C++ libraries', for `local_defines`.
SQ_DUCKDB_THIRD_PARTY_DEFINES = ["DUCKDB_BUILD_LIBRARY"] + _DUCKDB_FDATASYNC + _DUCKDB_JEMALLOC

# Its extensions' C++ (each source of an extension's archive and of its
# unity groups, parquet's third-party sources among them), for
# `local_defines`: no jemalloc.
SQ_DUCKDB_EXTENSION_DEFINES = ["DUCKDB_BUILD_LIBRARY"] + _DUCKDB_FDATASYNC

# Its third-party C's (jemalloc) and its extensions' describe files, for
# `local_defines`: no C++ flag reaches C.
SQ_DUCKDB_C_DEFINES = ["DUCKDB_BUILD_LIBRARY"] + _DUCKDB_FDATASYNC

# re2's own definitions (third_party/re2/CMakeLists.txt's add_definitions):
# RE2_ON_VALGRIND everywhere, and on Windows (its `if(WIN32)`) its windows.h
# and CRT definitions; public, by condition, for the check of DuckDB's lists
# at a version bump (validation/_duckdb_lists.py).
SQ_DUCKDB_RE2_OWN_DEFINES = {
    "": ["RE2_ON_VALGRIND"],
    "WIN32": [
        "UNICODE",
        "_UNICODE",
        "STRICT",
        "NOMINMAX",
        "_CRT_SECURE_NO_WARNINGS",
        "_SCL_SECURE_NO_WARNINGS",
    ],
}

SQ_DUCKDB_RE2_DEFINES = SQ_DUCKDB_RE2_OWN_DEFINES[""] + sq_by_compiler(
    "re2's own definitions",
    apple = [],
    llvm = [],
    msvc = SQ_DUCKDB_RE2_OWN_DEFINES["WIN32"],
)

# DuckDB's SQL test runner (@duckdb_python//:runner_objects and
# :test_helpers, engine/bazel/third_party/duckdb_targets.bzl): unittest.cpp,
# test/sqlite's unity group, test/extension/debug_fs and test/helpers, as
# DuckDB's test/CMakeLists.txt compiles them: third-party code's C++ flags
# (Release's, the sections, C++17, Clang's thread-safety warning, PIC, the
# profile), and unittest.cpp, the program's own source, position-independent
# as a program's (-fPIE: CMake's CMAKE_POSITION_INDEPENDENT_CODE on an
# executable). The reference on macOS is the compile database above. No
# Windows branch: no SQL test runs there, and the runner is not built there
# (decision 1 of part 5's plan).
SQ_DUCKDB_RUNNER_COPTS = _duckdb_flags(
    macos_arm64 = _duckdb_cxx("macos_arm64"),
    linux_x86_64 = _duckdb_cxx("linux_x86_64"),
    linux_aarch64 = _duckdb_cxx("linux_aarch64"),
    windows = [],
)

# The runner's link on Linux: its symbols exported (-rdynamic), as DuckDB's
# test/CMakeLists.txt gives unittest ENABLE_EXPORTS there (glibc's Linux
# alone), so an extension it loads and its crash stack trace find them;
# nothing elsewhere. For //engine/sqllogic:unittest's linkopts and its link
# test.
_EXPORT_SYMBOLS = ["-rdynamic"]

SQ_DUCKDB_RUNNER_LINKOPTS = sq_by_place(
    "the runner's exported symbols",
    linux_aarch64 = _EXPORT_SYMBOLS,
    linux_x86_64 = _EXPORT_SYMBOLS,
    macos_arm64 = [],
    windows_aarch64 = [],
    windows_x86_64 = [],
)

def _duckdb_program(place):
    """DuckDB's C++ flags for a program's own source with Clang at a place: PIE, not PIC."""
    return _DUCKDB_RELEASE + _DUCKDB_CXX + ["-fPIE"] + _DUCKDB_ARCH[place]

SQ_DUCKDB_UNITTEST_COPTS = _duckdb_flags(
    macos_arm64 = _duckdb_program("macos_arm64"),
    linux_x86_64 = _duckdb_program("linux_x86_64"),
    linux_aarch64 = _duckdb_program("linux_aarch64"),
    windows = [],
)

# The runner's definitions every compile of it takes: DuckDB's
# DUCKDB_BUILD_LIBRARY (DuckDB's CMakeLists.txt gives it every target of its
# tree, the tests' too) and on Linux fdatasync's and jemalloc's, which
# DuckDB adds to CMAKE_CXX_FLAGS, so to every C++ compile after; each part adds the folders its
# CMakeLists.txt defines (duckdb_targets.bzl, sq_duckdb_runner).
SQ_DUCKDB_RUNNER_DEFINES = ["DUCKDB_BUILD_LIBRARY"] + _DUCKDB_FDATASYNC + _DUCKDB_JEMALLOC

# duckdb-python's binding objects (its 41 sources, src/**/CMakeLists.txt's
# eleven OBJECT libraries, compiled a source a unit, as CMake compiles them:
# none is a unity group) and the nanobind they link
# (@duckdb_python//:duckdb_python_objects, :nanobind), each with what its
# CMake gives it in Release, built where DuckDB is (release, sanitize on
# macOS). duckdb-python's CMakeLists.txt gives its objects C++17, PIC,
# Release's levels and DuckDB's architecture profile
# (DUCKDB_PY_ARCHITECTURE_FLAGS), and nanobind's static library gives them on
# Linux its sections (a PUBLIC option of nanobind_build_library); nanobind's
# own add its symbols hidden (nanobind_set_visibility), type punning
# (-fno-strict-aliasing), no stack protector (nanobind_disable_stack_protector,
# Release) and on Linux x86-64 the TLSDESC model (-mtls-dialect=gnu2, which
# its probe finds there alone). The lines are the reference's, the compile
# database DuckDB's CMake step wrote at each place (read 2026-12-11 on macOS,
# Linux arm64 and Windows arm64, before part 5 removed the step); Linux
# x86-64's are written from the two
# CMake files, as no machine here builds it.
_NANOBIND_SECTIONS = [
    "-ffunction-sections",
    "-fdata-sections",
]

def _duckdb_python(place):
    """duckdb-python's flags with Clang at a place."""
    return _RELEASE_BUILD_TYPE + ["-std=c++17"] + _DUCKDB_PIC + _DUCKDB_ARCH[place]

def _nanobind(place, linux = [], tls = []):
    """nanobind's flags with Clang at a place: duckdb-python's, its own after."""
    return _RELEASE_BUILD_TYPE + ["-std=c++17"] + _DUCKDB_PIC + [
        "-fvisibility=hidden",
    ] + linux + ["-fno-strict-aliasing"] + tls + _DUCKDB_ARCH[place] + ["-fno-stack-protector"]

# MSVC's: CMake's own flags, Release's levels, the static C runtime
# (duckdb-python's CMAKE_MSVC_RUNTIME_LIBRARY), C++17 and duckdb-python's
# /bigobj (add_compile_options); its objects add the warnings
# _duckdb_dependencies turns off for whatever links it
# (cmake/duckdb_loader.cmake: the five /wd, the CRT's deprecation warnings,
# UTF-8 sources).
_DUCKDB_PYTHON_MSVC = _MSVC_CMAKE_FLAGS + _MSVC_RELEASE_BUILD_TYPE + _MSVC_RUNTIME + ["-std:c++17", "/bigobj"]

SQ_DUCKDB_PYTHON_COPTS = _duckdb_flags(
    macos_arm64 = _duckdb_python("macos_arm64"),
    linux_x86_64 = _duckdb_python("linux_x86_64") + _NANOBIND_SECTIONS,
    linux_aarch64 = _duckdb_python("linux_aarch64") + _NANOBIND_SECTIONS,
    windows = _DUCKDB_PYTHON_MSVC + [
        "/wd4244",
        "/wd4267",
        "/wd4200",
        "/wd26451",
        "/wd26495",
        "/D_CRT_SECURE_NO_WARNINGS",
        "/utf-8",
    ],
)

SQ_DUCKDB_NANOBIND_COPTS = _duckdb_flags(
    macos_arm64 = _nanobind("macos_arm64"),
    linux_x86_64 = _nanobind("linux_x86_64", linux = _NANOBIND_SECTIONS, tls = ["-mtls-dialect=gnu2"]),
    linux_aarch64 = _nanobind("linux_aarch64", linux = _NANOBIND_SECTIONS),
    # nanobind's /GS- (no stack protector) beside duckdb-python's.
    windows = _DUCKDB_PYTHON_MSVC + ["/GS-"],
)

# The Python stable ABI of 3.12, which nanobind's abi3 library gives
# whatever links it (PUBLIC): the objects and nanobind alike.
_STABLE_ABI = "Py_LIMITED_API=0x030C0000"

# Under MSVC no `#pragma comment(lib, ...)` of Python's headers: CMake's
# Python::SABIModule, which both link, gives Py_NO_LINK_LIB, and the
# module's link names python3.lib itself (engine/bazel/python, the stable
# ABI's library).
_NO_LINK_LIB = sq_by_compiler(
    "Python's library left to the link",
    apple = [],
    llvm = [],
    msvc = ["Py_NO_LINK_LIB"],
)

# duckdb-python's objects, for `local_defines`: _duckdb_dependencies'
# DUCKDB_STATIC_BUILD and NB_DOMAIN, and the stable ABI.
SQ_DUCKDB_PYTHON_DEFINES = [
    "DUCKDB_STATIC_BUILD",
    "NB_DOMAIN=duckdb",
    _STABLE_ABI,
] + _NO_LINK_LIB

# nanobind's own, for `local_defines`: NB_BUILD, its short assertions in
# Release (NB_COMPACT_ASSERTIONS), the stable ABI; under MSVC Python's
# library left to the link and _CRT_SECURE_NO_WARNINGS too.
SQ_DUCKDB_NANOBIND_DEFINES = [
    "NB_BUILD",
    "NB_COMPACT_ASSERTIONS",
    _STABLE_ABI,
] + _NO_LINK_LIB + sq_by_compiler(
    "nanobind's definitions",
    apple = [],
    llvm = [],
    msvc = ["_CRT_SECURE_NO_WARNINGS"],
)
