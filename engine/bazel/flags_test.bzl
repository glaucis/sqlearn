"""sq_flags_test: an analysis test of the flags a target's actions carry under
one flavour of //engine:flavor (docs/specs/bazel.md, §6.3), the home of what
tests/engine/test_presets.py pins for CMake. It reads each action's arguments
as the toolchains' probe does (engine/bazel/toolchain/probe/args_test.bzl):
`must` is held on every C++ compile, `must_not` on every compile, archive
and link, `link_must` on every link, and `once` on every compile.

A flavour not yet filled in fails the build in its configuration, before any
test can see it (a select's no_match_error, which analysistest's
expect_failure does not catch), so it has no test here.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

_FLAVOR = str(Label("//engine:flavor"))

# The actions a C++ target runs: its compiles (C++ and C alike), the archive
# of a library and the link of a program.
_COMPILE = "CppCompile"
_ARCHIVE = "CppArchive"
_LINK = "CppLink"

def _line(action):
    return " ".join(action.argv)

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    actions = [a for a in analysistest.target_actions(env) if a.mnemonic in [_COMPILE, _ARCHIVE, _LINK]]
    compiles = [a for a in actions if a.mnemonic == _COMPILE]
    links = [a for a in actions if a.mnemonic == _LINK]
    if not compiles:
        analysistest.fail(env, "{} has no C++ compile action".format(label))
    if ctx.attr.link_must and not links:
        analysistest.fail(env, "{} has no link action to hold link_must to".format(label))
    for action in compiles:
        missing = [f for f in ctx.attr.must if f not in action.argv[1:]]
        if missing:
            analysistest.fail(env, "{} of {} lacks {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(missing),
                _line(action),
            ))
        for prefix in ctx.attr.once:
            found = [a for a in action.argv[1:] if a.startswith(prefix)]
            if len(found) != 1:
                analysistest.fail(env, "{} of {} has {} arguments starting {}, not one: {}\nThe whole line: {}".format(
                    action.mnemonic,
                    label,
                    len(found),
                    prefix,
                    " ".join(found),
                    _line(action),
                ))
    for action in links:
        missing = [f for f in ctx.attr.link_must if f not in action.argv[1:]]
        if missing:
            analysistest.fail(env, "{} of {} lacks {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(missing),
                _line(action),
            ))
    for action in actions:
        found = [f for f in ctx.attr.must_not if f in action.argv[1:]]
        if found:
            analysistest.fail(env, "{} of {} carries {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(found),
                _line(action),
            ))
    return analysistest.end(env)

_ATTRS = {
    "link_must": attr.string_list(doc = "The arguments every link must carry."),
    "must": attr.string_list(doc = "The arguments every compile must carry."),
    "must_not": attr.string_list(doc = "The arguments no compile, archive or link may carry."),
    "once": attr.string_list(doc = "Prefixes of which every compile carries exactly one argument."),
}

# One rule a flavour that is built: the flavour is a configuration
# transition, fixed when the rule is made.
_dev_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = {_FLAVOR: "dev"})
_release_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = {_FLAVOR: "release"})

_FLAGS_TESTS = {
    "dev": _dev_flags_test,
    "release": _release_flags_test,
}

def sq_flags_test(name, target, flavor, must = [], must_not = [], once = [], link_must = [], **kwargs):
    """Hold the arguments of `target`'s C++ actions under one flavour.

    Args:
        name: The test's name.
        target: The C++ target whose actions are read.
        flavor: The value of //engine:flavor the target is analysed under.
        must: The arguments every compile must carry.
        must_not: The arguments no compile, archive or link may carry.
        once: Prefixes of which every compile carries exactly one argument,
            as `-O` for one optimisation level.
        link_must: The arguments every link must carry.
        **kwargs: Common test attributes.
    """
    if flavor not in _FLAGS_TESTS:
        fail("sq_flags_test: flavour {} is not built yet; one of {}".format(flavor, ", ".join(_FLAGS_TESTS)))
    _FLAGS_TESTS[flavor](
        name = name,
        target_under_test = target,
        must = must,
        must_not = must_not,
        once = once,
        link_must = link_must,
        **kwargs
    )
