"""The layering's manifest of Bazel's groups and its test (docs/specs/bazel.md
§6.4; docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md, task
5).

Bazel's `layering_check` refuses an include of a group not depended on, and
Bazel refuses a cycle; two rules of validation/_layering.py have no twin in
Bazel: a dependency none of the group's files include (stale: a change to it
reruns what it cannot affect), and an include climbing out with `..`. So:

- `sq_group_entry(name, group, depends, files)`: each `sq_group` writes its
  entry, its name, its folder (the package) and its group dependencies by
  name, with its files and its tests', which the check reads.
- `sq_groups_manifest(name, groups, shared)`: every entry gathered into one
  manifest (`<name>.json`), in the form of CMake's (validation/_groups.py's
  `read`), with the shared directories; its runfiles are every group's files.
- `sq_layering_test(name, manifest, folders)`: `python -m
  validation._layering --manifest <it> --folder <each folder under
  engine/src>` from the runfiles' root, which holds the groups' files: every
  rule of _layering.py, among them the stale dependencies and `..`; a folder
  under engine/src that no entry nor shared directory names fails it.
"""

load("@rules_python//python:py_test.bzl", "py_test")
load(":checks.bzl", "sq_before_checks")
load(":platforms.bzl", "sq_check_compatibility")

_GroupEntryInfo = provider(
    doc = "A group's entry in the layering's manifest.",
    fields = {
        "depends": "The groups it depends on, by name.",
        "dir": "Its folder, from the repository's root.",
        "files": "A depset of its files and its tests'.",
        "name": "Its name.",
    },
)

def _entry_impl(ctx):
    return [
        _GroupEntryInfo(
            name = ctx.attr.group,
            dir = ctx.label.package,
            depends = ctx.attr.depends,
            files = depset(ctx.files.files),
        ),
        DefaultInfo(files = depset(ctx.files.files)),
    ]

sq_group_entry = rule(
    implementation = _entry_impl,
    doc = "A group's entry in the layering's manifest: its name, folder, group dependencies and files.",
    attrs = {
        "depends": attr.string_list(doc = "The groups it depends on, by name."),
        "files": attr.label_list(
            doc = "Its files and its tests', which the check reads.",
            allow_files = True,
        ),
        "group": attr.string(doc = "The group's name.", mandatory = True),
    },
)

def _manifest_impl(ctx):
    entries = [g[_GroupEntryInfo] for g in ctx.attr.groups]
    manifest = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.write(manifest, json.encode_indent({
        "groups": [
            {
                "bench": [],
                "depends": e.depends,
                "dir": e.dir,
                "name": e.name,
                "python_tests": [],
                "validation": [],
            }
            for e in entries
        ],
        "shared": ctx.attr.shared,
    }) + "\n")
    return [DefaultInfo(
        files = depset([manifest]),
        runfiles = ctx.runfiles(
            files = [manifest],
            transitive_files = depset(transitive = [e.files for e in entries]),
        ),
    )]

sq_groups_manifest = rule(
    implementation = _manifest_impl,
    doc = "The layering's manifest of every group's entry, and the shared directories.",
    attrs = {
        "groups": attr.label_list(
            doc = "Each group's entry (sq_group's `:<name>_layering`).",
            providers = [_GroupEntryInfo],
            mandatory = True,
        ),
        "shared": attr.string_list(
            doc = "The folders no group may include, from the repository's root.",
        ),
    },
)

_LAYERING = Label("//validation:_layering.py")

def sq_layering_test(name, manifest, folders, **kwargs):
    """The layering check on Bazel's manifest of the groups.

    Args:
        name: The test's name.
        manifest: The sq_groups_manifest target.
        folders: The name of each folder under engine/src.
        **kwargs: The py_test's other attributes.
    """
    sq_before_checks("sq_layering_test", name)
    args = ["--root", ".", "--manifest", "$(rootpath {})".format(manifest)]
    for folder in folders:
        args += ["--folder", folder]
    py_test(
        name = name,
        size = "small",
        srcs = [_LAYERING],
        main = _LAYERING,
        args = args,
        data = [manifest],
        deps = [Label("//validation:lib")],
        # _layering lists the files by git, and falls back to every file
        # when there is no repository. Bazel's runfiles are no checkout, but
        # an output base inside a repository's ignored folder would list
        # none, and the check would pass on nothing: git is refused.
        env = {"GIT_DIR": "/nonexistent"},
        # validation/ has its own __init__.py: none is made.
        legacy_create_init = 0,
        # The layering is today's analysis's second step (validation/_checks.py).
        tags = [
            "check",
            "check_analysis",
        ],
        # No check runs on Windows (ruling 9 of part 8a's plan), and the
        # layering stays Clang's (ruling 15).
        target_compatible_with = sq_check_compatibility(kwargs.pop("target_compatible_with", [])),
        **kwargs
    )
