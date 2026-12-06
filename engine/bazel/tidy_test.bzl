"""sq_iwyu_compatible_test: the cases of sq_iwyu_compatible
(engine/bazel/tidy.bzl), a pure function, as a unit test.

sq_iwyu_test runs include-what-you-use on macOS alone: a caller's
target_compatible_with narrows it further and never takes it off macOS
(4b2df04). None gives macOS's alone; a list without macOS gains it; a list
naming macOS already is kept, since a label given twice is refused.
"""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")
load(":tidy.bzl", "sq_iwyu_compatible")

_MACOS = "@platforms//os:macos"
_ARM64 = "@platforms//cpu:arm64"

def _compatible_impl(ctx):
    env = unittest.begin(ctx)
    asserts.equals(env, [_MACOS], sq_iwyu_compatible(None))
    asserts.equals(env, [_ARM64, _MACOS], sq_iwyu_compatible([_ARM64]))
    asserts.equals(env, [_MACOS, _ARM64], sq_iwyu_compatible([_MACOS, _ARM64]))
    return unittest.end(env)

_compatible_test = unittest.make(_compatible_impl)

def sq_iwyu_compatible_test(name):
    """The cases of sq_iwyu_compatible.

    Args:
        name: The test's name.
    """
    _compatible_test(name = name)
