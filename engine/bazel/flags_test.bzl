"""sq_flags_test: an analysis test of the flags a target's actions carry under
one flavour (docs/specs/bazel.md, §6.3): the flags each flavour must and
must not give (fast math, FMA contraction, the warnings, the hardening, one
optimisation level), on our code and on third-party code. It reads each
action's arguments with the helpers every analysis test shares
(engine/bazel/actions.bzl): `must` is held on every C++ compile, `must_not` on every compile, archive
and link, `link_must` on every link, and `once` and `inputs` on every
compile.

On Windows a flavour MSVC does not build (any but dev, debug, release and
profile) fails analysis with CMake's "needs Clang" and its `Fix:` line, which
sq_needs_clang_test holds there.

A flavour that needs the locked LLVM on macOS (lsan, tysan, fuzzing, coverage,
mutate, sanitize: SQ_NEEDS_LLVM) is read with the locked LLVM's toolchain, as
`--config=llvm --config=<flavour>` builds it (sanitize, by its transition
alone). Under Xcode's clang each fails analysis with its `Fix:` line (sq_flavor_guard, engine/bazel/flags.bzl,
reached through both toolchains), which sq_needs_llvm_test holds: a
rule's fail(), which analysistest's expect_failure catches. A select's
no_match_error (a flavour or place not built) fails the build before any
test can see it, so that has no test here.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load(":actions.bzl", "ARCHIVE", "COMPILE", "LINK", "arguments", "cpp_actions", "line")
load(":flags.bzl", "SQ_NEEDS_LLVM")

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

_SANITIZE = "-fsanitize="
_CONTRACT = "-ffp-contract="

def _carries(argument, forbidden):
    """Whether one argument carries a forbidden one.

    An argument equal to it does; so does a -fsanitize= whose parts hold
    every part of a forbidden -fsanitize= (-fsanitize=leak,undefined holds
    -fsanitize=leak), and a -ffp-contract= that starts with a forbidden one
    (-ffp-contract=fast-honor-pragmas holds -ffp-contract=fast), and an
    argument that starts with a forbidden one ending in = (-fpass-plugin=
    by any path). Any other argument is read whole: -gline-tables-only does
    not carry -g.
    """
    if argument == forbidden:
        return True
    if forbidden.endswith("=") and argument.startswith(forbidden):
        return True
    if forbidden.startswith(_SANITIZE) and argument.startswith(_SANITIZE):
        parts = argument.removeprefix(_SANITIZE).split(",")
        return all([p in parts for p in forbidden.removeprefix(_SANITIZE).split(",")])
    if forbidden.startswith(_CONTRACT) and argument.startswith(_CONTRACT):
        return argument.startswith(forbidden)
    return False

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
    wanted = [f.path for target in ctx.attr.inputs for f in target.files.to_list()]
    for action in compiles:
        given = {f.path: True for f in action.inputs.to_list()}
        absent = [path for path in wanted if path not in given]
        if absent:
            analysistest.fail(env, "{} of {} lacks the inputs {}".format(action.mnemonic, label, " ".join(absent)))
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
        found = [f for f in ctx.attr.must_not if [a for a in arguments(action) if _carries(a, f)]]
        if found:
            analysistest.fail(env, "{} of {} carries {}\nThe whole line: {}".format(
                action.mnemonic,
                label,
                " ".join(found),
                line(action),
            ))
    return analysistest.end(env)

_ATTRS = {
    "inputs": attr.label_list(allow_files = True, doc = "The files every compile must have among its inputs."),
    "link_must": attr.string_list(doc = "The arguments every link must carry."),
    "must": attr.string_list(doc = "The arguments every compile must carry."),
    "must_not": attr.string_list(doc = "The arguments no compile, archive or link may carry (a -fsanitize= by its parts, a -ffp-contract= by its start)."),
    "once": attr.string_list(doc = "Prefixes of which every compile carries exactly one argument."),
}

# Which toolchain compiles on macOS (.bazelrc's --config=llvm sets it): the
# flavours of SQ_NEEDS_LLVM are read with the locked LLVM's, the one they
# build with there. On Linux the locked LLVM is the one toolchain and the
# setting changes nothing.
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

def _settings(flavor):
    """The configuration a flavour's flags are read in."""
    if flavor in SQ_NEEDS_LLVM:
        return {_COMPILER: "llvm", _FLAVOR: flavor}
    return {_FLAVOR: flavor}

# One rule a flavour that is built: the flavour is a configuration
# transition, fixed when the rule is made, and a rule is made only by a
# name of its own at the top of the file.
_dev_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("dev"))
_release_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("release"))
_debug_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("debug"))
_profile_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("profile"))
_tsan_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("tsan"))
_lsan_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("lsan"))
_tysan_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("tysan"))
_fuzzing_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("fuzzing"))
_coverage_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("coverage"))
_mutate_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("mutate"))
_sanitize_flags_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("sanitize"))

_FLAGS_TESTS = {
    "dev": _dev_flags_test,
    "release": _release_flags_test,
    "debug": _debug_flags_test,
    "profile": _profile_flags_test,
    "tsan": _tsan_flags_test,
    "lsan": _lsan_flags_test,
    "tysan": _tysan_flags_test,
    "fuzzing": _fuzzing_flags_test,
    "coverage": _coverage_flags_test,
    "mutate": _mutate_flags_test,
    "sanitize": _sanitize_flags_test,
}

def sq_flags_test(name, target, flavor, must = [], must_not = [], once = [], link_must = [], inputs = [], **kwargs):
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
        inputs: The files every compile must have among its inputs (Mull's
            plugin and engine/mull.yml in mutate).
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
        inputs = inputs,
        **kwargs
    )

# The Fix: line of a flavour of no --config: sanitize, reached by its
# transition alone (engine/bazel/sanitize.bzl).
_TRANSITION_FIX = "Fix: reach it through its transition alone (//engine/extension:sql_sanitized), never a --config"

# A flavour of SQ_NEEDS_LLVM under Xcode's clang on macOS: analysis fails
# with the flavour's own Fix: line (sq_flavor_guard, which both toolchains
# carry), never a build by another compiler.
def _refused_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, "needs the locked LLVM")
    if ctx.attr.flavor == "sanitize":
        asserts.expect_failure(env, _TRANSITION_FIX)
    else:
        asserts.expect_failure(env, "Fix: --config=llvm --config=" + ctx.attr.flavor)
    return analysistest.end(env)

_REFUSED_ATTRS = {"flavor": attr.string(doc = "The flavour, whose Fix: line is expected.")}

def _apple(flavor):
    return {_COMPILER: "apple", _FLAVOR: flavor}

_lsan_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("lsan"))
_tysan_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("tysan"))
_fuzzing_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("fuzzing"))
_coverage_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("coverage"))
_mutate_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("mutate"))
_sanitize_refused_test = analysistest.make(_refused_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = _apple("sanitize"))

_REFUSED_TESTS = {
    "lsan": _lsan_refused_test,
    "tysan": _tysan_refused_test,
    "fuzzing": _fuzzing_refused_test,
    "coverage": _coverage_refused_test,
    "mutate": _mutate_refused_test,
    "sanitize": _sanitize_refused_test,
}

# Xcode's clang's toolchain, which every C++ target resolves to on macOS
# unless --config=llvm: its guard fails, so they all do.
_APPLE_TOOLCHAIN = Label("//engine/bazel/toolchain:apple_clang")

# A flavour MSVC does not build, on Windows: analysis fails with CMake's
# message and a Fix: line (sq_flavor_guard, which MSVC's toolchain carries;
# hardening.cmake, lines 136-141), never a build of the flavour by MSVC.
def _needs_clang_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, "The flavour {} needs Clang; MSVC builds dev, debug, release and profile.".format(ctx.attr.flavor))
    asserts.expect_failure(env, "Fix: --config=release (or dev, debug, profile) on Windows")
    return analysistest.end(env)

# One rule a flavour (its transition is fixed when the rule is made): those
# the tests name, tsan (Linux's and macOS's) and lsan, one of the locked
# LLVM's.
_tsan_needs_clang_test = analysistest.make(_needs_clang_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = {_FLAVOR: "tsan"})
_lsan_needs_clang_test = analysistest.make(_needs_clang_impl, attrs = _REFUSED_ATTRS, expect_failure = True, config_settings = {_FLAVOR: "lsan"})

_NEEDS_CLANG_TESTS = {
    "tsan": _tsan_needs_clang_test,
    "lsan": _lsan_needs_clang_test,
}

# MSVC's toolchain, which every C++ target resolves to on Windows.
_MSVC_TOOLCHAIN = Label("//engine/bazel/toolchain:msvc")

def sq_needs_clang_test(name, flavor, **kwargs):
    """Hold that MSVC's toolchain fails analysis in `flavor`, which MSVC does not build, with its Fix: line.

    Windows' alone, where MSVC's toolchain is: it is read itself, as
    sq_needs_llvm_test reads Xcode's clang's.

    Args:
        name: The test's name.
        flavor: A flavour MSVC does not build, one of _NEEDS_CLANG_TESTS.
        **kwargs: Common test attributes.
    """
    if flavor not in _NEEDS_CLANG_TESTS:
        fail("sq_needs_clang_test: no test for the flavour {}; one of {}".format(flavor, ", ".join(_NEEDS_CLANG_TESTS)))
    _NEEDS_CLANG_TESTS[flavor](
        name = name,
        target_under_test = _MSVC_TOOLCHAIN,
        flavor = flavor,
        target_compatible_with = ["@platforms//os:windows"],
        **kwargs
    )

def sq_needs_llvm_test(name, flavor, **kwargs):
    """Hold that Xcode's clang's toolchain fails analysis in `flavor`, with its Fix: line.

    Each C++ target resolves that toolchain on macOS, so each fails with
    it. The test reads the toolchain itself: with analysis failures
    allowed (expect_failure), a target whose resolved toolchain failed is
    refused by toolchain resolution instead ("does not provide
    ToolchainInfo"), not passed the failure. macOS's alone: Xcode's clang
    is there alone.

    Args:
        name: The test's name.
        flavor: One of SQ_NEEDS_LLVM.
        **kwargs: Common test attributes.
    """
    if flavor not in _REFUSED_TESTS:
        fail("sq_needs_llvm_test: flavour {} does not need the locked LLVM; one of {}".format(flavor, ", ".join(_REFUSED_TESTS)))
    _REFUSED_TESTS[flavor](
        name = name,
        target_under_test = _APPLE_TOOLCHAIN,
        flavor = flavor,
        target_compatible_with = ["@platforms//os:macos"],
        **kwargs
    )
