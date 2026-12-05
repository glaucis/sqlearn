"""sq_canaries_test: an analysis test that each sanitizer's canary is built in
every flavour that carries its sanitizer, and in no other (part 1's review:
only parity.sh held it, and part 7 deletes what it reads).

`canaries_test_<flavour>` reads, in that flavour, each canary's
`:<canary>_flavours` (engine/bazel/compile_test.bzl, sq_canary): whether its
program and test are compatible there, and which sanitizers its compile
options turn on there. The flavour carries a sanitizer when its options name
it in -fsanitize=; each canary of _SANITIZERS whose sanitizer it carries must
be built, each other one must not, and a sanitizer it carries with no canary
fails too. So a `select` that skips a canary where its sanitizer is on, or
builds one where it is off, fails here, not by a test that never ran.

The flavour is set as sq_flags_test sets it (engine/bazel/flags_test.bzl):
analysistest.make's config_settings, one rule a flavour. Task 5 of part 5
adds the sanitizer flavours.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:compile_test.bzl", "SQ_CANARIES", "SqCanaryInfo")

_FLAVOR = "//command_line_option:platform_suffix"

_CanariesInfo = provider(
    doc = "Each canary's SqCanaryInfo, in the flavour the test sets.",
    fields = {"canaries": "A list of SqCanaryInfo."},
)

def _subject_impl(ctx):
    return [_CanariesInfo(canaries = [p[SqCanaryInfo] for p in ctx.attr.probes])]

_canaries_subject = rule(
    implementation = _subject_impl,
    doc = "Every canary's constraints and options, read together.",
    attrs = {"probes": attr.label_list(providers = [SqCanaryInfo], mandatory = True)},
)

def _impl(ctx):
    env = analysistest.begin(ctx)
    flavor = ctx.attr.flavor
    canaries = analysistest.target_under_test(env)[_CanariesInfo].canaries
    carried = {}
    for info in canaries:
        for sanitizer in info.carried:
            carried[sanitizer] = True
    for info in canaries:
        if info.sanitizer in carried and not info.built:
            analysistest.fail(env, ("canary_{} is not built in {}, which carries -fsanitize={}: a finding " +
                                    "of that sanitizer would go unproven.\nFix: add \"{}\" to the flavours " +
                                    "of \"{}\" in _SANITIZERS (engine/bazel/compile_test.bzl)").format(
                info.canary,
                flavor,
                info.sanitizer,
                flavor,
                info.sanitizer,
            ))
        if info.built and info.sanitizer not in carried:
            analysistest.fail(env, ("canary_{} is built in {}, which carries no -fsanitize={}: its test " +
                                    "would fail for the flavour, not the program.\nFix: take \"{}\" out of " +
                                    "the flavours of \"{}\" in _SANITIZERS (engine/bazel/compile_test.bzl)").format(
                info.canary,
                flavor,
                info.sanitizer,
                flavor,
                info.sanitizer,
            ))
    for sanitizer in carried:
        if sanitizer not in SQ_CANARIES:
            analysistest.fail(env, ("{} carries -fsanitize={}, which has no canary: nothing proves it " +
                                    "fires.\nFix: add its canary to engine/tests/canary/ and to " +
                                    "_SANITIZERS (engine/bazel/compile_test.bzl)").format(flavor, sanitizer))
    return analysistest.end(env)

_ATTRS = {"flavor": attr.string(doc = "The flavour, for the messages.")}

# One rule a flavour: the flavour is a configuration transition, fixed when
# the rule is made.
_dev_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = {_FLAVOR: "dev"})

_TESTS = {
    "dev": _dev_canaries_test,
}

def sq_canaries_test(flavor):
    """`canaries_test_<flavor>`: each canary built in `flavor` exactly when it carries its sanitizer.

    Args:
        flavor: The flavour, the output folder's suffix, the canaries are
            read under.
    """
    if flavor not in _TESTS:
        fail("sq_canaries_test: flavour {} has no test yet; one of {}".format(flavor, ", ".join(_TESTS)))
    subject = "canaries_in_{}".format(flavor)
    _canaries_subject(
        name = subject,
        probes = [
            Label("//engine/tests/canary:{}_flavours".format(canary))
            for canary in SQ_CANARIES.values()
        ],
        tags = ["manual"],
    )
    _TESTS[flavor](
        name = "canaries_test_" + flavor,
        target_under_test = ":" + subject,
        flavor = flavor,
        size = "small",
    )
