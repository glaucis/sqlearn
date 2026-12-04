"""sq_tested_copies_test: an analysis test that a test program links the
tests' copy of each group it names, `:<group>_tested`, and no other copy of
it (engine/bazel/group.bzl). CMake's presets put the test-only definitions
(SQ_LINALG_VARIANTS, SQ_CRASH_TEST_HOOKS) on the groups' libraries
themselves, so every program of a preset links the copy that carries them;
a program linking both a plain and a tested copy of one group would hold two
definitions of its functions, compiled two ways.

It reads the program's link: its inputs under engine/src/<group>/ must
include lib<group>_tested.a, and no other archive of the group (lib<group>.a,
its `_module` copy, its isolated sources' plain libraries) nor any object
compiled for one.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    links = [a for a in analysistest.target_actions(env) if a.mnemonic == "CppLink"]
    if not links:
        analysistest.fail(env, "{} has no link".format(label))
    for action in links:
        inputs = [f.short_path for f in action.inputs.to_list()]
        for group in ctx.attr.groups:
            folder = "engine/src/{}/".format(group)
            tested = "{}lib{}_tested.a".format(folder, group)
            if tested not in inputs:
                analysistest.fail(env, "{} does not link {}, the tests' copy of {}".format(label, tested, group))
            plain = []
            for path in inputs:
                if not path.startswith(folder):
                    continue
                base = path.removeprefix(folder)
                if base.startswith("_objs/"):
                    owner = base.split("/")[1]
                    if owner.startswith(group) and not owner.endswith("_tested"):
                        plain.append(path)
                elif base.startswith("lib") and not base.partition(".")[0].endswith("_tested"):
                    plain.append(path)
            if plain:
                analysistest.fail(env, "{} links a copy of {} other than its tests' copy: {}\nFix: map the group to its _tested label (sq_group, engine/bazel/group.bzl)".format(
                    label,
                    group,
                    " ".join(plain),
                ))
    return analysistest.end(env)

_tested_copies_test = analysistest.make(
    _impl,
    attrs = {"groups": attr.string_list(doc = "The groups whose tests' copy alone the program links.")},
)

def sq_tested_copies_test(name, target, groups, **kwargs):
    """Fail when `target` links a copy of one of `groups` other than `:<group>_tested`.

    Args:
        name: The test's name.
        target: The test program whose link is read.
        groups: The groups, by name ("raw"), whose tests' copy alone it links.
        **kwargs: Common test attributes.
    """
    _tested_copies_test(
        name = name,
        target_under_test = target,
        groups = groups,
        **kwargs
    )
