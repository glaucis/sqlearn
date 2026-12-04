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

# A compile's, on every system.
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

# A link's, on every system.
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
# (engine/cmake/toolchain-llvm.cmake): a link's alone.
_LINK_LLVM_ON_MACOS = [
    "-L*/tools/.pixi/envs/default/lib",
    "-Wl,-rpath,*/tools/.pixi/envs/default/lib",
]

# (a) The lock's libstdc++, loaded from the locked environment; glibc 2.28
# keeps threads in a library of their own: a link's alone.
_LINK_LINUX = [
    "-pthread",
    "-Wl,-rpath,*/tools/.pixi/envs/default/lib",
]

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

# (b) The arguments of the features our own packages turn on
# (package(features = ...)), which the toolchain defines
# (engine/bazel/toolchain/BUILD.bazel): parse_headers compiles a header
# alone with no object; layering_check names the target's module and its
# dependencies' module maps, and refuses an include outside them. A
# compile's alone.
FEATURES = [
    "-xc++-header",
    "-fsyntax-only",
    "-Xclang",
    "-fmodule-map-file=*",
    "-fmodule-name=*",
    "-fmodules-strict-decluse",
]

def _by_place(macos = [], linux = [], llvm_on_macos = []):
    """Return a list for macOS, another for Linux, and LLVM's on macOS added."""
    return select({
        "@platforms//os:macos": macos,
        "//conditions:default": linux,
    }) + select({
        Label("//engine/bazel/platforms:llvm_on_macos"): llvm_on_macos,
        "//conditions:default": [],
    })

# A compile's.
COMPILE_ALLOWED = _COMPILE + _by_place(macos = _SDK)

# A library's archive's.
ARCHIVE_ALLOWED = _by_place(macos = _ARCHIVE_MACOS, linux = _ARCHIVE_LINUX)

# A program's link's.
LINK_ALLOWED = _LINK + _by_place(
    macos = _LINK_MACOS,
    linux = _LINK_LINUX,
    llvm_on_macos = _LINK_LLVM_ON_MACOS,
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
# a tool has no debug information, and is stripped.
EXEC_COMPILE_EXTRA = ["-g0"]
EXEC_LINK_EXTRA = ["-Wl,-S"]

# The compilers of ours, the first element of a compile's and a link's line:
# the toolchains' repositories (engine/bazel/toolchain/repos.bzl), Apple
# clang's and the locked LLVM's. A line run by any other is another
# toolchain's.
TOOLS = [
    "external/+sq_apple_clang+sq_apple_clang/bin/*",
    "external/+sq_locked_llvm+sq_locked_llvm/bin/*",
]
