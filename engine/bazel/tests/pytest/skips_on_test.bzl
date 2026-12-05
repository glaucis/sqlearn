"""The tests of `sq_skip_arguments` (engine/bazel/pytest.bzl), which turns a
target's `skips_on` into the `--allowed-skip` arguments of each system.

This Mac cannot analyse a Linux target, so the select itself is tested as
data: the arguments of each system, which sq_pytest hands to
`sq_by_place`.

- `sq_skips_on_test(name)`: the arguments of one system's skip, and none of
  the other's.
- `sq_skips_on_refused_test(name, message, linux, macos, allowed_skips,
  other)`: the call refused at analysis, saying `message` and a `Fix:` line;
  `other` is a system skips_on does not know, under the key "windows".
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts", "unittest")
load("//engine/bazel:pytest.bzl", "sq_skip_arguments")

def _arguments_impl(ctx):
    env = unittest.begin(ctx)
    asserts.equals(
        env,
        {"linux": ["--allowed-skip", "'x.py::t'"], "macos": []},
        sq_skip_arguments({"linux": {"x.py::t": "r"}}),
    )
    asserts.equals(
        env,
        {"linux": [], "macos": ["--allowed-skip", "'tests/x.py::t[a]'"]},
        sq_skip_arguments({"macos": {"x.py::t[a]": "r"}}, prefix = "tests/"),
    )
    asserts.equals(env, {"linux": [], "macos": []}, sq_skip_arguments({}))
    return unittest.end(env)

sq_skips_on_test = unittest.make(_arguments_impl)

def _subject_impl(ctx):
    skips_on = {}
    if ctx.attr.linux:
        skips_on["linux"] = ctx.attr.linux
    if ctx.attr.macos:
        skips_on["macos"] = ctx.attr.macos
    if ctx.attr.other:
        skips_on["windows"] = ctx.attr.other
    sq_skip_arguments(skips_on, ctx.attr.allowed_skips)
    return []

_subject = rule(
    implementation = _subject_impl,
    attrs = {
        "allowed_skips": attr.string_dict(),
        "linux": attr.string_dict(),
        "macos": attr.string_dict(),
        "other": attr.string_dict(),
    },
)

def _refused_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, ctx.attr.message)
    asserts.expect_failure(env, "Fix:")
    return analysistest.end(env)

_refused_test = analysistest.make(
    _refused_impl,
    expect_failure = True,
    attrs = {"message": attr.string(mandatory = True)},
)

def sq_skips_on_refused_test(name, message, linux = {}, macos = {}, allowed_skips = {}, other = {}):
    """Hold that sq_skip_arguments refuses these lists, saying `message`.

    Args:
        name: The test's name.
        message: A part of the failure's text.
        linux: skips_on["linux"].
        macos: skips_on["macos"].
        allowed_skips: The target's allowed_skips.
        other: skips_on["windows"], a system it does not know.
    """
    _subject(
        name = name + "_subject",
        linux = linux,
        macos = macos,
        allowed_skips = allowed_skips,
        other = other,
        tags = ["manual"],
    )
    _refused_test(name = name, target_under_test = ":" + name + "_subject", message = message)
