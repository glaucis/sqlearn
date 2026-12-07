"""places_test: the selects of engine/bazel/platforms.bzl read under the
Windows places, on any machine (part 8a's task 1,
docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md).

Each test reads a stand-in target under another place than the machine's: a
transition on the test's target sets `--platforms` to one of
//engine/bazel/platforms's platforms, as part 5a's tests set the flavour
(crash_out_of_tysan_test). The stand-ins have no toolchain, so nothing of the
place is needed to analyse them.

- A select given both Windows values resolves to each place's own.
- A select given none keeps no Windows branch, so it fails analysis there
  with its no_match_error, which ends with the sentence every such message
  ends with (ruling 11) and holds its `Fix:` line. Bazel reports a select's
  no_match_error before any rule runs, so an analysis test cannot catch it
  (engine/bazel/flags_test.bzl says the same): unit tests hold the branches
  (sq_with_windows, which every select of platforms.bzl adds Windows
  through) and the message (sq_not_built) apart.
- SQ_NOT_ON_WINDOWS is incompatible on both Windows places and compatible on
  macOS arm64; sq_check_compatibility adds it to what its caller gives.
"""

load("@rules_testing//lib:analysis_test.bzl", "analysis_test", "test_suite")
load("@rules_testing//lib:util.bzl", "util")
load("//engine/bazel:platforms.bzl", "SQ_NOT_ON_WINDOWS", "SQ_WINDOWS", "sq_by_compiler", "sq_by_place", "sq_check_compatibility", "sq_not_built", "sq_with_the_step", "sq_with_windows")

_PLATFORMS = "//command_line_option:platforms"

_WINDOWS_X86_64 = Label("//engine/bazel/platforms:windows_x86_64_platform")
_WINDOWS_AARCH64 = Label("//engine/bazel/platforms:windows_aarch64_platform")
_MACOS_ARM64 = Label("//engine/bazel/platforms:macos_arm64_platform")

# A branch of the other places, beside which Windows' are added.
_MACOS = Label("//engine/bazel/platforms:macos_arm64")

# What every message of a select with no branch for the place ends with.
_ELSEWHERE = "Windows builds the two stages of part 8 alone"

_ValuesInfo = provider(
    doc = "What a stand-in was given, after its selects resolved.",
    fields = {
        "values": "The strings given.",
        "labels": "The labels given.",
    },
)

def _stand_in_impl(ctx):
    return [_ValuesInfo(values = ctx.attr.values, labels = [t.label for t in ctx.attr.labels])]

_stand_in = rule(
    implementation = _stand_in_impl,
    doc = "A target that holds a select's value, for an analysis test to read.",
    attrs = {
        "labels": attr.label_list(doc = "Labels, a select's value."),
        "values": attr.string_list(doc = "Strings, a select's value."),
    },
)

def _on(place):
    return {_PLATFORMS: [str(place)]}

def _values_are(expected):
    def impl(env, target):
        env.expect.that_collection(target[_ValuesInfo].values).contains_exactly(expected)

    return impl

def _labels_are(expected):
    def impl(env, target):
        env.expect.that_collection([str(label) for label in target[_ValuesInfo].labels]).contains_exactly(
            [str(Label(label)) for label in expected],
        )

    return impl

def _analysed(env, target):
    # A test whose target is incompatible is itself incompatible and skipped,
    # never run: this one runs, and reads what the stand-in returned, only
    # when the target was analysed as compatible.
    env.expect.where(detail = "the stand-in analysed on macOS arm64").that_collection(
        target[_ValuesInfo].labels,
    ).contains_exactly([])

def _by_place(name, **windows):
    util.helper_target(
        _stand_in,
        name = name,
        values = sq_by_place(
            "a stand-in of places_test",
            macos_arm64 = ["m"],
            linux_x86_64 = ["l"],
            linux_aarch64 = ["l"],
            **windows
        ),
    )

def _test_by_place_windows_x86_64(name):
    _by_place(name + "_subject", windows_x86_64 = ["x"], windows_aarch64 = ["a"])
    analysis_test(name = name, target = name + "_subject", impl = _values_are(["x"]), config_settings = _on(_WINDOWS_X86_64))

def _test_by_place_windows_aarch64(name):
    _by_place(name + "_subject", windows_x86_64 = ["x"], windows_aarch64 = ["a"])
    analysis_test(name = name, target = name + "_subject", impl = _values_are(["a"]), config_settings = _on(_WINDOWS_AARCH64))

def _test_by_place_macos_unchanged(name):
    _by_place(name + "_subject", windows_x86_64 = ["x"], windows_aarch64 = ["a"])
    analysis_test(name = name, target = name + "_subject", impl = _values_are(["m"]), config_settings = _on(_MACOS_ARM64))

def _test_by_compiler_msvc(name):
    util.helper_target(
        _stand_in,
        name = name + "_subject",
        values = sq_by_compiler("a stand-in of places_test", apple = ["apple"], llvm = ["llvm"], msvc = ["msvc"]),
    )
    analysis_test(name = name, target = name + "_subject", impl = _values_are(["msvc"]), config_settings = _on(_WINDOWS_AARCH64))

def _test_with_the_step_on_windows(name):
    util.helper_target(
        _stand_in,
        name = name + "_subject",
        labels = sq_with_the_step("a stand-in of places_test", on_windows = True),
    )
    analysis_test(name = name, target = name + "_subject", impl = _labels_are([]), config_settings = _on(_WINDOWS_X86_64))

# A select given no Windows value keeps no Windows branch; given one, a
# branch for each place, its own value.
def _no_windows_value_no_branch_test(env):
    branches = sq_with_windows({_MACOS: ["m"]}, None, None)
    env.expect.that_collection(branches.keys()).contains_exactly([_MACOS])

def _windows_values_their_branches_test(env):
    branches = sq_with_windows({_MACOS: ["m"]}, ["x"], ["a"])
    env.expect.that_dict(branches).contains_exactly({
        _MACOS: ["m"],
        Label(SQ_WINDOWS[0]): ["x"],
        Label(SQ_WINDOWS[1]): ["a"],
    })

def _one_windows_value_one_branch_test(env):
    branches = sq_with_windows({}, None, ["a"])
    env.expect.that_dict(branches).contains_exactly({Label(SQ_WINDOWS[1]): ["a"]})

# The message of a select with no branch for the place: what, where it is
# built, its Fix: line, and the sentence every such message ends with.
def _message_ends_with_the_sentence_test(env):
    message = sq_not_built("a stand-in of places_test", "Fix: build elsewhere")
    env.expect.that_str(message).contains("a stand-in of places_test")
    env.expect.that_str(message).contains("\nFix: build elsewhere; ")
    env.expect.where(detail = "the message's end").that_bool(
        message.endswith(_ELSEWHERE + "; the rest waits for #89."),
    ).equals(True)

# SQ_NOT_ON_WINDOWS read as the value it gives target_compatible_with: a
# target incompatible on a place is skipped there with every test that reads
# it, so the incompatible side is held by the value, the compatible side by
# a real target_compatible_with.
def _test_not_on_windows_x86_64(name):
    util.helper_target(_stand_in, name = name + "_subject", labels = SQ_NOT_ON_WINDOWS)
    analysis_test(name = name, target = name + "_subject", impl = _labels_are(["@platforms//:incompatible"]), config_settings = _on(_WINDOWS_X86_64))

def _test_not_on_windows_aarch64(name):
    util.helper_target(_stand_in, name = name + "_subject", labels = SQ_NOT_ON_WINDOWS)
    analysis_test(name = name, target = name + "_subject", impl = _labels_are(["@platforms//:incompatible"]), config_settings = _on(_WINDOWS_AARCH64))

def _test_not_on_windows_macos(name):
    util.helper_target(_stand_in, name = name + "_subject", target_compatible_with = SQ_NOT_ON_WINDOWS)
    analysis_test(name = name, target = name + "_subject", impl = _analysed, config_settings = _on(_MACOS_ARM64))

def _test_not_on_windows_macos_value(name):
    util.helper_target(_stand_in, name = name + "_subject", labels = SQ_NOT_ON_WINDOWS)
    analysis_test(name = name, target = name + "_subject", impl = _labels_are([]), config_settings = _on(_MACOS_ARM64))

def _test_check_compatibility_adds(name):
    util.helper_target(
        _stand_in,
        name = name + "_subject",
        labels = sq_check_compatibility(["@platforms//os:linux"]),
    )
    analysis_test(
        name = name,
        target = name + "_subject",
        impl = _labels_are(["@platforms//os:linux", "@platforms//:incompatible"]),
        config_settings = _on(_WINDOWS_X86_64),
    )

def sq_places_test(name):
    """The analysis tests of platforms.bzl's selects under the Windows places, one suite.

    Args:
        name: The suite's name.
    """
    test_suite(
        name = name,
        tests = [
            _test_by_place_windows_x86_64,
            _test_by_place_windows_aarch64,
            _test_by_place_macos_unchanged,
            _test_by_compiler_msvc,
            _test_with_the_step_on_windows,
            _test_not_on_windows_x86_64,
            _test_not_on_windows_aarch64,
            _test_not_on_windows_macos,
            _test_not_on_windows_macos_value,
            _test_check_compatibility_adds,
        ],
        basic_tests = [
            _no_windows_value_no_branch_test,
            _windows_values_their_branches_test,
            _one_windows_value_one_branch_test,
            _message_ends_with_the_sentence_test,
        ],
    )
