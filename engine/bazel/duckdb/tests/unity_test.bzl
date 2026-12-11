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
- `sq_duckdb_groups_test`: a test that DuckDB's src/ groups (an
  sq_duckdb_groups target) are as many as expected, each the sources of
  one folder found by pattern, every folder with sources a group, and the
  split folders, whose group leaves sources to another target, leaving out
  exactly the files named. It says what it found, passed or failed.
"""

load("@bazel_skylib//lib:paths.bzl", "paths")
load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel/duckdb:unity.bzl", "SqDuckdbGroupsInfo")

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

def _folder(source, include_root):
    """Return a source's folder, relative to its repository's `include_root`."""
    return paths.dirname(source.owner.name.removeprefix(include_root + "/"))

def _groups_impl(ctx):
    groups = ctx.attr.groups[SqDuckdbGroupsInfo].groups
    root = ctx.attr.include_root
    problems = []
    if len(groups) != ctx.attr.count:
        problems.append("{} groups, not {}".format(len(groups), ctx.attr.count))

    # Every source of the tree, by folder.
    tree = {}
    for source in ctx.files.sources:
        tree.setdefault(_folder(source, root), []).append(source.basename)

    seen = {}
    for group in groups:
        folders = sorted({_folder(source, root): True for source in group.sources})
        if len(folders) != 1:
            problems.append("{} takes the sources of {} folders, not one: {}".format(group.group, len(folders), ", ".join(folders)))
            continue
        folder = folders[0]
        if folder in seen:
            problems.append("{} and {} are both of {}".format(seen[folder], group.group, folder))
        seen[folder] = group.group
        taken = sorted([source.basename for source in group.sources])
        left = sorted([name for name in tree.get(folder, []) if name not in taken])
        strays = [name for name in taken if name not in tree.get(folder, [])]
        if strays:
            problems.append("{} takes {}, not among the tree's sources of {}".format(group.group, ", ".join(strays), folder))
        expected = sorted(ctx.attr.split.get(folder, []))
        if left != expected:
            problems.append("{} leaves out of {} {}, not {}".format(
                group.group,
                folder,
                ", ".join(left) or "nothing",
                ", ".join(expected) or "nothing",
            ))
    for folder in sorted(tree):
        if folder not in seen:
            problems.append("{} has sources and no group".format(folder))
    for folder in sorted(ctx.attr.split):
        if folder not in seen:
            problems.append("the split folder {} has no group".format(folder))

    said = "{} groups of DuckDB's src/, each a folder's sources ({} split): {}".format(
        len(groups),
        len(ctx.attr.split),
        "as expected" if not problems else "\n  " + "\n  ".join(problems),
    )
    windows = ctx.target_platform_has_constraint(ctx.attr._windows[platform_common.ConstraintValueInfo])
    script = ctx.actions.declare_file(ctx.label.name + (".bat" if windows else ".sh"))
    if windows:
        lines = ["@echo off"] + ["echo " + line for line in said.splitlines()] + ["exit /b {}".format(1 if problems else 0)]
        content = "\r\n".join(lines) + "\r\n"
    else:
        content = "#!/bin/sh\ncat <<'SQ_SAID'\n{}\nSQ_SAID\nexit {}\n".format(said, 1 if problems else 0)
    ctx.actions.write(script, content, is_executable = True)
    return [DefaultInfo(executable = script)]

sq_duckdb_groups_test = rule(
    implementation = _groups_impl,
    doc = "A test that DuckDB's src/ groups are `count`, each the sources of one folder, every folder with sources one group, and `split`'s folders leaving out exactly the files it names.",
    attrs = {
        "count": attr.int(
            doc = "The number of groups.",
            mandatory = True,
        ),
        "groups": attr.label(
            doc = "The groups, an sq_duckdb_groups target.",
            providers = [SqDuckdbGroupsInfo],
            mandatory = True,
        ),
        "include_root": attr.string(
            doc = "The folder of the sources' repository the groups' folders are relative to.",
            mandatory = True,
        ),
        "sources": attr.label_list(
            doc = "Every source of the tree the groups are of.",
            allow_files = True,
            mandatory = True,
        ),
        "split": attr.string_list_dict(
            doc = "Each folder whose group leaves sources out (another target compiles them), to the names it leaves out.",
        ),
        "_windows": attr.label(default = _WINDOWS),
    },
    test = True,
)
