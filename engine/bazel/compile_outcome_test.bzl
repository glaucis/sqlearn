"""sq_compile_outcome_test: a test that one compile of a C++ target fails, for
the reason named, or succeeds.

Bazel has no test that a target fails to build: a failed compile fails the
build. So the test replays the target's own compile action, its command
line, inputs and environment exactly as Bazel wrote them (read through an
aspect), in an action that records the exit code and the compiler's output
in place of failing. Only the action's outputs are moved, into a folder of
the test's own, so the replay writes nothing of the target's. The target
itself is tagged `manual`, so `bazel build //...` never compiles it.

Used by engine/bazel/tests/features/ to hold what the layering_check and
parse_headers features catch, with a control for each that compiles, and
by sq_must_not_compile (engine/bazel/compile_test.bzl) for the
must-not-compile cases and their controls.
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_shell//shell:sh_test.bzl", "sh_test")
load(":actions.bzl", "COMPILE", "arguments")
load(":platforms.bzl", "sq_by_compiler", "sq_cc_toolchain")

_CompileActionsInfo = provider(
    doc = "A target's C++ compile actions, as Bazel wrote them.",
    fields = {
        "actions": "The CppCompile actions of the target.",
        "headers": "Every header the target may include: Bazel adds them to a compile's inputs when it runs, not to the action's inputs as analysis sees them.",
    },
)

def _actions_aspect_impl(target, _ctx):
    return [_CompileActionsInfo(
        actions = [a for a in target.actions if a.mnemonic == COMPILE],
        headers = target[CcInfo].compilation_context.headers,
    )]

_actions_aspect = aspect(
    implementation = _actions_aspect_impl,
    doc = "Collects a target's C++ compile actions.",
)

def _compiled_file(action):
    """Return the file an action compiles: the argument after `-c` (MSVC's `/c`), or a header parsed alone."""
    argv = action.argv
    for i in range(len(argv) - 1):
        if argv[i] in ("-c", "/c"):
            return argv[i + 1]
    inputs = {f.path: True for f in action.inputs.to_list()}
    for i in range(1, len(argv)):
        if argv[i] in inputs and argv[i - 1] not in ("-o", "-MF") and argv[i].endswith((".h", ".hpp")):
            return argv[i]
    return None

# $1 the outcome, $2 the log, $3 the scratch folder, then the command line.
# On Windows the shell is Git's bash, which would rewrite each argument
# that looks like a POSIX path (cl's /c, /Fo...) before cl sees it: told
# not to, and given no mkdir when Bazel made the folder (the toolchain's
# PATH, which the action runs with, holds MSVC's folders alone).
_REPLAY = """
outcome=$1 log=$2 scratch=$3
shift 3
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
[ -d "$scratch" ] || mkdir -p "$scratch"
if "$@" > "$log" 2>&1; then
  echo 0 > "$outcome"
else
  echo 1 > "$outcome"
fi
"""

def _impl(ctx):
    info = ctx.attr.target[_CompileActionsInfo]
    actions = info.actions
    chosen = [a for a in actions if (_compiled_file(a) or "").endswith("/" + ctx.attr.source)]
    if len(chosen) != 1:
        fail("{} has {} compile actions of a file named {}, not one: {}.\nFix: name one file of the target in `source`".format(
            ctx.attr.target.label,
            len(chosen),
            ctx.attr.source,
            [_compiled_file(a) for a in actions],
        ))
    action = chosen[0]
    scratch = ctx.actions.declare_directory(ctx.label.name + ".scratch")
    argv = []
    for argument in action.argv:
        for output in action.outputs.to_list():
            argument = argument.replace(output.path, scratch.path + "/" + output.basename)
        argv.append(argument)

    # What the replayed line must carry: a case that lacks one of our flags
    # could fail, or compile, for a reason the real build never has.
    wanted = ctx.attr.carries + [ctx.attr.define_prefix + d for d in ctx.attr.defines]
    missing = [w for w in wanted if w not in arguments(action)]

    # The environment the compile runs in: its own (Bazel's), then the
    # toolchain's, which Bazel gives it only when it runs (MSVC's INCLUDE,
    # LIB, LIBPATH and PATH; none on Clang's compile).
    toolchain = sq_cc_toolchain(ctx)
    run_env = action.env | cc_common.get_environment_variables(
        feature_configuration = toolchain.features,
        action_name = ACTION_NAMES.cpp_compile,
        variables = cc_common.create_compile_variables(
            feature_configuration = toolchain.features,
            cc_toolchain = toolchain.toolchain,
        ),
    )
    outcome = ctx.actions.declare_file(ctx.label.name + ".outcome")
    log = ctx.actions.declare_file(ctx.label.name + ".log")
    ctx.actions.run_shell(
        outputs = [outcome, log, scratch],
        inputs = depset(transitive = [action.inputs, info.headers]),
        command = _REPLAY,
        arguments = [outcome.path, log.path, scratch.path] + argv,
        env = run_env,
        mnemonic = "CompileOutcome",
        progress_message = "Compiling %{label} to see whether it fails",
    )
    script = ctx.actions.declare_file(ctx.label.name + ".sh")
    ctx.actions.write(
        output = script,
        is_executable = True,
        content = """#!/bin/sh
outcome=$(cat "{outcome}")
cat "{log}"
if [ -n "{missing}" ]; then
  echo "{source} of {target} is compiled without {missing}: our flags in full, or the outcome means nothing." >&2
  exit 1
fi
if [ "{fails}" = 1 ]; then
  if [ "$outcome" != 1 ]; then
    echo "{source} of {target} compiled; it must fail ({message})." >&2
    exit 1
  fi
  if ! grep -q -F -e "{message}" "{log}"; then
    echo "{source} of {target} failed, but not with \\"{message}\\": see above." >&2
    exit 1
  fi
  echo "{source} of {target} failed, as it must: {message}"
else
  if [ "$outcome" != 0 ]; then
    echo "{source} of {target} failed; it must compile: see above." >&2
    exit 1
  fi
  echo "{source} of {target} compiled, as it must."
fi
""".format(
            outcome = outcome.short_path,
            log = log.short_path,
            fails = "1" if ctx.attr.fails else "0",
            message = ctx.attr.message,
            missing = " ".join(missing),
            source = ctx.attr.source,
            target = ctx.attr.target.label,
        ),
    )
    return [DefaultInfo(files = depset([script]), runfiles = ctx.runfiles(files = [outcome, log]))]

# The replay and the script that reads its outcome. The script is run by an
# sh_test (sq_compile_outcome_test), not by this rule as a test of its own:
# on Windows Bazel starts a test's program itself, and a shell script is no
# program there (run 47640111650), where sh_test's launcher is.
_compile_outcome = rule(
    implementation = _impl,
    toolchains = use_cc_toolchain(),
    fragments = ["cpp"],
    attrs = {
        "carries": attr.string_list(doc = "Arguments the replayed compile must carry."),
        "define_prefix": attr.string(default = "-D", doc = "How a compile spells a definition: -D, or MSVC's /D."),
        "defines": attr.string_list(doc = "Definitions the replayed compile must carry, each as -D<definition> (MSVC's /D<definition>)."),
        "fails": attr.bool(mandatory = True),
        "message": attr.string(),
        "source": attr.string(mandatory = True),
        "target": attr.label(aspects = [_actions_aspect], mandatory = True),
    },
)

def sq_compile_outcome_test(name, target, source, fails, message = "", carries = [], defines = [], **kwargs):
    """A test that the compile of `source` in `target` fails with `message`, or succeeds.

    Args:
        name: The test's name.
        target: The C++ target, tagged `manual` when its compile must fail.
        source: The file name (a source or a header) whose compile is replayed.
        fails: True when the compile must fail, False when it must succeed.
        message: Text the compiler's output must hold when it fails.
        carries: Arguments the replayed compile must carry (SQ_COPTS): the
            test fails without one.
        defines: Definitions it must carry as -D<definition> (MSVC's
            /D<definition>; SQ_DEFINES, the hardening define among them):
            the test fails without one.
        **kwargs: Common test attributes.
    """
    if fails and message == "":
        fail("sq_compile_outcome_test(name = \"{}\"): a compile that must fail names the message it fails with.\nFix: give `message`, a line the compiler writes".format(name))
    _compile_outcome(
        name = name + "_outcome",
        target = target,
        source = source,
        fails = fails,
        message = message,
        carries = carries,
        define_prefix = sq_by_compiler("the spelling of a definition", apple = "-D", llvm = "-D", msvc = "/D"),
        defines = defines,
        testonly = True,
        # Built by its test alone, never by `bazel build //...`.
        tags = ["manual"],
        target_compatible_with = kwargs.get("target_compatible_with", []),
    )
    sh_test(
        name = name,
        srcs = [":" + name + "_outcome"],
        data = [":" + name + "_outcome"],
        **kwargs
    )
