# Boost.Math boost-1.93.0 from engine/third_party/boost_math, at the commit
# engine/cmake/pins.cmake names (SQ_BOOST_MATH_COMMIT): its headers, a
# system include (`includes`, -isystem), so our warnings do not reach them.
# Header-only, in standalone mode (BOOST_MATH_STANDALONE, given to whatever
# compiles against it), so no other Boost library is needed: the
# distribution functions (//engine/src/dist) compile its code with our
# flags, through one policy of ours (engine/src/dist/policy.hpp).

load("@rules_cc//cc:cc_library.bzl", "cc_library")

cc_library(
    name = "boost_math",
    hdrs = glob([
        "include/boost/**/*.hpp",
        "include/boost/**/*.ipp",
    ]),
    defines = ["BOOST_MATH_STANDALONE"],
    includes = ["include"],
    # The group's, and its exact references' (test_reference.cpp, which
    # computes the same distributions at 50 digits).
    visibility = [
        "@sqlearn//engine/src/dist:__pkg__",
        "@sqlearn//engine/tests/dist:__pkg__",
    ],
)

# Its licence, which THIRD_PARTY.md's Boost.Math row links and the licence
# check reads (tests/validation/BUILD.bazel).
filegroup(
    name = "licences",
    srcs = ["LICENSE"],
    visibility = ["//visibility:public"],
)

exports_files(["LICENSE"])
