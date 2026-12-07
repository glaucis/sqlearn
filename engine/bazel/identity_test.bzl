"""sq_identity_seen_test: an analysis test of which compiles of a target see
the build identity (engine/bazel/identity.bzl). CMake puts build_identity.hpp
on version.cpp's include path alone; under Bazel a compile sees it when its
line names the identity library's include folder or module map, so a test
of each line holds the same rule: another source of core that included it
would not compile, under either build.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load(":actions.bzl", "COMPILE", "arguments", "cpp_actions")

# What a compile's line holds when the identity library is among its
# dependencies: its include folder (_virtual_includes/build_identity) and its
# module map (build_identity.cppmap).
_TOKEN = "build_identity"

def _compiled(argv):
    """Return the base name of the file a compile line compiles."""
    for i in range(len(argv) - 1):
        # Clang's -c, MSVC's /c, each before the source it compiles.
        if argv[i] in ("-c", "/c"):
            return argv[i + 1].rpartition("/")[2]
    for i in range(1, len(argv)):
        if argv[i] == "-o":
            return argv[i - 1].rpartition("/")[2]
    return "?"

def _impl(ctx):
    env = analysistest.begin(ctx)
    seeing = []
    compiles = cpp_actions(env, [COMPILE])
    if not compiles:
        analysistest.fail(env, "{} has no C++ compile".format(ctx.attr.target_under_test.label))
    for action in compiles:
        if [a for a in arguments(action) if _TOKEN in a]:
            seeing.append(_compiled(arguments(action)))
    for name in seeing:
        if name not in ctx.attr.seen_by:
            analysistest.fail(env, "{} of {} sees the build identity, which {}.\nFix: give :build_identity to version.cpp alone, in sq_group's isolated_srcs (engine/src/core/BUILD.bazel)".format(
                name,
                ctx.attr.target_under_test.label,
                "only {} may include".format(", ".join(ctx.attr.seen_by)) if ctx.attr.seen_by else "no file of it may include",
            ))
    for name in ctx.attr.seen_by:
        if name not in seeing:
            analysistest.fail(env, "{} of {} does not see the build identity, which it includes".format(
                name,
                ctx.attr.target_under_test.label,
            ))
    return analysistest.end(env)

_identity_seen_test = analysistest.make(
    _impl,
    attrs = {"seen_by": attr.string_list()},
)

def sq_identity_seen_test(name, target, seen_by = [], **kwargs):
    """Fail when a compile of `target` other than those of `seen_by` sees the build identity, or one of them does not.

    Args:
        name: The test's name.
        target: The C++ target whose compiles are read.
        seen_by: The base names of the files whose compile must see it.
        **kwargs: Common test attributes.
    """
    _identity_seen_test(
        name = name,
        target_under_test = target,
        seen_by = seen_by,
        **kwargs
    )
