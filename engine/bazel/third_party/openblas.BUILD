# OpenBLAS 0.3.34 from engine/third_party/openblas, at the commit
# engine/cmake/pins.cmake names (SQ_OPENBLAS_COMMIT), never edited: Linux's
# BLAS and LAPACK. Its sources are the input of OpenBLAS's step
# (//engine/bazel/blas:step, engine/bazel/blas/step.bzl), which builds it
# with its own CMake as engine/cmake/blas.cmake does; its licence files are
# the ones THIRD_PARTY.md's rows link and the licence check reads
# (tests/validation/BUILD.bazel). macOS builds none of it: its BLAS is
# Accelerate.

package(default_visibility = ["//visibility:public"])

filegroup(
    name = "licences",
    srcs = [
        "LICENSE",
        "lapack-netlib/LICENSE",
    ],
)

# Every file of OpenBLAS: the step's input, opaque to Bazel, so any change
# reruns it. Not its inputs: git's own files, and what a Python or Finder
# leaves.
filegroup(
    name = "sources",
    srcs = glob(
        ["**"],
        exclude = [
            ".git",
            "**/.git",
            "**/.git/**",
            "**/.DS_Store",
            "**/__pycache__/**",
            "**/*.pyc",
        ],
    ),
)
