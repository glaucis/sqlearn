"""The fuzz targets' programs, tests and merge runs under Bazel
(docs/specs/bazel.md, §6.5; engine/fuzz/CMakeLists.txt's fuzz_<target>),
macOS alone with the locked LLVM, as the fuzzing preset is today.

sq_fuzz_target (engine/bazel/compile_test.bzl) makes, beside the objects and
the replay of each target:

- `fuzz_<target>`: fuzz_<target>.cpp's objects linked with
  `-fsanitize=fuzzer` (libFuzzer's main), in the fuzzing flavour alone
  (`SQ_FUZZING_ONLY`); elsewhere incompatible.
- `fuzz_<target>_test` (`full`): engine/bazel/fuzz.sh's test mode, run
  through the sanitizers' launcher, on a copy of the kept corpus in
  TEST_TMPDIR for SQ_FUZZ_SECONDS (60 by default).
- `merge_<target>` (`sq_fuzz_merge`): a run target, never a test, that
  fuzzes and merges into the checkout's corpus (fuzz.sh's merge mode):
  `tools/bin/bazel run //engine/fuzz:merge_<target> -- [seconds]`. Its
  program is built through `sq_fuzzing_transition`, so the command needs no
  --config: from a command under Xcode's clang the program is a folder of its
  own, `<platform>-fastbuild-fuzzing-ST-<hash>` (a Starlark setting, the
  compiler, changes), as the sanitized DuckDB's is (engine/bazel/sanitize.bzl);
  under --config=llvm --config=fuzzing the transition changes nothing, and
  the program is the fuzz test's own. Both are `manual`, so a wildcard
  build (`bazel build //engine/...`) never compiles the groups a second
  time in that folder; `bazel run` names them.

rules_fuzzing was tried first (task 8 of part 5) and not kept: its
`cc_fuzz_test` links on macOS with libFuzzer and its regression test runs
the kept corpus, but it brings Python packages outside uv.lock (absl-py and
six, by a pip.parse of its own) and puts flags of its own on our objects
(-DFUZZING_BUILD_MODE_UNSAFE_FOR_PRODUCTION and its own -fsanitize= options,
on core's objects too); the index plan (docs/plans/2026-12-03-bazel.md,
"Part 5b, as built") has every answer.
"""

load("@rules_shell//shell:sh_binary.bzl", "sh_binary")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON")

# The fuzzing flavour on macOS: it fails under Xcode's clang and on Linux by
# itself (engine/bazel/flags.bzl), so a fuzz program needs only its flavour;
# macOS is named so that a Linux command skips it before its flags are read.
SQ_FUZZING_ONLY = ["@platforms//os:macos"] + select({
    Label("//engine:flavor_fuzzing"): [],
    "//conditions:default": ["@platforms//:incompatible"],
})

_SUFFIX = "//command_line_option:platform_suffix"
_PYTHON = "@rules_python//python/config_settings:python_version"
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

def _to_fuzzing(_settings, _attr):
    return {
        _SUFFIX: "fuzzing",
        _COMPILER: "llvm",
        _PYTHON: SQ_DEFAULT_PYTHON,
    }

sq_fuzzing_transition = transition(
    implementation = _to_fuzzing,
    inputs = [],
    outputs = [_SUFFIX, _COMPILER, _PYTHON],
)

def _in_fuzzing_impl(ctx):
    infos = [src[DefaultInfo] for src in ctx.attr.srcs]
    return [DefaultInfo(
        files = depset(transitive = [info.files for info in infos]),
        runfiles = ctx.runfiles().merge_all([info.default_runfiles for info in infos]),
    )]

_in_fuzzing = rule(
    implementation = _in_fuzzing_impl,
    doc = "Build `srcs` in the fuzzing flavour under the locked LLVM and forward their files and runfiles.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The targets built there.",
            cfg = sq_fuzzing_transition,
            mandatory = True,
        ),
    },
)

_SCRIPT = Label("//engine/bazel:fuzz.sh")
_CAP = Label("//engine/bazel:fuzz_cap")

def sq_fuzz_merge(name, target):
    """`:merge_<target>`, the run that fuzzes `:fuzz_<target>` and merges into the checkout's corpus.

    Args:
        name: The run target's name, `merge_<target>`.
        target: The fuzz target's name, as sq_fuzz_target's.
    """
    program = "{}_program".format(name)
    _in_fuzzing(
        name = program,
        srcs = [":fuzz_" + target],
        tags = ["manual"],
        target_compatible_with = ["@platforms//os:macos"],
    )
    sh_binary(
        name = name,
        srcs = [_SCRIPT],
        args = [
            "merge",
            "$(rootpath :{})".format(program),
            "$(rootpath {})".format(_CAP),
            target,
        ],
        data = [
            ":" + program,
            _CAP,
        ],
        tags = ["manual"],
        target_compatible_with = ["@platforms//os:macos"],
    )
