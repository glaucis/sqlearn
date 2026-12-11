"""DuckDB's unity groups for Bazel (part 5 of the build loop,
docs/plans/2026-12-11-build-loop-part-5-duckdb-in-bazel.md): the wrapper
DuckDB's CMake writes for each `add_library_unity` group,
`ub_<group>.cpp`, one `#include` a source, so a folder compiles as one
translation unit, as it does under DuckDB's own build.

- `sq_duckdb_unity(name, group, srcs, defines = {}, include_root)`: writes
  `ub_<group>.cpp`: each of `defines` as a `#define NAME VALUE` line, by
  name, then one `#include <path>` a source, in the order `srcs` gives them
  (CMake's: the order the folder's CMakeLists.txt lists them, which
  add_library_unity keeps), each path relative to `include_root`, a folder
  of the sources' repository. It returns the wrapper as its one file, and a
  `CcInfo` whose compilation context declares the sources as headers
  (textual ones) and gives the include root as an include folder (`-I`,
  MSVC's `/I`): a `cc_library` with the target in both its `srcs` and its
  `deps` compiles the wrapper, the sources it includes among the compile's
  inputs, so the sandbox holds them and Bazel's check of the included files
  takes them.

The includes are `<...>`, never `"..."`, and relative to the include root,
never absolute: no path of a checkout reaches the wrapper, so its compile is
the same in every checkout, and MSVC does not join the wrapper's own folder
to the path (it applies MAX_PATH to that joined path: DuckDB's
CMakeLists.txt, its comment on C1083).
"""

load("@bazel_skylib//lib:paths.bzl", "paths")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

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
        headers = depset(sources),
        direct_textual_headers = sources,
        includes = depset([root]),
    )
    return [
        DefaultInfo(files = depset([wrapper])),
        CcInfo(compilation_context = context),
    ]

sq_duckdb_unity = rule(
    implementation = _impl,
    doc = "DuckDB's unity wrapper of one group, `ub_<group>.cpp`, and a CcInfo that declares the sources it includes.",
    attrs = {
        "defines": attr.string_dict(
            doc = "The group's own definitions, NAME to VALUE, written as `#define` lines before the includes, by name.",
        ),
        "group": attr.string(
            doc = "The group's name, as add_library_unity names it (`duckdb_common_types`): the wrapper is `ub_<group>.cpp`.",
            mandatory = True,
        ),
        "include_root": attr.string(
            doc = "The folder of the sources' repository the includes are relative to (`external/duckdb`); a compile of the wrapper is given it as an include folder.",
            mandatory = True,
        ),
        "srcs": attr.label_list(
            doc = "The group's sources, in CMake's order.",
            allow_files = [".c", ".cc", ".cpp"],
            mandatory = True,
        ),
    },
    provides = [CcInfo],
)
