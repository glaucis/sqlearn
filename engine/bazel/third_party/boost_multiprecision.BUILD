# Boost.Multiprecision boost-1.93.0 from
# engine/third_party/boost_multiprecision, at the commit
# engine/cmake/pins.cmake names (SQ_BOOST_MULTIPRECISION_COMMIT): its
# headers, a system include (`includes`, -isystem), so our warnings do not
# reach them. Header-only, in standalone mode (BOOST_MP_STANDALONE), with
# Boost.Config (@boost_config), which it needs standalone (Tomas,
# 2026-12-13). Test-only: the dist group's exact references at 50 digits
# (engine/tests/dist/test_reference.cpp, spec §4.4 of
# docs/specs/native-engine-phase-3b.md) alone see it, never the module
# (//engine/wheel:installed_checks holds that).

load("@rules_cc//cc:cc_library.bzl", "cc_library")

cc_library(
    name = "boost_multiprecision",
    testonly = True,
    hdrs = glob(["include/boost/**/*.hpp"]),
    defines = ["BOOST_MP_STANDALONE"],
    includes = ["include"],
    visibility = ["@sqlearn//engine/tests/dist:__pkg__"],
    deps = ["@boost_config"],
)

# Its licence, which THIRD_PARTY.md's Boost.Multiprecision row links.
exports_files(["LICENSE"])
