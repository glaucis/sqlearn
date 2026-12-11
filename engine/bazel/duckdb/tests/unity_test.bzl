"""The tests of DuckDB's unity wrappers (engine/bazel/duckdb/unity.bzl).

- `sq_unity_wrapper_test`: an analysis test that a wrapper's lines are
  exactly `lines`, the defines' `#define` lines first, then one
  `#include <...>` a source in the order given (CMake's), and that its
  `CcInfo` declares every source it includes, and the include root, so the
  compile that includes them is given them as inputs and finds them.
- `sq_unity_paths_test`: a test that the longest path a wrapper's include
  reaches, `<include root>/<source path>`, joined to an output root
  (Windows' `D:/sqb/<hash>/execroot/_main/`, as Bazel's execroot is there),
  is under MSVC's 260 characters (MAX_PATH; DuckDB's CMakeLists.txt, its
  comment on C1083). It says the longest it measured, passed or failed.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

def _impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    label = target.label
    wrappers = target[DefaultInfo].files.to_list()
    if [f.basename for f in wrappers] != [ctx.attr.wrapper]:
        analysistest.fail(env, "{} gives {}, not the one wrapper {}".format(
            label,
            [f.basename for f in wrappers],
            ctx.attr.wrapper,
        ))
        return analysistest.end(env)
    wrapper = wrappers[0]
    writes = [a for a in analysistest.target_actions(env) if wrapper in a.outputs.to_list()]
    if len(writes) != 1 or writes[0].content == None:
        analysistest.fail(env, "{} writes {} by no action whose content is known at analysis".format(label, wrapper.short_path))
        return analysistest.end(env)
    lines = writes[0].content.splitlines()
    if lines != ctx.attr.lines:
        analysistest.fail(env, "{}'s wrapper is not the expected one.\nExpected:\n  {}\nWritten:\n  {}".format(
            label,
            "\n  ".join(ctx.attr.lines),
            "\n  ".join(lines),
        ))

    context = target[CcInfo].compilation_context
    headers = {f.path: True for f in context.headers.to_list()}
    missing = [f.path for f in ctx.files.sources if f.path not in headers]
    if missing:
        analysistest.fail(env, "{}'s CcInfo does not declare the sources its wrapper includes: {}".format(label, ", ".join(missing)))
    roots = context.includes.to_list()
    if [r for r in roots if not r.endswith(ctx.attr.root)] or len(roots) != 1:
        analysistest.fail(env, "{}'s CcInfo gives the include folders {}, not the one root ending {}".format(label, roots, ctx.attr.root))
    return analysistest.end(env)

_wrapper_test = analysistest.make(
    _impl,
    attrs = {
        "lines": attr.string_list(
            doc = "The wrapper's lines, exactly.",
            mandatory = True,
        ),
        "root": attr.string(
            doc = "The end of the one include folder its CcInfo gives: the include root, under its repository.",
            mandatory = True,
        ),
        "sources": attr.label_list(
            doc = "The sources its CcInfo must declare.",
            allow_files = True,
            mandatory = True,
        ),
        "wrapper": attr.string(
            doc = "The wrapper's file name, `ub_<group>.cpp`.",
            mandatory = True,
        ),
    },
)

def sq_unity_wrapper_test(name, target_under_test, wrapper, lines, sources, root, **kwargs):
    """The analysis test of one sq_duckdb_unity target's wrapper and CcInfo.

    Args:
        name: The test's name.
        target_under_test: The sq_duckdb_unity target.
        wrapper: The wrapper's file name, `ub_<group>.cpp`.
        lines: The wrapper's lines, exactly.
        sources: The sources its CcInfo must declare.
        root: The end of its one include folder.
        **kwargs: The test's common attributes.
    """
    _wrapper_test(
        name = name,
        target_under_test = target_under_test,
        wrapper = wrapper,
        lines = lines,
        sources = sources,
        root = root,
        **kwargs
    )

_WINDOWS = "@platforms//os:windows"

def _paths_impl(ctx):
    longest = ""
    for source in ctx.files.srcs:
        path = ctx.attr.output_root + source.path
        if len(path) > len(longest):
            longest = path
    if not longest:
        fail("sq_unity_paths_test(name = \"{}\") was given no source.\nFix: give it the sources the wrappers include".format(ctx.label.name))
    passed = len(longest) < ctx.attr.limit
    said = "The longest path a wrapper's include reaches: {} characters ({} the limit, {}): {}".format(
        len(longest),
        "under" if passed else "NOT under",
        ctx.attr.limit,
        longest,
    )
    windows = ctx.target_platform_has_constraint(ctx.attr._windows[platform_common.ConstraintValueInfo])
    script = ctx.actions.declare_file(ctx.label.name + (".bat" if windows else ".sh"))
    if windows:
        content = "@echo off\r\necho {}\r\nexit /b {}\r\n".format(said, 0 if passed else 1)
    else:
        content = "#!/bin/sh\necho '{}'\nexit {}\n".format(said.replace("'", "'\\''"), 0 if passed else 1)
    ctx.actions.write(script, content, is_executable = True)
    return [DefaultInfo(executable = script)]

sq_unity_paths_test = rule(
    implementation = _paths_impl,
    doc = "A test that every wrapper include's whole path, under `output_root`, is under `limit` characters; it says the longest.",
    attrs = {
        "limit": attr.int(
            doc = "The limit, MSVC's MAX_PATH: a path must be shorter.",
            default = 260,
        ),
        "output_root": attr.string(
            doc = "The execroot a compile runs in, ending in `/`: a source's path is joined to it.",
            mandatory = True,
        ),
        "srcs": attr.label_list(
            doc = "The sources the wrappers include.",
            allow_files = True,
            mandatory = True,
        ),
        "_windows": attr.label(default = _WINDOWS),
    },
    test = True,
)
