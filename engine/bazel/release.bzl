"""The transition to the release flavour (docs/specs/bazel.md, §6.3): what the
module, the SQL tests' program and DuckDB's step need is built in `release`,
whatever flavour the command names, so one command builds both and DuckDB is
compiled once, not once a flavour.

A flavour is the output folder's suffix, `--platform_suffix` (.bazelrc), and
the transition changes nothing else. Measured with Bazel 9.3.3
(docs/plans/2026-12-03-bazel.md, "A transition's output folder"): a
transition that sets the suffix alone lands in the folder `--config=release`
builds in, from `dev` and from `--config=llvm`; one that also changes a
Starlark setting lands in a folder of its own (`…-release-ST-<hash>`), where
everything under it is compiled a second time. So the transition changes no
Starlark setting from the top level's value; the one it names, Python's
version, it sets back to that value (//engine/bazel/tests: release_folder_test,
and release_folder_py313_test and release_folder_py314_test hold it).

- `sq_release_transition`: sets `//command_line_option:platform_suffix` to
  `release`, and rules_python's `python_version` back to the default,
  `SQ_DEFAULT_PYTHON`, the value the command line leaves it. A test on 3.13
  or 3.14 (engine/bazel/pytest.bzl, python_versions) has py_test's
  transition set that Starlark setting; without the reset the module and
  DuckDB's step under it would land in `…-release-ST-<hash>` and be built a
  second time (measured, docs/plans/2026-12-03-bazel.md, "Measured"). Set
  to its top-level value, it adds no folder of its own. The module is built
  against 3.12's stable ABI and serves every version. A test of what is
  built in release alone goes through it too (sq_analysis_test_rule, engine/bazel/actions.bzl): an
  analysistest.make test with `config_settings`, when the command names
  another flavour, reads its target in `…-release-ST-<hash>` (Bazel's
  "evaluating for analysis test" marker), where it would analyse DuckDB's
  step a second time.
- `sq_in_release(name, srcs)`: builds `srcs` under it and forwards their
  files and runfiles; the transition's smallest user, for any file that must
  come from the release.
- `sq_profile_transition` and `sq_in_profile(name, srcs)`: the same to the
  profile flavour, the other one the benchmark programs are built in
  (engine/bench/BUILD.bazel): its suffix, `profile`, and Python's version
  set back to the default, so it lands in the folder `--config=profile`
  builds in, as the release one does in release's.
- `sq_default_python_transition`: sets Python's version back to the default
  alone, the flavour kept: for what is the same whatever version a test
  runs on, as a test's copy (engine/bazel/tree.bzl), so a test on 3.13 and
  its twin on 3.12 share one.
"""

load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON")

_SUFFIX = "//command_line_option:platform_suffix"
_PYTHON = "@rules_python//python/config_settings:python_version"

def _to_release(_settings, _attr):
    return {_SUFFIX: "release", _PYTHON: SQ_DEFAULT_PYTHON}

sq_release_transition = transition(
    implementation = _to_release,
    inputs = [],
    outputs = [_SUFFIX, _PYTHON],
)

def _to_profile(_settings, _attr):
    return {_SUFFIX: "profile", _PYTHON: SQ_DEFAULT_PYTHON}

sq_profile_transition = transition(
    implementation = _to_profile,
    inputs = [],
    outputs = [_SUFFIX, _PYTHON],
)

def _to_default_python(_settings, _attr):
    return {_PYTHON: SQ_DEFAULT_PYTHON}

sq_default_python_transition = transition(
    implementation = _to_default_python,
    inputs = [],
    outputs = [_PYTHON],
)

def _in_flavor_impl(ctx):
    infos = [src[DefaultInfo] for src in ctx.attr.srcs]
    return [DefaultInfo(
        files = depset(transitive = [info.files for info in infos]),
        runfiles = ctx.runfiles().merge_all([info.default_runfiles for info in infos]),
    )]

sq_in_release = rule(
    implementation = _in_flavor_impl,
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

sq_in_profile = rule(
    implementation = _in_flavor_impl,
    doc = "Build `srcs` in the profile flavour and forward their files and runfiles.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The targets built in profile.",
            allow_files = True,
            cfg = sq_profile_transition,
            mandatory = True,
        ),
    },
)
