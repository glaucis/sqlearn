# cpptrace 1.0.4 from engine/third_party/cpptrace, at the commit
# engine/cmake/pins.cmake names (SQ_CPPTRACE_COMMIT), with the back-ends
# engine/cmake/cpptrace.cmake chooses: symbols through libdl (dladdr), and
# unwinding through the system's libunwind on macOS, the one back-end it
# makes signal-safe, or libgcc's unwinder elsewhere; on Windows symbols
# through dbghelp and the stack through the Windows API (lines 22-30).
# Never libdwarf (LGPL-2.1, ADR 0066) or zstd: neither is in the submodule,
# and no source of theirs is named here. Its own BUILD.bazel, which this
# file stands in for, compiles libdwarf from the registry.

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@sqlearn//engine/bazel:flags.bzl", "SQ_THIRD_PARTY_COPTS")
load("@sqlearn//engine/bazel:platforms.bzl", "SQ_LIBDL_LINK", "sq_by_compiler", "sq_by_place")

# Its CMakeLists.txt's own options (lines 182-192): hidden symbols,
# position-independent code and its warnings on Clang; /W4 and the
# standard's rules under MSVC (run 47638261902's lines). No language
# standard (it asks for C++11, which the compiler's default gives).
_CLANG_COPTS = [
    "-fPIC",
    "-fvisibility=hidden",
    "-fvisibility-inlines-hidden",
    "-Wall",
    "-Wextra",
    "-Werror=return-type",
    "-Wundef",
]

# What its CMakeLists.txt defines for its own compiles, as configured by
# engine/cmake/cpptrace.cmake and its probes: on macOS read from
# engine/build/dev's compile_commands.json; on Linux (glibc 2.28: no
# _dl_find_object, so dladdr1) from its Autoconfig.cmake, unrun here; on
# Windows from today's presets' lines on both runners (run 47638261902).
_CLANG_DEFINES = [
    "CPPTRACE_DEMANGLE_WITH_CXXABI",
    "CPPTRACE_GET_SYMBOLS_WITH_LIBDL",
    "CPPTRACE_HAS_CXX_EXCEPTION_TYPE",
    "HAS_ATTRIBUTE_PACKED",
    "NOMINMAX",
]

_LINUX_DEFINES = _CLANG_DEFINES + [
    "CPPTRACE_HAS_DLADDR1",
    "CPPTRACE_UNWIND_WITH_UNWIND",
]

_WINDOWS_DEFINES = [
    "CPPTRACE_DEMANGLE_WITH_WINAPI",
    "CPPTRACE_GET_SYMBOLS_WITH_DBGHELP",
    "CPPTRACE_UNWIND_WITH_WINAPI",
    "NOMINMAX",
]

# What a program linking it links: libdl on Linux, dbghelp on Windows
# (its CMakeLists.txt, as run 47638261902's test_crash links it).
_WINDOWS_LINK = ["dbghelp.lib"]

package(default_visibility = ["//visibility:public"])

# Its licence, which THIRD_PARTY.md's row links and the licence check reads
# (tests/validation/BUILD.bazel).
filegroup(
    name = "licences",
    srcs = ["LICENSE"],
)

# cpptrace/version.hpp as its CMakeLists.txt writes it from
# cmake/in/version-hpp.in, for its project(VERSION 1.0.4).
genrule(
    name = "version_header",
    srcs = ["cmake/in/version-hpp.in"],
    outs = ["generated/cpptrace/version.hpp"],
    cmd = " ".join([
        "sed",
        "-e 's|@CPPTRACE_VERSION_MAJOR@|1|'",
        "-e 's|@CPPTRACE_VERSION_MINOR@|0|'",
        "-e 's|@CPPTRACE_VERSION_PATCH@|4|'",
        "$< > $@",
    ]),
)

# Its src/ folder, on its own compiles' include path alone (CMake's PRIVATE
# directory).
cc_library(
    name = "private_headers",
    hdrs = glob(["src/**/*.hpp"]),
    includes = ["src"],
    visibility = ["//visibility:private"],
)

# Every source its CMakeLists.txt lists, in its order; each back-end's file
# compiles to nothing unless its definition below is set.
_SOURCES = [
    "src/binary/elf.cpp",
    "src/binary/mach-o.cpp",
    "src/binary/module_base.cpp",
    "src/binary/object.cpp",
    "src/binary/pe.cpp",
    "src/binary/safe_dl.cpp",
    "src/cpptrace.cpp",
    "src/ctrace.cpp",
    "src/exceptions.cpp",
    "src/from_current.cpp",
    "src/formatting.cpp",
    "src/logging.cpp",
    "src/options.cpp",
    "src/utils.cpp",
    "src/prune_symbol.cpp",
    "src/demangle/demangle_with_cxxabi.cpp",
    "src/demangle/demangle_with_nothing.cpp",
    "src/demangle/demangle_with_winapi.cpp",
    "src/jit/jit_objects.cpp",
    "src/snippets/snippet.cpp",
    "src/symbols/dwarf/debug_map_resolver.cpp",
    "src/symbols/dwarf/dwarf_options.cpp",
    "src/symbols/dwarf/dwarf_resolver.cpp",
    "src/symbols/symbols_core.cpp",
    "src/symbols/symbols_with_addr2line.cpp",
    "src/symbols/symbols_with_dbghelp.cpp",
    "src/symbols/symbols_with_dl.cpp",
    "src/symbols/symbols_with_libbacktrace.cpp",
    "src/symbols/symbols_with_libdwarf.cpp",
    "src/symbols/symbols_with_nothing.cpp",
    "src/unwind/unwind_with_dbghelp.cpp",
    "src/unwind/unwind_with_execinfo.cpp",
    "src/unwind/unwind_with_libunwind.cpp",
    "src/unwind/unwind_with_nothing.cpp",
    "src/unwind/unwind_with_unwind.cpp",
    "src/unwind/unwind_with_winapi.cpp",
    "src/utils/io/file.cpp",
    "src/utils/io/memory_file_view.cpp",
    "src/utils/error.cpp",
    "src/utils/microfmt.cpp",
    "src/utils/replace_all.cpp",
    "src/utils/string_view.cpp",
    "src/utils/utils.cpp",
    "src/platform/dbghelp_utils.cpp",
    "src/platform/memory_mapping.cpp",
]

cc_library(
    name = "cpptrace",
    srcs = _SOURCES,
    hdrs = glob([
        "include/**/*.hpp",
        "include/**/*.h",
    ]) + [":version_header"],
    copts = SQ_THIRD_PARTY_COPTS + sq_by_compiler(
        "cpptrace's own compile options",
        apple = _CLANG_COPTS,
        llvm = _CLANG_COPTS,
        msvc = [
            "/W4",
            "/permissive-",
        ],
    ) + select({
        # TypeSanitizer is experimental, and it finds strict aliasing broken
        # inside cpptrace's own string_view (src/utils/string_view.hpp),
        # third-party code and not ours to fix: tysan builds cpptrace without
        # it, after the flavour's -fsanitize=type, and our code, which calls
        # it, stays instrumented (engine/cmake/cpptrace.cmake, lines 54-59).
        "@sqlearn//engine:flavor_tysan": ["-fno-sanitize=type"],
        "//conditions:default": [],
    }),
    defines = ["CPPTRACE_STATIC_DEFINE"],
    implementation_deps = [":private_headers"],
    includes = [
        "generated",
        "include",
    ],
    linkopts = SQ_LIBDL_LINK + sq_by_place(
        "cpptrace's dbghelp",
        linux_aarch64 = [],
        linux_x86_64 = [],
        macos_arm64 = [],
        windows_aarch64 = _WINDOWS_LINK,
        windows_x86_64 = _WINDOWS_LINK,
    ),
    linkstatic = True,
    local_defines = sq_by_place(
        "cpptrace's back-ends",
        linux_aarch64 = _LINUX_DEFINES,
        linux_x86_64 = _LINUX_DEFINES,
        macos_arm64 = _CLANG_DEFINES + [
            "CPPTRACE_HAS_MACH_VM",
            "CPPTRACE_UNWIND_WITH_LIBUNWIND",
            "UNW_LOCAL_ONLY",
        ],
        windows_aarch64 = _WINDOWS_DEFINES,
        windows_x86_64 = _WINDOWS_DEFINES,
    ),
)
