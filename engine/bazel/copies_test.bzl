"""sq_copies_test: an analysis test that a program links one copy of each
group it names, and never the other (engine/bazel/group.bzl).

A group has two copies: the development one, `:<group>`, with the test-only
definitions (SQ_LINALG_VARIANTS, SQ_CRASH_TEST_HOOKS), which the tests,
replays and benchmarks link, as every program of a CMake preset linked the
libraries that carry them; and the module's, `:<group>_module`, the shipped
objects, which carry none. A test program that took a module copy would
test objects compiled another way; the module, if it took a development
copy, would ship the test hooks; a program holding both would hold two
definitions of the group's functions.

It reads the program's link: for each group named, an archive of the wanted
copy must be among its inputs under engine/src/<group>/; and of every group,
named or not, no archive or object of the other copy (its isolated sources'
libraries, as core_version, count with the copy they belong to), nor any
group linked as a shared library.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load(":actions.bzl", "LINK", "cpp_actions", "sq_analysis_test_rule")
load(":release.bzl", "sq_release_transition")

_MODULE = "_module"

# The folders under engine/src/ that hold no group: the bindings and the
# compositor, expression, hand-over, query, session, step and built-in steps'
# libraries, which have one copy, the module's alone
# (engine/src/bindings/BUILD.bazel, engine/src/compose/BUILD.bazel,
# engine/src/expr/BUILD.bazel, engine/src/feed/BUILD.bazel, engine/src/query/BUILD.bazel,
# engine/src/session/BUILD.bazel, engine/src/step/BUILD.bazel,
# engine/src/steps/BUILD.bazel).
_NOT_GROUPS = [
    "bindings",
    "compose",
    "expr",
    "feed",
    "query",
    "session",
    "step",
    "steps",
]

def _owner(base):
    """Return the library an input under a group's folder belongs to, or None.

    `lib<owner>.a` (or `.lo`, an alwayslink archive) is an archive, and
    `<owner>.lib` (or `<owner>.lo.lib`) MSVC's; `_objs/<owner>/…` an object
    compiled for one.
    """
    if base.startswith("_objs/"):
        return base.split("/")[1]
    if base.startswith("lib"):
        return base.removeprefix("lib").partition(".")[0]
    if "/" not in base and base.endswith(".lib"):
        return base.partition(".")[0]
    return None

def _group_of(path):
    """Return the group of an input under engine/src/<group>/, or None."""
    parts = path.split("/")
    if len(parts) > 3 and parts[0] == "engine" and parts[1] == "src" and parts[2] not in _NOT_GROUPS:
        return parts[2]
    return None

def _impl(ctx):
    env = analysistest.begin(ctx)
    label = analysistest.target_under_test(env).label
    module = ctx.attr.copy == "module"
    links = cpp_actions(env, [LINK])
    if not links:
        analysistest.fail(env, "{} has no link.\nFix: name a program, the module or a library's link as the target (sq_copies_test)".format(label))
    for action in links:
        inputs = [f.short_path for f in action.inputs.to_list()]

        # Every group's libraries among the inputs, by group and owner: the
        # wrong copy is looked for in every group, listed or not, so a copy
        # that came in by a dependency nobody listed is found too. The
        # target's own package is read only when it is a listed group (raw's
        # test program lives beside raw); the bindings and the expression
        # library live under engine/src/ and are no group (_NOT_GROUPS).
        owners = {}
        for path in inputs:
            group = _group_of(path)
            if group == None:
                continue
            if label.package == "engine/src/" + group and group not in ctx.attr.groups:
                continue
            owner = _owner(path.removeprefix("engine/src/{}/".format(group)))

            # The group's libraries alone: `<group>`, its isolated sources'
            # `<group>_<stem>`, and their `_module` twins; a program of the
            # same package (test_<group>) is not one.
            if owner != None and (owner == group or owner.startswith(group + "_")):
                owners.setdefault(group, {}).setdefault(owner, []).append(path)

        # A group's library linked as a shared library lies under _solib_,
        # its name mangled; a group is linked statically, whichever copy.
        shared = [p for p in inputs if "_solib_" in p and "engine_Ssrc_S" in p]
        if shared:
            analysistest.fail(env, "{} links a group as a shared library: {}\nFix: link it statically (linkstatic = True, sq_group, engine/bazel/group.bzl)".format(
                label,
                " ".join(sorted(shared)),
            ))

        for group in ctx.attr.groups:
            wanted = group + _MODULE if module else group
            folder = "engine/src/{}/".format(group)
            found = owners.get(group, {}).get(wanted, [])
            if not [p for p in found if not p.removeprefix(folder).startswith("_objs/")]:
                analysistest.fail(env, "{} does not link {}, the {} copy of {}\nFix: depend on //{}:{} (sq_group, engine/bazel/group.bzl)".format(
                    label,
                    ":" + wanted,
                    "module's" if module else "development",
                    group,
                    folder.removesuffix("/"),
                    wanted,
                ))
        for group, by_owner in owners.items():
            other = []
            for owner, paths in by_owner.items():
                if owner.endswith(_MODULE) != module:
                    other += paths
            if other:
                analysistest.fail(env, "{} links the {} copy of {}: {}\nFix: depend on {} (sq_group, engine/bazel/group.bzl)".format(
                    label,
                    "development" if module else "module's",
                    group,
                    " ".join(sorted(other)),
                    ":" + (group + _MODULE if module else group),
                ))
    return analysistest.end(env)

_ATTRS = {
    "copy": attr.string(
        doc = "The copy the program links: dev or module.",
        values = ["dev", "module"],
    ),
    "groups": attr.string_list(doc = "The groups, by name, whose one copy the program links."),
}

_copies_test = analysistest.make(_impl, attrs = _ATTRS)

# The same check in the release flavour, whatever the command names, for a
# program built in release alone (engine/bazel/release.bzl): made by hand,
# so it reads the very configured target the release builds, never one of
# analysistest.make's own configurations (sq_analysis_test_rule,
# engine/bazel/actions.bzl).
_release_copies_test = sq_analysis_test_rule(_impl, _ATTRS, cfg = sq_release_transition)

def sq_copies_test(name, target, groups, copy, in_release = False, **kwargs):
    """Fail when `target` links the other copy of one of `groups`, or not `copy`.

    Args:
        name: The test's name.
        target: The program whose link is read.
        groups: The groups, by name ("raw"), whose wanted copy it must
            link. The other copy is refused of every group, named or not.
        copy: "dev", the development copies (`:<group>`), as every test,
            replay and benchmark; or "module", the module's
            (`:<group>_module`), as the module and the programs built from
            its objects.
        in_release: Read `target` in the release flavour, whatever flavour
            the command names: for a program built in release alone. False,
            the command's flavour.
        **kwargs: Common test attributes.
    """
    rule = _release_copies_test if in_release else _copies_test
    rule(
        name = name,
        target_under_test = target,
        groups = groups,
        copy = copy,
        **kwargs
    )
