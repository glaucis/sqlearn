"""sq_python_compatibilities: what each Python version's targets are
compatible with, read under macOS arm64 and both Windows places on any
machine, for //engine/bazel/tests:python_versions_test (part 8b's task 7).

A stand-in a version holds `sq_python_compatibility(version)`
(engine/bazel/python/package.bzl), the value every target on that version
takes as its target_compatible_with (the twins of engine/bazel/pytest.bzl,
python_versions_test's own). A split transition sets `--platforms` to each
place, as places_test.bzl does for one; the stand-ins have no toolchain, so
nothing of the place is needed to analyse them. The rule writes one JSON
file, `{place: {version: [label, ...]}}`, which the test reads: an
incompatible version holds `@platforms//:incompatible`.
"""

load("//engine/bazel/python:package.bzl", "SQ_PYTHON_VERSIONS", "sq_python_compatibility")

_PLACES = {
    "macos_arm64": "//engine/bazel/platforms:macos_arm64_platform",
    "windows_aarch64": "//engine/bazel/platforms:windows_aarch64_platform",
    "windows_x86_64": "//engine/bazel/platforms:windows_x86_64_platform",
}

_PLATFORMS = "//command_line_option:platforms"

_VersionInfo = provider(
    doc = "A version's target_compatible_with, after its select resolved.",
    fields = {
        "labels": "The labels, as strings.",
        "version": "The Python version.",
    },
)

def _stand_in_impl(ctx):
    return [_VersionInfo(
        version = ctx.attr.version,
        labels = [str(target.label) for target in ctx.attr.constraints],
    )]

_stand_in = rule(
    implementation = _stand_in_impl,
    doc = "A target that holds a version's compatibility as a value, never as its own.",
    attrs = {
        "constraints": attr.label_list(doc = "sq_python_compatibility(version)."),
        "version": attr.string(doc = "The Python version.", mandatory = True),
    },
)

def _each_place_impl(_settings, _attr):
    return {place: {_PLATFORMS: [str(Label(platform))]} for place, platform in _PLACES.items()}

_each_place = transition(
    implementation = _each_place_impl,
    inputs = [],
    outputs = [_PLATFORMS],
)

def _compatibilities_impl(ctx):
    read = {}
    for place, targets in ctx.split_attr.stand_ins.items():
        read[place] = {target[_VersionInfo].version: target[_VersionInfo].labels for target in targets}
    out = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.write(out, json.encode_indent(read))
    return [DefaultInfo(files = depset([out]), runfiles = ctx.runfiles([out]))]

_compatibilities = rule(
    implementation = _compatibilities_impl,
    doc = "Each stand-in read under each place, as one JSON file.",
    attrs = {
        "stand_ins": attr.label_list(cfg = _each_place, providers = [_VersionInfo]),
    },
)

def sq_python_compatibilities(name):
    """The JSON file of each version's compatibility at each place.

    Args:
        name: The file's target; `<name>_<version>` are the stand-ins.
    """
    stand_ins = []
    for version in SQ_PYTHON_VERSIONS:
        stand_in = "{}_{}".format(name, version.replace(".", ""))
        _stand_in(
            name = stand_in,
            version = version,
            constraints = sq_python_compatibility(version),
            testonly = True,
        )
        stand_ins.append(":" + stand_in)
    _compatibilities(name = name, stand_ins = stand_ins, testonly = True)
