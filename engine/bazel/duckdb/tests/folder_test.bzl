"""sq_duckdb_folder_test: an analysis test that DuckDB, as a target of
engine/bazel/duckdb/BUILD.bazel hands it to what links it, is compiled by
Bazel in the release configuration's folder alone, whatever flavour the
command names (review focus 2 of part 5 of the build loop: a second DuckDB
under dev, fastbuild or another flavour would compile it all again).

It reads the target's CcInfo: every library it links, each object Bazel
compiled for it and each archive, must lie in `<platform>-fastbuild-release`,
with no `-ST-` (a transition that changed a Starlark setting would land in
a folder of its own, engine/bazel/release.bzl). And at least one object
must be there: an archive handed over whole (a `cc_import`) carries no
object Bazel compiled, and fails it.

sq_duckdb_sanitized_folder_test: the same of the sanitized DuckDB (macOS
alone, the full tier): the test goes through sq_sanitize_transition, as
sq_in_sanitize takes //engine/sqllogic:unittest_sanitized there, and every
object and archive of the target must lie in that configuration's own
folder, a `sanitize` one (`<platform>-fastbuild-sanitize-ST-<hash>` from a
command under Xcode's clang, `…-sanitize` under --config=llvm): never the
release's, and never a second folder of its own.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel:actions.bzl", "sq_analysis_test_rule")
load("//engine/bazel:sanitize.bzl", "sq_sanitize_transition")

def _folder(file):
    """Return the output folder of a built file: bazel-out/<folder>/bin/…."""
    return file.root.path.split("/")[1] if file.root.path else "(a source file)"

def _files(env, target):
    """Return the objects and archives `target` links, failing the test when it has no object."""
    if CcInfo not in target:
        analysistest.fail(env, "{} gives no CcInfo.\nFix: name one of DuckDB's libraries as the target under test".format(target.label))
        return []
    objects = []
    archives = []
    for linker_input in target[CcInfo].linking_context.linker_inputs.to_list():
        for library in linker_input.libraries:
            objects.extend(library.objects or [])
            objects.extend(library.pic_objects or [])
            archives.extend([f for f in [library.static_library, library.pic_static_library] if f])
    if not objects:
        analysistest.fail(env, "{} links no object Bazel compiled: its DuckDB is an archive handed over whole.\nFix: forward the library @duckdb_python builds, through sq_duckdb_library's transition (engine/bazel/duckdb/library.bzl)".format(target.label))
    return objects + archives

def _impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    for file in _files(env, target):
        folder = _folder(file)
        if not folder.endswith("-release") or "-ST-" in folder:
            analysistest.fail(env, "{} of {} was built in {}, not the release's folder (<platform>-fastbuild-release): DuckDB would be compiled a second time.\nFix: reach it through sq_duckdb_library's transition (engine/bazel/duckdb/library.bzl)".format(
                file.short_path,
                target.label,
                folder,
            ))
    return analysistest.end(env)

sq_duckdb_folder_test = analysistest.make(_impl)

def _sanitized_impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)

    # The folder of the test's own configuration: the one sq_in_sanitize
    # builds the sanitized runner in.
    own = ctx.bin_dir.path.split("/")[1]
    if "-sanitize" not in own:
        analysistest.fail(env, "{} runs in {}, not a sanitize folder.\nFix: make it through sq_sanitize_transition (engine/bazel/sanitize.bzl)".format(ctx.label, own))
    for file in _files(env, target):
        folder = _folder(file)
        if folder != own:
            analysistest.fail(env, "{} of {} was built in {}, not the sanitized DuckDB's folder {}: DuckDB would be compiled a second time.\nFix: keep sanitize's settings in sq_duckdb_library's transition (engine/bazel/duckdb/library.bzl)".format(
                file.short_path,
                target.label,
                folder,
                own,
            ))
    return analysistest.end(env)

sq_duckdb_sanitized_folder_test = sq_analysis_test_rule(_sanitized_impl, {}, cfg = sq_sanitize_transition)
