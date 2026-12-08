"""The locked LLVM as a C++ toolchain's tools (docs/specs/bazel.md, §6.2): the
macro the repository @sq_locked_llvm calls (repos.bzl), with what it found of
this machine. It writes the tools and class (a) of §6.2, what finds the SDK and
the standard library, as engine/cmake/toolchain-llvm.cmake does; the toolchain
itself is //engine/bazel/toolchain:locked_llvm.
"""

load("@rules_cc//cc/toolchains:args.bzl", "cc_args")
load("@rules_cc//cc/toolchains:args_list.bzl", "cc_args_list")
load("@rules_cc//cc/toolchains:feature.bzl", "cc_feature")
load("@rules_cc//cc/toolchains:tool.bzl", "cc_tool")
load("@rules_cc//cc/toolchains:tool_map.bzl", "cc_tool_map")

# Every tool's input: a changed tool's identity reruns every action of it.
_IDENTITY = "@sq_tools_identity//:identity"

def sq_llvm_tools(libcxx, includes, sdk = None):
    """Declare the locked LLVM's tools, and what they compile and link against.

    Args:
        libcxx: The folder of the standard library the program loads.
        includes: The folders of the compiler's built-in headers, allowed to
            Bazel's check of what a compile includes.
        sdk: On macOS, the SDK's folder, as `xcrun --show-sdk-path` names it.
    """
    for tool in ["clang", "clang++", "archiver"]:
        cc_tool(
            name = tool,
            src = "bin/" + tool,
            data = [_IDENTITY],
            visibility = ["//visibility:private"],
        )

    # The toolchain's own module, the system's headers (repos.bzl); the
    # wrapped clang++, which probe:conda_config_test runs.
    native.exports_files([
        "bin/clang++",
        "module.modulemap",
    ])

    # The locked readers, for the tests that read a binary (llvm-objdump a
    # Mach-O program's libraries, hook_loaded_test): one file each,
    # for $(rootpath), the tools' identity in its runfiles, so a moved tool
    # reruns them.
    # llvm-symbolizer is AddressSanitizer's symbolizer under this compiler
    # (//engine/bazel/toolchain:symbolizer); llvm-cov and llvm-profdata read
    # the coverage flavour's profiles (//engine:coverage_test).
    for name in ["cov", "nm", "objdump", "profdata", "readelf", "symbolizer"]:
        native.filegroup(
            name = name,
            srcs = ["bin/llvm-" + name],
            data = [_IDENTITY],
            visibility = ["//visibility:public"],
        )

    # The checks' tools of the same LLVM (repos.bzl): clang-tidy and
    # clang-format, each a link to the lock's, the tools' identity in its
    # runfiles, so a moved tool reruns every check of it.
    for name in ["clang-tidy", "clang-format"]:
        native.filegroup(
            name = name,
            srcs = ["bin/" + name],
            data = [_IDENTITY],
            visibility = ["//visibility:public"],
        )

    cc_tool_map(
        name = "tools",
        tools = {
            "@rules_cc//cc/toolchains/actions:assembly_actions": ":clang",
            "@rules_cc//cc/toolchains/actions:c_compile": ":clang",
            "@rules_cc//cc/toolchains/actions:cpp_compile_actions": ":clang++",
            "@rules_cc//cc/toolchains/actions:link_actions": ":clang++",
            "@rules_cc//cc/toolchains/actions:ar_actions": ":archiver",
        },
        visibility = ["//visibility:public"],
    )

    if sdk:
        # (a) The SDK, Apple's system root: without it this clang finds no
        # system headers.
        cc_args(
            name = "sdk",
            actions = [
                "@rules_cc//cc/toolchains/actions:compile_actions",
                "@rules_cc//cc/toolchains/actions:link_actions",
            ],
            args = ["-isysroot", sdk],
            # This clang adds xcode-select's SDK after -isysroot unless
            # SDKROOT names one: on GitHub's xcode-27, whose default Xcode is
            # another, it read Xcode 27.1's headers (run 47975340640).
            env = {"SDKROOT": sdk},
            allowlist_absolute_include_directories = includes,
            visibility = ["//visibility:private"],
        )

        # (a) LLVM's own libc++, the library its headers are from, not the
        # system's; it finds its libc++abi and libunwind through its own
        # rpaths. Its run path is the feature below.
        cc_args(
            name = "standard_library",
            actions = ["@rules_cc//cc/toolchains/actions:link_actions"],
            args = ["-L" + libcxx],
            visibility = ["//visibility:private"],
        )
    else:
        # (a) The compiler's built-in headers, allowed to Bazel's check.
        cc_args(
            name = "sdk",
            actions = ["@rules_cc//cc/toolchains/actions:compile_actions"],
            args = [],
            allowlist_absolute_include_directories = includes,
            visibility = ["//visibility:private"],
        )

        # (a) The lock's libstdc++, which Clang takes by itself; glibc 2.28
        # keeps threads in a library of their own. Its run path is the
        # feature below.
        cc_args(
            name = "standard_library",
            actions = ["@rules_cc//cc/toolchains/actions:link_actions"],
            args = ["-pthread"],
            visibility = ["//visibility:private"],
        )

    # (a) Where a program finds the standard library when it runs: the
    # locked environment's folder. A feature, on by default, so a link that
    # loads no standard library from it turns it off: the module, which
    # holds libstdc++ inside it on Linux and must name no folder of this
    # checkout (engine/bazel/module.bzl; engine/cmake/toolchain-llvm.cmake
    # gives a module's link -pthread alone).
    cc_args(
        name = "standard_library_run_path_args",
        actions = ["@rules_cc//cc/toolchains/actions:link_actions"],
        args = ["-Wl,-rpath," + libcxx],
        visibility = ["//visibility:private"],
    )

    cc_feature(
        name = "standard_library_run_path",
        args = [":standard_library_run_path_args"],
        feature_name = "sq_standard_library_run_path",
        visibility = ["//visibility:public"],
    )

    cc_args_list(
        name = "system",
        args = [":sdk", ":standard_library"],
        visibility = ["//visibility:public"],
    )
