"""sq_release_folder_test: an analysis test that the files a target built
through the transition to release gives (engine/bazel/release.bzl: an
sq_in_release target, DuckDB's libraries, the module, the site) were built in the
release's own output folder, the one `--config=release` builds in, whatever
flavour the command names.

A transition that changed a Starlark setting would land in a folder of its
own, `<platform>-fastbuild-release-ST-<hash>`, and compile everything under
it a second time (docs/plans/2026-12-03-bazel.md, "A transition's output
folder"): each file's folder must end in `-release` and hold no `-ST-`.

sq_shared_folder_test: the same, for a target built in the command's own
flavour (a test's copy, engine/bazel/tree.bzl): each file's folder holds no
`-ST-`.

sq_on_python(version, srcs): builds `srcs` on Python `version`, as a test of
that version reaches them (py_test's transition sets rules_python's
`python_version`), and forwards their files: the subject of either test, for
what a test on 3.13 or 3.14 reaches.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

def _folder(file):
    """Return the output folder of a built file: bazel-out/<folder>/bin/…."""
    return file.root.path.split("/")[1] if file.root.path else "(a source file)"

def _impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    files = target[DefaultInfo].files.to_list()
    if not files:
        analysistest.fail(env, "{} forwards no file.\nFix: name a target that builds files as the target under test".format(target.label))
    for file in files:
        folder = _folder(file)
        if not folder.endswith("-release") or "-ST-" in folder:
            analysistest.fail(env, "{} was built in {}, not the release's folder (<platform>-fastbuild-release).\nFix: build it through sq_release_transition, which sets no Starlark setting away from its top-level value (engine/bazel/release.bzl)".format(
                file.short_path,
                folder,
            ))
    return analysistest.end(env)

sq_release_folder_test = analysistest.make(_impl)

def _shared_impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    files = target[DefaultInfo].files.to_list()
    if not files:
        analysistest.fail(env, "{} forwards no file.\nFix: name a target that builds files as the target under test".format(target.label))
    for file in files:
        folder = _folder(file)
        if "-ST-" in folder:
            analysistest.fail(env, "{} was built in {}, a folder of its own.\nFix: build it at the default Python (sq_default_python_transition, engine/bazel/release.bzl), so each version's test shares it".format(
                file.short_path,
                folder,
            ))
    return analysistest.end(env)

sq_shared_folder_test = analysistest.make(_shared_impl)

_PYTHON = "@rules_python//python/config_settings:python_version"

def _on_python_transition_impl(_settings, attr):
    return {_PYTHON: attr.version}

_on_python_transition = transition(
    implementation = _on_python_transition_impl,
    inputs = [],
    outputs = [_PYTHON],
)

def _on_python_impl(ctx):
    return [DefaultInfo(files = depset(transitive = [src[DefaultInfo].files for src in ctx.attr.srcs]))]

sq_on_python = rule(
    implementation = _on_python_impl,
    doc = "Build `srcs` on Python `version`, as a test of that version reaches them, and forward their files.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The targets a test of that version reaches.",
            cfg = _on_python_transition,
            mandatory = True,
        ),
        "version": attr.string(
            doc = "The Python version, as py_test's python_version.",
            mandatory = True,
        ),
    },
)
