"""sq_tier_test: a test that some targets of its package carry a tier's tag
(docs/specs/bazel.md, §5), so a target meant for the full tier alone cannot
slip back into the by-change one unseen.

`sq_tier_test(name, targets, tag)` reads each target's tags when the package
loads (native.existing_rule), so call it after them; the test fails naming
each target that lacks `tag`, or that is not declared above it. It carries
no tier's tag itself: it runs by change.
"""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")

def _impl(ctx):
    env = unittest.begin(ctx)
    asserts.equals(
        env,
        [],
        ctx.attr.lacking,
        "These targets lack the tag {}, so they run outside its tier: {}\nFix: tag each {}".format(
            ctx.attr.tag,
            ", ".join(ctx.attr.lacking),
            ctx.attr.tag,
        ),
    )
    return unittest.end(env)

_tier_test = unittest.make(_impl, attrs = {
    "lacking": attr.string_list(doc = "The targets without the tag, each as `:<name>`."),
    "tag": attr.string(doc = "The tier's tag."),
})

def sq_tier_test(name, targets, tag):
    """Fail when a target of `targets`, of this package, lacks the tag `tag`.

    Args:
        name: The test's name.
        targets: The targets' names in this package, declared above the call.
        tag: The tier's tag, as `full`.
    """
    lacking = []
    for target in targets:
        rule = native.existing_rule(target)
        if rule == None:
            lacking.append(":{} (not declared above the test)".format(target))
        elif tag not in rule.get("tags", []):
            lacking.append(":" + target)
    _tier_test(
        name = name,
        lacking = lacking,
        tag = tag,
        size = "small",
    )
