"""The path list of the checked files, and the Markdown among them.

A test that must know which files exist, not what they hold (a link's
target, a `related:` entry), reads a list of paths, not the files: the list
is written by `ctx.actions.write` at analysis, so its action has no input
file and a file's content, edited, changes nothing the test sees; only a
file added, removed or renamed does (engine/bazel/paths_test.bzl holds that).

- `sq_paths(name, srcs)`: the file `<name>.txt`, the sorted
  workspace-relative paths of `srcs`' files, one a line, empty when they have
  none (an argument `$(rootpaths)` would refuse on an empty filegroup).
  //:checked_paths is one over //:checked_files, which //:checks_cover_test
  holds to git's file set; //:excluded_paths is another, for its
  `--excluded-from` (a fresh checkout has nothing to exclude).
- `sq_filter_files(name, srcs, suffix, prefix)`: the files of `srcs` whose
  path starts with `prefix` and ends in `suffix` (either may be empty), so a
  test declares the Markdown alone (//:checked_markdown) or the engine's files
  alone (//:checked_engine_files).
"""

def _paths_impl(ctx):
    listing = ctx.actions.declare_file(ctx.label.name + ".txt")
    ctx.actions.write(
        listing,
        "".join([p + "\n" for p in sorted([f.short_path for f in ctx.files.srcs])]),
    )
    return [DefaultInfo(
        files = depset([listing]),
        runfiles = ctx.runfiles(files = [listing]),
    )]

sq_paths = rule(
    implementation = _paths_impl,
    doc = "A file `<name>.txt` of the sorted paths of the files of `srcs`, one a line, empty when they have none, written at analysis.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The files listed.",
            allow_files = True,
        ),
    },
)

def _filter_files_impl(ctx):
    kept = [
        f
        for f in ctx.files.srcs
        if f.short_path.startswith(ctx.attr.prefix) and f.short_path.endswith(ctx.attr.suffix)
    ]
    return [DefaultInfo(
        files = depset(kept),
        runfiles = ctx.runfiles(files = kept),
    )]

sq_filter_files = rule(
    implementation = _filter_files_impl,
    doc = "The files of `srcs` whose path starts with `prefix` and ends in `suffix`.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The files filtered.",
            allow_files = True,
        ),
        "prefix": attr.string(
            doc = "What a kept file's path starts with, from the workspace's root; empty keeps every folder.",
        ),
        "suffix": attr.string(
            doc = "What a kept file's path ends in; empty keeps every name.",
        ),
    },
)
