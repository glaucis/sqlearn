"""Each header compiled alone, twice in a unit of its own (docs/specs/bazel.md
§6.4; docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md, task
5): Bazel's twin of engine/cmake/headers_alone.cmake's
sq_headers_alone_sources, "twice, so a missing guard fails".

Bazel's `parse_headers` compiles each header alone, so a header that leans on
an include it does not make fails the build; but a header parsed once never
shows a missing include guard. Here each header has a unit that includes it
twice and nothing else, so a header without its guard fails to compile.

- `sq_headers_twice(name, library, hdrs, copts, local_defines)`: for each of
  `hdrs`, a unit `<name>_units/<group>/<header>.cpp` that includes it
  twice, by its path from engine/src; the library `:<name>` compiling them
  against `library`, with the strict flags of a group outside the raw layer
  (SQ_COPTS), as CMake's units; `:<name>_test`, a build_test of it, so
  `bazel test`'s build compiles them in every by-change run
  (`--build_tests_only` builds nothing else); and `:<name>_cover_test`, the
  analysis test that every header `library` gives has its unit, including it
  twice, and that `:<name>` compiles it.
- `sq_twice_text(include)`: a unit's text.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@bazel_skylib//rules:build_test.bzl", "build_test")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load(":actions.bzl", "COMPILE", "arguments", "cpp_actions")
load(":flags.bzl", "SQ_COMPILER_INPUTS", "SQ_COPTS", "SQ_DEFINES")

# The groups' include root (sq_group's strip_include_prefix).
_ROOT = "engine/src/"

def sq_twice_text(include):
    """Return the text of the unit of the header included as `include`."""
    return "// {0} alone, twice (engine/bazel/headers_twice.bzl).\n#include \"{0}\"\n#include \"{0}\"\n".format(include)

_TwiceInfo = provider(
    doc = "The units of sq_headers_twice: each header's include path and its unit.",
    fields = {
        "units": "A dict of each header's include path to its unit's path.",
    },
)

def _include(file):
    """Return a header's path from engine/src, as a group's file includes it."""
    if not file.short_path.startswith(_ROOT):
        fail("{} lies outside engine/src: no group includes it by its path from there.\nFix: give sq_headers_twice the headers of a folder under engine/src".format(file.short_path))
    return file.short_path.removeprefix(_ROOT)

def _units_impl(ctx):
    units = {}
    outputs = []
    for header in ctx.files.hdrs:
        include = _include(header)
        unit = ctx.actions.declare_file("{}/{}.cpp".format(ctx.label.name, include.removesuffix(".hpp")))
        ctx.actions.write(unit, sq_twice_text(include))
        units[include] = unit.path
        outputs.append(unit)
    return [
        DefaultInfo(files = depset(outputs)),
        _TwiceInfo(units = units),
    ]

_units = rule(
    implementation = _units_impl,
    doc = "One unit a header, including it twice.",
    attrs = {
        "hdrs": attr.label_list(
            doc = "The headers, each under engine/src.",
            allow_files = [".hpp"],
            mandatory = True,
        ),
    },
)

def _cover_impl(ctx):
    env = analysistest.begin(ctx)
    info = ctx.attr.units[_TwiceInfo]
    headers = ctx.attr.library[CcInfo].compilation_context.direct_public_headers
    compiled = []
    for action in cpp_actions(env, [COMPILE]):
        argv = arguments(action)

        # Clang's -c, MSVC's /c, each before the source it compiles.
        compiled += [argv[i + 1] for i in range(len(argv) - 1) if argv[i] in ("-c", "/c")]
    for header in headers:
        # A header given at a _virtual_includes link ends as its include
        # path does; one given at its source, under engine/src.
        _, virtual, after = header.short_path.rpartition("/_virtual_includes/")
        include = after.partition("/")[2] if virtual else _include(header)
        unit = info.units.get(include)
        if unit == None:
            analysistest.fail(env, "{} gives {}, which has no unit including it twice.\nFix: give it to sq_headers_twice's hdrs (engine/bazel/headers_twice.bzl), as the library's hdrs".format(
                ctx.attr.library.label,
                include,
            ))
            continue

        # The text every unit is written with (_units_impl); the written
        # file itself is not readable at analysis, and its compile is
        # :<name>_test's.
        if sq_twice_text(include).count("#include \"{}\"".format(include)) != 2:
            analysistest.fail(env, "sq_twice_text does not include {} twice".format(include))
        if unit not in compiled:
            analysistest.fail(env, "{} does not compile {}, the unit of {}".format(
                ctx.attr.target_under_test.label,
                unit,
                include,
            ))
    if not headers:
        analysistest.fail(env, "{} gives no header".format(ctx.attr.library.label))
    return analysistest.end(env)

_cover_test = analysistest.make(
    _cover_impl,
    attrs = {
        "library": attr.label(providers = [CcInfo], mandatory = True),
        "units": attr.label(providers = [_TwiceInfo], mandatory = True),
    },
)

def sq_headers_twice(name, library, hdrs, local_defines = SQ_DEFINES, visibility = None):
    """Each of `hdrs` compiled alone, twice in a unit of its own.

    Args:
        name: The library's name, `<group>_headers_twice`.
        library: The library whose headers they are, which the units
            compile against.
        hdrs: Its headers, each under engine/src.
        local_defines: The definitions its own sources are compiled with.
        visibility: The library's visibility.
    """
    _units(
        name = name + "_units",
        hdrs = hdrs,
        visibility = ["//visibility:private"],
    )
    cc_library(
        name = name,
        srcs = [":" + name + "_units"],
        additional_compiler_inputs = SQ_COMPILER_INPUTS,
        copts = SQ_COPTS,
        local_defines = local_defines,
        deps = [library],
        visibility = visibility or ["//visibility:private"],
    )

    # Both are `just check local headers`' (validation/_bazel.py), by their
    # tag; neither is a check of the `check` tag, which reads files alone.
    build_test(
        name = name + "_test",
        targets = [":" + name],
        tags = ["check_headers"],
    )
    _cover_test(
        name = name + "_cover_test",
        target_under_test = ":" + name,
        library = library,
        units = ":" + name + "_units",
        tags = ["check_headers"],
    )
