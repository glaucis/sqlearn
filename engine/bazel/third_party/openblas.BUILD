# OpenBLAS 0.3.34 from engine/third_party/openblas, at the commit
# engine/cmake/pins.cmake names (SQ_OPENBLAS_COMMIT): its licence files
# alone, which THIRD_PARTY.md's rows link and the licence check reads
# (tests/validation/BUILD.bazel). Nothing of it is compiled by Bazel yet:
# the Linux wheels build it (engine/cmake/blas.cmake), part 4's.

package(default_visibility = ["//visibility:public"])

filegroup(
    name = "licences",
    srcs = [
        "LICENSE",
        "lapack-netlib/LICENSE",
    ],
)
