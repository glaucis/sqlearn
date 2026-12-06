"""sq_env_test: an analysis test that holds the environment of a compile and
a link (part 8a's ruling 4) to exactly the variables named, and every PATH
among them to none of the folders refused.

On Windows MSVC's toolchain gives every action INCLUDE, LIB, LIBPATH and the
PATH folders vcvarsall.bat added (engine/bazel/toolchain/repos.bzl, @sq_msvc),
and a compile VSLANG, the language cl prints /showIncludes in: nothing of the
runner's own PATH, whose folders differ between two runs and would rerun
every action. A run that reads both from a cache cannot show it; this test
reads it as analysis writes it, in two places:

- the toolchain's environment of each action (`toolchain`, read by a helper
  rule through cc_common, as the action runs in it), exactly the variables
  named;
- the environment the target's CppCompile and CppLink actions carry in
  their key (`action.env`): Bazel's own, which on Windows is a PATH of its
  shell's folders (BAZEL_SH's, Git's bin and usr/bin) and the system's, the
  same every run (runs 47635651919, 47635655150), which the toolchain's PATH
  replaces when the action runs. It must hold none of `key_refused`, the
  runner's tool cache above all.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("//engine/bazel:actions.bzl", "COMPILE", "LINK", "cpp_actions")
load("//engine/bazel:platforms.bzl", "sq_cc_toolchain")

_EnvInfo = provider(
    doc = "The C++ toolchain's environment of a compile and of a link.",
    fields = {
        "compile": "The variables of a C++ compile.",
        "link": "The variables of a program's link.",
    },
)

def _toolchain_env_impl(ctx):
    found = sq_cc_toolchain(ctx)

    def env(action):
        return cc_common.get_environment_variables(
            feature_configuration = found.features,
            action_name = action,
            variables = cc_common.create_compile_variables(
                feature_configuration = found.features,
                cc_toolchain = found.toolchain,
            ),
        )

    return [_EnvInfo(
        compile = env(ACTION_NAMES.cpp_compile),
        link = env(ACTION_NAMES.cpp_link_executable),
    )]

_toolchain_env = rule(
    implementation = _toolchain_env_impl,
    toolchains = use_cc_toolchain(),
    fragments = ["cpp"],
    doc = "The C++ toolchain's environment of a compile and of a link.",
)

def _refused(words, path):
    """Return each folder of a PATH that holds one of `words`, any case."""
    return [
        folder
        for folder in path.split(";")
        if [word for word in words if word.lower() in folder.lower()]
    ]

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    toolchain = ctx.attr.toolchain_env[_EnvInfo]
    for what, found, keys in [
        ("a compile", toolchain.compile, ctx.attr.compile),
        ("a link", toolchain.link, ctx.attr.link),
    ]:
        if sorted(found.keys()) != sorted(keys):
            analysistest.fail(env, "The toolchain runs {} in {}, not exactly {}: {}".format(what, sorted(found.keys()), sorted(keys), found))
        bad = _refused(ctx.attr.refused, found.get("PATH", ""))
        if bad:
            analysistest.fail(env, "The toolchain's PATH of {} holds the runner's folders {}".format(what, bad))
    for mnemonic in [COMPILE, LINK]:
        actions = cpp_actions(env, [mnemonic])
        if not actions:
            analysistest.fail(env, "{} has no {} action".format(label, mnemonic))
        for action in actions:
            bad = _refused(ctx.attr.key_refused, action.env.get("PATH", ""))
            if bad:
                analysistest.fail(env, "{} of {} carries in its key a PATH with the runner's folders {}\nIts environment: {}".format(mnemonic, label, bad, action.env))
    return analysistest.end(env)

_env_test = analysistest.make(
    _impl,
    attrs = {
        "compile": attr.string_list(doc = "The variables of the toolchain's compile environment, exactly."),
        "key_refused": attr.string_list(doc = "Words no folder of an action's own PATH, in its key, may hold."),
        "link": attr.string_list(doc = "The variables of the toolchain's link environment, exactly."),
        "refused": attr.string_list(doc = "Words no folder of the toolchain's PATH may hold, any case."),
        "toolchain_env": attr.label(providers = [_EnvInfo], doc = "The toolchain's environments."),
    },
)

def sq_env_test(name, target, compile, link, refused, key_refused, **kwargs):
    """Fail when the toolchain's or `target`'s environment is not as named.

    Args:
        name: The test's name.
        target: The C++ program whose actions' keys are read.
        compile: The variables of the toolchain's compile environment, exactly.
        link: The variables of the toolchain's link environment, exactly.
        refused: Words no folder of the toolchain's PATH may hold.
        key_refused: Words no folder of the actions' own PATH may hold.
        **kwargs: Common test attributes.
    """
    _toolchain_env(
        name = name + "_toolchain_env",
        tags = ["manual"],
        target_compatible_with = kwargs.get("target_compatible_with", []),
        visibility = ["//visibility:private"],
    )
    _env_test(
        name = name,
        target_under_test = target,
        compile = compile,
        link = link,
        refused = refused,
        key_refused = key_refused,
        toolchain_env = ":" + name + "_toolchain_env",
        **kwargs
    )
