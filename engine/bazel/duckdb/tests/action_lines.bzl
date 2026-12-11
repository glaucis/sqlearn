"""sq_action_lines: the command line and the written text of every action
under a program, one JSON object a line, for a test that reads them where
the paths of a machine are known, at run time (runner_paths_test: no action
of DuckDB's or of its SQL test runner names the checkout or the cache root,
so their objects are the same in every checkout and worktree, part 5 of the
build loop).

- `sq_action_lines(name, target)`: `<name>.jsonl`, one line an action of
  `target` and of every target under it along `_ALONG` (the C++ libraries'
  `deps` and `implementation_deps`, `srcs`, a unity group's `preamble`,
  across their transitions: sq_in_release's, sq_in_sanitize's,
  sq_duckdb_library's), each `{"owner", "mnemonic", "argv", "content"}`: the
  action's command line where Bazel gives one (a compile, an archive, a
  link, a script's run), the text it writes where it writes one (a unity
  wrapper, an expanded template), null otherwise.
"""

_LinesInfo = provider(
    doc = "The lines of a target's actions and of those under it.",
    fields = {"lines": "A depset of JSON lines, one an action."},
)

# The attributes along which the lines are gathered: what a C++ program, the
# libraries under it, the rules that move them into another configuration
# and a unity group's wrapper are made of.
_ALONG = [
    "deps",
    "implementation_deps",
    "srcs",
    "preamble",
]

def _content(action):
    """Return the text an action writes, or None where it writes none Bazel knows."""
    if action.mnemonic not in ("FileWrite", "TemplateExpand"):
        return None
    return action.content

def _lines_aspect_impl(target, ctx):
    own = [
        json.encode({
            "argv": action.argv,
            "content": _content(action),
            "mnemonic": action.mnemonic,
            "owner": str(target.label),
        })
        for action in target.actions
    ]
    under = [
        dep[_LinesInfo].lines
        for attribute in _ALONG
        for dep in getattr(ctx.rule.attr, attribute, None) or []
        if type(dep) == "Target" and _LinesInfo in dep
    ]
    return [_LinesInfo(lines = depset(own, transitive = under))]

_lines_aspect = aspect(
    implementation = _lines_aspect_impl,
    attr_aspects = _ALONG,
)

def _impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name + ".jsonl")
    lines = ctx.attr.target[_LinesInfo].lines.to_list()
    if not lines:
        fail("sq_action_lines(name = \"{}\"): {} registers no action, nor does anything under it.\nFix: name the program whose actions are to be read".format(ctx.label.name, ctx.attr.target.label))
    ctx.actions.write(out, "\n".join(lines) + "\n")
    return [DefaultInfo(files = depset([out]))]

sq_action_lines = rule(
    implementation = _impl,
    doc = "The command line and written text of every action under a target, one JSON object a line.",
    attrs = {
        "target": attr.label(
            doc = "The program (or a rule moving it into its configuration) whose actions are read.",
            aspects = [_lines_aspect],
            mandatory = True,
        ),
    },
)
