"""sq_canaries_test: an analysis test that each sanitizer's canary is built in
every flavour that carries its sanitizer, and in no other (part 1's review:
only parity.sh held it, and part 7 deletes what it reads).

`canaries_test_<flavour>` reads, in that flavour, each canary's
`:<canary>_flavours` (engine/bazel/compile_test.bzl, sq_canary): whether its
program and test are compatible there, and which sanitizers its compile
options and its sanitizer options turn on there. The flavour carries a
sanitizer when its options name it in -fsanitize= (MSVC's /fsanitize=;
fuzzing's fuzzer-no-link is no sanitizer), when an entry of
SQ_TEST_ENVIRONMENT turns it on (dev's leak check under the locked LLVM), or
when its test programs link a check (SQ_TEST_PROGRAM_DEPS: MSVC's debug
heap's leak check, in Windows' debug); each canary of
_SANITIZERS whose sanitizer it carries must be built, each other one must
not, and a sanitizer it carries with no canary fails too. So a `select` that
skips a canary where its sanitizer is on, or builds one where it is off,
fails here, not by a test that never ran.

`<group>_out_of_<flavour>_test` (sq_left_out_test) reads, in one flavour,
each group's `:test_<group>_flavours` (engine/bazel/group.bzl): the groups
whose test leaves the flavour (sq_group's `skip_flavors`) must be exactly
those named, so a group cannot leave a flavour unseen
(//engine/bazel/tests:crash_out_of_tysan_test). Its `leaks` reads, in
release, which groups have no `:leaks_<group>` there (sq_group's
`skip_leaks`; //engine/bazel/tests:crash_out_of_leaks_test).

The flavour is set as sq_flags_test sets it (engine/bazel/flags_test.bzl):
analysistest.make's config_settings, one rule a flavour, with the locked
LLVM where the flavour needs it on macOS (llvm_dev for dev under it).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:compile_test.bzl", "SQ_CANARIES", "SqCanaryInfo")
load("//engine/bazel:group.bzl", "SqTestFlavoursInfo")

_FLAVOR = "//command_line_option:platform_suffix"
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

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
            analysistest.fail(env, ("canary_{} is not built in {}, which carries the sanitizer {}: a finding " +
                                    "of that sanitizer would go unproven.\nFix: add \"{}\" to the flavours " +
                                    "of \"{}\" in _SANITIZERS (engine/bazel/compile_test.bzl)").format(
                info.canary,
                flavor,
                info.sanitizer,
                flavor,
                info.sanitizer,
            ))
        if info.built and info.sanitizer not in carried:
            analysistest.fail(env, ("canary_{} is built in {}, which carries no sanitizer {}: its test " +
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
            analysistest.fail(env, ("{} carries the sanitizer {}, which has no canary: nothing proves it " +
                                    "fires.\nFix: add its canary to engine/tests/canary/ and to " +
                                    "_SANITIZERS (engine/bazel/compile_test.bzl)").format(flavor, sanitizer))
    return analysistest.end(env)

_ATTRS = {"flavor": attr.string(doc = "The flavour, for the messages.")}

def _settings(flavor, compiler = "apple"):
    return {_FLAVOR: flavor, _COMPILER: compiler}

# One rule a flavour: the flavour is a configuration transition, fixed when
# the rule is made. On Linux the compiler setting changes nothing: the
# locked Clang is the one toolchain there.
_dev_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("dev"))
_debug_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("debug"))
_llvm_dev_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("dev", "llvm"))
_tsan_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("tsan"))
_lsan_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("lsan", "llvm"))
_tysan_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("tysan", "llvm"))
_fuzzing_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("fuzzing", "llvm"))
_sanitize_canaries_test = analysistest.make(_impl, attrs = _ATTRS, config_settings = _settings("sanitize", "llvm"))

_TESTS = {
    "dev": _dev_canaries_test,
    "debug": _debug_canaries_test,
    "llvm_dev": _llvm_dev_canaries_test,
    "tsan": _tsan_canaries_test,
    "lsan": _lsan_canaries_test,
    "tysan": _tysan_canaries_test,
    "fuzzing": _fuzzing_canaries_test,
    "sanitize": _sanitize_canaries_test,
}

def sq_canaries_test(flavor, **kwargs):
    """`canaries_test_<flavor>`: each canary built in `flavor` exactly when it carries its sanitizer.

    Args:
        flavor: The flavour, the output folder's suffix, the canaries are
            read under; llvm_dev for dev under the locked LLVM.
        **kwargs: The test's other attributes (target_compatible_with).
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
        **kwargs
    )

_GroupsInfo = provider(
    doc = "Each group's SqTestFlavoursInfo, in the flavour the test sets.",
    fields = {"groups": "A list of SqTestFlavoursInfo."},
)

def _groups_subject_impl(ctx):
    return [_GroupsInfo(groups = [p[SqTestFlavoursInfo] for p in ctx.attr.probes])]

_groups_subject = rule(
    implementation = _groups_subject_impl,
    doc = "Every group's test's constraints, read together.",
    attrs = {"probes": attr.label_list(providers = [SqTestFlavoursInfo], mandatory = True)},
)

def _left_out_impl(ctx):
    env = analysistest.begin(ctx)
    groups = analysistest.target_under_test(env)[_GroupsInfo].groups
    leaks = ctx.attr.flavor == "leaks"
    left = sorted([g.group for g in groups if not (g.leaks if leaks else g.built)])
    want = sorted(ctx.attr.left)
    if not groups:
        analysistest.fail(env, "no group was read: the test proves nothing")
    if left != want and leaks:
        analysistest.fail(env, ("Under macOS's leaks the tests of {} are left out, not those of {} alone: " +
                                "a group left out of leaks unseen is a check lost.\nFix: say why in the " +
                                "group's skip_leaks, or take it out (engine/bazel/group.bzl), as " +
                                "just/slow.just's _leaks-run leaves test_crash alone out").format(
            ", ".join(left) or "no group",
            ", ".join(want) or "no group",
        ))
    elif left != want:
        analysistest.fail(env, ("In {} the tests of {} are left out, not those of {} alone: a group whose " +
                                "tests leave a flavour unseen is a check lost.\nFix: name the flavour in " +
                                "the group's skip_flavors with why, or take it out (engine/bazel/group.bzl), " +
                                "as engine/CMakeLists.txt gives the group no TESTS there").format(
            ctx.attr.flavor,
            ", ".join(left) or "no group",
            ", ".join(want) or "no group",
        ))
    return analysistest.end(env)

_LEFT_OUT_ATTRS = {
    "flavor": attr.string(doc = "The flavour, for the messages."),
    "left": attr.string_list(doc = "The groups whose tests leave the flavour."),
}

_tysan_left_out_test = analysistest.make(_left_out_impl, attrs = _LEFT_OUT_ATTRS, config_settings = _settings("tysan", "llvm"))

# leaks is no flavour: its tests are built in release (engine/bazel/leaks.bzl).
_leaks_left_out_test = analysistest.make(_left_out_impl, attrs = _LEFT_OUT_ATTRS, config_settings = _settings("release"))

_LEFT_OUT_TESTS = {
    "leaks": _leaks_left_out_test,
    "tysan": _tysan_left_out_test,
}

def sq_left_out_test(name, flavor, left, programs, **kwargs):
    """`:<name>`: in `flavor`, the tests of the groups `left` alone are not built.

    Args:
        name: The test's name.
        flavor: The flavour, or `leaks` for the groups with no
            `:leaks_<group>` in release.
        left: The groups whose tests leave it.
        programs: Every group's test program (report_lines_test's list),
            whose `:test_<group>_flavours` is read.
        **kwargs: The test's other attributes (target_compatible_with).
    """
    if flavor not in _LEFT_OUT_TESTS:
        fail("sq_left_out_test: flavour {} has no test yet; one of {}".format(flavor, ", ".join(_LEFT_OUT_TESTS)))
    probes = []
    for program in programs:
        label = Label(program)
        if label.name.startswith("test_"):
            probes.append(label.same_package_label(label.name + "_flavours"))
    _groups_subject(
        name = name + "_subject",
        probes = probes,
        tags = ["manual"],
    )
    _LEFT_OUT_TESTS[flavor](
        name = name,
        target_under_test = ":{}_subject".format(name),
        flavor = flavor,
        left = left,
        size = "small",
        **kwargs
    )
