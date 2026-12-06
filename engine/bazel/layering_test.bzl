"""sq_layering_entry_test: an analysis test that a group's entry in the
layering's manifest (engine/bazel/layering.bzl's sq_group_entry, made by
engine/bazel/group.bzl's sq_group as `:<group>_layering`) holds a file of
its folder that is no `.cpp` or `.hpp`, as validation/_layering.py reads
every file git lists in the folder, whatever its suffix (4b2df04): a `.h`,
a `.inc` or a `.mm` includes as a `.hpp` does.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")

def _entry_impl(ctx):
    env = analysistest.begin(ctx)
    files = [f.short_path for f in analysistest.target_under_test(env)[DefaultInfo].files.to_list()]
    asserts.true(
        env,
        ctx.attr.expected in files,
        "{} is not among {}'s files: {}.\nFix: give sq_group_entry every file of the group's folder (`:<group>_files`, engine/bazel/group.bzl)".format(
            ctx.attr.expected,
            analysistest.target_under_test(env).label,
            files,
        ),
    )
    return analysistest.end(env)

_entry_test = analysistest.make(
    _entry_impl,
    attrs = {"expected": attr.string()},
)

def sq_layering_entry_test(name, target_under_test, expected):
    """A group's layering entry holds `expected`, a file no C++ suffix names.

    Args:
        name: The test's name.
        target_under_test: The group's `:<group>_layering`.
        expected: The file's path from the repository's root.
    """
    _entry_test(
        name = name,
        target_under_test = target_under_test,
        expected = expected,
    )
