"""sq_no_other_toolchain_test: an analysis test that no other module's C++
toolchain stands in for ours (docs/specs/bazel.md, §6.2).

rules_cc (a toolchain it detects, on Windows MSVC's with flags of its own)
and apple_support (through rules_apple) each register a C++ toolchain with
flags of its own. Ours are registered for macOS on Apple silicon, for Linux,
and for Windows on x86-64 and arm64 alone, so on any other platform Bazel
would take theirs without a word. The test asks for a C++ toolchain,
optional, on a platform none of ours is registered for, and fails when one
is found: macOS on Intel, or with `windows`, Windows on 32-bit x86.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")

_CC = "@bazel_tools//tools/cpp:toolchain_type"

_ResolvedInfo = provider(
    doc = "The C++ toolchain resolution found, or None.",
    fields = {"toolchain": "The resolved toolchain's ToolchainInfo, or None."},
)

def _resolved_impl(ctx):
    return [_ResolvedInfo(toolchain = ctx.toolchains[_CC])]

_resolved = rule(
    implementation = _resolved_impl,
    toolchains = [config_common.toolchain_type(_CC, mandatory = False)],
    doc = "What C++ toolchain this target's platform resolves to, if any.",
)

def _impl(ctx):
    env = analysistest.begin(ctx)
    found = analysistest.target_under_test(env)[_ResolvedInfo].toolchain
    asserts.true(
        env,
        found == None,
        "A C++ toolchain was found for {}, a platform none of ours is registered for: {}".format(
            ctx.attr.platform,
            str(found)[:400],
        ),
    )
    return analysistest.end(env)

# A target platform none of our toolchains is registered for: macOS on Intel,
# which ADR 0062 does not build for.
_UNREGISTERED = "//engine/bazel/toolchain/probe:macos_x86_64"

_no_other_toolchain_test = analysistest.make(
    _impl,
    attrs = {"platform": attr.string(default = _UNREGISTERED)},
    config_settings = {"//command_line_option:platforms": str(Label(_UNREGISTERED))},
)

# A Windows none of ours is registered for: 32-bit x86, which rules_cc's
# detected toolchain serves (x64_x86) when its detection is on.
_UNREGISTERED_WINDOWS = "//engine/bazel/toolchain/probe:windows_x86_32"

_no_other_windows_toolchain_test = analysistest.make(
    _impl,
    attrs = {"platform": attr.string(default = _UNREGISTERED_WINDOWS)},
    config_settings = {"//command_line_option:platforms": str(Label(_UNREGISTERED_WINDOWS))},
)

def sq_no_other_toolchain_test(name, windows = False, **kwargs):
    """Fail when a platform none of ours is registered for finds a C++ toolchain.

    Args:
        name: The test's name.
        windows: Ask on Windows on 32-bit x86, not on macOS on Intel.
        **kwargs: Common test attributes.
    """
    _resolved(
        name = name + "_resolved",
        tags = ["manual"],
        visibility = ["//visibility:private"],
    )
    rule = _no_other_windows_toolchain_test if windows else _no_other_toolchain_test
    rule(
        name = name,
        target_under_test = ":" + name + "_resolved",
        **kwargs
    )
