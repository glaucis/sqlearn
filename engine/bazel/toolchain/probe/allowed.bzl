"""The probe's allow-lists (docs/specs/bazel.md, §6.2): what a toolchain of
ours may put on a compile, an archive and a link line, one list a mnemonic,
so an argument allowed on one (the archiver's `-D` or `-static`) is not
allowed on another. Each entry is one of §6.2's three classes, named beside
it. The paths of an action's own inputs and outputs (the source, the
object, the dependency file, the program) are allowed by sq_args_test
itself, class (b).

Read by the probe's tests (BUILD.bazel) and by the test of a real group's
lines (//engine/src/core:core_args_test), which allows these and the flags
of engine/bazel/flags.bzl alone.
"""

load("//engine/bazel:platforms.bzl", "sq_by_place")

# A compile's, on macOS and Linux (Clang's spelling).
_COMPILE = [
    # (b) Bazel's own arguments for inputs, outputs and include paths.
    "-c",
    "-o *",
    "-MD",
    "-MF *",
    "-I *",
    "-I*",
    "-iquote *",
    "-isystem *",
    # (c) The settings that make a build's bytes repeatable.
    "-frandom-seed=*",
    "-ffile-prefix-map=__BAZEL_EXECUTION_ROOT__=.",
    "-no-canonical-prefixes",
]

# A link's, on macOS and Linux.
_LINK = [
    # (b) Bazel's own argument for the program.
    "-o *",
    # (c) The setting that makes a build's bytes repeatable.
    "-no-canonical-prefixes",
]

# (a) What finds the SDK on macOS, on a compile and a link alike: its
# folder, from xcrun, and the oldest macOS the program runs on (ADR 0062).
_SDK = [
    "-isysroot *",
    "-mmacosx-version-min=27.0",
]

_LINK_MACOS = _SDK + [
    # (c) The link's debug map names objects relative to the execution root.
    "-Wl,-oso_prefix,__BAZEL_EXECUTION_ROOT__/",
]

# (a) LLVM's own libc++, found and loaded from the locked environment
# (engine/cmake/toolchain-llvm.cmake): a link's alone. Its run path is the
# toolchain's feature sq_standard_library_run_path (llvm.bzl), below.
_LINK_LLVM_ON_MACOS = ["-L*/tools/.pixi/envs/default/lib"]

# (a) Glibc 2.28 keeps threads in a library of their own: a link's alone.
_LINK_LINUX = ["-pthread"]

# (a) Where a program finds the locked environment's standard library when it
# runs (libc++ on macOS, libstdc++ on Linux): a link's alone, on every link
# of the locked LLVM that does not turn the feature off.
_RUN_PATH = ["-Wl,-rpath,*/tools/.pixi/envs/default/lib"]

# (b) Bazel's own arguments for a library's archive (rules_cc's
# archiver_flags): Apple's libtool and llvm-libtool-darwin make a static
# archive with deterministic member names (-D) and no warning for an object
# of no symbols; llvm-ar on Linux replaces, creates, indexes and is
# deterministic (rcsD).
_ARCHIVE_MACOS = [
    "-D",
    "-no_warning_for_no_symbols",
    "-static",
    "-o *",
]

_ARCHIVE_LINUX = ["rcsD"]

# Clang's module maps: the layering check's arguments.
_MODULE_MAPS = [
    "-Xclang",
    "-fmodule-map-file=*",
    "-fmodule-name=*",
    "-fmodules-strict-decluse",
]

# MSVC's on Windows (engine/bazel/toolchain/msvc.bzl; part 8a's ruling 4),
# each list the whole line: no legacy feature of rules_cc reaches cl, link or
# lib, so GCC's spelling (-c, -o, -I, -MD) is refused there as any stray is.
# (b) Bazel's own arguments: no banner, the source compiled alone, the object
# written, the include folders (the external ones with their warnings off),
# what each compile includes as cl prints it; (c) /Brepro, the setting that
# makes MSVC's bytes repeatable.
_COMPILE_MSVC = [
    "/nologo",
    "/Brepro",
    "/c",
    "/Fo*",
    "/I*",
    "/external:W0",
    "/external:I*",
    "/showIncludes",
]

# (b) What lib writes; (c) /Brepro.
_ARCHIVE_MSVC = [
    "/nologo",
    "/Brepro",
    "/OUT:*",
]

# (b) What link writes; (c) /Brepro.
_LINK_MSVC = [
    "/nologo",
    "/Brepro",
    "/OUT:*",
]

def _by_place(macos = [], linux = [], llvm_on_macos = [], windows = []):
    """Return a list for macOS, another for Linux, another for Windows, and LLVM's on macOS added."""
    return sq_by_place(
        "the probe's allowed flags",
        macos_arm64 = macos,
        linux_x86_64 = linux,
        linux_aarch64 = linux,
        windows_x86_64 = windows,
        windows_aarch64 = windows,
    ) + select({
        Label("//engine/bazel/platforms:llvm_on_macos"): llvm_on_macos,
        "//conditions:default": [],
    })

# (b) The arguments of the features our own packages turn on
# (package(features = ...)), which the toolchain defines
# (engine/bazel/toolchain/BUILD.bazel): parse_headers compiles a header
# alone with no object; layering_check names the target's module and its
# dependencies' module maps, and refuses an include outside them. A
# compile's alone.
FEATURES = _by_place(
    macos = [
        "-xc++-header",
        "-fsyntax-only",
    ] + _MODULE_MAPS,
    linux = [
        "-xc++-header",
        "-fsyntax-only",
    ] + _MODULE_MAPS,
    # MSVC's compile of a header alone, as C++; no layering_check, which is
    # Clang's module maps (ruling 15), so no module-map argument.
    windows = ["/TP"],
)

# The layering check's arguments alone, the Clang toolchains' (the probe's
# layering_args_test): none on Windows, where a target that asks for the
# feature gets nothing.
LAYERING = _by_place(macos = _MODULE_MAPS, linux = _MODULE_MAPS)

# A compile's.
COMPILE_ALLOWED = _by_place(macos = _COMPILE + _SDK, linux = _COMPILE, windows = _COMPILE_MSVC)

# A library's archive's.
ARCHIVE_ALLOWED = _by_place(macos = _ARCHIVE_MACOS, linux = _ARCHIVE_LINUX, windows = _ARCHIVE_MSVC)

# A program's link's.
LINK_ALLOWED = _by_place(
    macos = _LINK + _LINK_MACOS,
    linux = _LINK + _LINK_LINUX + _RUN_PATH,
    llvm_on_macos = _LINK_LLVM_ON_MACOS + _RUN_PATH,
    windows = _LINK_MSVC,
)

# The link's of a binary that loads no standard library from the locked
# environment and so turns its run path off (the module, which holds
# libstdc++ inside it on Linux, engine/bazel/module.bzl): LINK_ALLOWED
# without the run path, so a link that carries one again fails.
LINK_ALLOWED_WITHOUT_RUN_PATH = _by_place(
    macos = _LINK + _LINK_MACOS,
    linux = _LINK + _LINK_LINUX,
    llvm_on_macos = _LINK_LLVM_ON_MACOS,
    windows = _LINK_MSVC,
)

# The exec configuration's alone, where a target is built as a tool another
# action runs (//engine/bazel/toolchain/probe:exec_args_test), and nothing
# else's: a compile or link in the target configuration still refuses both.
# Bazel puts them there itself, and no flag of ours takes them away: that
# configuration has `copt` and `cxxopt` [-g0] and `strip` always (Bazel
# 9.3.3, `bazel config` on darwin_arm64-opt-exec; .bazelrc's --strip=never
# does not reach it), so rules_cc's compile_flags give -g0 twice and its
# strip_flags once more, and its strip_debug_symbols give -Wl,-S. Neither is
# an optimisation, warning, hardening, language-standard or sanitizer flag:
# a tool has no debug information, and is stripped. None on Windows, where
# MSVC's toolchain offers no strip (no_stripping) and cl would read -g0 as
# an unknown option: there the exec line is the target's.
EXEC_COMPILE_EXTRA = _by_place(macos = ["-g0"], linux = ["-g0"])
EXEC_LINK_EXTRA = _by_place(macos = ["-Wl,-S"], linux = ["-Wl,-S"])

# The compilers of ours, the first element of a compile's and a link's line:
# the toolchains' repositories (engine/bazel/toolchain/repos.bzl), Apple
# clang's, the locked LLVM's and MSVC's. A line run by any other is another
# toolchain's.
TOOLS = [
    "external/+sq_apple_clang+sq_apple_clang/bin/*",
    "external/+sq_locked_llvm+sq_locked_llvm/bin/*",
    "external/+sq_msvc+sq_msvc/bin/*",
]
