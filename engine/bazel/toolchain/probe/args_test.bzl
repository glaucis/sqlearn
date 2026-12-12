"""sq_args_test: an analysis test that holds the compile, archive and link
lines of a target each to an allow-list of its own (docs/specs/bazel.md,
§6.2), so an argument allowed on one (an archiver's `-D` or `-static`) is not
allowed on another.

An entry of a list is one of:

- an exact argument, as `-c`;
- a pattern with one `*`, which stands for any text, as `-frandom-seed=*`
  or `-L*/tools/.pixi/envs/default/lib`;
- an option and the one argument after it, written with ` *` after the
  option, as `-isysroot *`;
- an argument with a Make variable, as a copt names a file
  (`-fpass-plugin=$(execpath @sq_mull//:plugin)`, mutate's): the variable
  stands for any text, as a `*` does. An entry with two, or with a `*`
  beside one, fails the test's analysis rather than be read wrong.

`defines` are allowed on a compile as `-D<define>` (MSVC's `/D<define>` on
Windows), exactly: a target's SQ_DEFINES, which engine/bazel/flags.bzl gives
as definitions, not options.

`must` names what every compile must carry, and `never` what no compile may
carry, each entry an exact argument or a pattern with one `*`: so a list
can be held as exactly a target's flags, none missing and none beyond
(DuckDB's, engine/bazel/duckdb/tests), and an argument the allow-list
takes for other targets (`-isystem`) can be refused on one.

A list left out is not looked at; a list given fails the test when the
target has no action of its mnemonic. An argument that is the path of one of
the action's own inputs or outputs (the source, the object, the dependency
file, the program) is Bazel's own, class (b) of §6.2, and is always allowed.
The first element of the command line is the tool, not an argument
(engine/bazel/actions.bzl).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("//engine/bazel:actions.bzl", "ARCHIVE", "COMPILE", "LINK", "arguments", "cpp_actions", "line", "sq_analysis_test_rule")
load("//engine/bazel:platforms.bzl", "sq_by_place")
load("//engine/bazel:release.bzl", "sq_release_transition")
load("//engine/bazel:sanitize.bzl", "sq_sanitize_transition")

# How a compile spells a definition at each place: Clang's -D, MSVC's /D.
_DEFINE = sq_by_place(
    "the spelling of a definition",
    macos_arm64 = "-D",
    linux_x86_64 = "-D",
    linux_aarch64 = "-D",
    windows_x86_64 = "/D",
    windows_aarch64 = "/D",
)

def _parse(allowed):
    """Return the exact entries, the patterns (start, end) and the options with a value."""
    exact, patterns, options = [], [], []
    for entry in allowed:
        start, variable, rest = entry.partition("$(")
        if variable:
            end = rest.partition(")")[2]
            if ")" not in rest or "$(" in end or "*" in start + end:
                fail("sq_args_test: {} has more than one Make variable or `*`, or an unclosed one.\nFix: give each such argument one `$(...)` and no `*`".format(entry))
            entry = start + "*" + end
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

def _held(argument, entries):
    """Return whether an argument is one of `entries`, exact or a pattern with one `*`."""
    for entry in entries:
        if "*" in entry:
            start, _, end = entry.partition("*")
            if _matches(argument, start, end):
                return True
        elif argument == entry:
            return True
    return False

def _must_and_never(env, label, action, must, never):
    """Fail the test for each entry of `must` the action lacks and each argument `never` names."""
    given = arguments(action)
    missing = [entry for entry in must if not [a for a in given if _held(a, [entry])]]
    if missing:
        analysistest.fail(env, "{} of {} lacks {}\nThe whole line: {}".format(action.mnemonic, label, " ".join(missing), line(action)))
    refused = [a for a in given if _held(a, never)]
    if refused:
        analysistest.fail(env, "{} of {} carries {}, which it must not\nThe whole line: {}".format(action.mnemonic, label, " ".join(refused), line(action)))

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    allowed = {
        ARCHIVE: ctx.attr.archive,
        COMPILE: ctx.attr.compile + [ctx.attr.define_prefix + d for d in ctx.attr.defines],
        LINK: ctx.attr.link,
    }
    _, tool_patterns, _ = _parse(ctx.attr.tools)
    for mnemonic in ctx.attr.checked:
        exact, patterns, options = _parse(allowed[mnemonic])
        actions = cpp_actions(env, [mnemonic])
        if not actions:
            analysistest.fail(env, "{} has no {} action to hold its list to".format(label, mnemonic))
        for action in actions:
            tool = action.argv[0]
            if ctx.attr.tools and not [t for t in tool_patterns if _matches(tool, t[0], t[1])]:
                analysistest.fail(env, "{} of {} is run by {}, no compiler of ours ({})\nThe whole line: {}".format(
                    mnemonic,
                    label,
                    tool,
                    ", ".join(ctx.attr.tools),
                    line(action),
                ))
            if mnemonic == COMPILE:
                _must_and_never(env, label, action, ctx.attr.must, ctx.attr.never)
            strays = _strays(action, exact, patterns, options)
            if strays:
                analysistest.fail(env, "{} of {} carries arguments outside its allow-list: {}\nThe whole line: {}".format(
                    mnemonic,
                    label,
                    " ".join(strays),
                    line(action),
                ))
    return analysistest.end(env)

_ATTRS = {
    "archive": attr.string_list(doc = "The arguments allowed on an archive."),
    "checked": attr.string_list(doc = "The mnemonics whose list was given, each held."),
    "compile": attr.string_list(doc = "The arguments allowed on a compile."),
    "define_prefix": attr.string(default = "-D", doc = "How a compile spells a definition: -D, or MSVC's /D."),
    "defines": attr.string_list(doc = "Definitions allowed on a compile, each as -D<define> (/D<define> under MSVC)."),
    "link": attr.string_list(doc = "The arguments allowed on a link."),
    "must": attr.string_list(doc = "What every compile must carry: exact arguments, or patterns with one `*`."),
    "never": attr.string_list(doc = "What no compile may carry: exact arguments, or patterns with one `*`."),
    "tools": attr.string_list(doc = "Patterns of the tools a held line may be run by; empty, not looked at."),
}

_args_test = analysistest.make(_impl, attrs = _ATTRS)

# The same check in the release flavour, whatever the command names, for a
# target built in release alone (engine/bazel/release.bzl): the test itself
# goes through the transition, so its lists' selects resolve in release and
# its target is the very configured target the release builds. Made by hand:
# analysistest.make's config_settings would read a configuration of its own
# (engine/bazel/actions.bzl, sq_analysis_test_rule).
_release_args_test = sq_analysis_test_rule(_impl, _ATTRS, cfg = sq_release_transition)

# The same check in the sanitized DuckDB's configuration (engine/bazel/
# sanitize.bzl), whatever the command names, as sq_in_sanitize builds it for
# the sanitized SQL tests: for DuckDB's compiles there (macOS alone).
_sanitize_args_test = sq_analysis_test_rule(_impl, _ATTRS, cfg = sq_sanitize_transition)

# The same check on the target built for the exec configuration, as a tool
# another action runs, which analysistest.make cannot configure: made by
# hand too.
_exec_args_test = sq_analysis_test_rule(_impl, _ATTRS, target_cfg = "exec")

def _lists(macro, name, compile, archive, link, defines):
    """Return the mnemonics whose list was given; fail when none is, or defines lack a compile."""
    lists = {COMPILE: compile, ARCHIVE: archive, LINK: link}
    checked = [m for m, allowed in lists.items() if allowed != None]
    if not checked:
        fail("{}(name = \"{}\"): no list given.\nFix: give {}, the lines to hold".format(
            macro,
            name,
            "compile or link" if macro == "sq_exec_args_test" else "compile, archive or link",
        ))
    if defines and compile == None:
        fail("{}(name = \"{}\"): defines are allowed on a compile, and no compile list is given.\nFix: give compile, or leave defines out".format(macro, name))
    return checked

def sq_exec_args_test(name, target, tools, compile = None, link = None, **kwargs):
    """Fail when `target`, built for the exec configuration, carries an argument outside its list.

    sq_args_test's check on a target built as a tool, and that each line it
    holds is run by one of `tools`: so a C++ tool another action runs is
    compiled and linked by a compiler of ours, with no flag from elsewhere.

    Args:
        name: The test's name.
        target: The C++ program whose actions are read, built for exec.
        tools: Patterns, each with one `*`, of the compilers that may run
            its compiles and links: ours.
        compile: The allow-list of every compile; None, not looked at.
        link: The allow-list of every link; None, not looked at.
        **kwargs: Common test attributes.
    """
    if not tools:
        fail("sq_exec_args_test(name = \"{}\"): no tools given, so no line's compiler would be looked at.\nFix: give tools, the patterns of our compilers (TOOLS in allowed.bzl)".format(name))
    _exec_args_test(
        name = name,
        target_under_test = target,
        checked = _lists("sq_exec_args_test", name, compile, None, link, []),
        compile = [] if compile == None else compile,
        archive = [],
        link = [] if link == None else link,
        defines = [],
        must = [],
        never = [],
        tools = tools,
        **kwargs
    )

def sq_args_test(name, target, compile = None, archive = None, link = None, defines = [], in_release = False, in_sanitize = False, must = [], never = [], **kwargs):
    """Fail when a compile, archive or link of `target` carries an argument outside its own list.

    Args:
        name: The test's name.
        target: The C++ target whose actions are read.
        compile: The allow-list of every compile, as this file's header
            writes it; None, not looked at.
        archive: The allow-list of every archive; None, not looked at.
        link: The allow-list of every link; None, not looked at.
        defines: Definitions allowed on a compile, each as -D<define>.
        in_release: Read `target`, and resolve the lists, in the release
            flavour, whatever flavour the command names: for a target built
            in release alone. False, the command's flavour.
        in_sanitize: Read `target`, and resolve the lists, in the
            sanitized DuckDB's configuration (sq_sanitize_transition),
            whatever the command names: for DuckDB's compiles there, macOS
            alone. Not with in_release.
        must: What every compile must carry, exact or a pattern with one
            `*`; needs a compile list.
        never: What no compile may carry, exact or a pattern with one `*`;
            needs a compile list.
        **kwargs: Common test attributes.
    """
    if (must or never) and compile == None:
        fail("sq_args_test(name = \"{}\"): must and never hold a compile, and no compile list is given.\nFix: give compile, or leave must and never out".format(name))
    if in_release and in_sanitize:
        fail("sq_args_test(name = \"{}\"): in_release and in_sanitize are two configurations.\nFix: give one of them".format(name))
    rule = _release_args_test if in_release else _sanitize_args_test if in_sanitize else _args_test
    rule(
        name = name,
        target_under_test = target,
        checked = _lists("sq_args_test", name, compile, archive, link, defines),
        compile = [] if compile == None else compile,
        archive = [] if archive == None else archive,
        link = [] if link == None else link,
        defines = defines,
        define_prefix = _DEFINE,
        must = must,
        never = never,
        **kwargs
    )
