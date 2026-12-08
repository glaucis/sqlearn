# Catch2 3.16.1 from engine/third_party/catch2, at the commit
# engine/cmake/pins.cmake names (SQ_CATCH2_COMMIT), as its own CMake builds
# it for our CMake build before Bazel: the library and its main, with the flavour's
# third-party flags (SQ_THIRD_PARTY_COPTS) and none of our warnings. Its own
# BUILD.bazel, which this file stands in for, sets CATCH_CONFIG_BAZEL_SUPPORT;
# CMake does not, so neither does this.

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@sqlearn//engine/bazel:flags.bzl", "SQ_THIRD_PARTY_COPTS")
load("@sqlearn//engine/bazel:platforms.bzl", "sq_by_compiler")

package(default_visibility = ["//visibility:public"])

# Catch2's CMake (CMake/CatchMiscFunctions.cmake) strips its own folder from
# the paths its objects record; here the folder is this repository's. MSVC
# has no such option, and CMake gives Catch2 nothing of its own there (run
# 47638261902's lines).
_PREFIX_MAP = "-ffile-prefix-map={}/=".format(package_relative_label(":x").workspace_root)

_COPTS = SQ_THIRD_PARTY_COPTS + sq_by_compiler(
    "Catch2's own compile options",
    apple = [_PREFIX_MAP],
    llvm = [_PREFIX_MAP],
    msvc = [],
)

# catch2/catch_user_config.hpp as CMake's configure_file writes it with
# Catch2's defaults: every option undefined, the console reporter, 80
# columns.
genrule(
    name = "user_config",
    srcs = ["src/catch2/catch_user_config.hpp.in"],
    outs = ["generated/catch2/catch_user_config.hpp"],
    cmd = " ".join([
        "sed",
        "-e 's|^#cmakedefine \\([A-Z0-9_]*\\).*$$|/* #undef \\1 */|'",
        "-e 's|@CATCH_CONFIG_DEFAULT_REPORTER@|console|'",
        "-e 's|@CATCH_CONFIG_CONSOLE_WIDTH@|80|'",
        "$< > $@",
    ]),
)

cc_library(
    name = "user_config_header",
    hdrs = [":user_config"],
    includes = ["generated"],
    visibility = ["//visibility:private"],
)

# Every source but the main, as Catch2's src/CMakeLists.txt lists them.
cc_library(
    name = "catch2",
    srcs = glob(
        ["src/catch2/**/*.cpp"],
        exclude = ["src/catch2/internal/catch_main.cpp"],
    ),
    hdrs = glob(["src/catch2/**/*.hpp"]),
    copts = _COPTS,
    includes = ["src"],
    linkstatic = True,
    deps = [":user_config_header"],
)

cc_library(
    name = "catch2_main",
    srcs = ["src/catch2/internal/catch_main.cpp"],
    copts = _COPTS,
    linkstatic = True,
    deps = [":catch2"],
)
