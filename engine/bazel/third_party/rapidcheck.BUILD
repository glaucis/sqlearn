# RapidCheck from engine/third_party/rapidcheck, at the commit
# engine/cmake/pins.cmake names (SQ_RAPIDCHECK_COMMIT), as its own CMake
# built it for our CMake build before Bazel: the library alone (no tests, examples
# or extras but its Catch2 header, sq_rapidcheck_catch), with its own C++11
# and warnings, the flavour's third-party flags (SQ_THIRD_PARTY_COPTS) and
# none of ours.

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@sqlearn//engine/bazel:flags.bzl", "SQ_THIRD_PARTY_COPTS_WITHOUT_RUN_TIME_CHECKS")
load("@sqlearn//engine/bazel:platforms.bzl", "sq_by_compiler", "sq_by_place")

package(default_visibility = ["//visibility:public"])

# Its CMakeLists.txt: CMAKE_CXX_STANDARD 11 (GNU extensions on, CMake's
# default), its warnings, and libc++ named on Apple's systems. Under MSVC
# (lines 15-22): big objects, a name-truncation warning off, warnings as
# errors, and no run-time checks in any compile (the third-party flags
# without them), for its Random.cpp's /O2; C++11 is MSVC's default, so no
# standard (run 47638261902's lines).
_COPTS = SQ_THIRD_PARTY_COPTS_WITHOUT_RUN_TIME_CHECKS + sq_by_place(
    "RapidCheck's own compile options",
    linux_aarch64 = [
        "-Wall",
        "-Wno-missing-braces",
        "-Wno-unused-command-line-argument",
        "-std=gnu++11",
    ],
    linux_x86_64 = [
        "-Wall",
        "-Wno-missing-braces",
        "-Wno-unused-command-line-argument",
        "-std=gnu++11",
    ],
    macos_arm64 = [
        "-Wall",
        "-Wno-missing-braces",
        "-Wno-unused-command-line-argument",
        "-stdlib=libc++",
        "-std=gnu++11",
    ],
    windows_aarch64 = [
        "/bigobj",
        "/wd4503",
        "/WX",
    ],
    windows_x86_64 = [
        "/bigobj",
        "/wd4503",
        "/WX",
    ],
)

# Random.cpp's own level, after the rest (lines 76-82): -O3, MSVC's /O2.
_RANDOM_LEVEL = sq_by_compiler(
    "RapidCheck's Random.cpp's level",
    apple = ["-O3"],
    llvm = ["-O3"],
    msvc = ["/O2"],
)

_SOURCES = [
    "src/BeforeMinimalTestCase.cpp",
    "src/Check.cpp",
    "src/Classify.cpp",
    "src/GenerationFailure.cpp",
    "src/Log.cpp",
    "src/Show.cpp",
    "src/detail/Any.cpp",
    "src/detail/Assertions.cpp",
    "src/detail/Base64.cpp",
    "src/detail/Configuration.cpp",
    "src/detail/DefaultTestListener.cpp",
    "src/detail/FrequencyMap.cpp",
    "src/detail/ImplicitParam.cpp",
    "src/detail/LogTestListener.cpp",
    "src/detail/MapParser.cpp",
    "src/detail/MulticastTestListener.cpp",
    "src/detail/ParseException.cpp",
    "src/detail/Platform.cpp",
    "src/detail/Property.cpp",
    "src/detail/PropertyContext.cpp",
    "src/detail/ReproduceListener.cpp",
    "src/detail/Results.cpp",
    "src/detail/Serialization.cpp",
    "src/detail/StringSerialization.cpp",
    "src/detail/TestMetadata.cpp",
    "src/detail/TestParams.cpp",
    "src/detail/Testing.cpp",
    "src/gen/Numeric.cpp",
    "src/gen/Text.cpp",
    "src/gen/detail/ExecHandler.cpp",
    "src/gen/detail/GenerationHandler.cpp",
    "src/gen/detail/Recipe.cpp",
    "src/gen/detail/ScaleInteger.cpp",
]

_HEADERS = glob([
    "include/**/*.h",
    "include/**/*.hpp",
])

_PRIVATE_HEADERS = glob(["src/**/*.h"])

# Random.cpp alone takes -O3 (MSVC's /O2) after the rest, as its
# CMakeLists.txt gives it ("Random is used a LOT").
cc_library(
    name = "random",
    srcs = ["src/Random.cpp"] + _PRIVATE_HEADERS,
    hdrs = _HEADERS,
    copts = _COPTS + _RANDOM_LEVEL,
    includes = ["include"],
    linkstatic = True,
    visibility = ["//visibility:private"],
)

cc_library(
    name = "rapidcheck",
    srcs = _SOURCES + _PRIVATE_HEADERS,
    hdrs = _HEADERS,
    copts = _COPTS,
    includes = ["include"],
    linkstatic = True,
    deps = [":random"],
)

# Its Catch2 integration, one header (extras/catch/include).
cc_library(
    name = "rapidcheck_catch",
    hdrs = ["extras/catch/include/rapidcheck/catch.h"],
    includes = ["extras/catch/include"],
    deps = [
        ":rapidcheck",
        "@catch2",
    ],
)
