"""sq_step_key_test: an analysis test that DuckDB's step's action is keyed on
its inputs alone (docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md,
"The step's action key loses the machine's cores"): its command line names
no `--cores`, so two machines of other sizes share the step's entry in a
cache. step.sh counts the cores itself; the action asks for every core
through its resource_set, which is no part of its key. Nor does its
environment or its command line name a variable of the machine's own on
Windows (`NUMBER_OF_PROCESSORS`, `COMPUTERNAME`): the step's environment is
what is the same on every runner of a place (part 8b's task 8).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

_MNEMONIC = "SqDuckdbStep"

_MACHINES_OWN = ["--cores"]

# Windows' variables of the machine's own, which neither the action's
# environment (its names and its values) nor any word of its command line
# may name.
_MACHINES_VARIABLES = ["NUMBER_OF_PROCESSORS", "COMPUTERNAME"]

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
    for variable in _MACHINES_VARIABLES:
        if variable in actions[0].env:
            analysistest.fail(env, "DuckDB's step's environment holds {}, this machine's own, so its key differs from one machine to another.\nFix: leave it out of the step's environment (engine/bazel/duckdb/step.bzl, _environment; engine/bazel/toolchain/repos.bzl, STEP_ENV)".format(variable))
        valued = [name for name, value in actions[0].env.items() if variable in value]
        if valued:
            analysistest.fail(env, "DuckDB's step's environment names {} in the value of {}, this machine's own, so its key differs from one machine to another.\nFix: give the step the value itself, the same on every runner (engine/bazel/duckdb/step.bzl, _environment; engine/bazel/toolchain/repos.bzl, STEP_ENV)".format(
                variable,
                ", ".join(sorted(valued)),
            ))
        named = [arg for arg in actions[0].argv if variable in arg]
        if named:
            analysistest.fail(env, "DuckDB's step's command line names {}, this machine's own, so its key differs from one machine to another: {}\nFix: let step.sh read it itself (engine/bazel/duckdb/step.bzl, step.sh)".format(
                variable,
                " ".join(named),
            ))
    return analysistest.end(env)

sq_step_key_test = analysistest.make(_impl)
