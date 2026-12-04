"""sq_group, the one macro every C++ group of engine/src/ uses
(docs/specs/bazel.md, §6.4): Bazel's form of engine/cmake/groups.cmake's
sq_add_group.

A group gives these targets in its package:

- `:<name>`, the static library, with our flags, from which a program takes
  only the objects it uses (as CMake's archive);
- `:<name>_module`, the same sources with every object kept (alwayslink), for
  the one binary of part 2, as sq_add_to_module compiles every object of a
  group into _duckdb; its dependencies are the other groups' `_module`
  copies, and it never carries a test-only definition;
- `:<name>_tested`, the tests' copy: the library compiled with the group's
  test-only `defines` (SQ_CRASH_TEST_HOOKS, SQ_LINALG_VARIANTS), and against
  the other groups' `_tested` copies, whose definitions reach it as CMake's
  PUBLIC ones do. A group with no such definition and no group dependency
  (core) has nothing to compile differently: its `_tested` is an alias of
  `:<name>`;
- `:test_<name>`, the Catch2 program of its tests, with RapidCheck, linked
  with the flavour's link options (SQ_LINKOPTS). It links the `_tested`
  copy of its group and of every group it depends on, as every program of a
  CMake preset links the libraries that carry the test-only definitions, so
  no program links a plain and a tested copy of one group
  (sq_tested_copies_test, engine/bazel/copies_test.bzl, holds it);
- for a group with `isolated_srcs` (core alone, for version.cpp), private
  libraries beside each copy that is compiled: `:<name>_<stem>` for each
  isolated source, with its `_module` and `_tested` twins, and
  `:<name>_isolated_headers` with the same twins, the group's headers for
  those sources alone. Where `:<name>_tested` is an alias, no `_tested`
  twin is made.

A group dependency is a label under engine/src/; any other (a third-party
library, //engine/bazel/blas) is the same for every copy.

`bazel build //...` builds every copy: each group's sources compile two
or three times (`:<name>`, `:<name>_module`, and `:<name>_tested` where it
is not an alias), the cost of keeping the module's and the tests' objects
apart from the library's.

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

# The tests' copies are for the groups' test programs and tested copies, and
# for the fuzz targets' replays (engine/fuzz), which are test programs too:
# nothing else links one.
_TESTED_VISIBILITY = [
    "//engine/fuzz:__pkg__",
    "//engine/src:__subpackages__",
]

def _is_group(label):
    """Return whether a label is a group's library, under engine/src/."""
    return label.repo_name == "" and label.package.startswith("engine/src/")

def _copy_label(dep, suffix):
    """Return the `suffix` copy of a group's label, any other label as it is."""
    label = native.package_relative_label(dep)
    if suffix and _is_group(label):
        return label.same_package_label(label.name + suffix)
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
        isolated_srcs = {}):
    """A group of engine/src/: its library, module and tested copies, test program.

    Each copy comes with the private libraries of its `isolated_srcs`; the
    module's docstring lists every target by name.

    Args:
        name: The group's name, its directory under engine/src/.
        srcs: Its sources, but those of `isolated_srcs`.
        hdrs: Its headers, included as "<name>/<header>".
        deps: The groups and libraries its headers or sources include.
        tests: Its Catch2 sources, or None for a group with no test (say
            why beside it); an empty list fails.
        test_deps: What the test program needs beyond its group's.
        copts: The group's compile options: SQ_COPTS, or SQ_RAW_COPTS for
            the raw memory layer alone.
        defines: Definitions on the tests' build of the group alone (as
            SQ_CRASH_TEST_HOOKS): `:<name>_tested` has them, and passes
            them on to whatever links it; neither `:<name>` nor
            `:<name>_module` has them.
        test_args: The arguments the test program is run with (a Catch2
            test filter).
        data: The files the test program reads when it runs.
        isolated_srcs: Sources of the group that alone see some libraries,
            each mapped to those libraries (core's {"version.cpp":
            [":build_identity"]}, as CMake gives one source an include path
            of its own). Each is compiled in a private library of its own,
            `:<name>_<stem>` (with its `_module` and `_tested` twins), which
            the group's library links; no other source of the group, and
            nothing depending on it, sees those libraries.
    """
    if tests == None:
        pass
    elif not tests:
        fail("sq_group(name = \"{}\"): {}".format(name, _NO_TEST))

    # The copies of the group, each with its group dependencies' copies of
    # the same kind: the static library, the module's (every object kept)
    # and the tests' (with the test-only definitions). The tests' copy is
    # compiled only when something in it differs from the library: its own
    # definitions, or a group dependency's tested copy, whose definitions
    # reach it.
    tested_deps = [_copy_label(d, "_tested") for d in deps]
    copies = [
        struct(suffix = "", deps = deps, alwayslink = False, defines = []),
        struct(suffix = "_module", deps = [_copy_label(d, "_module") for d in deps], alwayslink = True, defines = []),
    ]
    if defines or [d for d in deps if _is_group(native.package_relative_label(d))]:
        copies.append(struct(suffix = "_tested", deps = tested_deps, alwayslink = False, defines = defines))
    else:
        native.alias(
            name = name + "_tested",
            actual = ":" + name,
            visibility = _TESTED_VISIBILITY,
        )

    for copy in copies:
        isolated = []
        if isolated_srcs:
            # The group's headers, for the isolated sources alone, as
            # textual headers: the group's library stays their one owner.
            cc_library(
                name = "{}_isolated_headers{}".format(name, copy.suffix),
                textual_hdrs = hdrs,
                strip_include_prefix = "/engine/src",
                deps = copy.deps,
                visibility = ["//visibility:private"],
            )
        for src, sees in isolated_srcs.items():
            stem = src.removesuffix(".cpp").replace("/", "_")
            isolated.append(":{}_{}{}".format(name, stem, copy.suffix))
            cc_library(
                name = "{}_{}{}".format(name, stem, copy.suffix),
                srcs = [src],
                copts = copts,
                local_defines = SQ_DEFINES,
                defines = copy.defines,
                implementation_deps = sees + [":{}_isolated_headers{}".format(name, copy.suffix)],
                deps = copy.deps,
                alwayslink = copy.alwayslink,
                visibility = ["//visibility:private"],
            )
        cc_library(
            name = name + copy.suffix,
            srcs = srcs,
            hdrs = hdrs,
            copts = copts,
            local_defines = SQ_DEFINES,
            defines = copy.defines,
            strip_include_prefix = "/engine/src",
            deps = copy.deps + isolated,
            alwayslink = copy.alwayslink,
            visibility = _TESTED_VISIBILITY if copy.suffix == "_tested" else ["//visibility:public"],
        )
    if tests == None:
        return

    cc_test(
        name = "test_" + name,
        srcs = tests,
        copts = copts,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        args = test_args,
        data = data,
        deps = [":" + name + "_tested"] + tested_deps + _TEST_LIBRARIES + test_deps,
        # Our groups and the test libraries linked into the program, as
        # CMake's static libraries are, never as shared libraries beside it.
        linkstatic = True,
        # CTest's TIMEOUT of 300 s (groups.cmake, SQ_TEST_TIMEOUT) is
        # `moderate`'s.
        size = "small",
        timeout = "moderate",
    )
