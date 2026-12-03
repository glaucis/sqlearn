"""The probe's allow-list (docs/specs/bazel.md, §6.2): what a toolchain of
ours may put on a compile, archive or link line, each entry one of §6.2's
three classes, named beside it. The paths of an action's own inputs and
outputs (the source, the object, the dependency file, the program) are
allowed by sq_args_test itself, class (b).

Read by the probe's tests (BUILD.bazel) and by the test of a real group's
lines (//engine/src/core:core_args_test), which allows these and the flags
of engine/bazel/flags.bzl alone.
"""

_EVERYWHERE = [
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

_MACOS = [
    # (a) What finds the SDK: its folder, from xcrun, and the oldest macOS
    # the program runs on (ADR 0062).
    "-isysroot *",
    "-mmacosx-version-min=27.0",
    # (c) The link's debug map names objects relative to the execution root.
    "-Wl,-oso_prefix,__BAZEL_EXECUTION_ROOT__/",
]

_LLVM_ON_MACOS = [
    # (a) LLVM's own libc++, found and loaded from the locked environment
    # (engine/cmake/toolchain-llvm.cmake).
    "-L*/tools/.pixi/envs/default/lib",
    "-Wl,-rpath,*/tools/.pixi/envs/default/lib",
]

_LLVM_ON_LINUX = [
    # (a) The lock's libstdc++, loaded from the locked environment; glibc
    # 2.28 keeps threads in a library of their own.
    "-pthread",
    "-Wl,-rpath,*/tools/.pixi/envs/default/lib",
]

# (b) Bazel's own arguments for a library's archive (rules_cc's
# archiver_flags): Apple's libtool and llvm-libtool-darwin make a static
# archive with deterministic member names (-D) and no warning for an object
# of no symbols; llvm-ar on Linux replaces, creates, indexes and is
# deterministic (rcsD). Held on the archive alone, not on a compile or link.
_ARCHIVE_MACOS = [
    "-D",
    "-no_warning_for_no_symbols",
    "-static",
]

_ARCHIVE_LINUX = ["rcsD"]

# (b) The arguments of the features our own packages turn on
# (package(features = ...)), which the toolchain defines
# (engine/bazel/toolchain/BUILD.bazel): parse_headers compiles a header
# alone with no object; layering_check names the target's module and its
# dependencies' module maps, and refuses an include outside them.
FEATURES = [
    "-xc++-header",
    "-fsyntax-only",
    "-Xclang",
    "-fmodule-map-file=*",
    "-fmodule-name=*",
    "-fmodules-strict-decluse",
]

def _by_place(macos, linux):
    return _EVERYWHERE + select({
        "@platforms//os:macos": _MACOS + macos,
        "//conditions:default": _LLVM_ON_LINUX + linux,
    }) + select({
        Label(":llvm_on_macos"): _LLVM_ON_MACOS,
        "//conditions:default": [],
    })

# A compile's and a link's.
ALLOWED = _by_place([], [])

# A compile's, a link's and a library's archive.
ALLOWED_WITH_ARCHIVE = _by_place(_ARCHIVE_MACOS, _ARCHIVE_LINUX)
