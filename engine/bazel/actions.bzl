"""The helpers every analysis test of engine/bazel/ reads a target's actions
with: the one home of the mnemonics and of what a line is, so no test keeps
its own copy.

- `COMPILE`, `ARCHIVE`, `LINK`: the mnemonics of a C++ target's actions, its
  compiles (C++ and C alike, a header's parse among them), a library's
  archive and a program's link.
- `cpp_actions(env, mnemonics)`: the target under test's actions of those
  mnemonics, in the order Bazel registered them.
- `arguments(action)`: an action's command line without its tool, the first
  element.
- `line(action)`: the whole command line, tool included, for a failure
  message.
- `ACTIONS_ASPECT`: for an analysis test of our own making, whose
  `target_under_test` analysistest.make cannot configure (the exec
  configuration): put on that attribute, it hands `cpp_actions` the
  target's actions, as analysistest's own aspect does for its tests.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")

COMPILE = "CppCompile"
ARCHIVE = "CppArchive"
LINK = "CppLink"

_ActionsInfo = provider(
    doc = "The actions a target under test registered, for a test analysistest.make did not make.",
    fields = {"actions": "The target's actions."},
)

def _actions_aspect_impl(target, _ctx):
    return [_ActionsInfo(actions = target.actions)]

ACTIONS_ASPECT = aspect(
    implementation = _actions_aspect_impl,
    attr_aspects = [],
)

def cpp_actions(env, mnemonics):
    """Return the target under test's actions whose mnemonic is one of `mnemonics`.

    Args:
        env: The analysis test's environment, from analysistest.begin.
        mnemonics: The mnemonics wanted: COMPILE, ARCHIVE, LINK.

    Returns:
        The actions, in the order the target registered them.
    """
    target = analysistest.target_under_test(env)
    actions = target[_ActionsInfo].actions if _ActionsInfo in target else analysistest.target_actions(env)
    return [a for a in actions if a.mnemonic in mnemonics]

def arguments(action):
    """Return an action's command line without its tool.

    Args:
        action: A C++ action of the target under test.

    Returns:
        Its arguments, the first element of its command line left out.
    """
    return action.argv[1:]

def line(action):
    """Return an action's whole command line, tool included, for a failure message.

    Args:
        action: A C++ action of the target under test.

    Returns:
        The command line as one string, its elements joined by spaces.
    """
    return " ".join(action.argv)
