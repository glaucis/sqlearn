"""Xcode's clang as a C++ toolchain's tools (docs/specs/bazel.md, §6.2): the
macro the repository @sq_apple_clang calls (repos.bzl), with what it found of
this machine. It writes the tools and class (a) of §6.2, what finds the SDK;
the toolchain itself is //engine/bazel/toolchain:apple_clang.
"""

load("@rules_cc//cc/toolchains:args.bzl", "cc_args")
load("@rules_cc//cc/toolchains:tool.bzl", "cc_tool")
load("@rules_cc//cc/toolchains:tool_map.bzl", "cc_tool_map")

# Every tool's input: a changed tool's identity reruns every action of it.
_IDENTITY = "@sq_tools_identity//:identity"

def sq_apple_tools(sdk, includes):
    """Declare Xcode's tools, and the SDK they compile and link against.

    Args:
        sdk: The SDK's folder, as `xcrun --show-sdk-path` names it.
        includes: The folders of the compiler's built-in headers, allowed to
            Bazel's check of what a compile includes.
    """
    for tool in ["clang", "clang++", "libtool"]:
        cc_tool(
            name = tool,
            src = "bin/" + tool,
            data = [_IDENTITY],
            visibility = ["//visibility:private"],
        )

    # The toolchain's own module, the system's headers (repos.bzl).
    native.exports_files(["module.modulemap"])

    # AddressSanitizer's symbolizer under this compiler, Xcode's atos, which
    # reads the .dSYM beside a program (//engine/bazel/toolchain:symbolizer);
    # the tools' identity in its runfiles, so a moved Xcode reruns its tests.
    native.filegroup(
        name = "symbolizer",
        srcs = ["bin/atos"],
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
            "@rules_cc//cc/toolchains/actions:ar_actions": ":libtool",
        },
        visibility = ["//visibility:public"],
    )

    # (a) The SDK: its headers and libraries, and Bazel's check told that
    # the compiler's own headers are its.
    cc_args(
        name = "system",
        actions = [
            "@rules_cc//cc/toolchains/actions:compile_actions",
            "@rules_cc//cc/toolchains/actions:link_actions",
        ],
        args = ["-isysroot", sdk],
        # SDKROOT names the same SDK, so no compiler takes xcode-select's.
        # Both are written from the one `sdk` argument, so they cannot
        # drift; no test reads the toolchain's environment (an analysis
        # test sees none of it). The proof is the runner's locked-LLVM rows:
        # run 47975340640 failed without it, 48003262894 passed with it.
        env = {"SDKROOT": sdk},
        allowlist_absolute_include_directories = includes,
        visibility = ["//visibility:public"],
    )
