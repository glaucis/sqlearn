"""The one home of what the build writes once for the places it builds on
(docs/plans/2026-12-04-bazel-part-4-linux-on-github.md, task 1): part 2
wrote each of these twice or more. The settings are
//engine/bazel/platforms's; //engine/bazel/tests:one_home_test fails when a
second copy comes back.

- `SQ_PLATFORMS`: the places Bazel builds on, each a setting of
  //engine/bazel/platforms. macOS arm64 alone for now; Linux x86-64 and
  aarch64 join when they are built.
- `sq_on_our_platforms(labels)`: `labels` on each of `SQ_PLATFORMS`, a
  select that fails elsewhere with a `Fix:` line. The pip hub holds each
  package for the machine it runs on (pip.parse reads uv.lock for the host
  platform), one hub of three Pythons (MODULE.bazel): a label of it gives
  the package of the version the target is built for.
- `sq_with_the_step(what)`: what DuckDB's step, the extension and the module
  are compatible with: built by the release's compiler alone, Xcode's clang
  on macOS, and skipped under --config=llvm, never compiled or linked
  against a DuckDB of another compiler. Elsewhere it fails with one message
  naming `what`.
- `sq_not_built(what, fix)`: the message of a select with no branch for the
  place it is built on, naming `what`, ending with the `Fix:` line `fix`.
- `SQ_ACCELERATE_LINK`: the link option of Accelerate, macOS's BLAS and
  LAPACK (//engine/bazel/blas), which every program linking raw carries.
- `SQ_FORCE_LOAD_ALLOWED`: the form, as a pattern of sq_args_test
  (engine/bazel/toolchain/probe/args_test.bzl), that rules_cc gives Apple's
  linker for a library whose every object is kept (alwayslink).
- `SQ_CPPTRACE_DEFINES`: the definitions cpptrace passes on to whatever
  compiles against it (engine/bazel/third_party/cpptrace.BUILD).
- `sq_cc_toolchain(ctx, unsupported = [])`: the C++ toolchain in force, its
  feature configuration (the target's features, less its disabled ones and
  `unsupported`) and the paths of its C and C++ compilers, for a rule that
  declares `toolchains = use_cc_toolchain()` and `fragments = ["cpp"]`.
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "find_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")

SQ_PLATFORMS = ["//engine/bazel/platforms:macos_arm64"]

# What every select with no branch for Linux says, until Linux is built.
_LINUX_LATER = ("Linux is part 4 (docs/plans/2026-12-03-bazel.md), " +
                "Windows waits for #89")

def sq_not_built(what, fix):
    """Return the message of a select with no branch for this place, naming `what`."""
    return "Not built here under Bazel: {}, macOS arm64's alone so far. {}.\n{}".format(what, _LINUX_LATER, fix)

def sq_on_our_platforms(labels):
    """Return `labels` on each of SQ_PLATFORMS, and a select that fails elsewhere."""
    return select(
        {Label(platform): labels for platform in SQ_PLATFORMS},
        no_match_error = sq_not_built(
            "what the lock gives (its packages, the wheel's platform tag)",
            "Fix: build on macOS, or with CMake and uv (engine/CMakeLists.txt)",
        ),
    )

def sq_with_the_step(what):
    """Return the compatibility of what is built with DuckDB's step, `what` naming it."""
    return select(
        {
            Label("//engine/bazel/platforms:apple_on_macos"): [],
            Label("//engine/bazel/platforms:llvm_on_macos"): ["@platforms//:incompatible"],
        },
        no_match_error = sq_not_built(
            what,
            "Fix: build on macOS, or with CMake (engine/CMakeLists.txt)",
        ),
    )

SQ_ACCELERATE_LINK = [
    "-framework",
    "Accelerate",
]

SQ_FORCE_LOAD_ALLOWED = ["-Wl,-force_load,*"]

SQ_CPPTRACE_DEFINES = ["CPPTRACE_STATIC_DEFINE"]

def sq_cc_toolchain(ctx, unsupported = []):
    """Return the C++ toolchain, its feature configuration and its compilers' paths."""
    toolchain = find_cc_toolchain(ctx)
    features = cc_common.configure_features(
        ctx = ctx,
        cc_toolchain = toolchain,
        requested_features = ctx.features,
        unsupported_features = ctx.disabled_features + unsupported,
    )
    return struct(
        toolchain = toolchain,
        features = features,
        c = cc_common.get_tool_for_action(feature_configuration = features, action_name = ACTION_NAMES.c_compile),
        cxx = cc_common.get_tool_for_action(feature_configuration = features, action_name = ACTION_NAMES.cpp_compile),
    )
