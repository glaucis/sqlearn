"""sq_declares_test: an analysis test that a copy (engine/bazel/tree.bzl's
sq_tree) holds every file of a list under some folders.

//:docs_test runs Sphinx from a copy of docs/ and src/sqlearn: a page or a
module the copy lacks would be missing from the build, which Sphinx may not
notice (a page no toctree names, a file conf.py only looks for). This test
reads the copy's action, SqTree, and fails naming each file of `expected`
under one of `prefixes` that is not among its inputs. `expected` is the
files the checks take (//:checked_files, what //:checks_cover_test holds
against git's listing), so a file git lists under docs/ is in the copy.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    actions = [a for a in analysistest.target_actions(env) if a.mnemonic == "SqTree"]
    if len(actions) != 1:
        analysistest.fail(env, "{} has {} copies (SqTree), not one.\nFix: name an sq_tree as the target (sq_declares_test)".format(label, len(actions)))
        return analysistest.end(env)
    held = {f.short_path: True for f in actions[0].inputs.to_list()}
    wanted = [
        f.short_path
        for f in ctx.files.expected
        if [p for p in ctx.attr.prefixes if f.short_path.startswith(p)]
    ]
    if not wanted:
        analysistest.fail(env, "{} is held to no file: {} has none under {}.\nFix: name the files the copy must hold (sq_declares_test)".format(
            label,
            ctx.attr.expected,
            ", ".join(ctx.attr.prefixes),
        ))
    missing = sorted([p for p in wanted if p not in held])
    if missing:
        analysistest.fail(env, "{} does not hold {} of the files the checks take under {}:\n  {}\nFix: declare them in its srcs".format(
            label,
            len(missing),
            ", ".join(ctx.attr.prefixes),
            "\n  ".join(missing),
        ))
    return analysistest.end(env)

sq_declares_test = analysistest.make(
    _impl,
    attrs = {
        "expected": attr.label_list(
            doc = "The files the copy must hold, those under prefixes.",
            allow_files = True,
        ),
        "prefixes": attr.string_list(
            doc = "The folders, each ending in /, whose files of expected are read.",
            mandatory = True,
        ),
    },
)
