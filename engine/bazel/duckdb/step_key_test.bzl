"""sq_step_key_test: an analysis test that DuckDB's step's action is keyed on
its inputs alone (docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md,
"The step's action key loses the machine's cores"): its command line names
no `--cores`, so two machines of other sizes share the step's entry in a
cache. step.sh counts the cores itself; the action asks for every core
through its resource_set, which is no part of its key.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

_MNEMONIC = "SqDuckdbStep"

_MACHINES_OWN = ["--cores"]

def _impl(ctx):
    env = analysistest.begin(ctx)
    actions = [a for a in analysistest.target_actions(env) if a.mnemonic == _MNEMONIC]
    if len(actions) != 1:
        analysistest.fail(env, "{} has {} {} actions, not one.\nFix: name DuckDB's step (//engine/bazel/duckdb:step) as the target under test".format(
            analysistest.target_under_test(env).label,
            len(actions),
            _MNEMONIC,
        ))
        return analysistest.end(env)
    for flag in _MACHINES_OWN:
        if flag in actions[0].argv:
            analysistest.fail(env, "DuckDB's step's command line names {}, this machine's own, so its key differs from one machine to another:\n{}\nFix: let step.sh find it itself (engine/bazel/duckdb/step.bzl, step.sh)".format(
                flag,
                " ".join(actions[0].argv),
            ))
    return analysistest.end(env)

sq_step_key_test = analysistest.make(_impl)
