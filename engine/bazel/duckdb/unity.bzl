"""DuckDB's unity groups for Bazel (part 5 of the build loop,
docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md): the wrapper
DuckDB's CMake writes for each `add_library_unity` group,
`ub_<group>.cpp`, one `#include` a source, so a folder compiles as one
translation unit, as it does under DuckDB's own build.

- `sq_duckdb_unity(name, group, srcs, defines = {}, preamble = [],
  include_root)`: writes `ub_<group>.cpp`: each of `defines` as a
  `#define NAME VALUE` line, by name, then one `#include "<name>"` a
  header of `preamble` (a generated header of the group's own
  definitions, whose values an action gives: the version group's,
  engine/bazel/third_party/duckdb_targets.bzl), linked beside the wrapper
  so no include folder of its reaches another compile, then one
  `#include <path>` a source, in the order `srcs` gives them (DuckDB's
  groups give them as their glob finds them, by name), each path relative
  to `include_root`, a folder of the sources' repository. It returns the
  wrapper as its one file, a `CcInfo` whose compilation context declares
  the sources and the preamble as headers (textual ones) and gives the
  include root as an include folder (`-I`, MSVC's `/I`), and an
  `SqDuckdbUnityInfo` naming the group and its sources: a
  `cc_library` with the target in both its `srcs` and its `deps` (or
  `implementation_deps`) compiles the wrapper, the files it includes among
  the compile's inputs, so the sandbox holds them and Bazel's check of the
  included files takes them.
- `SqDuckdbUnityInfo`: a group's name and its sources.
- `sq_duckdb_groups(name, groups)` and `SqDuckdbGroupsInfo`: the groups of a
  library, each its name and its sources, for the test that they are a
  folder's each (//engine/bazel/duckdb/tests:duckdb_groups_test).

A source's include is `<...>`, never `"..."`, and relative to the include root,
never absolute: no path of a checkout reaches the wrapper, so its compile is
the same in every checkout, and MSVC does not join the wrapper's own folder
to the path (it applies MAX_PATH to that joined path: DuckDB's
CMakeLists.txt, its comment on C1083).
"""

load("@bazel_skylib//lib:paths.bzl", "paths")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

SqDuckdbUnityInfo = provider(
    doc = "One unity group: its name and the sources its wrapper includes.",
    fields = {
        "group": "The group's name, `ub_<group>.cpp` its wrapper's.",
        "sources": "The sources its wrapper includes, in its order (Files).",
    },
)

SqDuckdbGroupsInfo = provider(
    doc = "The unity groups of a library.",
    fields = {
        "groups": "Each unity group's SqDuckdbUnityInfo, in the order given.",
        "per_file": "Each one-source unit's SqDuckdbUnityInfo, of the folders compiled file by file.",
    },
)

def _root_of(source, include_root):
    """Return the include root of a source: its repository's `include_root`, under its output root."""
    return paths.join(source.root.path, source.owner.workspace_root, include_root)

def _impl(ctx):
    sources = ctx.files.srcs
    if not sources:
        fail("sq_duckdb_unity(name = \"{}\") was given no source.\nFix: give it the group's sources in srcs".format(ctx.label.name))
    roots = {_root_of(source, ctx.attr.include_root): True for source in sources}
    if len(roots) != 1:
        fail("sq_duckdb_unity(name = \"{}\"): its sources lie in more than one repository or output root: {}.\nFix: give one group the sources of one repository".format(
            ctx.label.name,
            ", ".join(sorted(roots)),
        ))
    root = list(roots)[0]
    lines = ["#define {} {}".format(name, ctx.attr.defines[name]) for name in sorted(ctx.attr.defines)]

    # The preamble's headers, each linked beside the wrapper and included
    # as "<name>", found in the wrapper's own folder: no include folder of
    # theirs reaches the library's other compiles. The path cl joins is the
    # wrapper's folder and a short name, far under MSVC's limit.
    preamble = []
    for header in ctx.files.preamble:
        beside = ctx.actions.declare_file("{}/{}".format(ctx.label.name, header.basename))
        ctx.actions.symlink(output = beside, target_file = header)
        preamble.append(beside)
        lines.append("#include \"{}\"".format(header.basename))
    for source in sources:
        if not source.path.startswith(root + "/"):
            fail("sq_duckdb_unity(name = \"{}\"): {} is not under the include root {}.\nFix: give an include_root that holds every source".format(
                ctx.label.name,
                source.path,
                root,
            ))
        lines.append("#include <{}>".format(source.path.removeprefix(root + "/")))

    wrapper = ctx.actions.declare_file("{}/ub_{}.cpp".format(ctx.label.name, ctx.attr.group))
    ctx.actions.write(wrapper, "\n".join(lines) + "\n")
    context = cc_common.create_compilation_context(
        headers = depset(sources + preamble),
        direct_textual_headers = sources + preamble,
        includes = depset([root]),
    )
    return [
        DefaultInfo(files = depset([wrapper])),
        CcInfo(compilation_context = context),
        SqDuckdbUnityInfo(group = ctx.attr.group, sources = sources),
    ]

def _groups_impl(ctx):
    return [SqDuckdbGroupsInfo(
        groups = [group[SqDuckdbUnityInfo] for group in ctx.attr.groups],
        per_file = [unit[SqDuckdbUnityInfo] for unit in ctx.attr.per_file],
    )]

sq_duckdb_groups = rule(
    implementation = _groups_impl,
    doc = "The unity groups of a library, for a test of how its sources are grouped.",
    attrs = {
        "groups": attr.label_list(
            doc = "The library's sq_duckdb_unity targets.",
            providers = [SqDuckdbUnityInfo],
            mandatory = True,
        ),
        "per_file": attr.label_list(
            doc = "The library's one-source units, of the folders compiled file by file.",
            providers = [SqDuckdbUnityInfo],
        ),
    },
    provides = [SqDuckdbGroupsInfo],
)

sq_duckdb_unity = rule(
    implementation = _impl,
    doc = "DuckDB's unity wrapper of one group, `ub_<group>.cpp`, and a CcInfo that declares the sources it includes.",
    attrs = {
        "defines": attr.string_dict(
            doc = "The group's own definitions, NAME to VALUE, written as `#define` lines before the includes, by name.",
        ),
        "group": attr.string(
            doc = "The group's name (`duckdb_common_types`): the wrapper is `ub_<group>.cpp`.",
            mandatory = True,
        ),
        "include_root": attr.string(
            doc = "The folder of the sources' repository the includes are relative to (`external/duckdb`); a compile of the wrapper is given it as an include folder.",
            mandatory = True,
        ),
        "preamble": attr.label_list(
            doc = "Headers included after the defines, before the sources: a generated header of the group's own definitions.",
            allow_files = [".h", ".hpp"],
        ),
        "srcs": attr.label_list(
            doc = "The group's sources, in the order its wrapper includes them.",
            allow_files = [".cc", ".cpp"],
            mandatory = True,
        ),
    },
    provides = [CcInfo, SqDuckdbUnityInfo],
)
