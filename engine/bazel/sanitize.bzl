"""The sanitized DuckDB's configuration (docs/specs/bazel.md §6.5): the SQL
tests run a second time, macOS alone in the full tier, by a runner whose every
object carries AddressSanitizer and UndefinedBehaviorSanitizer, DuckDB's
among them, as CMake's sqllogic-sanitize preset builds it
(engine/sqllogic/CMakeLists.txt, lines 41-58).

The flavour `sanitize` (engine/bazel/flags.bzl) has no --config of .bazelrc:
it is reached by this transition alone, which sets the output folder's suffix
to `sanitize` and the compiler to the locked LLVM (the preset's toolchain),
and rules_python's version back to the default, as the transition to release
does (engine/bazel/release.bzl). The compiler is a Starlark setting, so from a
command under Xcode's clang the configuration is a folder of its own,
`<platform>-fastbuild-sanitize-ST-<hash>` (under --config=llvm, where the
compiler already is the locked LLVM, `…-sanitize`): a second DuckDB, never
the release's, built once for each compiler the command names, whatever its
flavour (so once under Xcode's clang and once more under --config=llvm:
engine/bazel/full.sh keeps the llvm rows off it).

- `sq_sanitize_transition`: that transition.
- `SQ_SANITIZE_SETTINGS`: the settings it sets, for a rule's own transition
  (DuckDB's step, engine/bazel/duckdb/step.bzl).
- `sq_in_sanitize(name, srcs)`: builds `srcs` there and forwards their files,
  their runfiles and their .dSYM (the output group `dsyms`), for a test of the
  command's own configuration that runs a sanitized program
  (engine/bazel/sql_test.bzl, engine/bazel/compile_test.bzl).
- `sq_sanitized_toolchain(name)`: the C++ toolchain's make variables ($(CC))
  in that configuration, for a test that names the sanitized step's compiler.
- `sq_sanitize_folder_test`: an analysis test that each file a target gives is
  built in a `sanitize` folder.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON")

_SUFFIX = "//command_line_option:platform_suffix"
_PYTHON = "@rules_python//python/config_settings:python_version"
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

SQ_SANITIZE_SETTINGS = {
    _SUFFIX: "sanitize",
    _COMPILER: "llvm",
    _PYTHON: SQ_DEFAULT_PYTHON,
}

def _to_sanitize(_settings, _attr):
    return SQ_SANITIZE_SETTINGS

sq_sanitize_transition = transition(
    implementation = _to_sanitize,
    inputs = [],
    outputs = [_SUFFIX, _COMPILER, _PYTHON],
)

def _in_sanitize_impl(ctx):
    infos = [src[DefaultInfo] for src in ctx.attr.srcs]
    dsyms = [
        src[OutputGroupInfo].dsyms
        for src in ctx.attr.srcs
        if OutputGroupInfo in src and hasattr(src[OutputGroupInfo], "dsyms")
    ]
    return [
        DefaultInfo(
            files = depset(transitive = [info.files for info in infos]),
            runfiles = ctx.runfiles().merge_all([info.default_runfiles for info in infos]),
        ),
        OutputGroupInfo(dsyms = depset(transitive = dsyms)),
    ]

sq_in_sanitize = rule(
    implementation = _in_sanitize_impl,
    doc = "Build `srcs` in the sanitized DuckDB's configuration and forward their files, runfiles and .dSYM.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The targets built there.",
            allow_files = True,
            cfg = sq_sanitize_transition,
            mandatory = True,
        ),
    },
)

def _toolchain_impl(ctx):
    return [ctx.attr.toolchain[0][platform_common.TemplateVariableInfo]]

sq_sanitized_toolchain = rule(
    implementation = _toolchain_impl,
    doc = "The C++ toolchain's make variables ($(CC)) in the sanitized DuckDB's configuration.",
    attrs = {
        "toolchain": attr.label(
            default = "@rules_cc//cc:current_cc_toolchain",
            cfg = sq_sanitize_transition,
        ),
    },
)

def _folder(file):
    """Return the output folder of a built file: bazel-out/<folder>/bin/…."""
    return file.root.path.split("/")[1] if file.root.path else "(a source file)"

def _folder_impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    files = target[DefaultInfo].files.to_list()
    if not files:
        analysistest.fail(env, "{} gives no file.\nFix: name a target that builds files as the target under test".format(target.label))
    for file in files:
        folder = _folder(file)
        if not (folder.endswith("-sanitize") or "-sanitize-ST-" in folder):
            analysistest.fail(env, "{} was built in {}, not a sanitize folder (<platform>-fastbuild-sanitize-ST-<hash>).\nFix: build it through sq_sanitize_transition (engine/bazel/sanitize.bzl)".format(
                file.short_path,
                folder,
            ))
    return analysistest.end(env)

sq_sanitize_folder_test = analysistest.make(_folder_impl)
