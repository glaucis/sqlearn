"""sq_wheel: sqlearn's wheel, packed from the site folder (docs/specs/bazel.md
§6.6; docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md, "Settled
before this plan").

A rule of ours, not rules_python's `py_wheel`, which takes files rather than
the site folder and has no recipe for a binary wheel's tags. The packer,
engine/bazel/wheel.py, run by Bazel's own Python, writes every file of the
site folder (engine/bazel/site.bzl), its `METADATA` among them, and adds
`WHEEL`, `licenses/` and `RECORD`; the entries sorted and dated 1980-01-01,
so the same inputs give the same bytes. It strips nothing: the module's
own link strips it (engine/bazel/module.bzl).

Built in the release flavour whatever the command names
(engine/bazel/release.bzl), as the site is, so DuckDB is compiled once.

- `sq_wheel(name, site, licences, python_tag = "cp312", abi_tag = "abi3",
  platform_tag = "macosx_27_0_arm64")`: one output,
  `sqlearn-<version>-<python_tag>-<abi_tag>-<platform_tag>.whl`, the
  version the site's (`SqSiteInfo`), which names its dist-info folder.
"""

load(":release.bzl", "sq_release_transition")
load(":site.bzl", "SqSiteInfo")

def _wheel_impl(ctx):
    site = ctx.attr.site
    version = site[SqSiteInfo].version
    folder = site[DefaultInfo].files.to_list()
    if len(folder) != 1:
        fail("sq_wheel(name = \"{}\"): {} gives {} files, not the one site folder.\nFix: give site an sq_site target".format(
            ctx.label.name,
            ctx.attr.site,
            len(folder),
        ))
    tag = "-".join([ctx.attr.python_tag, ctx.attr.abi_tag, ctx.attr.platform_tag])
    for part in [version, ctx.attr.python_tag, ctx.attr.abi_tag, ctx.attr.platform_tag]:
        if not part or "-" in part or "/" in part:
            fail("sq_wheel(name = \"{}\"): \"{}\" cannot be a part of a wheel's name.\nFix: give a version and tags with no '-' or '/'".format(
                ctx.label.name,
                part,
            ))
    wheel = ctx.actions.declare_file("sqlearn-{}-{}.whl".format(version, tag))
    python = ctx.attr._python[DefaultInfo]

    arguments = ctx.actions.args()
    arguments.add("-I")
    arguments.add(ctx.file._packer)
    arguments.add("--site", folder[0].path)
    arguments.add("--version", version)
    arguments.add("--tag", tag)
    arguments.add_all(ctx.files.licences, before_each = "--licence")
    arguments.add("--out", wheel)
    ctx.actions.run(
        executable = ctx.file._python,
        arguments = [arguments],
        inputs = depset(
            [ctx.file._packer] + folder + ctx.files.licences,
            transitive = [python.files, python.default_runfiles.files],
        ),
        outputs = [wheel],
        mnemonic = "SqWheel",
        progress_message = "Packing sqlearn's wheel %{output}",
    )
    return [DefaultInfo(files = depset([wheel]))]

sq_wheel = rule(
    implementation = _wheel_impl,
    doc = "sqlearn's wheel: the site folder and its dist-info, packed the same way from the same inputs.",
    attrs = {
        "abi_tag": attr.string(default = "abi3"),
        "licences": attr.label_list(
            doc = "The licence files, each packed as dist-info/licenses/<its name>.",
            allow_files = True,
            mandatory = True,
        ),
        "platform_tag": attr.string(default = "macosx_27_0_arm64"),
        "python_tag": attr.string(default = "cp312"),
        "site": attr.label(
            doc = "The site folder (sq_site).",
            providers = [SqSiteInfo],
            mandatory = True,
        ),
        "_packer": attr.label(
            allow_single_file = True,
            default = Label("//engine/bazel:wheel.py"),
        ),
        # The packer's Python, Bazel's own, run on the machine that builds.
        "_python": attr.label(
            allow_single_file = True,
            cfg = "exec",
            default = Label("//engine/bazel/python:interpreter"),
        ),
    },
    cfg = sq_release_transition,
)
