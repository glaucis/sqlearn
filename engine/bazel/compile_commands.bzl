"""The units of clangd's compile database (docs/specs/bazel.md §6.8;
docs/plans/archived/2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md,
task 6).

- `sq_compile_units(name, units)`: the files of `units`, each a unit of a
  clang-tidy test (engine/bazel/tidy.bzl's `<name>_unit`, its compile line
  read from its CppCompile action by the aspect there) or another
  `sq_compile_units`, without their runfiles: a unit's runfiles are every
  header its compile may read, which the database names by path and never
  needs as files. engine/bazel/checks.bzl's `sq_checks()` makes one in every
  package, `:compile_units`, from the one list its `:tidied_files` is made
  from, so `//:checks_cover_test`, which holds that every C++ source has a
  clang-tidy test, holds that it has an entry in the database too.
  `//engine/bazel:compile_commands` writes the database from the root's.
"""

def _units_impl(ctx):
    files = depset(transitive = [u[DefaultInfo].files for u in ctx.attr.units])
    return [DefaultInfo(files = files, runfiles = ctx.runfiles(transitive_files = files))]

sq_compile_units = rule(
    implementation = _units_impl,
    doc = "The unit files of clang-tidy tests, for clangd's compile database, their runfiles left out.",
    attrs = {
        "units": attr.label_list(
            doc = "The units (sq_tidy_test's `<name>_unit`) and the sq_compile_units of the packages below.",
        ),
    },
)
