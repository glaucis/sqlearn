"""sq_blas_link_test: an analysis test of the BLAS a program links
(//engine/src/raw:blas_link_test), read from its link in the command's own
configuration: no platform transition, since a machine analyses only the
targets of its own system (a Linux toolchain runs on Linux alone), so each
place's branch is seen where it runs.

`must` and `must_not` are arguments of the program's link, each exact, or a
pattern `*<end>` that an argument ending with `<end>` matches (an archive's
path, `*/libopenblas.a`): every one of `must` is on the link, none of
`must_not`.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:actions.bzl", "LINK", "arguments", "cpp_actions", "line")

def _matches(pattern, argument):
    """Return whether `argument` is `pattern`, or ends as `*<end>` says."""
    if pattern.startswith("*"):
        return argument.endswith(pattern[1:])
    return argument == pattern

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    links = cpp_actions(env, [LINK])
    if not links:
        analysistest.fail(env, "{} has no link action: name a program as the target under test".format(label))
    for action in links:
        found = arguments(action)
        missing = [p for p in ctx.attr.must if not [a for a in found if _matches(p, a)]]
        if missing:
            analysistest.fail(env, "The link of {} lacks {}\nThe whole line: {}\nFix: give //engine/bazel/blas:blas this place's BLAS (engine/bazel/blas/BUILD.bazel)".format(
                label,
                " ".join(missing),
                line(action),
            ))
        carried = [p for p in ctx.attr.must_not if [a for a in found if _matches(p, a)]]
        if carried:
            analysistest.fail(env, "The link of {} carries {}, another place's BLAS\nThe whole line: {}\nFix: give //engine/bazel/blas:blas this place's BLAS alone (engine/bazel/blas/BUILD.bazel)".format(
                label,
                " ".join(carried),
                line(action),
            ))
    return analysistest.end(env)

sq_blas_link_test = analysistest.make(
    _impl,
    attrs = {
        "must": attr.string_list(doc = "The arguments, or `*<end>` patterns, the link must carry."),
        "must_not": attr.string_list(doc = "The arguments, or `*<end>` patterns, the link may not carry."),
    },
)
