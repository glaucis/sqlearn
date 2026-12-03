# RapidCheck from engine/third_party/rapidcheck, at the commit
# engine/cmake/pins.cmake names (SQ_RAPIDCHECK_COMMIT), as its own CMake
# builds it for engine/CMakeLists.txt: the library alone (no tests, examples
# or extras but its Catch2 header, sq_rapidcheck_catch), with its own C++11
# and warnings, the flavour's third-party flags (SQ_THIRD_PARTY_COPTS) and
# none of ours.

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@sqlearn//engine/bazel:flags.bzl", "SQ_THIRD_PARTY_COPTS")

package(default_visibility = ["//visibility:public"])

# Its CMakeLists.txt: CMAKE_CXX_STANDARD 11 (GNU extensions on, CMake's
# default), its warnings, and libc++ named on Apple's systems.
_COPTS = SQ_THIRD_PARTY_COPTS + [
    "-Wall",
    "-Wno-missing-braces",
    "-Wno-unused-command-line-argument",
] + select({
    "@platforms//os:macos": ["-stdlib=libc++"],
    "//conditions:default": [],
}) + ["-std=gnu++11"]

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

# Random.cpp alone takes -O3 after the rest, as its CMakeLists.txt gives it
# ("Random is used a LOT").
cc_library(
    name = "random",
    srcs = ["src/Random.cpp"] + _PRIVATE_HEADERS,
    hdrs = _HEADERS,
    copts = _COPTS + ["-O3"],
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
