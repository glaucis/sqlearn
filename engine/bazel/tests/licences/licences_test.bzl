"""An analysis test of the licence facts' aspect (engine/bazel/licences.bzl):
a rule giving CcInfo with srcs, neither a compiling rule nor a known
headers-only one, fails the analysis, naming it, so its srcs are never left
out of the facts unseen.

- `sq_licence_facts_refused_test(name)`: a stand-in rule of that kind, the
  facts over it, and the test that their analysis fails.
- `sq_licence_facts_longer_flag_test(name)`: a library whose copts name
  clang's `-isystem-after`, and the test that the facts' analysis fails.
- `sq_licence_facts_copts_test(name)`: a library whose copts name an include
  folder and a file outside every row (`-I/opt/homebrew/include`, and the
  other include flags), a stand-in module over it, and the test that the
  facts hand the mapper each of them, which no provider gives: the mapper
  then refuses them (licence_facts_cases_test.py).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel:licences.bzl", "sq_licence_facts")
load("//engine/bazel:platforms.bzl", "sq_macos_alone")

# A stopgap of part 4: the facts are skipped on Linux until task 8 writes
# their Linux branch (sq_licence_facts), and so are their tests.
_MACOS_ALONE = sq_macos_alone("the licence facts' tests", "task 8 of part 4")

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
    _refused_test(name = name, target_under_test = ":" + name + "_facts", target_compatible_with = _MACOS_ALONE)

# What the library's copts name, each through another flag, and the file
# of the facts that must hold it.
_FLAGGED = {
    "/opt/homebrew/include": "includes",
    "/opt/joined/include": "includes",
    "/opt/system": "includes",
    "/opt/quote": "includes",
    "/opt/after": "includes",
    "/opt/Frameworks": "includes",
    "/opt/iframeworks": "includes",
    "/opt/root": "includes",
    "/opt/sdk": "includes",
    "opt/glued_system": "includes",
    "opt/glued.h": "sources",
    "/opt/forced.h": "sources",
    "/opt/macros.h": "sources",
}

_COPTS = [
    "-I/opt/homebrew/include",
    "-I",
    "/opt/joined/include",
    "-isystem",
    "/opt/system",
    "-iquote",
    "/opt/quote",
    "-idirafter",
    "/opt/after",
    "-F/opt/Frameworks",
    "-iframework",
    "/opt/iframeworks",
    "--sysroot=/opt/root",
    "-isysroot",
    "/opt/sdk",
    "-isystemopt/glued_system",
    "-includeopt/glued.h",
    "-include",
    "/opt/forced.h",
    "-imacros",
    "/opt/macros.h",
]

def _longer_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, "a longer flag the licence facts do not read")
    asserts.expect_failure(env, "Fix:")
    return analysistest.end(env)

_longer_test = analysistest.make(_longer_impl, expect_failure = True)

def sq_licence_facts_longer_flag_test(name):
    """Hold that a library's copts naming a longer include flag fail analysis.

    `-isystem-after` is clang's own flag, not `-isystem` with a value: the
    facts cannot read it, so they refuse it rather than drop what it names.

    Args:
        name: The test's name.
    """
    cc_library(
        name = name + "_library",
        srcs = ["stand_in.c"],
        copts = ["-isystem-after", "/opt/after"],
        tags = ["manual"],
    )
    _module_stand_in(
        name = name + "_module",
        deps = [":" + name + "_library"],
        link = "stand_in.c",
        tags = ["manual"],
    )
    sq_licence_facts(
        name = name + "_facts",
        module = ":" + name + "_module",
        step_report = "report.json",
        tags = ["manual"],
    )
    _longer_test(name = name, target_under_test = ":" + name + "_facts", target_compatible_with = _MACOS_ALONE)

def _module_stand_in_impl(ctx):
    return [OutputGroupInfo(link = depset([ctx.file.link]), map = depset([ctx.file.link]))]

_module_stand_in = rule(
    implementation = _module_stand_in_impl,
    doc = "A module's stand-in: its libraries, and one file for its link and map.",
    attrs = {
        "deps": attr.label_list(),
        "link": attr.label(allow_single_file = True),
    },
)

def _copts_impl(ctx):
    env = analysistest.begin(ctx)
    written = {}
    for action in analysistest.target_actions(env):
        for output in action.outputs.to_list():
            for kind in ("includes", "sources"):
                if output.basename.endswith("." + kind):
                    written[kind] = action.content
    for kind in ("includes", "sources"):
        if written.get(kind) == None:
            analysistest.fail(env, "the facts write no .{} whose content analysis can read".format(kind))
    for value, kind in _FLAGGED.items():
        lines = (written.get(kind) or "").splitlines()
        if value not in lines:
            analysistest.fail(env, "the facts' .{} lack {}, which the library's copts name; the mapper never sees it".format(kind, value))
    return analysistest.end(env)

_copts_test = analysistest.make(_copts_impl)

def sq_licence_facts_copts_test(name):
    """Hold that the facts read the include flags of a library's copts.

    Args:
        name: The test's name.
    """
    cc_library(
        name = name + "_library",
        srcs = ["stand_in.c"],
        copts = _COPTS,
        tags = ["manual"],
    )
    _module_stand_in(
        name = name + "_module",
        deps = [":" + name + "_library"],
        link = "stand_in.c",
        tags = ["manual"],
    )
    sq_licence_facts(
        name = name + "_facts",
        module = ":" + name + "_module",
        step_report = "report.json",
        tags = ["manual"],
    )
    _copts_test(name = name, target_under_test = ":" + name + "_facts", target_compatible_with = _MACOS_ALONE)
