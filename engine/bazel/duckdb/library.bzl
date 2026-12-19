"""sq_duckdb_library: one of DuckDB's libraries Bazel builds
(@duckdb_python, engine/bazel/third_party/duckdb_targets.bzl), handed to what
links it under the name it had when DuckDB's CMake step built it
(engine/bazel/duckdb/BUILD.bazel), compiled in DuckDB's own configuration
whatever flavour the command names (part 5 of the build loop).

- Its transition, `_to_duckdb`, is sq_release_transition's
  (engine/bazel/release.bzl) with the compiler set back to the value it has,
  which adds no folder of its own (//engine/bazel/duckdb/tests:
  duckdb_folder_test holds the folder); from the sanitized DuckDB's configuration
  (engine/bazel/sanitize.bzl, the flavour `sanitize`) it keeps that one's
  settings, so the sanitized SQL tests' program links DuckDB compiled under
  the sanitizers. From mutate it takes the same, the one DuckDB the locked
  LLVM builds: the programs Mull runs on the compositor and the steps
  (//engine:mutate_steps_test) link it, our objects carrying Mull's mutants,
  the link DuckDB's sanitizers' runtime (SQ_MUTATE_DUCKDB_LINKOPTS). DuckDB
  is so compiled once a flavour: release, and sanitize on macOS; never in
  dev, fastbuild or another (flags.bzl's `_duckdb_flags` fails anywhere
  else).
- It gives the library's CcInfo as it is, an `alwayslink` among it, and its
  files. Its one attribute is `deps`, so the licence facts' aspect
  (engine/bazel/licences.bzl) walks through it to the compiles under it.
- Under --config=llvm on macOS DuckDB's libraries are incompatible
  (sq_with_the_step, engine/bazel/platforms.bzl), and so is this target:
  DuckDB is never compiled by a second compiler, the sanitized DuckDB's
  configuration aside (sanitize's, and mutate's through it).
"""

load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel:sanitize.bzl", "SQ_SANITIZE_SETTINGS")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON")

_SUFFIX = "//command_line_option:platform_suffix"
_PYTHON = "@rules_python//python/config_settings:python_version"
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

# Mull's flavour, whose programs link the sanitized DuckDB (engine/bazel/mutate.bzl).
_MUTATE = "mutate"

def _to_duckdb(settings, _attr):
    """DuckDB's configuration: sanitize's from sanitize and mutate, the release's from any other."""
    if settings[_SUFFIX] in (SQ_SANITIZE_SETTINGS[_SUFFIX], _MUTATE):
        return SQ_SANITIZE_SETTINGS
    return {
        _SUFFIX: "release",
        _PYTHON: SQ_DEFAULT_PYTHON,
        _COMPILER: settings[_COMPILER],
    }

_duckdb_transition = transition(
    implementation = _to_duckdb,
    inputs = [_SUFFIX, _COMPILER],
    outputs = [_SUFFIX, _PYTHON, _COMPILER],
)

def _impl(ctx):
    if len(ctx.attr.deps) != 1:
        fail("sq_duckdb_library(name = \"{}\") forwards {} libraries, not one.\nFix: give it one target of @duckdb_python in deps".format(ctx.label.name, len(ctx.attr.deps)))
    library = ctx.attr.deps[0]
    return [
        library[CcInfo],
        DefaultInfo(files = library[DefaultInfo].files),
    ]

sq_duckdb_library = rule(
    implementation = _impl,
    doc = "One of DuckDB's libraries Bazel builds, compiled in DuckDB's configuration (release, or sanitize), its CcInfo forwarded.",
    attrs = {
        "deps": attr.label_list(
            doc = "The one library, a target of @duckdb_python.",
            cfg = _duckdb_transition,
            providers = [CcInfo],
            mandatory = True,
        ),
    },
    provides = [CcInfo],
)
