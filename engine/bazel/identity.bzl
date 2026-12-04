"""The build identity, core/version.cpp's build_identity.hpp: Bazel's form of
engine/CMakeLists.txt's sq_build_identity, from the same template
(engine/cmake/build_identity.hpp.in).

Each field as a preset's CMake build writes it: sqlearn's version
0+unknown (a preset's build has no version from scikit-build-core),
DuckDB's version and commit read from engine/cmake/pins.cmake when the
action runs (one place for the pins), the compiler as CMake names it
(AppleClang <version>.<build> or Clang <version>) from the C++ toolchain's
own compiler, the build type of the flavour's preset, and the system and
processor built for.
"""

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:find_cc_toolchain.bzl", "find_cc_toolchain", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")

# The header's name, as version.cpp includes it.
_HEADER = "build_identity.hpp"

# CMakePresets.json's CMAKE_BUILD_TYPE of each flavour's preset.
_BUILD_TYPES = {
    "coverage": "Debug",
    "debug": "Debug",
    "dev": "Debug",
    "fuzzing": "Debug",
    "lsan": "Debug",
    "mutate": "Debug",
    "profile": "RelWithDebInfo",
    "release": "Release",
    "tsan": "Debug",
    "tysan": "Debug",
}

# CMake's "${CMAKE_SYSTEM_NAME} ${CMAKE_SYSTEM_PROCESSOR}" of each place.
_TARGETS = {
    "macos_arm64": "Darwin arm64",
    "linux_x86_64": "Linux x86_64",
    "linux_aarch64": "Linux aarch64",
}

# The version an unstamped build says (docs/specs/bazel.md, §6.6): in the
# build identity, the extension's describe file and the package's metadata
# alike. Only the release wheel is stamped, by a later part.
SQ_UNSTAMPED_VERSION = "0+unknown"

# The one reader of engine/cmake/pins.cmake in an action's shell: `pin NAME`
# prints the value of the line set(NAME "value") of the file at $pins, and
# nothing when there is none. The build identity and DuckDB's describe files
# (engine/bazel/duckdb/static_extensions.bzl) read the pins with it.
SQ_PIN_READER = r"""pin() { sed -n "s/^set($1 \"\(.*\)\")$/\1/p" "$pins"; }"""

# $1 the compiler, $2 the template, $3 pins.cmake, $4 the header, $5 the
# build type, $6 the target. Each value is refused, as CMake refuses it,
# when a C++ string literal cannot hold it as it is.
_COMMAND = r"""
set -eu
cxx=$1 template=$2 pins=$3 header=$4 build_type=$5 target=$6
macros=$("$cxx" -x c++ -dM -E /dev/null)
macro() { printf '%s\n' "$macros" | sed -n "s/^#define $1 //p"; }
version="$(macro __clang_major__).$(macro __clang_minor__).$(macro __clang_patchlevel__)"
apple=$(macro __apple_build_version__)
if [ -n "$apple" ]; then
  compiler="AppleClang $version.$apple"
else
  compiler="Clang $version"
fi
""" + SQ_PIN_READER + r"""
tag=$(pin SQ_DUCKDB_TAG)
commit=$(pin SQ_DUCKDB_COMMIT)
if [ -z "$tag" ] || [ -z "$commit" ]; then
  echo "$pins has no SQ_DUCKDB_TAG or SQ_DUCKDB_COMMIT line of the form set(NAME \"value\")." >&2
  echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
  exit 1
fi
for value in "$compiler" "$tag" "$commit" "$build_type" "$target"; do
  case "$value" in
    *'"'* | *'\'* | *'|'* | *'&'*)
      echo "\"$value\" is no value a C++ string literal holds as it is." >&2
      echo "Fix: give it no quote, backslash, bar or ampersand" >&2
      exit 1
      ;;
  esac
done
sed -e "s|@SQ_SQLEARN_VERSION@|""" + SQ_UNSTAMPED_VERSION + r"""|" \
    -e "s|@SQ_DUCKDB_VERSION@|${tag#v}|" \
    -e "s|@SQ_DUCKDB_COMMIT@|$commit|" \
    -e "s|@SQ_COMPILER@|$compiler|" \
    -e "s|@SQ_BUILD_TYPE@|$build_type|" \
    -e "s|@SQ_TARGET@|$target|" \
    "$template" > "$header"
"""

def _header_impl(ctx):
    cc = find_cc_toolchain(ctx)
    features = cc_common.configure_features(ctx = ctx, cc_toolchain = cc)
    compiler = cc_common.get_tool_for_action(
        feature_configuration = features,
        action_name = "c++-compile",
    )
    env = cc_common.get_environment_variables(
        feature_configuration = features,
        action_name = "c++-compile",
        variables = cc_common.create_compile_variables(
            feature_configuration = features,
            cc_toolchain = cc,
        ),
    )
    header = ctx.actions.declare_file("{}/{}".format(ctx.label.name, _HEADER))
    ctx.actions.run_shell(
        outputs = [header],
        inputs = [ctx.file.template, ctx.file.pins],
        # The compiler, with the tools' identity (engine/bazel/toolchain/):
        # another compiler writes the header again.
        tools = cc.all_files,
        command = _COMMAND,
        arguments = [
            compiler,
            ctx.file.template.path,
            ctx.file.pins.path,
            header.path,
            ctx.attr.build_type,
            ctx.attr.target,
        ],
        env = env,
        mnemonic = "BuildIdentity",
        progress_message = "Writing the build identity %{output}",
    )
    return [DefaultInfo(files = depset([header]))]

_header = rule(
    implementation = _header_impl,
    attrs = {
        "build_type": attr.string(mandatory = True),
        "pins": attr.label(allow_single_file = True, mandatory = True),
        "target": attr.string(mandatory = True),
        "template": attr.label(allow_single_file = True, mandatory = True),
    },
    toolchains = use_cc_toolchain(),
    fragments = ["cpp"],
)

def sq_build_identity(name, visibility = None):
    """`name`, a library of the one header build_identity.hpp, included as "build_identity.hpp".

    Give it to the one source that includes it through sq_group's
    `isolated_srcs` (core's {"version.cpp": [":build_identity"]}), so that
    no other source of the group, and nothing depending on the group, sees
    it (CMake puts it on version.cpp's include path alone).

    Args:
        name: The library's name.
        visibility: The library's visibility.
    """
    _header(
        name = name + "_header",
        build_type = select({
            Label("//engine:flavor_" + flavor): build_type
            for flavor, build_type in _BUILD_TYPES.items()
        }),
        pins = Label("//engine:cmake/pins.cmake"),
        target = select(
            {Label("//engine:" + place): target for place, target in _TARGETS.items()},
            no_match_error = "The build identity knows Apple silicon's macOS and Linux on x86-64 or arm64 alone (ADR 0062).\nFix: build on one of those places",
        ),
        template = Label("//engine:cmake/build_identity.hpp.in"),
        visibility = ["//visibility:private"],
    )
    cc_library(
        name = name,
        hdrs = [":" + name + "_header"],
        strip_include_prefix = name + "_header",
        visibility = visibility,
    )
