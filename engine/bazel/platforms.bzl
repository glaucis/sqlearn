"""The one home of what the build writes once for the places it builds on
(docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md, task 1): part 2
wrote each of these twice or more. The settings are
//engine/bazel/platforms's; //engine/bazel/tests:one_home_test fails when a
second copy comes back.

- `SQ_WINDOWS`: the two Windows places, each a setting of
  //engine/bazel/platforms: Windows x86-64 and Windows arm64, where MSVC
  builds the two stages of part 8 (docs/plans/2026-12-03-bazel.md, #89).
- `SQ_PLATFORMS`: the places Bazel builds on, each a setting of
  //engine/bazel/platforms: macOS arm64, Linux x86-64 and Linux aarch64,
  and `SQ_WINDOWS` since the hub resolves there (part 8b's task 7).
- `sq_on_our_platforms(labels)`: `labels` on each of `SQ_PLATFORMS`, a
  select that fails elsewhere with a `Fix:` line. The pip hub holds each
  package for the machine it runs on (pip.parse reads uv.lock for the host
  platform, Linux's wheels on Linux, Windows' on Windows), one hub of three
  Pythons (MODULE.bazel): a label of it gives the package of the version
  the target is built for. On Windows only 3.12's is built
  (engine/bazel/python/package.bzl, `sq_python_compatibility`).
- `sq_by_place(what, macos_arm64, linux_x86_64, linux_aarch64,
  windows_x86_64 = None, windows_aarch64 = None)`: a value for each of
  macOS arm64, Linux x86-64 and Linux aarch64, and for each Windows place
  its caller gives one, a select
  that fails elsewhere naming `what`. A caller that gives no Windows value
  keeps no Windows branch, so the select fails there with its message, never
  with a guessed value: the task that builds it there decides it.
- `sq_with_the_step(what, on_windows = False)`: what DuckDB's libraries,
  the extension and the module are compatible with (named for DuckDB's
  CMake step, which Bazel's libraries replaced in part 5 of the build loop): built by the release's
  compiler alone, Xcode's clang on macOS, and skipped under --config=llvm,
  never compiled or linked against a DuckDB of another compiler; on Linux
  the locked Clang, the one toolchain there; on Windows, when `on_windows`,
  MSVC, the one toolchain there. In the sanitized DuckDB's configuration
  (engine/bazel/sanitize.bzl) the locked LLVM builds DuckDB and what
  links it, there alone. Elsewhere it fails with one message naming
  `what`.
- `sq_by_compiler(what, apple, llvm, msvc = None)`: `apple` where Xcode's
  clang compiles (macOS, the default), `llvm` where the locked LLVM does
  (macOS under --config=llvm, and Linux, where it is the one toolchain),
  `msvc` on both Windows places when given; elsewhere it fails naming
  `what`.
- `sq_with_windows(branches, windows_x86_64, windows_aarch64)`: a select's
  branches with each Windows place whose value is given (not None), the one
  place the selects above add Windows.
- `SQ_NOT_ON_WINDOWS`: a `target_compatible_with` value, incompatible on
  both Windows places and `[]` elsewhere: what no Windows stage builds or
  runs (the checks, ruling 9 of part 8a's plan).
- `sq_check_compatibility(given = [])`: `given` plus `SQ_NOT_ON_WINDOWS`,
  the one function every check macro takes its compatibility from.
- `sq_not_built(what, fix, built)`: the message of a select with no branch
  for the place it is built on, naming `what` and where it is `built`,
  ending with the `Fix:` line `fix` and the one constant every such line
  ends with: Windows builds the two stages of part 8 alone; the rest waits
  for #89.
- `SQ_ACCELERATE_LINK`: the link option of Accelerate, macOS's BLAS and
  LAPACK (//engine/bazel/blas), which every program linking raw carries.
- `SQ_OPENBLAS_LINK`: the link option OpenBLAS, Linux's BLAS and LAPACK,
  gives whatever links it (//engine/bazel/blas:openblas): libm, as
  CMake's sq_blas gave it; its archive is an input, not an option.
- `SQ_BLAS_LINK`: the link options of the BLAS of each place, which every
  program linking raw carries: `SQ_ACCELERATE_LINK` on macOS,
  `SQ_OPENBLAS_LINK` on Linux, nothing on Windows (no BLAS there).
- `SQ_LIBDL_LINK`: on Linux, glibc 2.28's libdl, which keeps dlopen and
  dladdr1 in a library of their own, for what calls them (DuckDB, as its
  `CMAKE_DL_LIBS`; cpptrace); nothing on macOS or Windows.
- `SQ_CPPTRACE_LINK`: what a program linking cpptrace links
  (engine/bazel/third_party/cpptrace.BUILD): `SQ_LIBDL_LINK`, and dbghelp on
  Windows, as its CMakeLists.txt links it.
- `SQ_PSAPI_LINK`: psapi on Windows, which raw's loaded modules' table reads
  (CMake's `target_link_libraries(sq_raw PUBLIC psapi)`), so every program
  linking raw carries it; nothing on macOS or Linux.
- `SQ_ALWAYSLINK_ALLOWED`: the form, as patterns of sq_args_test
  (engine/bazel/toolchain/probe/args_test.bzl), that rules_cc gives the
  linker of each place for a library whose every object is kept
  (alwayslink): `-force_load` on macOS, the whole-archive pair on Linux,
  `/WHOLEARCHIVE:` on Windows, `SQ_MSVC_WHOLE_ARCHIVE`.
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

# The Windows places (//engine/bazel/platforms), where MSVC builds the two
# stages of part 8.
SQ_WINDOWS = [
    "//engine/bazel/platforms:windows_x86_64",
    "//engine/bazel/platforms:windows_aarch64",
]

# Every place: the pip hub, the one select of it, resolves on Windows too
# since part 8b's task 7 (MODULE.bazel.lock read there, uv.lock's wheels).
SQ_PLATFORMS = [
    "//engine/bazel/platforms:macos_arm64",
    "//engine/bazel/platforms:linux_x86_64",
    "//engine/bazel/platforms:linux_aarch64",
] + SQ_WINDOWS

# The places a message of sq_not_built names, in SQ_PLATFORMS' order.
_PLACE_NAMES = ["macOS arm64", "Linux x86-64", "Linux aarch64"]
_WINDOWS_NAMES = ["Windows x86-64", "Windows arm64"]

def _listed(names):
    """Return `names` as prose: commas, then "and" before the last."""
    return ", ".join(names[:-1]) + " and " + names[-1]

def _built_on(windows_x86_64 = None, windows_aarch64 = None):
    """Return where a select is built: the other places, and each Windows place given a value."""
    windows = [name for name, value in zip(_WINDOWS_NAMES, [windows_x86_64, windows_aarch64]) if value != None]
    return _listed(_PLACE_NAMES + windows)

# Where a select is built when its caller gives no Windows value, as a
# message names it.
_EVERY_PLACE = _built_on()

# What every Fix: line of a select with no branch for the place ends with.
_ELSEWHERE = "Windows builds the two stages of part 8 alone; the rest waits for #89"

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

_BUILD_THERE = "Fix: build on one of them, or with CMake"

def sq_on_our_platforms(labels):
    """Return `labels` on each of SQ_PLATFORMS, and a select that fails elsewhere."""
    return select(
        {Label(platform): labels for platform in SQ_PLATFORMS},
        no_match_error = sq_not_built(
            "what the lock gives (its packages, the wheel's platform tag)",
            _BUILD_THERE,
            built = _listed(_PLACE_NAMES + _WINDOWS_NAMES),
        ),
    )

def sq_with_windows(branches, windows_x86_64, windows_aarch64):
    """Return a select's `branches` with each Windows place whose value is given.

    The one place the selects below add Windows: a value of None adds no
    branch, so the select fails there with its no_match_error (an analysis
    test cannot catch that error, so //engine/bazel/tests:places_test holds
    this function's branches and sq_not_built's message apart).

    Args:
        branches: The select's branches for the other places.
        windows_x86_64: The value on Windows x86-64, or None.
        windows_aarch64: The value on Windows arm64, or None.

    Returns:
        A new dict of the branches.
    """
    given = dict(branches)
    for setting, value in zip(SQ_WINDOWS, [windows_x86_64, windows_aarch64]):
        if value != None:
            given[Label(setting)] = value
    return given

def sq_by_place(what, macos_arm64, linux_x86_64, linux_aarch64, windows_x86_64 = None, windows_aarch64 = None):
    """Return a select of one value for each place given, failing elsewhere naming `what`.

    Args:
        what: What the select chooses, for the message where it has no value.
        macos_arm64: The value on macOS arm64.
        linux_x86_64: The value on Linux x86-64.
        linux_aarch64: The value on Linux aarch64.
        windows_x86_64: The value on Windows x86-64; None keeps no branch, so
            the select fails there.
        windows_aarch64: The value on Windows arm64; None keeps no branch.

    Returns:
        The select.
    """
    return select(
        sq_with_windows(
            {
                Label("//engine/bazel/platforms:macos_arm64"): macos_arm64,
                Label("//engine/bazel/platforms:linux_x86_64"): linux_x86_64,
                Label("//engine/bazel/platforms:linux_aarch64"): linux_aarch64,
            },
            windows_x86_64,
            windows_aarch64,
        ),
        no_match_error = sq_not_built(what, _BUILD_THERE, built = _built_on(windows_x86_64, windows_aarch64)),
    )

def sq_with_the_step(what, on_windows = False):
    """Return the compatibility of what is built with DuckDB, `what` naming it.

    Args:
        what: What is built with DuckDB, for the message elsewhere.
        on_windows: True when it is built on both Windows places too, by
            MSVC; False keeps no Windows branch, so it fails there.

    Returns:
        A select for target_compatible_with.
    """
    windows = [] if on_windows else None
    return select(
        sq_with_windows(
            {
                Label("//engine/bazel/platforms:apple_on_macos"): [],
                Label("//engine/bazel/platforms:llvm_on_macos"): ["@platforms//:incompatible"],
                # The sanitized DuckDB's configuration (engine/bazel/sanitize.bzl),
                # which refines llvm_on_macos: its own DuckDB, built by the
                # locked LLVM, and what links it.
                Label("//engine/bazel/platforms:sanitize_on_llvm_on_macos"): [],
                Label("//engine/bazel/platforms:linux_x86_64"): [],
                Label("//engine/bazel/platforms:linux_aarch64"): [],
            },
            windows,
            windows,
        ),
        no_match_error = sq_not_built(what, _BUILD_THERE, built = _built_on(windows, windows)),
    )

def sq_by_compiler(what, apple, llvm, msvc = None):
    """Return a select by the compiler, failing elsewhere naming `what`.

    Args:
        what: What the select chooses, for the message where it has no value.
        apple: The value under Xcode's clang (macOS, the default).
        llvm: The value under the locked LLVM (macOS under --config=llvm,
            and Linux).
        msvc: The value under MSVC, on both Windows places; None keeps no
            Windows branch, so the select fails there.

    Returns:
        The select.
    """
    return select(
        sq_with_windows(
            {
                Label("//engine/bazel/platforms:apple_on_macos"): apple,
                Label("//engine/bazel/platforms:llvm_on_macos"): llvm,
                Label("//engine/bazel/platforms:linux_x86_64"): llvm,
                Label("//engine/bazel/platforms:linux_aarch64"): llvm,
            },
            msvc,
            msvc,
        ),
        no_match_error = sq_not_built(what, _BUILD_THERE, built = _built_on(msvc, msvc)),
    )

# What no Windows stage builds or runs, as target_compatible_with:
# incompatible on both Windows places, compatible elsewhere.
SQ_NOT_ON_WINDOWS = select(
    {Label(setting): ["@platforms//:incompatible"] for setting in SQ_WINDOWS} |
    {"//conditions:default": []},
)

def sq_check_compatibility(given = []):
    """Return a check's target_compatible_with: `given`, and never on Windows.

    Args:
        given: What the check is compatible with besides, a list or a select.

    Returns:
        `given` plus SQ_NOT_ON_WINDOWS.
    """
    return given + SQ_NOT_ON_WINDOWS

SQ_ACCELERATE_LINK = [
    "-framework",
    "Accelerate",
]

SQ_OPENBLAS_LINK = ["-lm"]

# Windows links no BLAS: CMake's SQ_BLAS is off there (ruling 10 of part 8a).
SQ_BLAS_LINK = sq_by_place(
    "the BLAS a program linking raw links (//engine/bazel/blas)",
    macos_arm64 = SQ_ACCELERATE_LINK,
    linux_x86_64 = SQ_OPENBLAS_LINK,
    linux_aarch64 = SQ_OPENBLAS_LINK,
    windows_x86_64 = [],
    windows_aarch64 = [],
)

SQ_LIBDL_LINK = sq_by_place(
    "glibc's libdl",
    macos_arm64 = [],
    linux_x86_64 = ["-ldl"],
    linux_aarch64 = ["-ldl"],
    windows_x86_64 = [],
    windows_aarch64 = [],
)

SQ_CPPTRACE_LINK = SQ_LIBDL_LINK + sq_by_place(
    "cpptrace's dbghelp",
    macos_arm64 = [],
    linux_x86_64 = [],
    linux_aarch64 = [],
    windows_x86_64 = ["dbghelp.lib"],
    windows_aarch64 = ["dbghelp.lib"],
)

SQ_PSAPI_LINK = sq_by_place(
    "psapi, which raw's loaded modules' table reads",
    macos_arm64 = [],
    linux_x86_64 = [],
    linux_aarch64 = [],
    windows_x86_64 = ["psapi.lib"],
    windows_aarch64 = ["psapi.lib"],
)

# On Windows link.exe's /WHOLEARCHIVE:<archive>, as MSVC's toolchain writes
# it (engine/bazel/toolchain/msvc.bzl): SQ_MSVC_WHOLE_ARCHIVE, also what a
# group's test program keeps whole in MSVC's debug (the leak check,
# engine/bazel/group.bzl).
SQ_MSVC_WHOLE_ARCHIVE = ["/WHOLEARCHIVE:*"]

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
    windows_x86_64 = SQ_MSVC_WHOLE_ARCHIVE,
    windows_aarch64 = SQ_MSVC_WHOLE_ARCHIVE,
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
