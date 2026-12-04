"""sq_bazel_files: every BUILD.bazel and .bzl file under a package, as one
filegroup, for the test that reads the build's own files
(//engine/bazel/tests:one_home_test).

A glob stops at a package's edge, and a BUILD.bazel is visible to no other
package unless it says so, so every package under engine/ calls this macro
once. A package that does not fails the analysis of its parent's
filegroup, naming it: no package's files are left out unseen.

- `sq_bazel_files(visibility = ...)`: the filegroup `bazel_files`: this
  package's BUILD.bazel and .bzl files, and the `bazel_files` of each
  package directly below it.
"""

def sq_bazel_files(visibility = ["//engine:__subpackages__"]):
    """The filegroup `bazel_files`: this package's Bazel files and those below it."""
    package = native.package_name()
    native.filegroup(
        name = "bazel_files",
        srcs = ["BUILD.bazel"] + native.glob(["*.bzl"], allow_empty = True) + [
            "//{}/{}:bazel_files".format(package, below)
            for below in native.subpackages(include = ["**"], allow_empty = True)
        ],
        visibility = visibility,
    )
