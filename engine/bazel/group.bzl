"""sq_group, the one macro every C++ group of engine/src/ uses
(docs/specs/bazel.md, §6.4): Bazel's form of engine/cmake/groups.cmake's
sq_add_group.

A group gives three targets in its package:

- `:<name>`, the static library, with our flags, from which a program takes
  only the objects it uses (as CMake's archive);
- `:<name>_module`, the same sources with every object kept (alwayslink), for
  the one binary of part 2, as sq_add_to_module compiles every object of a
  group into _duckdb; its dependencies are the other groups' `_module` copies;
- `:test_<name>`, the Catch2 program of its tests, with RapidCheck, linked
  with the flavour's link options (SQ_LINKOPTS).

Its headers are found from the include root engine/src ("core/error.hpp"),
on a `-I` path as CMake's, never `-isystem`: our warnings still reach our
headers wherever they are included.

Bazel's `deps` are transitive for linking, so a test program links what
its group needs. The layering check (the package's `layering_check`
feature) wants each file's includes declared by its own target, as
CMake's DEPENDS: name in `deps` every group whose headers the group
includes, and the test program gets them too.
"""

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:cc_test.bzl", "cc_test")
load(":flags.bzl", "SQ_COPTS", "SQ_DEFINES", "SQ_LINKOPTS")

# What every test program links besides its group: Catch2 with its main,
# and RapidCheck with its Catch2 header (engine/CMakeLists.txt,
# sq_rapidcheck_catch), compiled from the submodules
# (engine/bazel/third_party/).
_TEST_LIBRARIES = [
    "@catch2",
    "@catch2//:catch2_main",
    "@rapidcheck",
    "@rapidcheck//:rapidcheck_catch",
]

_NO_TEST = "a group without a test: say `tests = None` and why"

def _module_label(dep):
    """Return the `_module` copy of a group's label, any other label as it is."""
    label = native.package_relative_label(dep)
    if label.repo_name == "" and label.package.startswith("engine/src/"):
        return label.same_package_label(label.name + "_module")
    return label

def sq_group(
        name,
        srcs,
        hdrs,
        deps = [],
        tests = [],
        test_deps = [],
        copts = SQ_COPTS,
        defines = [],
        test_args = [],
        data = [],
        implementation_deps = []):
    """A group of engine/src/: its library, its module copy and its test program.

    Args:
        name: The group's name, its directory under engine/src/.
        srcs: Its sources.
        hdrs: Its headers, included as "<name>/<header>".
        deps: The groups and libraries its headers or sources include.
        tests: Its Catch2 sources, or None for a group with no test (say
            why beside it); an empty list fails.
        test_deps: What the test program needs beyond its group's.
        copts: The group's compile options: SQ_COPTS, or SQ_RAW_COPTS for
            the raw memory layer alone.
        defines: Definitions on the tests' build of the group alone (as
            SQ_CRASH_TEST_HOOKS): neither `:<name>` nor `:<name>_module` has
            them. With any, the test program links a third copy of the
            group, `:<name>_tested`.
        test_args: The arguments the test program is run with (a Catch2
            test filter).
        data: The files the test program reads when it runs.
        implementation_deps: Libraries the group's own files include, never
            passed on to what depends on it (core's build identity).
    """
    if tests == None:
        pass
    elif not tests:
        fail("sq_group(name = \"{}\"): {}".format(name, _NO_TEST))

    common = dict(
        srcs = srcs,
        hdrs = hdrs,
        copts = copts,
        local_defines = SQ_DEFINES,
        implementation_deps = implementation_deps,
        strip_include_prefix = "/engine/src",
    )
    cc_library(
        name = name,
        deps = deps,
        visibility = ["//visibility:public"],
        **common
    )
    cc_library(
        name = name + "_module",
        deps = [_module_label(d) for d in deps],
        alwayslink = True,
        visibility = ["//visibility:public"],
        **common
    )
    if tests == None:
        return

    tested = ":" + name
    if defines:
        tested = ":" + name + "_tested"
        cc_library(
            name = name + "_tested",
            deps = deps,
            defines = defines,
            visibility = ["//visibility:private"],
            **common
        )
    cc_test(
        name = "test_" + name,
        srcs = tests,
        copts = copts,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        args = test_args,
        data = data,
        deps = [tested] + deps + _TEST_LIBRARIES + test_deps,
        # CTest's TIMEOUT of 300 s (groups.cmake, SQ_TEST_TIMEOUT) is
        # `moderate`'s.
        size = "small",
        timeout = "moderate",
        tags = ["change"],
    )
