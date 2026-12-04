"""The transition to the release flavour (docs/specs/bazel.md, §6.3): what the
module, the SQL tests' program and DuckDB's step need is built in `release`,
whatever flavour the command names, so one command builds both and DuckDB is
compiled once, not once a flavour.

A flavour is the output folder's suffix, `--platform_suffix` (.bazelrc), and
the transition sets that alone. Measured with Bazel 9.3.3
(docs/plans/2026-12-03-bazel.md, "A transition's output folder"): a
transition that sets the suffix alone lands in the folder `--config=release`
builds in, from `dev` and from `--config=llvm`; one that also changes a
Starlark setting lands in a folder of its own (`…-release-ST-<hash>`), where
everything under it is compiled a second time. So no Starlark setting may
join this transition (//engine/bazel/tests:release_folder_test holds it).

- `sq_release_transition`: sets `//command_line_option:platform_suffix` to
  `release`, and nothing else. A test of what is built in release alone
  goes through it too (sq_analysis_test_rule, engine/bazel/actions.bzl): an
  analysistest.make test with `config_settings`, when the command names
  another flavour, reads its target in `…-release-ST-<hash>` (Bazel's
  "evaluating for analysis test" marker), where it would analyse DuckDB's
  step a second time.
- `sq_in_release(name, srcs)`: builds `srcs` under it and forwards their
  files and runfiles; the transition's smallest user, for any file that must
  come from the release.
"""

_SUFFIX = "//command_line_option:platform_suffix"

def _to_release(_settings, _attr):
    return {_SUFFIX: "release"}

sq_release_transition = transition(
    implementation = _to_release,
    inputs = [],
    outputs = [_SUFFIX],
)

def _in_release_impl(ctx):
    infos = [src[DefaultInfo] for src in ctx.attr.srcs]
    return [DefaultInfo(
        files = depset(transitive = [info.files for info in infos]),
        runfiles = ctx.runfiles().merge_all([info.default_runfiles for info in infos]),
    )]

sq_in_release = rule(
    implementation = _in_release_impl,
    doc = "Build `srcs` in the release flavour and forward their files and runfiles.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The targets built in release.",
            allow_files = True,
            cfg = sq_release_transition,
            mandatory = True,
        ),
    },
)
