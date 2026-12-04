"""sq_flags_test: an analysis test of the flags a target's actions carry under
one flavour (docs/specs/bazel.md, §6.3), the home of what
tests/engine/test_presets.py pins for CMake. It reads each action's arguments
with the helpers every analysis test shares (engine/bazel/actions.bzl):
`must` is held on every C++ compile, `must_not` on every compile, archive
and link, `link_must` on every link, and `once` on every compile.

A flavour not yet filled in fails the build in its configuration, before any
test can see it (a select's no_match_error, which analysistest's
expect_failure does not catch), so it has no test here.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load(":actions.bzl", "ARCHIVE", "COMPILE", "LINK", "arguments", "cpp_actions", "line")

# A flavour is the output folder's suffix (engine/BUILD.bazel). The test
# reads its target with the flavour's settings. When the command names
# another flavour, it reads it in a configuration of its own:
# analysistest.make's config_settings also sets Bazel's "evaluating for
# analysis test" marker, so the target is analysed in
# `…-<flavour>-ST-<hash>`, never built, and not the configured target
# --config=<flavour> builds (when the command names the test's own flavour,
# Bazel drops the transition, which changes nothing, and the target is the
# built one). That is enough for the flags: they are the flavour's either
# way. Its targets are groups, the probe's and third-party
# libraries, nothing of DuckDB's; a test of a target built in release alone
# reads the very configured target the release builds through the transition
# instead (sq_analysis_test_rule, engine/bazel/actions.bzl).
_FLAVOR = "//command_line_option:platform_suffix"

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    actions = cpp_actions(env, [COMPILE, ARCHIVE, LINK])
    compiles = [a for a in actions if a.mnemonic == COMPILE]
    links = [a for a in actions if a.mnemonic == LINK]
    if not compiles:
        analysistest.fail(env, "{} has no C++ compile action".format(label))
    if ctx.attr.link_must and not links:
        analysistest.fail(env, "{} has no link action to hold link_must to".format(label))
    for action in compiles:
        missing = [f for f in ctx.attr.must if f not in arguments(action)]
        if missing:
            analysistest.fail(env, "{} of {} lacks {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(missing),
                line(action),
            ))
        for prefix in ctx.attr.once:
            found = [a for a in arguments(action) if a.startswith(prefix)]
            if len(found) != 1:
                analysistest.fail(env, "{} of {} has {} arguments starting {}, not one: {}\nThe whole line: {}".format(
                    action.mnemonic,
                    label,
                    len(found),
                    prefix,
                    " ".join(found),
                    line(action),
                ))
    for action in links:
        missing = [f for f in ctx.attr.link_must if f not in arguments(action)]
        if missing:
            analysistest.fail(env, "{} of {} lacks {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(missing),
                line(action),
            ))
    for action in actions:
        found = [f for f in ctx.attr.must_not if f in arguments(action)]
        if found:
            analysistest.fail(env, "{} of {} carries {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(found),
                line(action),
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
        flavor: The flavour, the output folder's suffix, the target is
            analysed under.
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
