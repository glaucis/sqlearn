"""sq_path_list_has_no_input_test: an analysis test that a path list's action
reads no file.

A list of paths written by `ctx.actions.write` at analysis has no input, so a
file's content, edited, changes nothing the list's tests read; only the set of
files does (engine/bazel/paths.bzl). The test fails when the target's action
has an input, or when it has not exactly one action.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    actions = analysistest.target_actions(env)
    if len(actions) != 1:
        analysistest.fail(env, "{} has {} actions, not one.\nFix: name an sq_path_list as the target (sq_path_list_has_no_input_test)".format(label, len(actions)))
        return analysistest.end(env)
    inputs = [f.short_path for f in actions[0].inputs.to_list()]
    if inputs:
        analysistest.fail(env, "{}'s action reads {} files, so their content is an input:\n  {}\nFix: write the list at analysis (ctx.actions.write)".format(
            label,
            len(inputs),
            "\n  ".join(inputs[:5]),
        ))
    return analysistest.end(env)

sq_path_list_has_no_input_test = analysistest.make(_impl)
