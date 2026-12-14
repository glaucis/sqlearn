# Boost.Config boost-1.93.0 from engine/third_party/boost_config, at the
# commit engine/cmake/pins.cmake names (SQ_BOOST_CONFIG_COMMIT): its
# headers, a system include (`includes`, -isystem), so our warnings do not
# reach them. Header-only, and here only because Boost.Multiprecision needs
# it standalone (@boost_multiprecision; Tomas, 2026-12-13): test-only, seen
# by Multiprecision alone, never the module. Its files carry the BSL-1.0
# header; the submodule has no licence file of its own.

load("@rules_cc//cc:cc_library.bzl", "cc_library")

cc_library(
    name = "boost_config",
    testonly = True,
    hdrs = glob(["include/boost/**/*.hpp"]),
    includes = ["include"],
    visibility = ["@boost_multiprecision//:__pkg__"],
)
