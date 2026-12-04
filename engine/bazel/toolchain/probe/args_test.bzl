"""sq_args_test: an analysis test that holds the compile, archive and link
lines of a target to an allow-list (docs/specs/bazel.md, §6.2).

An entry of `allowed` is one of:

- an exact argument, as `-c`;
- a pattern with one `*`, which stands for any text, as `-frandom-seed=*`
  or `-L*/tools/.pixi/envs/default/lib`;
- an option and the one argument after it, written with ` *` after the
  option, as `-isysroot *`.

`defines` are allowed as `-D<define>`, exactly: a target's SQ_DEFINES,
which engine/bazel/flags.bzl gives as definitions, not options.

An argument that is the path of one of the action's own inputs or outputs
(the source, the object, the dependency file, the program) is Bazel's own,
class (b) of §6.2, and is always allowed. The first element of the command
line is the tool, not an argument.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

# The actions a C++ target runs: its compiles, a library's archive and a
# program's link.
_MNEMONICS = ["CppCompile", "CppArchive", "CppLink"]

def _parse(allowed):
    """Return the exact entries, the patterns (start, end) and the options with a value."""
    exact, patterns, options = [], [], []
    for entry in allowed:
        if entry.endswith(" *"):
            options.append(entry[:-2])
        elif "*" in entry:
            start, _, end = entry.partition("*")
            patterns.append((start, end))
        else:
            exact.append(entry)
    return exact, patterns, options

def _matches(argument, start, end):
    """Return whether an argument is `start`, any text, then `end`."""
    return len(argument) >= len(start) + len(end) and argument.startswith(start) and argument.endswith(end)

def _strays(action, exact, patterns, options):
    """Return each argument of an action that no entry allows."""
    own = {f.path: True for f in action.inputs.to_list() + action.outputs.to_list()}
    strays = []
    value_next = False
    for argument in action.argv[1:]:
        if value_next:
            value_next = False
            continue
        if argument in options:
            value_next = True
            continue
        if argument in exact or argument in own:
            continue
        if [p for p in patterns if _matches(argument, p[0], p[1])]:
            continue
        strays.append(argument)
    return strays

def _impl(ctx):
    env = analysistest.begin(ctx)
    exact, patterns, options = _parse(ctx.attr.allowed + ["-D" + d for d in ctx.attr.defines])
    actions = [a for a in analysistest.target_actions(env) if a.mnemonic in _MNEMONICS]
    if not [a for a in actions if a.mnemonic == "CppCompile"]:
        analysistest.fail(env, "{} has no C++ compile action".format(ctx.attr.target_under_test.label))
    for action in actions:
        strays = _strays(action, exact, patterns, options)
        if strays:
            analysistest.fail(env, "{} of {} carries arguments outside the allow-list: {}\nThe whole line: {}".format(
                action.mnemonic,
                ctx.attr.target_under_test.label,
                " ".join(strays),
                " ".join(action.argv),
            ))
    return analysistest.end(env)

_args_test = analysistest.make(
    _impl,
    attrs = {
        "allowed": attr.string_list(
            doc = "The arguments allowed: exact ones, patterns with one `*`, and options with a value (` *` after).",
        ),
        "defines": attr.string_list(
            doc = "Definitions allowed, each as -D<define>.",
        ),
    },
)

def sq_args_test(name, target, allowed, defines = [], **kwargs):
    """Fail when a compile, archive or link action of `target` carries an argument outside `allowed`.

    Args:
        name: The test's name.
        target: The C++ target whose actions are read.
        allowed: The allow-list, as this file's header writes it.
        defines: Definitions allowed, each as -D<define>.
        **kwargs: Common test attributes.
    """
    _args_test(
        name = name,
        target_under_test = target,
        allowed = allowed,
        defines = defines,
        **kwargs
    )
