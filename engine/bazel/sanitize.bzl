"""The sanitized DuckDB's configuration (docs/specs/bazel.md §6.5): the SQL
tests run a second time, macOS alone in the full tier, by a runner whose every
object carries AddressSanitizer and UndefinedBehaviorSanitizer, DuckDB's
among them, as CMake's sqllogic-sanitize preset built it
.

The flavour `sanitize` (engine/bazel/flags.bzl) has no --config of .bazelrc:
it is reached by this transition alone, which sets the output folder's suffix
to `sanitize` and the compiler to the locked LLVM (that preset's toolchain),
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
  (DuckDB's libraries, engine/bazel/duckdb/library.bzl).
- `sq_in_sanitize(name, srcs)`: builds `srcs` there and forwards their files,
  their runfiles and their .dSYM (the output group `dsyms`), for a test of the
  command's own configuration that runs a sanitized program
  (engine/bazel/sql_test.bzl, engine/bazel/compile_test.bzl).
"""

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
