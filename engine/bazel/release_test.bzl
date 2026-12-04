"""sq_release_folder_test: an analysis test that the files a target built
through the transition to release gives (engine/bazel/release.bzl: an
sq_in_release target, DuckDB's step, the module, the site) were built in the
release's own output folder, the one `--config=release` builds in, whatever
flavour the command names.

A transition that changed a Starlark setting would land in a folder of its
own, `<platform>-fastbuild-release-ST-<hash>`, and compile everything under
it a second time (docs/plans/2026-12-03-bazel.md, "A transition's output
folder"): each file's folder must end in `-release` and hold no `-ST-`.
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
            analysistest.fail(env, "{} was built in {}, not the release's folder (<platform>-fastbuild-release).\nFix: build it through sq_release_transition, which sets the folder's suffix alone (engine/bazel/release.bzl), and add no Starlark setting to it".format(
                file.short_path,
                folder,
            ))
    return analysistest.end(env)

sq_release_folder_test = analysistest.make(_impl)
