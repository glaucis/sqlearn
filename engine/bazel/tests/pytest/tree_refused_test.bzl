"""An analysis test of the copy's refusals (engine/bazel/tree.bzl).

- `sq_tree_refused_test(name, srcs, message)`: a copy of `srcs`, and the
  test that its analysis fails with `message` and a `Fix:` line.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load("//engine/bazel:tree.bzl", "sq_tree")

def _refused_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, ctx.attr.message)
    asserts.expect_failure(env, "Fix:")
    return analysistest.end(env)

_refused_test = analysistest.make(
    _refused_impl,
    expect_failure = True,
    attrs = {"message": attr.string(mandatory = True)},
)

def sq_tree_refused_test(name, srcs, message):
    """Hold that a copy of `srcs` fails at analysis, saying `message`.

    Args:
        name: The test's name.
        srcs: What the copy is given.
        message: A part of the failure's text.
    """
    sq_tree(name = name + "_tree", srcs = srcs, tags = ["manual"], testonly = True)
    _refused_test(name = name, target_under_test = ":" + name + "_tree", message = message)
