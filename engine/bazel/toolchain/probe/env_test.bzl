"""sq_env_test: an analysis test that holds the environment of a target's
compile and link to exactly the variables named, and its PATH to none of the
folders refused (part 8a's ruling 4).

On Windows MSVC's toolchain gives every action INCLUDE, LIB, LIBPATH and the
PATH folders vcvarsall.bat added (engine/bazel/toolchain/repos.bzl, @sq_msvc),
and a compile VSLANG, the language cl prints /showIncludes in: nothing of the
runner's own PATH, whose folders differ between two runs and would rerun
every action. A run that reads both from a cache cannot show it; this test
reads the actions' environment as analysis writes it.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:actions.bzl", "COMPILE", "LINK", "cpp_actions")

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    wanted = {COMPILE: ctx.attr.compile, LINK: ctx.attr.link}
    for mnemonic, keys in wanted.items():
        actions = cpp_actions(env, [mnemonic])
        if not actions:
            analysistest.fail(env, "{} has no {} action to hold its environment to".format(label, mnemonic))
        for action in actions:
            found = sorted(action.env.keys())
            if found != sorted(keys):
                analysistest.fail(env, "{} of {} runs in {}, not exactly {}".format(mnemonic, label, found, sorted(keys)))
            path = action.env.get("PATH", "")
            for folder in path.split(";"):
                refused = [word for word in ctx.attr.refused if word.lower() in folder.lower()]
                if refused:
                    analysistest.fail(env, "{} of {} has the folder {} on its PATH, which holds {}: a folder of the runner's own\nThe whole PATH: {}".format(mnemonic, label, folder, refused, path))
    return analysistest.end(env)

_env_test = analysistest.make(
    _impl,
    attrs = {
        "compile": attr.string_list(doc = "The variables of every compile's environment, exactly."),
        "link": attr.string_list(doc = "The variables of every link's environment, exactly."),
        "refused": attr.string_list(doc = "Words no folder of PATH may hold, any case."),
    },
)

def sq_env_test(name, target, compile, link, refused, **kwargs):
    """Fail when `target`'s compile or link runs in other variables, or a refused PATH folder.

    Args:
        name: The test's name.
        target: The C++ program whose actions are read.
        compile: The variables of every compile's environment, exactly.
        link: The variables of every link's environment, exactly.
        refused: Words no folder of the actions' PATH may hold.
        **kwargs: Common test attributes.
    """
    _env_test(
        name = name,
        target_under_test = target,
        compile = compile,
        link = link,
        refused = refused,
        **kwargs
    )
