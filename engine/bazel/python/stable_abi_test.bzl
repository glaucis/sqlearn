"""stable_abi_library_test: //engine/bazel/python:stable_abi_library gives
python3.lib on Windows, once, and no file on macOS and Linux (part 8b's task
7), at the place it is built: on Windows its rule finds the file in the
Python toolchain's stable-ABI headers, which the Mac cannot analyse without
fetching Windows' interpreter, so the runner's by-change tier holds it there.
"""

load("@rules_testing//lib:analysis_test.bzl", "analysis_test")
load("//engine/bazel:platforms.bzl", "sq_by_place")

def _gives(env, target):
    env.expect.that_collection(
        [file.basename for file in target[DefaultInfo].files.to_list()],
    ).contains_exactly(env.ctx.attr.expected)

def sq_stable_abi_test(name, target):
    """That `target` gives python3.lib on Windows and nothing elsewhere.

    Args:
      name: The test's name.
      target: The stable ABI's library target.
    """
    analysis_test(
        name = name,
        target = target,
        impl = _gives,
        attrs = {"expected": attr.string_list()},
        attr_values = {"expected": sq_by_place(
            "what the stable ABI's library gives",
            linux_aarch64 = [],
            linux_x86_64 = [],
            macos_arm64 = [],
            windows_aarch64 = ["python3.lib"],
            windows_x86_64 = ["python3.lib"],
        )},
    )
