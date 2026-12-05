# nanobench 4.6.0 from engine/third_party/nanobench, at the commit
# engine/cmake/pins.cmake names (SQ_NANOBENCH_COMMIT): its one header, as
# engine/bench/CMakeLists.txt's sq_nanobench takes it, a system include
# (`includes`, -isystem), so our warnings do not reach it. Header-only: the
# benchmark that defines ANKERL_NANOBENCH_IMPLEMENT compiles its code
# with our flags. The benchmarks' alone, never the module's
# (//engine/bench).

load("@rules_cc//cc:cc_library.bzl", "cc_library")

cc_library(
    name = "nanobench",
    hdrs = ["src/include/nanobench.h"],
    includes = ["src/include"],
    visibility = ["@sqlearn//engine/bench:__pkg__"],
)

# Its licence, which THIRD_PARTY.md's nanobench row links.
exports_files(["LICENSE"])
