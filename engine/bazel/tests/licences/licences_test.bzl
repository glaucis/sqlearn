"""An analysis test of the licence facts' aspect (engine/bazel/licences.bzl):
a rule giving CcInfo with srcs, neither a compiling rule nor a known
headers-only one, fails the analysis, naming it, so its srcs are never left
out of the facts unseen.

- `sq_licence_facts_refused_test(name)`: a stand-in rule of that kind, the
  facts over it, and the test that their analysis fails.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel:licences.bzl", "sq_licence_facts")

def _stand_in_impl(_ctx):
    return [CcInfo(compilation_context = cc_common.create_compilation_context())]

_stand_in = rule(
    implementation = _stand_in_impl,
    doc = "A rule giving CcInfo, with srcs the aspect does not know.",
    attrs = {"srcs": attr.label_list(allow_files = True)},
)

def _refused_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, "and has srcs, but is no rule the licence facts know")
    asserts.expect_failure(env, "Fix:")
    return analysistest.end(env)

_refused_test = analysistest.make(_refused_impl, expect_failure = True)

def sq_licence_facts_refused_test(name):
    """Hold that the facts over a rule of unknown srcs fail at analysis.

    Args:
        name: The test's name.
    """
    _stand_in(name = name + "_stand_in", srcs = ["stand_in.c"], tags = ["manual"])
    sq_licence_facts(
        name = name + "_facts",
        module = ":" + name + "_stand_in",
        step_report = "report.json",
        tags = ["manual"],
    )
    _refused_test(name = name, target_under_test = ":" + name + "_facts")
