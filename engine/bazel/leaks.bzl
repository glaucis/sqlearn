"""sq_leaks_test: macOS's `leaks` on a group's release test program
(docs/specs/bazel.md, §6.9), Bazel's form of just/slow.just's _leaks-run.

`:leaks_<group>` runs `test_<group>` alone first, then under
`/usr/bin/leaks --atExit` (engine/bazel/leaks_test.sh), and fails with
leaks' report and a `Fix:` line when the tests fail or a block leaks. It is
built in release on macOS alone, where `leaks` is and where CMake's
`_leaks-run` reads its programs; elsewhere it is incompatible. Tagged
`full`: the full tier runs it, never the by-change tier. It runs in
Bazel's sandbox: leaks starts the program itself and reads its heap there
(the planted leak of task 6 of part 5 was found inside it: the index
plan's "Part 5a, as built"), so no `no-sandbox` is needed.

sq_group makes one for each group with tests (engine/bazel/group.bzl), but
for a group that says why not in its `skip_leaks` (crash, whose forked
children hang under leaks); //engine/bazel/tests:crash_out_of_leaks_test
holds that crash alone is left out.

The program runs as itself, not through engine/bazel/sanitizer_env.sh:
release carries no sanitizer, so the launcher would have nothing to put
before the user's options. No MallocNanoZone=0 either, which the macOS leak
checks of the sanitizer flavours need (engine/bazel/flags.bzl): leaks reads
every malloc zone, the nano zone among them, so the blocks Accelerate's
dispatch threads hold are reached as they are (gram's and linalg's tests
pass with the zone on; task 6 of part 5, the index plan's "Part 5a, as
built").
"""

load("@rules_shell//shell:sh_test.bzl", "sh_test")

_SCRIPT = Label("//engine/bazel:leaks_test.sh")

# Release on macOS alone: leaks is macOS's, and CMake's _leaks-run reads the
# release build's programs.
_COMPATIBLE = ["@platforms//os:macos"] + select({
    Label("//engine:flavor_release"): [],
    "//conditions:default": ["@platforms//:incompatible"],
})

def sq_leaks_test(name, program, args = [], data = [], target_compatible_with = [], **kwargs):
    """A test, `:<name>`, that runs `program` alone, then under leaks.

    Args:
        name: The test's name, `leaks_<group>`.
        program: The group's test program.
        args: What follows the program on its command line.
        data: What else the program reads when it runs.
        target_compatible_with: Constraints beyond release on macOS (the
            group's skip_flavors).
        **kwargs: The sh_test's other attributes.
    """
    sh_test(
        name = name,
        srcs = [_SCRIPT],
        args = ["$(rootpath {})".format(program)] + args,
        data = [program] + data,
        # CTest's TIMEOUT of 300 s, as the group's own test.
        size = "small",
        timeout = "moderate",
        tags = ["full"],
        target_compatible_with = _COMPATIBLE + target_compatible_with,
        **kwargs
    )

# The constraints of sq_leaks_test's tests, for a group's
# `:test_<group>_flavours` (engine/bazel/group.bzl).
SQ_LEAKS_COMPATIBLE = _COMPATIBLE
