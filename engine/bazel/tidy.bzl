"""clang-tidy, one test a translation unit (docs/specs/bazel.md §6.8;
docs/plans/2026-12-05-bazel-part-6a-the-checks-of-each-file.md, task 4).

- `sq_tidy_test(name, target, src, expect = None, in_release = False, **kwargs)`:
  the test of one unit. An aspect on `target` hands over its actions as the
  target is configured where the test reads it: in the flavour the command
  names, or, with `in_release`, through the transition to release
  (engine/bazel/release.bzl), where the module's units are built. Of them,
  the CppCompile action whose `-c` names `src` and whose output is an
  object (not a header's parse) is the unit's: its arguments, and each of
  its inputs by its execution path and its runfile, go into
  `<name>_unit.json`; its inputs and the two `.clang-tidy` files are the
  test's runfiles. The test (engine/bazel/tidy_test.py) rebuilds the
  execution root in TEST_TMPDIR, each input linked at its execution path,
  rewrites the line (engine/bazel/compile_lines.py: the group headers'
  `_virtual_includes` folders mapped back to their sources, the layering
  check's arguments dropped), and runs the locked clang-tidy on `src`
  there, every finding an error (engine/.clang-tidy's WarningsAsErrors;
  the body fails on any finding besides). With `expect`, the checks the
  unit must fail with, it passes only when clang-tidy fails it with
  exactly those checks: the standing cases of
  engine/tests/must_not_pass_tidy/. Tagged `check` and `check_analysis`.
  The unit's compile itself is never built: the test needs its inputs
  alone.
- `sq_iwyu_test(name, target, src, in_release = False, **kwargs)`: the
  include-what-you-use test of the same unit: the same aspect, unit file
  and execution root (engine/bazel/iwyu_test.py), the locked
  include-what-you-use run with today's arguments (validation/_tidy.py's
  iwyu: `--error`, `--no_fwd_decls`, engine/iwyu.imp and the python3.8.imp
  it ships, `--check_also` for the headers of engine/src). macOS's alone,
  as today's `systems=macos` (`target_compatible_with`; each a line of
  engine/bazel/skipped_on_linux.txt). Tagged `check` and `check_includes`.
- `sq_tidy_tests(target, srcs, prefix = None, **kwargs)`: one
  `sq_tidy_test` a source of `srcs` that is a `.cpp`, named
  `<prefix>_tidy_<the file's stem>`, `prefix` the target's name by default,
  and its `sq_iwyu_test`, `<prefix>_includes_<the file's stem>`.

A unit with no such action (its source is not among the target's) fails
the analysis, with its Fix: line.
"""

load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_python//python:py_test.bzl", "py_test")
load(":release.bzl", "sq_release_transition")

_COMPILE = "CppCompile"

_ActionsInfo = provider(
    doc = "A target's own actions, as the configuration it is read in made them, and the headers its compiles may read.",
    fields = {
        "actions": "The target's actions.",
        "headers": "A depset of every header its compiles may include.",
    },
)

# The attributes whose libraries' headers a target's compiles may include,
# and those of its own files.
_DEPS = ["deps", "implementation_deps"]
_OWN = ["srcs", "hdrs", "textual_hdrs", "additional_compiler_inputs"]
_SOURCES = ["c", "cc", "cpp"]

def _actions_aspect_impl(target, ctx):
    # A CppCompile action's inputs, as Starlark reads them, are its
    # mandatory ones alone (the source, the module maps, the compiler):
    # the headers are added when it runs, from the compilation contexts
    # of the target and its libraries, which aquery shows. So they are
    # gathered here: the target's own (a library's, its _virtual_includes
    # links and their sources among them), every library's it compiles
    # against, and its own files but its other sources.
    headers = []
    if CcInfo in target:
        headers.append(target[CcInfo].compilation_context.headers)
    for name in _DEPS:
        for dep in getattr(ctx.rule.attr, name, []) or []:
            if CcInfo in dep:
                headers.append(dep[CcInfo].compilation_context.headers)
    own = []
    for name in _OWN:
        own += [
            f
            for f in getattr(ctx.rule.files, name, []) or []
            # Another source of the target is no input of this compile.
            if f.extension not in _SOURCES
        ]
    return [_ActionsInfo(
        actions = target.actions,
        headers = depset(own, transitive = headers),
    )]

_ACTIONS = aspect(
    implementation = _actions_aspect_impl,
    attr_aspects = [],
)

_SETTINGS = [
    "//engine:.clang-tidy",
    "//engine/src/raw:.clang-tidy",
]

def _runfile(ctx, file):
    """Return a file's place under the runfiles' root."""
    if file.short_path.startswith("../"):
        return file.short_path[3:]
    return ctx.workspace_name + "/" + file.short_path

def _unit_impl(ctx):
    src = ctx.file.src

    # Through a transition the attribute is a list of the one target.
    target = ctx.attr.target[0] if type(ctx.attr.target) == "list" else ctx.attr.target
    info = target[_ActionsInfo]
    actions = info.actions
    found = []
    for action in actions:
        if action.mnemonic != _COMPILE or not action.argv:
            continue
        argv = action.argv
        named = [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == "-c"]
        objects = [o for o in action.outputs.to_list() if o.extension == "o"]
        if src.path in named and objects:
            found.append(action)
    if not found:
        fail(("{} compiles no object of {}.\nFix: name a target whose srcs hold it " +
              "(sq_tidy_test's target), as the build compiles it").format(target.label, src.path))

    # One compile a source and a configuration; Bazel may make a PIC and a
    # plain object of it, of one line but -fPIC: the first is read.
    action = found[0]
    every = depset(transitive = [action.inputs, info.headers])
    inputs = every.to_list()
    unit = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.write(unit, json.encode({
        "arguments": action.argv,
        "inputs": {f.path: _runfile(ctx, f) for f in inputs},
        "source": src.path,
    }))
    return [DefaultInfo(
        files = depset([unit]),
        runfiles = ctx.runfiles(files = [unit], transitive_files = every),
    )]

def _unit_rule(cfg):
    return rule(
        implementation = _unit_impl,
        doc = "A translation unit's compile line and inputs, read from its CppCompile action.",
        attrs = {
            "src": attr.label(
                doc = "The unit's source.",
                allow_single_file = [".cpp"],
                mandatory = True,
            ),
            "target": attr.label(
                doc = "The target whose srcs compile it.",
                aspects = [_ACTIONS],
                cfg = cfg,
                mandatory = True,
            ),
        },
    )

_sq_tidy_unit = _unit_rule(None)

_sq_tidy_unit_in_release = _unit_rule(sq_release_transition)

_sq_iwyu_unit = _unit_rule(None)

_sq_iwyu_unit_in_release = _unit_rule(sq_release_transition)

_BODY = "//engine/bazel:tidy_test.py"
_CLANG_TIDY = "@sq_locked_llvm//:clang-tidy"

# The units clang-tidy fails on Linux alone: misc-include-cleaner on glibc's
# headers (engine/.clang-tidy's IgnoreHeaders name the macOS SDK's), and
# includes used only under `#if defined(__APPLE__)`. Today's analysis never
# runs on Linux (verify's Linux proof holds no check), so these are the
# tree's, first seen at part 6a's checkpoint (bazel.yml runs 47593757547 and
# 47593760291; docs/plans/2026-12-03-bazel.md, "Waiting on Tomas"). Each is
# macOS's alone until its findings are fixed, and listed with its reason in
# engine/bazel/skipped_on_linux.txt, whose check fails once one is not
# skipped: then it leaves this list too.
_FAILS_ON_LINUX = [
    "engine/src/crash/handler.cpp",
    "engine/src/raw/blas.cpp",
    "engine/src/raw/images.cpp",
    "engine/src/raw/signal_stack.cpp",
    "engine/tests/crash/test_handler.cpp",
    "engine/tests/linalg/test_eigh.cpp",
    "engine/tests/raw/test_lapack.cpp",
    "engine/tests/raw/test_signal_safe.cpp",
]

def _path(src):
    """Return a source's path from the repository's root."""
    label = native.package_relative_label(src)
    return label.package + "/" + label.name

def sq_tidy_test(name, target, src, expect = None, in_release = False, **kwargs):
    """The clang-tidy test of one translation unit.

    Args:
        name: The test's name, `<target>_tidy_<the file's stem>`.
        target: The target whose srcs compile `src`.
        src: The unit's source.
        expect: The checks clang-tidy must fail the unit with, every one and
            no other; None, the unit must pass.
        in_release: Whether `target` is read through the transition to
            release, where it is built (the module's units, the benchmarks).
        **kwargs: The test's own attributes (target_compatible_with); a
            unit of _FAILS_ON_LINUX is macOS's alone besides.
    """
    if _path(src) in _FAILS_ON_LINUX:
        kwargs["target_compatible_with"] = _on_macos(kwargs.get("target_compatible_with"))
    unit = name + "_unit"
    (_sq_tidy_unit_in_release if in_release else _sq_tidy_unit)(
        name = unit,
        src = src,
        target = target,
        testonly = True,
        tags = ["manual"],
        # Where the test is not built, nor is the unit read: a source of one
        # platform alone is compiled nowhere else.
        target_compatible_with = kwargs.get("target_compatible_with"),
        visibility = ["//visibility:private"],
    )
    args = [
        "--unit",
        "$(rootpath :{})".format(unit),
        "--clang-tidy",
        "$(rootpath {})".format(_CLANG_TIDY),
    ]
    for settings in _SETTINGS:
        args += ["--settings", "$(rootpath {})".format(settings)]
    for check in expect or []:
        args += ["--expect", check]
    py_test(
        name = name,
        size = "medium",
        srcs = [_BODY],
        main = _BODY,
        args = args,
        data = [":" + unit, _CLANG_TIDY] + _SETTINGS,
        deps = ["//engine/bazel:compile_lines"],
        tags = [
            "check",
            "check_analysis",
        ],
        # No __init__.py is made: the body imports the module by its name.
        legacy_create_init = 0,
        **kwargs
    )

_IWYU_BODY = "//engine/bazel:iwyu_test.py"
_IWYU = "@sq_build_tools//:include-what-you-use"
_IWYU_MAPPINGS = "@sq_build_tools//:iwyu_mappings"
_OUR_MAPPINGS = "//engine:iwyu.imp"
_MACOS = ["@platforms//os:macos"]

def _on_macos(compatible):
    """Return `compatible` with macOS added, or macOS's alone when None.

    A caller's constraints narrow the test further; they never take it off
    macOS's alone, where include-what-you-use runs (a list naming macOS
    already is kept as it is, since a label given twice is refused).
    """
    if compatible == None:
        return _MACOS
    if type(compatible) == "list" and _MACOS[0] in compatible:
        return compatible
    return compatible + _MACOS

def sq_iwyu_test(name, target, src, in_release = False, **kwargs):
    """The include-what-you-use test of one translation unit, macOS's alone.

    Args:
        name: The test's name, `<target>_includes_<the file's stem>`.
        target: The target whose srcs compile `src`.
        src: The unit's source.
        in_release: Whether `target` is read through the transition to
            release, as its clang-tidy test is.
        **kwargs: The test's own attributes; its target_compatible_with,
            when given, is added to macOS's, never in its place.
    """
    compatible = _on_macos(kwargs.pop("target_compatible_with", None))
    unit = name + "_unit"
    (_sq_iwyu_unit_in_release if in_release else _sq_iwyu_unit)(
        name = unit,
        src = src,
        target = target,
        testonly = True,
        tags = ["manual"],
        # Never read on Linux, where the test is not built.
        target_compatible_with = compatible,
        visibility = ["//visibility:private"],
    )
    py_test(
        name = name,
        size = "medium",
        srcs = [_IWYU_BODY, _BODY],
        main = _IWYU_BODY,
        args = [
            "--unit",
            "$(rootpath :{})".format(unit),
            "--iwyu",
            "$(rootpath {})".format(_IWYU),
            "--mapping",
            "$(rootpath {})".format(_OUR_MAPPINGS),
            # The mappings it ships, of which the body takes Python's C
            # API's (python3.8.imp), as validation/_tidy.py does.
            "--shipped",
            "$(rootpaths {})".format(_IWYU_MAPPINGS),
        ],
        data = [":" + unit, _IWYU, _IWYU_MAPPINGS, _OUR_MAPPINGS],
        deps = ["//engine/bazel:compile_lines"],
        tags = [
            "check",
            "check_includes",
        ],
        target_compatible_with = compatible,
        # No __init__.py is made: the body imports the modules by their names.
        legacy_create_init = 0,
        **kwargs
    )

def sq_tidy_tests(target, srcs, prefix = None, **kwargs):
    """One sq_tidy_test a `.cpp` of `srcs`, each named `<prefix>_tidy_<stem>`.

    Args:
        target: The target whose srcs compile them, a label of this package.
        srcs: The sources, labels or files of this package; headers skipped.
        prefix: The names' prefix, the target's name by default.
        **kwargs: What each sq_tidy_test takes besides (in_release,
            target_compatible_with).
    """
    prefix = prefix or native.package_relative_label(target).name
    for src in srcs:
        file = native.package_relative_label(src).name.rpartition("/")[2]
        if not file.endswith(".cpp"):
            continue
        sq_tidy_test(
            name = "{}_tidy_{}".format(prefix, file.removesuffix(".cpp")),
            target = target,
            src = src,
            **kwargs
        )
        sq_iwyu_test(
            name = "{}_includes_{}".format(prefix, file.removesuffix(".cpp")),
            target = target,
            src = src,
            **kwargs
        )
