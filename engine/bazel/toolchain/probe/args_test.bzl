"""sq_args_test: an analysis test that holds the compile, archive and link
lines of a target each to an allow-list of its own (docs/specs/bazel.md,
§6.2), so an argument allowed on one (an archiver's `-D` or `-static`) is not
allowed on another.

An entry of a list is one of:

- an exact argument, as `-c`;
- a pattern with one `*`, which stands for any text, as `-frandom-seed=*`
  or `-L*/tools/.pixi/envs/default/lib`;
- an option and the one argument after it, written with ` *` after the
  option, as `-isysroot *`.

`defines` are allowed on a compile as `-D<define>`, exactly: a target's
SQ_DEFINES, which engine/bazel/flags.bzl gives as definitions, not options.

A list left out is not looked at; a list given fails the test when the
target has no action of its mnemonic. An argument that is the path of one of
the action's own inputs or outputs (the source, the object, the dependency
file, the program) is Bazel's own, class (b) of §6.2, and is always allowed.
The first element of the command line is the tool, not an argument
(engine/bazel/actions.bzl).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:actions.bzl", "ARCHIVE", "COMPILE", "LINK", "arguments", "cpp_actions", "line")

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
    for argument in arguments(action):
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
    label = ctx.attr.target_under_test.label
    allowed = {
        ARCHIVE: ctx.attr.archive,
        COMPILE: ctx.attr.compile + ["-D" + d for d in ctx.attr.defines],
        LINK: ctx.attr.link,
    }
    for mnemonic in ctx.attr.checked:
        exact, patterns, options = _parse(allowed[mnemonic])
        actions = cpp_actions(env, [mnemonic])
        if not actions:
            analysistest.fail(env, "{} has no {} action to hold its list to".format(label, mnemonic))
        for action in actions:
            strays = _strays(action, exact, patterns, options)
            if strays:
                analysistest.fail(env, "{} of {} carries arguments outside its allow-list: {}\nThe whole line: {}".format(
                    mnemonic,
                    label,
                    " ".join(strays),
                    line(action),
                ))
    return analysistest.end(env)

_args_test = analysistest.make(
    _impl,
    attrs = {
        "archive": attr.string_list(doc = "The arguments allowed on an archive."),
        "checked": attr.string_list(doc = "The mnemonics whose list was given, each held."),
        "compile": attr.string_list(doc = "The arguments allowed on a compile."),
        "defines": attr.string_list(doc = "Definitions allowed on a compile, each as -D<define>."),
        "link": attr.string_list(doc = "The arguments allowed on a link."),
    },
)

def sq_args_test(name, target, compile = None, archive = None, link = None, defines = [], **kwargs):
    """Fail when a compile, archive or link of `target` carries an argument outside its own list.

    Args:
        name: The test's name.
        target: The C++ target whose actions are read.
        compile: The allow-list of every compile, as this file's header
            writes it; None, not looked at.
        archive: The allow-list of every archive; None, not looked at.
        link: The allow-list of every link; None, not looked at.
        defines: Definitions allowed on a compile, each as -D<define>.
        **kwargs: Common test attributes.
    """
    lists = {COMPILE: compile, ARCHIVE: archive, LINK: link}
    checked = [m for m, allowed in lists.items() if allowed != None]
    if not checked:
        fail("sq_args_test(name = \"{}\"): no list given.\nFix: give compile, archive or link, the lines to hold".format(name))
    if defines and compile == None:
        fail("sq_args_test(name = \"{}\"): defines are allowed on a compile, and no compile list is given.\nFix: give compile, or leave defines out".format(name))
    _args_test(
        name = name,
        target_under_test = target,
        checked = checked,
        compile = [] if compile == None else compile,
        archive = [] if archive == None else archive,
        link = [] if link == None else link,
        defines = defines,
        **kwargs
    )
