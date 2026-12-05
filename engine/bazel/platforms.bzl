"""The one home of what the build writes once for the places it builds on
(docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md, task 1): part 2
wrote each of these twice or more. The settings are
//engine/bazel/platforms's; //engine/bazel/tests:one_home_test fails when a
second copy comes back.

- `SQ_PLATFORMS`: the places Bazel builds on, each a setting of
  //engine/bazel/platforms: macOS arm64, Linux x86-64 and Linux aarch64.
- `sq_on_our_platforms(labels)`: `labels` on each of `SQ_PLATFORMS`, a
  select that fails elsewhere with a `Fix:` line. The pip hub holds each
  package for the machine it runs on (pip.parse reads uv.lock for the host
  platform, Linux's wheels on Linux), one hub of three Pythons
  (MODULE.bazel): a label of it gives the package of the version the
  target is built for.
- `sq_by_place(what, macos_arm64, linux_x86_64, linux_aarch64)`: a value for
  each of `SQ_PLATFORMS`, a select that fails elsewhere naming `what`.
- `sq_with_the_step(what)`: what DuckDB's step, the extension and the
  module are compatible with: built by the release's compiler alone,
  Xcode's clang on macOS, and skipped under --config=llvm, never compiled
  or linked against a DuckDB of another compiler; on Linux the locked
  Clang, the one toolchain there. In the sanitized DuckDB's configuration
  (engine/bazel/sanitize.bzl) the locked LLVM builds the step and what
  links it, there alone. Elsewhere it fails with one message naming
  `what`.
- `sq_by_compiler(what, apple, llvm)`: `apple` where Xcode's clang
  compiles (macOS, the default), `llvm` where the locked LLVM does (macOS
  under --config=llvm, and Linux, where it is the one toolchain); elsewhere
  it fails naming `what`.
- `sq_not_built(what, fix, built)`: the message of a select with no branch
  for the place it is built on, naming `what` and where it is `built`,
  ending with the `Fix:` line `fix` and the one constant every such line
  ends with: Windows waits for #89.
- `SQ_ACCELERATE_LINK`: the link option of Accelerate, macOS's BLAS and
  LAPACK (//engine/bazel/blas), which every program linking raw carries.
- `SQ_OPENBLAS_LINK`: the link option OpenBLAS, Linux's BLAS and LAPACK,
  gives whatever links it (//engine/bazel/blas:openblas): libm, as
  engine/cmake/blas.cmake's `m`; its archive is an input, not an option.
- `SQ_BLAS_LINK`: the link options of the BLAS of each place, which every
  program linking raw carries: `SQ_ACCELERATE_LINK` on macOS,
  `SQ_OPENBLAS_LINK` on Linux.
- `SQ_LIBDL_LINK`: on Linux, glibc 2.28's libdl, which keeps dlopen and
  dladdr1 in a library of their own, for what calls them (DuckDB, as its
  `CMAKE_DL_LIBS`; cpptrace); nothing on macOS.
- `SQ_ALWAYSLINK_ALLOWED`: the form, as patterns of sq_args_test
  (engine/bazel/toolchain/probe/args_test.bzl), that rules_cc gives the
  linker of each place for a library whose every object is kept
  (alwayslink): `-force_load` on macOS, the whole-archive pair on Linux.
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

SQ_PLATFORMS = [
    "//engine/bazel/platforms:macos_arm64",
    "//engine/bazel/platforms:linux_x86_64",
    "//engine/bazel/platforms:linux_aarch64",
]

# Where everything of SQ_PLATFORMS is built, as a message names it.
_EVERY_PLACE = "macOS arm64, Linux x86-64 and Linux aarch64"

# What every Fix: line of a select with no branch for the place ends with.
_ELSEWHERE = "Windows waits for #89 (docs/plans/2026-11-30-windows.md)"

def sq_not_built(what, fix, built = _EVERY_PLACE):
    """Return the message of a select with no branch for this place, naming `what`.

    Args:
        what: What is not built here.
        fix: The `Fix:` line, without a full stop.
        built: Where it is built.

    Returns:
        The message, its last line `fix` and the one constant every such
        line ends with.
    """
    return "Not built here under Bazel: {}, built on {} alone.\n{}; {}.".format(what, built, fix, _ELSEWHERE)

_BUILD_THERE = "Fix: build on one of them, or with CMake (engine/CMakeLists.txt)"

def sq_on_our_platforms(labels):
    """Return `labels` on each of SQ_PLATFORMS, and a select that fails elsewhere."""
    return select(
        {Label(platform): labels for platform in SQ_PLATFORMS},
        no_match_error = sq_not_built(
            "what the lock gives (its packages, the wheel's platform tag)",
            _BUILD_THERE,
        ),
    )

def sq_by_place(what, macos_arm64, linux_x86_64, linux_aarch64):
    """Return a select of one value for each of SQ_PLATFORMS, failing elsewhere naming `what`."""
    return select(
        {
            Label("//engine/bazel/platforms:macos_arm64"): macos_arm64,
            Label("//engine/bazel/platforms:linux_x86_64"): linux_x86_64,
            Label("//engine/bazel/platforms:linux_aarch64"): linux_aarch64,
        },
        no_match_error = sq_not_built(what, _BUILD_THERE),
    )

def sq_with_the_step(what):
    """Return the compatibility of what is built with DuckDB's step, `what` naming it.

    Args:
        what: What is built with the step, for the message elsewhere.

    Returns:
        A select for target_compatible_with.
    """
    return select(
        {
            Label("//engine/bazel/platforms:apple_on_macos"): [],
            Label("//engine/bazel/platforms:llvm_on_macos"): ["@platforms//:incompatible"],
            # The sanitized DuckDB's configuration (engine/bazel/sanitize.bzl),
            # which refines llvm_on_macos: its own step, built by the locked
            # LLVM, and what links it.
            Label("//engine/bazel/platforms:sanitize_on_llvm_on_macos"): [],
            Label("//engine/bazel/platforms:linux_x86_64"): [],
            Label("//engine/bazel/platforms:linux_aarch64"): [],
        },
        no_match_error = sq_not_built(what, _BUILD_THERE),
    )

def sq_by_compiler(what, apple, llvm):
    """Return a select of `apple` under Xcode's clang and `llvm` under the locked LLVM, failing elsewhere naming `what`."""
    return select(
        {
            Label("//engine/bazel/platforms:apple_on_macos"): apple,
            Label("//engine/bazel/platforms:llvm_on_macos"): llvm,
            Label("//engine/bazel/platforms:linux_x86_64"): llvm,
            Label("//engine/bazel/platforms:linux_aarch64"): llvm,
        },
        no_match_error = sq_not_built(what, _BUILD_THERE),
    )

SQ_ACCELERATE_LINK = [
    "-framework",
    "Accelerate",
]

SQ_OPENBLAS_LINK = ["-lm"]

SQ_BLAS_LINK = sq_by_place(
    "the BLAS a program linking raw links (//engine/bazel/blas)",
    macos_arm64 = SQ_ACCELERATE_LINK,
    linux_x86_64 = SQ_OPENBLAS_LINK,
    linux_aarch64 = SQ_OPENBLAS_LINK,
)

SQ_LIBDL_LINK = sq_by_place(
    "glibc's libdl",
    macos_arm64 = [],
    linux_x86_64 = ["-ldl"],
    linux_aarch64 = ["-ldl"],
)

SQ_ALWAYSLINK_ALLOWED = sq_by_place(
    "the linker's form of a library kept whole",
    macos_arm64 = ["-Wl,-force_load,*"],
    linux_x86_64 = [
        "-Wl,-whole-archive",
        "-Wl,-no-whole-archive",
    ],
    linux_aarch64 = [
        "-Wl,-whole-archive",
        "-Wl,-no-whole-archive",
    ],
)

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
