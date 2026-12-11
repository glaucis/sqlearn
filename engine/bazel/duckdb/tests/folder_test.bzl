"""sq_duckdb_folder_test: an analysis test that DuckDB, as a target of
engine/bazel/duckdb/BUILD.bazel hands it to what links it, is compiled by
Bazel in the release configuration's folder alone, whatever flavour the
command names (review focus 2 of part 5 of the build loop: a second DuckDB
under dev, fastbuild or another flavour would compile it all again).

It reads the target's CcInfo: every library it links, each object Bazel
compiled for it and each archive, must lie in `<platform>-fastbuild-release`,
with no `-ST-` (a transition that changed a Starlark setting would land in
a folder of its own, engine/bazel/release.bzl). And at least one object
must be there: an archive handed over whole (DuckDB's CMake step's, a
`cc_import`) carries no object Bazel compiled, and fails it.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

def _folder(file):
    """Return the output folder of a built file: bazel-out/<folder>/bin/…."""
    return file.root.path.split("/")[1] if file.root.path else "(a source file)"

def _impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    if CcInfo not in target:
        analysistest.fail(env, "{} gives no CcInfo.\nFix: name one of DuckDB's libraries as the target under test".format(target.label))
        return analysistest.end(env)
    objects = []
    archives = []
    for linker_input in target[CcInfo].linking_context.linker_inputs.to_list():
        for library in linker_input.libraries:
            objects.extend(library.objects or [])
            objects.extend(library.pic_objects or [])
            archives.extend([f for f in [library.static_library, library.pic_static_library] if f])
    if not objects:
        analysistest.fail(env, "{} links no object Bazel compiled: its DuckDB is an archive handed over whole (DuckDB's CMake step's).\nFix: forward the library @duckdb_python builds, through the transition to release (engine/bazel/duckdb/library.bzl)".format(target.label))
    for file in objects + archives:
        folder = _folder(file)
        if not folder.endswith("-release") or "-ST-" in folder:
            analysistest.fail(env, "{} of {} was built in {}, not the release's folder (<platform>-fastbuild-release): DuckDB would be compiled a second time.\nFix: reach it through sq_duckdb_library's transition (engine/bazel/duckdb/library.bzl)".format(
                file.short_path,
                target.label,
                folder,
            ))
    return analysistest.end(env)

sq_duckdb_folder_test = analysistest.make(_impl)
