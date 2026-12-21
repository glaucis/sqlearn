"""sq_group, the one macro every C++ group of engine/src/ uses
(docs/specs/bazel.md, §6.4): Bazel's form of CMake's sq_add_group, which
it replaced.

A group gives these targets in its package:

- `:<name>`, the development copy: the static library, with our flags and
  the group's test-only `defines` (SQ_CRASH_TEST_HOOKS, SQ_LINALG_VARIANTS),
  compiled against the other groups' development copies, whose definitions
  reach it as CMake's PUBLIC ones do. A program takes only the objects it
  uses (as CMake's archive). Tests, replays and benchmarks link it, as every
  program of a CMake preset linked the libraries that carry the test-only
  definitions.
- `:<name>_module`, the shipped objects: the same sources with no test-only
  definition and every object kept (alwayslink), against the other groups'
  `_module` copies, as sq_add_to_module compiles every object of a group
  into _duckdb. Tagged `manual`, so `bazel build //...` compiles it only
  for what links it (the module, part 2); seen by the groups, the
  extension, the bindings, the module and the SQL tests alone.
- `:test_<name>`, the Catch2 program of its tests, with RapidCheck, linked
  statically with the flavour's link options (SQ_LINKOPTS), against the
  development copies: a program, named as CMake's (raw's test reads its own
  name), and `:<name>_test`, CTest's test_<name>, which runs it through the
  launcher that puts the flavour's sanitizer options before the user's
  (sq_launched_test, engine/bazel/compile_test.bzl); neither in a flavour
  of `skip_flavors`;
- `:leaks_<name>`, macOS's `leaks` on the release program (sq_leaks_test,
  engine/bazel/leaks.bzl), tagged `full`; not for a group that says why in
  its `skip_leaks`;
- `:test_<name>_flavours`, which says whether the two are built in the
  flavour at hand, and whether `:leaks_<name>` is, for
  //engine/bazel/tests:crash_out_of_tysan_test and crash_out_of_leaks_test;
- `:<name>_sources`, every C++ source and header in the group's folder,
  compiled or not, which the C++ coverage gate reads
  (//engine:coverage_test, engine/bazel/coverage.bzl): a `.cpp` there that
  no program compiles is named unmeasured, and the headers are what
  llvm-cov's report of engine/src finds;
- `:<name>_headers_twice`, each header compiled alone, twice in a unit of
  its own, so a header without its guard fails (sq_headers_twice,
  engine/bazel/headers_twice.bzl), with its build_test
  `:<name>_headers_twice_test` and its analysis test
  `:<name>_headers_twice_cover_test`;
- `:<name>_layering`, its entry in the layering's manifest (//engine:groups,
  engine/bazel/layering.bzl): its name, folder and group dependencies, and
  its files and its tests', every file of each folder whatever its suffix
  (`:<name>_files`), as validation/_layering.py reads every file git lists;
- for a group with `isolated_srcs` (core alone, for version.cpp), private
  libraries beside each copy: `:<name>_<stem>` for each isolated source,
  with its `_module` twin, and `:<name>_isolated_headers` with its twin,
  the group's headers for those sources alone.

And the tests that hold them, made here so no group can leave one out:

- `<name>_args_test`, `<name>_module_args_test`, `test_<name>_args_test`,
  and `<name>_<stem>_args_test` with its `_module` twin for each isolated
  source: each library's and the program's compile, archive and link lines
  hold the toolchains' allow-lists (engine/bazel/toolchain/probe/allowed.bzl),
  the package's features' arguments and exactly the flags and definitions
  engine/bazel/flags.bzl gives a group in the flavour built: a flag that
  reaches a group from anywhere else fails it. A development copy and its
  program may carry exactly the test-only definitions that reach them (the
  group's own `defines` and its group dependencies', transitively:
  `_PASSED_ON`); core none. The development copies are
  read in the flavour the command names; the module's in release, the one
  flavour they are built in, whatever the command names.
- `test_<name>_copies_test`: the program links the development copies of
  its group and of the groups it depends on, never a module's
  (sq_copies_test, engine/bazel/copies_test.bzl).
- clang-tidy's test of each translation unit (engine/bazel/tidy.bzl):
  `<name>_tidy_<stem>` of each source, read from the development copy's
  compile in the flavour the command names; `<name>_<stem>_tidy_<stem>`
  of each isolated source, from its private library's; and
  `test_<name>_tidy_<stem>` of each test source, from the test program's
  (macOS's alone for `macos_tests`); and beside each its
  include-what-you-use test, `<...>_includes_<stem>`, macOS's alone.

The compile options are chosen by the group's name, as CMake does: raw, the
one layer allowed raw memory (ADR 0065), takes SQ_RAW_COPTS, without
-Wunsafe-buffer-usage; every other group SQ_COPTS. A group cannot give its
own.

On Windows (part 8a of docs/plans/2026-12-03-bazel.md) a group builds what
CMake builds there: `not_on_windows` names what macOS and Linux alone build
(raw's BLAS, LAPACK and alternate signal stack, crash's POSIX handler),
`windows_alone` what Windows alone builds (raw's stack walk, crash's Windows
handler, with no clang-tidy test: no check runs there), and `windows_skipped`
a group not built there at all (gram and linalg). A test program there adds
SQ_TEST_PROGRAM_COPTS (MSVC's /wd4702) and, in MSVC's debug, links the debug
heap's leak check (SQ_TEST_PROGRAM_DEPS), as CMake gave every test
program under MSVC; `test_args_on_windows` gives its arguments in one of
MSVC's flavours (crash's `~[dies]` in dev, CMake's ARGS).

A group dependency is a label under engine/src/; any other (a third-party
library, //engine/bazel/blas) is the same for every copy.

Its headers are found from the include root engine/src ("core/error.hpp"),
on a `-I` path as CMake's, never `-isystem`: our warnings still reach our
headers wherever they are included.

Bazel's `deps` are transitive for linking, so a test program links what
its group needs. The layering check (the package's `layering_check`
feature) wants each file's includes declared by its own target, as
CMake's DEPENDS: name in `deps` every group whose headers the group
includes, and the test program gets them too.
"""

load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("//engine/bazel/toolchain/probe:allowed.bzl", "ARCHIVE_ALLOWED", "COMPILE_ALLOWED", "FEATURES", "LINK_ALLOWED")
load("//engine/bazel/toolchain/probe:args_test.bzl", "sq_args_test")
load(":compile_test.bzl", "sq_launched_test")
load(":copies_test.bzl", "sq_copies_test")
load(":flags.bzl", "SQ_COMPILER_INPUTS", "SQ_COPTS", "SQ_DEFINES", "SQ_FLAVORS", "SQ_LINKOPTS", "SQ_MSVC_FLAVORS", "SQ_PROGRAM_DEPS", "SQ_PROGRAM_DEPS_LINK", "SQ_RAW_COPTS", "SQ_TEST_PROGRAM_COPTS", "SQ_TEST_PROGRAM_DEPS")
load(":headers_twice.bzl", "sq_headers_twice")
load(":layering.bzl", "sq_group_entry")
load(":leaks.bzl", "SQ_LEAKS_COMPATIBLE", "sq_leaks_test")
load(":platforms.bzl", "SQ_BLAS_LINK", "SQ_CPPTRACE_DEFINES", "SQ_CPPTRACE_LINK", "SQ_MSVC_WHOLE_ARCHIVE", "SQ_NOT_ON_WINDOWS", "SQ_PSAPI_LINK", "sq_by_place")
load(":tidy.bzl", "sq_tidy_tests")

# What every test program links besides its group: Catch2 with its main,
# and RapidCheck with its Catch2 header, compiled from the submodules
# (engine/bazel/third_party/).
_TEST_LIBRARIES = [
    "@catch2",
    "@catch2//:catch2_main",
    "@rapidcheck",
    "@rapidcheck//:rapidcheck_catch",
]

_NO_TEST = "a group without a test: say `tests = None` and why"

# The group allowed raw memory, which takes SQ_RAW_COPTS (chosen by name,
# as CMake chose it).
_RAW = "raw"

# The test-only definitions a group may give its development copy. Each
# reaches the copies built on it, as CMake's PUBLIC definitions do, so a
# development copy's lines may carry any of them; the module's carry none,
# and the variants_on_* tests hold which copy carries which.
_TEST_ONLY_DEFINES = [
    "SQ_CRASH_TEST_HOOKS",
    "SQ_LINALG_VARIANTS",
]

# The test-only definitions each group's development copy passes on: its own
# `defines` and those of its group dependencies, transitively, as CMake's
# PUBLIC definitions reach. A group's args tests allow exactly its entry, so
# a definition that reaches it from nowhere fails them. sq_group checks its
# own entry against its `defines` and its dependencies' entries, so the
# table cannot go stale unseen.
_PASSED_ON = {
    "agg": [],
    "core": [],
    "crash": [
        "SQ_CRASH_TEST_HOOKS",
        "SQ_LINALG_VARIANTS",
    ],
    "dist": [],
    "gram": ["SQ_LINALG_VARIANTS"],
    "group": [],
    "linalg": ["SQ_LINALG_VARIANTS"],
    "memory": [],
    "names": [],
    "raw": ["SQ_LINALG_VARIANTS"],
    "select": [],
}

# The definitions a third-party library passes on to whatever compiles
# against it (engine/bazel/third_party/), allowed on the lines of a group
# that names it in `deps`.
_DEPENDENCY_DEFINES = {
    "@boost_math": ["BOOST_MATH_STANDALONE"],
    "@cpptrace": SQ_CPPTRACE_DEFINES,
}

# The link options a third-party library gives whatever links it, allowed on
# the link of a group's program that names it in `deps`: cpptrace's libdl
# on Linux (engine/bazel/third_party/cpptrace.BUILD), where glibc 2.28 keeps
# dladdr1 in a library of its own, and dbghelp on Windows; none on macOS.
_DEPENDENCY_LINKS = {
    "@cpptrace": SQ_CPPTRACE_LINK,
}

# The link options a library outside our flags, or raw itself, gives a
# program that links a group: those of //engine/bazel/blas, which raw links
# and so every group's program: Accelerate on macOS, and OpenBLAS's libm on
# Linux (its archive is an input of the link, not an option); and raw's
# psapi on Windows, where its loaded modules' table reads it.
_DEPENDENCY_LINKOPTS = SQ_BLAS_LINK + SQ_PSAPI_LINK

# MSVC's debug heap's leak check (SQ_TEST_PROGRAM_DEPS), which a test
# program keeps whole in debug on Windows: the link's form of a library
# kept whole, there alone.
_LEAK_CHECK_LINK = select({
    Label("//engine:debug_on_windows"): SQ_MSVC_WHOLE_ARCHIVE,
    "//conditions:default": [],
})

# What `not_on_windows` and `windows_alone` may name.
_NOT_ON_WINDOWS_KEYS = ("defines", "deps", "srcs", "tests")
_WINDOWS_ALONE_KEYS = ("srcs", "tests")

# The module's copies are for the other groups' module copies, the four
# packages of part 2 that build the one binary from them, and the test
# programs of the expression, hand-over, session, step, compositor and built-in
# steps' libraries, which link the copies the module ships, as the libraries
# they test do (engine/tests/expr, engine/tests/feed, engine/tests/session,
# engine/tests/step, engine/tests/compose, engine/tests/steps).
_MODULE_VISIBILITY = [
    "//engine/extension:__pkg__",
    "//engine/module:__pkg__",
    "//engine/sqllogic:__pkg__",
    "//engine/src:__subpackages__",
    "//engine/tests/compose:__pkg__",
    "//engine/tests/expr:__pkg__",
    "//engine/tests/feed:__pkg__",
    "//engine/tests/session:__pkg__",
    "//engine/tests/step:__pkg__",
    "//engine/tests/steps:__pkg__",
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

SqTestFlavoursInfo = provider(
    doc = "Whether a group's test program and test are built in the flavour at hand.",
    fields = {
        "built": "Whether they are compatible here.",
        "group": "The group's name.",
        "leaks": "Whether its `:leaks_<group>` is made and compatible here.",
    },
)

_INCOMPATIBLE = Label("@platforms//:incompatible")

def _test_flavours_impl(ctx):
    built = _INCOMPATIBLE not in [c.label for c in ctx.attr.constraints]

    # The leaks test's constraints are its own and the group's test's,
    # read apart: both may name @platforms//:incompatible at once.
    return [SqTestFlavoursInfo(
        built = built,
        group = ctx.attr.group,
        leaks = ctx.attr.leaks and built and _INCOMPATIBLE not in [c.label for c in ctx.attr.leaks_constraints],
    )]

# Never incompatible itself: it reads the very constraints the group's test
# is given, so a test of the flavours a group's test leaves sees one skipped.
_test_flavours = rule(
    implementation = _test_flavours_impl,
    doc = "A group's test's constraints, as they resolve in the flavour at hand.",
    attrs = {
        "constraints": attr.label_list(doc = "The test's target_compatible_with."),
        "group": attr.string(mandatory = True),
        "leaks": attr.bool(doc = "Whether the group has a `:leaks_<group>`."),
        "leaks_constraints": attr.label_list(doc = "Its target_compatible_with beyond the group's test's."),
    },
)

def _windows_or_not(what, elsewhere, windows):
    """Return a select of `elsewhere` on macOS and Linux, `windows` on Windows."""
    return sq_by_place(
        what,
        macos_arm64 = elsewhere,
        linux_x86_64 = elsewhere,
        linux_aarch64 = elsewhere,
        windows_x86_64 = windows,
        windows_aarch64 = windows,
    )

def sq_group(
        name,
        srcs,
        hdrs,
        deps = [],
        tests = [],
        macos_tests = [],
        test_deps = [],
        defines = [],
        test_args = [],
        test_args_by_flavor = {},
        test_args_on_windows = {},
        test_defines_by_flavor = {},
        skip_flavors = {},
        skip_leaks = None,
        data = [],
        isolated_srcs = {},
        linkopts = [],
        not_on_windows = {},
        windows_alone = {},
        windows_skipped = None):
    """A group of engine/src/: its two copies, its test program and their tests.

    Each copy comes with the private libraries of its `isolated_srcs`; the
    module's docstring lists every target by name.

    Args:
        name: The group's name, its directory under engine/src/. raw takes
            SQ_RAW_COPTS, every other group SQ_COPTS.
        srcs: Its sources, but those of `isolated_srcs`.
        hdrs: Its headers, included as "<name>/<header>".
        deps: The groups and libraries its headers or sources include.
        tests: Its Catch2 sources, or None for a group with no test (say
            why beside it); an empty list fails.
        macos_tests: Catch2 sources its test program compiles on macOS
            alone (say why beside it): their clang-tidy tests are macOS's
            alone too.
        test_deps: What the test program needs beyond its group's.
        defines: Test-only definitions (one of _TEST_ONLY_DEFINES), on the
            development copy alone: `:<name>` has them and passes them on to
            whatever links it; `:<name>_module` never has them.
        test_args: The arguments the test program is run with (a Catch2
            test filter).
        test_args_by_flavor: More arguments in one flavour, after
            `test_args`: {"tsan": ["~[signals]"]}. Say why beside it.
        test_defines_by_flavor: Definitions of the test program's own
            sources in one flavour: {"coverage": ["SQ_COVERAGE"]}, as CMake
            gives test_crash. Say why beside it.
        skip_flavors: The flavours that build neither the test program
            nor its test, each with why: {"tysan": "<why>"}. Every other
            flavour runs it (//engine/bazel/tests:crash_out_of_tysan_test
            holds which group leaves which).
        skip_leaks: Why the group has no `:leaks_<name>`, or None: every
            group with tests runs under macOS's leaks in release
            (//engine/bazel/tests:crash_out_of_leaks_test holds which
            group leaves it).
        data: The files the test program reads when it runs.
        isolated_srcs: Sources of the group that alone see some libraries,
            each mapped to those libraries (core's {"version.cpp":
            [":build_identity"]}, as CMake gives one source an include path
            of its own). Each is compiled in a private library of its own,
            `:<name>_<stem>` (with its `_module` twin), which the group's
            library links; no other source of the group, and nothing
            depending on it, sees those libraries.
        test_args_on_windows: More arguments in one flavour on Windows (one
            of MSVC's), after the others: {"dev": ["~[dies]"]}, as CMake's
            ARGS under MSVC. Say why beside it.
        linkopts: The link options the group's library gives whatever links
            it, as CMake's PUBLIC libraries (raw's psapi on Windows); a
            select by place, one value a place.
        not_on_windows: What macOS and Linux build and Windows does not, as
            CMake's `if(WIN32)` and SQ_BLAS give them: "srcs" and "tests"
            (the library's and the program's sources), "deps" (libraries,
            never a group) and "defines" (test-only definitions, one of
            _TEST_ONLY_DEFINES). Say why beside each.
        windows_alone: What Windows alone builds: "srcs" and "tests". No
            clang-tidy test is made of them (ruling 9 of part 8a's plan:
            //:checks_cover_test names them).
        windows_skipped: Why the group is not built on Windows at all, or
            None: its libraries, program and tests are incompatible there,
            and so is whatever links them (gram and linalg, over BLAS and
            LAPACK, which CMake's SQ_BLAS leaves off there).
    """
    if tests == None:
        pass
    elif not tests:
        fail("sq_group(name = \"{}\"): {}".format(name, _NO_TEST))
    for given, keys, what in [
        (not_on_windows, _NOT_ON_WINDOWS_KEYS, "not_on_windows"),
        (windows_alone, _WINDOWS_ALONE_KEYS, "windows_alone"),
    ]:
        unknown = [k for k in given if k not in keys]
        if unknown:
            fail("sq_group(name = \"{}\"): {} names {}.\nFix: one of {}".format(name, what, ", ".join(unknown), ", ".join(keys)))
    if windows_skipped != None and not windows_skipped:
        fail("sq_group(name = \"{}\"): windows_skipped gives no reason.\nFix: say why the group is not built on Windows, or leave it None".format(name))
    unknown = [f for f in test_args_on_windows if f not in SQ_MSVC_FLAVORS]
    if unknown:
        fail("sq_group(name = \"{}\"): test_args_on_windows names {}, no flavour of MSVC's.\nFix: one of {}".format(name, ", ".join(unknown), ", ".join(SQ_MSVC_FLAVORS)))
    elsewhere_srcs = not_on_windows.get("srcs", [])
    elsewhere_tests = not_on_windows.get("tests", [])
    elsewhere_deps = not_on_windows.get("deps", [])
    elsewhere_defines = not_on_windows.get("defines", [])
    windows_srcs = windows_alone.get("srcs", [])
    windows_tests = windows_alone.get("tests", [])
    groups_elsewhere = [d for d in elsewhere_deps if _is_group(native.package_relative_label(d))]
    if groups_elsewhere:
        fail("sq_group(name = \"{}\"): not_on_windows names the groups {} among its deps.\nFix: a group is a dependency everywhere; leave out its sources instead".format(name, ", ".join(groups_elsewhere)))
    if tests == None and (elsewhere_tests or windows_tests):
        fail("sq_group(name = \"{}\"): a group without a test names tests by place.\nFix: give `tests` too".format(name))
    unknown = [d for d in defines + elsewhere_defines if d not in _TEST_ONLY_DEFINES]
    if unknown:
        fail("sq_group(name = \"{}\"): {} is no test-only definition.\nFix: one of {}; a definition of every build goes in engine/bazel/flags.bzl".format(
            name,
            ", ".join(unknown),
            ", ".join(_TEST_ONLY_DEFINES),
        ))

    for flavors, what in [
        (skip_flavors, "skip_flavors"),
        (test_args_by_flavor, "test_args_by_flavor"),
        (test_defines_by_flavor, "test_defines_by_flavor"),
    ]:
        unknown = [f for f in flavors if f not in SQ_FLAVORS]
        if unknown:
            fail("sq_group(name = \"{}\"): {} names {}, no flavour.\nFix: one of {}".format(name, what, ", ".join(unknown), ", ".join(SQ_FLAVORS)))
    if skip_leaks != None and not skip_leaks:
        fail("sq_group(name = \"{}\"): skip_leaks gives no reason.\nFix: say why its tests leave macOS's leaks, or leave it None".format(name))
    unsaid = [f for f, why in skip_flavors.items() if not why]
    if unsaid:
        fail("sq_group(name = \"{}\"): skip_flavors gives no reason for {}.\nFix: say why its tests leave that flavour".format(name, ", ".join(unsaid)))

    copts = SQ_RAW_COPTS if name == _RAW else SQ_COPTS

    # The test-only definitions that reach the development copy's lines:
    # its own (on any place) and its group dependencies', as _PASSED_ON
    # gives them; an args test allows them, so one a place leaves off passes.
    reached = {d: True for d in defines + elsewhere_defines}
    for dep in deps:
        label = native.package_relative_label(dep)
        if not _is_group(label):
            continue
        if label.name not in _PASSED_ON:
            fail("sq_group(name = \"{}\"): the group {} has no entry in _PASSED_ON.\nFix: add it, with the test-only definitions it passes on (engine/bazel/group.bzl)".format(name, label.name))
        for d in _PASSED_ON[label.name]:
            reached[d] = True
    reaching = sorted(reached)
    if sorted(_PASSED_ON.get(name, [None])) != reaching:
        fail("sq_group(name = \"{}\"): _PASSED_ON gives it {}, but its defines and its group dependencies give {}.\nFix: set its entry to {} (engine/bazel/group.bzl)".format(
            name,
            _PASSED_ON.get(name, "no entry"),
            reaching,
            reaching,
        ))
    dependency_defines = []
    dependency_links = []
    for dep in deps:
        dependency_defines += _DEPENDENCY_DEFINES.get(dep, [])
        dependency_links += _DEPENDENCY_LINKS.get(dep, [])

    # The two copies of the group, each with its group dependencies' copies
    # of the same kind: the development one (the test-only definitions),
    # held in the flavour the command names; and the module's (every object
    # kept, none of them), held in release whatever the command names, the
    # one flavour it is built in (the module and the SQL tests' program take
    # it through the transition to release), so every commit's run holds the
    # lines that ship.
    # What the libraries add by place: the sources and libraries macOS and
    # Linux alone build, and the sources Windows alone builds; the
    # definitions macOS and Linux alone give the development copy.
    place_srcs = _windows_or_not("the sources of the group " + name, elsewhere_srcs, windows_srcs) if elsewhere_srcs or windows_srcs else []
    place_deps = _windows_or_not("the libraries of the group " + name, elsewhere_deps, []) if elsewhere_deps else []
    place_defines = _windows_or_not("the test-only definitions of the group " + name, elsewhere_defines, []) if elsewhere_defines else []

    # Not on Windows at all (windows_skipped): every library of the group is
    # incompatible there, and so whatever links one.
    on_windows = SQ_NOT_ON_WINDOWS if windows_skipped else []

    copies = [
        struct(
            suffix = "",
            deps = deps,
            alwayslink = False,
            defines = defines + place_defines,
            in_release = False,
            tags = [],
            visibility = ["//visibility:public"],
        ),
        struct(
            suffix = "_module",
            deps = [_copy_label(d, "_module") for d in deps],
            alwayslink = True,
            defines = [],
            in_release = True,
            tags = ["manual"],
            visibility = _MODULE_VISIBILITY,
        ),
    ]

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
                tags = copy.tags,
                visibility = ["//visibility:private"],
            )
        for src, sees in isolated_srcs.items():
            stem = src.removesuffix(".cpp").replace("/", "_")
            isolated.append(":{}_{}{}".format(name, stem, copy.suffix))
            cc_library(
                name = "{}_{}{}".format(name, stem, copy.suffix),
                srcs = [src],
                additional_compiler_inputs = SQ_COMPILER_INPUTS,
                copts = copts,
                local_defines = SQ_DEFINES,
                defines = copy.defines,
                implementation_deps = sees + [":{}_isolated_headers{}".format(name, copy.suffix)],
                deps = copy.deps + place_deps,
                alwayslink = copy.alwayslink,
                tags = copy.tags,
                target_compatible_with = on_windows,
                visibility = ["//visibility:private"],
            )

            # Its lines, as its copy's: the group's args test reads the
            # group's own actions alone, never this library's.
            sq_args_test(
                name = "{}_{}{}_args_test".format(name, stem, copy.suffix),
                archive = ARCHIVE_ALLOWED,
                compile = COMPILE_ALLOWED + FEATURES + copts,
                defines = SQ_DEFINES + dependency_defines + (reaching if copy.suffix == "" else []),
                in_release = copy.in_release,
                target = ":{}_{}{}".format(name, stem, copy.suffix),
            )
        cc_library(
            name = name + copy.suffix,
            srcs = srcs + place_srcs,
            hdrs = hdrs,
            additional_compiler_inputs = SQ_COMPILER_INPUTS,
            copts = copts,
            local_defines = SQ_DEFINES,
            defines = copy.defines,
            strip_include_prefix = "/engine/src",
            deps = copy.deps + isolated + place_deps,
            linkopts = linkopts,
            alwayslink = copy.alwayslink,
            tags = copy.tags,
            target_compatible_with = on_windows,
            visibility = copy.visibility,
        )

        # Its compile and archive lines: the allow-lists and our flags alone.
        # A development copy may carry the test-only definitions that reach
        # it, its own or a group dependency's; the module's none.
        sq_args_test(
            name = "{}{}_args_test".format(name, copy.suffix),
            archive = ARCHIVE_ALLOWED,
            compile = COMPILE_ALLOWED + FEATURES + copts,
            defines = SQ_DEFINES + dependency_defines + (reaching if copy.suffix == "" else []),
            in_release = copy.in_release,
            target = ":" + name + copy.suffix,
        )

    # clang-tidy, a test a translation unit, each read from the compile of
    # the development copy that builds it, in the flavour the command names:
    # every source but Windows' alone (ruling 9 of part 8a's plan; no check
    # runs on Windows).
    sq_tidy_tests(target = ":" + name, srcs = srcs + elsewhere_srcs)
    for src in isolated_srcs:
        sq_tidy_tests(
            target = ":{}_{}".format(name, src.removesuffix(".cpp").replace("/", "_")),
            srcs = [src],
        )

    # Each header compiled alone, twice in a unit of its own, so a header
    # without its guard fails the by-change run (engine/bazel/headers_twice.bzl).
    sq_headers_twice(
        name = name + "_headers_twice",
        library = ":" + name,
        hdrs = hdrs,
    )

    # Its entry in the layering's manifest (//engine:groups,
    # engine/bazel/layering.bzl): its name, folder and group dependencies,
    # and the files the check reads, its own and its tests'.
    sq_group_entry(
        name = name + "_layering",
        group = name,
        depends = [
            native.package_relative_label(d).name
            for d in deps
            if _is_group(native.package_relative_label(d))
        ],
        files = [":" + name + "_files"] + (
            [] if tests == None else ["//engine/tests/{}:checked_files".format(name)]
        ),
        visibility = ["//engine:__pkg__"],
    )

    # Every file of the folder, whatever its suffix (a `.h`, a `.inc`, a
    # `.mm` includes as a `.hpp` does), for the layering's entry above.
    native.filegroup(
        name = name + "_files",
        srcs = native.glob(["**"], allow_empty = True),
        visibility = ["//visibility:private"],
    )

    # Every source and header of the folder, compiled or not, for the
    # coverage gate (engine/bazel/coverage.bzl).
    native.filegroup(
        name = name + "_sources",
        srcs = native.glob(
            ["**/*.cpp", "**/*.hpp"],
            allow_empty = True,
        ),
        visibility = ["//engine:__pkg__"],
    )
    if tests == None:
        return

    # The flavours the test leaves (skip_flavors): neither its program nor
    # its test is built there, as CMake gives the group no TESTS there.
    compatible = select(
        {Label("//engine:flavor_" + f): ["@platforms//:incompatible"] for f in skip_flavors} |
        {"//conditions:default": []},
    ) + on_windows
    program = "test_" + name
    program_defines = select(
        {Label("//engine:flavor_" + f): d for f, d in test_defines_by_flavor.items()} |
        {"//conditions:default": []},
    )

    # The program's copts: the group's, and MSVC's C4702 off. Its deps: in
    # MSVC's debug, the debug heap's leak check too.
    program_copts = copts + SQ_TEST_PROGRAM_COPTS
    cc_binary(
        name = program,
        srcs = tests + sq_by_place(
            "the Catch2 sources of a group's program by place",
            linux_aarch64 = elsewhere_tests,
            linux_x86_64 = elsewhere_tests,
            macos_arm64 = macos_tests + elsewhere_tests,
            windows_aarch64 = windows_tests,
            windows_x86_64 = windows_tests,
        ),
        additional_compiler_inputs = SQ_COMPILER_INPUTS,
        copts = program_copts,
        local_defines = SQ_DEFINES + program_defines,
        linkopts = SQ_LINKOPTS,
        deps = [":" + name] + deps + place_deps + _TEST_LIBRARIES + test_deps + SQ_PROGRAM_DEPS + SQ_TEST_PROGRAM_DEPS,
        # Our groups and the test libraries linked into the program, as
        # CMake's static libraries are, never as shared libraries beside it.
        linkstatic = True,
        testonly = True,
        target_compatible_with = compatible,
        # Read by report_lines_test (its .dSYM), hook_loaded_test and the
        # flags tests; core's and raw's by //engine:mutate_test.
        visibility = [
            "//engine:__pkg__",
            "//engine/bazel/tests:__pkg__",
        ],
    )
    sq_launched_test(
        name = name + "_test",
        run = ":" + program,
        programs = [":" + program],
        args = test_args + select(
            {Label("//engine:flavor_" + f): a for f, a in test_args_by_flavor.items()} |
            {"//conditions:default": []},
        ) + select(
            {Label("//engine:{}_on_windows".format(f)): a for f, a in test_args_on_windows.items()} |
            {"//conditions:default": []},
        ),
        data = data,
        # CTest's TIMEOUT of 300 s, before Bazel, is `moderate`'s.
        size = "small",
        timeout = "moderate",
        target_compatible_with = compatible,
    )

    # clang-tidy on each test source, read from the test program's compile,
    # but Windows' alone.
    sq_tidy_tests(target = ":" + program, srcs = tests + elsewhere_tests)
    sq_tidy_tests(
        target = ":" + program,
        srcs = macos_tests,
        target_compatible_with = ["@platforms//os:macos"],
    )

    # macOS's leaks on the release program, but where the group says why
    # not (skip_leaks).
    if skip_leaks == None:
        sq_leaks_test(
            name = "leaks_" + name,
            program = ":" + program,
            args = test_args,
            data = data,
            target_compatible_with = compatible,
        )
    _test_flavours(
        name = "test_{}_flavours".format(name),
        group = name,
        constraints = compatible,
        leaks = skip_leaks == None,
        leaks_constraints = SQ_LEAKS_COMPATIBLE,
        visibility = ["//engine/bazel/tests:__pkg__"],
    )

    # The program's compile and link lines, as its group's, with what the
    # flavour's own libraries add (TypeSanitizer's hook in tysan).
    sq_args_test(
        name = "test_{}_args_test".format(name),
        compile = COMPILE_ALLOWED + FEATURES + program_copts,
        link = LINK_ALLOWED + SQ_LINKOPTS + _DEPENDENCY_LINKOPTS + dependency_links + SQ_PROGRAM_DEPS_LINK + _LEAK_CHECK_LINK,
        defines = SQ_DEFINES + dependency_defines + reaching + program_defines,
        target = ":" + program,
    )

    # It links the development copies alone: of its group and of each group
    # it depends on.
    sq_copies_test(
        name = "test_{}_copies_test".format(name),
        copy = "dev",
        groups = [name] + [
            native.package_relative_label(d).name
            for d in deps
            if _is_group(native.package_relative_label(d))
        ],
        target = ":" + program,
    )
