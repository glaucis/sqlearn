"""The build identity, core/version.cpp's build_identity.hpp, from its
template (engine/bazel/build_identity.hpp.in).

Each field as CMake's build of our code wrote it, before Bazel replaced it:
sqlearn's version, the flag //engine:version's (0+unknown unless the
command line gives one), DuckDB's version and commit read from
engine/cmake/pins.cmake when the action runs (one place for the pins), the
compiler as CMake names it (AppleClang <version>.<build>, Clang <version>,
or MSVC <major>.<minor>.<patch>.<build>) from the C++ toolchain's own
compiler, the flavour's build type, and the system and processor built for.

- `SQ_VERSION`: the flag's label, an attribute's default for each reader:
  the build identity, the extension's describe file
  (engine/bazel/duckdb/static_extensions.bzl) and the site's METADATA
  (engine/bazel/site.bzl), whose version the wheel's name carries.
- `sq_version(ctx, attribute)`: the flag's value, refused unless it is a
  normalised PEP 440 version (a digit first; lower-case letters, digits,
  `.`, `+`, `!`), which a wheel's name, a C string literal, sed's
  replacement with its `|` delimiter and a shell word all hold as they are;
  so a typo fails at analysis.
- `sq_version_file(name)`: `<name>`, a file holding the value and a line
  break, which the tests take as the version they expect.
"""

load("@bazel_skylib//rules:common_settings.bzl", "BuildSettingInfo")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load(":platforms.bzl", "sq_by_place", "sq_cc_toolchain")

# The header's name, as version.cpp includes it.
_HEADER = "build_identity.hpp"

# The build type each flavour names, CMake's words (Debug, Release,
# RelWithDebInfo), as CMake's presets gave them before Bazel.
_BUILD_TYPES = {
    "coverage": "Debug",
    "debug": "Debug",
    "dev": "Debug",
    "fuzzing": "Debug",
    "lsan": "Debug",
    "mutate": "Debug",
    "profile": "RelWithDebInfo",
    "release": "Release",
    # Release, as the sanitized DuckDB under it is.
    "sanitize": "Release",
    "tsan": "Debug",
    "tysan": "Debug",
}

# CMake's "${CMAKE_SYSTEM_NAME} ${CMAKE_SYSTEM_PROCESSOR}" of each place: on
# Windows CMake's processor is the registry's name of it (AMD64, ARM64).
_TARGET = sq_by_place(
    "the build identity's system and processor",
    macos_arm64 = "Darwin arm64",
    linux_x86_64 = "Linux x86_64",
    linux_aarch64 = "Linux aarch64",
    windows_x86_64 = "Windows AMD64",
    windows_aarch64 = "Windows ARM64",
)

# The version an unstamped build says (docs/specs/bazel.md, §6.6): the
# default of the flag //engine:version, which the build identity, the
# extension's describe file and the package's metadata read alike. The
# release recipe (part 7) gives setuptools-scm's on the command line.
SQ_UNSTAMPED_VERSION = "0+unknown"

SQ_VERSION = Label("//engine:version")

# A version starts with a digit and holds these alone: a normalised PEP 440
# version's characters, which a wheel's name, a C string literal, sed's
# replacement with its `|` delimiter and a shell word all hold as they are.
_VERSION_CHARACTERS = "abcdefghijklmnopqrstuvwxyz0123456789.+!"

def sq_version(ctx, attribute = "_version"):
    """Return the flag //engine:version's value, checked.

    Args:
        ctx: The rule's context.
        attribute: The attribute holding the flag.

    Returns:
        The version.
    """
    version = getattr(ctx.attr, attribute)[BuildSettingInfo].value
    if not version or not version[0].isdigit() or [c for c in version.elems() if c not in _VERSION_CHARACTERS]:
        fail("--//engine:version={} is no version sqlearn's build can carry.\nFix: give a normalised PEP 440 version, as setuptools-scm writes it: a digit first, then lower-case letters, digits, '.', '+' and '!'".format(version))
    return version

def _version_file_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name)
    ctx.actions.write(out, sq_version(ctx) + "\n")
    return [DefaultInfo(files = depset([out]), runfiles = ctx.runfiles(files = [out]))]

sq_version_file = rule(
    implementation = _version_file_impl,
    doc = "A file holding the flag //engine:version's value, for the tests that expect it.",
    attrs = {"_version": attr.label(default = SQ_VERSION)},
)

# The one reader of engine/cmake/pins.cmake in an action's shell: `pin NAME`
# prints the value of the line set(NAME "value") of the file at $pins, and
# nothing when there is none. The build identity and DuckDB's describe files
# (engine/bazel/duckdb/static_extensions.bzl) read the pins with it.
SQ_PIN_READER = r"""pin() { sed -n "s/^set($1 \"\(.*\)\")$/\1/p" "$pins"; }"""

# DuckDB's two pins in an action's shell, read with SQ_PIN_READER into
# $tag and $commit, each refused, with a Fix: line, when its line is
# missing or a C or C++ string literal cannot hold it as it is (a quote, a
# backslash, or the bar and ampersand the actions' sed takes as its own).
# The build identity and DuckDB's version header
# (engine/bazel/third_party/duckdb_targets.bzl) read them with it.
SQ_DUCKDB_PINS = SQ_PIN_READER + r"""
tag=$(pin SQ_DUCKDB_TAG)
commit=$(pin SQ_DUCKDB_COMMIT)
if [ -z "$tag" ] || [ -z "$commit" ]; then
  echo "$pins has no SQ_DUCKDB_TAG or SQ_DUCKDB_COMMIT line of the form set(NAME \"value\")." >&2
  echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
  exit 1
fi
for value in "$tag" "$commit"; do
  case "$value" in
    *'"'* | *'\'* | *'|'* | *'&'*)
      echo "\"$value\" is no value a C++ string literal holds as it is." >&2
      echo "Fix: give it no quote, backslash, bar or ampersand" >&2
      exit 1
      ;;
  esac
done
"""

# $1 the compiler, $2 the template, $3 pins.cmake, $4 the header, $5 the
# build type, $6 the target, $7 sqlearn's version (checked by sq_version),
# $8 the source MSVC's preprocessor reads (a declared input, _MSC_PROBE).
# Each other value is refused, as CMake refuses it, when a C++ string
# literal cannot hold it as it is.
_COMMAND = r"""
set -eu
cxx=$1 template=$2 pins=$3 header=$4 build_type=$5 target=$6 sqlearn_version=$7 probe=$8
case "$cxx" in
*/cl.exe)
  # MSVC, as CMake identifies it: _MSC_FULL_VER (19 52 37025) and
  # _MSC_BUILD, which cl's preprocessor writes out (/EP). Under Git's bash
  # cl's options are kept from its path rewriting, and Git's own folders
  # come after the toolchain's for sed.
  export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
  PATH="$PATH:/usr/bin:/bin"
  found=$("$cxx" /nologo /EP "$probe" 2> /dev/null | sed -n 's/^sq_msc \([0-9]*\) \([0-9]*\)/\1 \2/p')
  full=${found%% *} build=${found#* }
  case "$full-$build" in
    [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9]*) ;;
    *)
      echo "$cxx gave no _MSC_FULL_VER and _MSC_BUILD: '$found'." >&2
      echo "Fix: check the toolchain's cl.exe (engine/bazel/toolchain/msvc.bzl)" >&2
      exit 1
      ;;
  esac
  rest=${full#??}
  compiler="MSVC ${full%???????}.${rest%?????}.${rest#??}.$build"
  ;;
*)
  macros=$("$cxx" -x c++ -dM -E /dev/null)
  macro() { printf '%s\n' "$macros" | sed -n "s/^#define $1 //p"; }
  version="$(macro __clang_major__).$(macro __clang_minor__).$(macro __clang_patchlevel__)"
  apple=$(macro __apple_build_version__)
  if [ -n "$apple" ]; then
    compiler="AppleClang $version.$apple"
  else
    compiler="Clang $version"
  fi
  ;;
esac
""" + SQ_DUCKDB_PINS + r"""
for value in "$compiler" "$build_type" "$target"; do
  case "$value" in
    *'"'* | *'\'* | *'|'* | *'&'*)
      echo "\"$value\" is no value a C++ string literal holds as it is." >&2
      echo "Fix: give it no quote, backslash, bar or ampersand" >&2
      exit 1
      ;;
  esac
done
sed -e "s|@SQ_SQLEARN_VERSION@|$sqlearn_version|" \
    -e "s|@SQ_DUCKDB_VERSION@|${tag#v}|" \
    -e "s|@SQ_DUCKDB_COMMIT@|$commit|" \
    -e "s|@SQ_COMPILER@|$compiler|" \
    -e "s|@SQ_BUILD_TYPE@|$build_type|" \
    -e "s|@SQ_TARGET@|$target|" \
    "$template" > "$header"
"""

# What MSVC's preprocessor writes out for the command's MSVC branch: a
# declared input, so the action writes nothing but its header.
_MSC_PROBE = "sq_msc _MSC_FULL_VER _MSC_BUILD\n"

def _header_impl(ctx):
    found = sq_cc_toolchain(ctx)
    cc = found.toolchain
    features = found.features
    compiler = found.cxx
    env = cc_common.get_environment_variables(
        feature_configuration = features,
        action_name = "c++-compile",
        variables = cc_common.create_compile_variables(
            feature_configuration = features,
            cc_toolchain = cc,
        ),
    )
    header = ctx.actions.declare_file("{}/{}".format(ctx.label.name, _HEADER))
    probe = ctx.actions.declare_file("{}/msc_probe.cpp".format(ctx.label.name))
    ctx.actions.write(probe, _MSC_PROBE)
    ctx.actions.run_shell(
        outputs = [header],
        inputs = [ctx.file.template, ctx.file.pins, probe],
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
            sq_version(ctx),
            probe.path,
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
        "_version": attr.label(default = SQ_VERSION),
    },
    toolchains = use_cc_toolchain(),
    fragments = ["cpp"],
)

def sq_build_identity(name, visibility = None):
    """`name`, a library of the one header build_identity.hpp, included as "build_identity.hpp".

    Give it to the one source that includes it through sq_group's
    `isolated_srcs` (core's {"version.cpp": [":build_identity"]}), so that
    no other source of the group, and nothing depending on the group, sees
    it (on version.cpp's include path alone).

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
        target = _TARGET,
        template = Label("//engine/bazel:build_identity.hpp.in"),
        # Read by //engine/bazel/tests:identity_compiler_test.
        visibility = [Label("//engine/bazel/tests:__pkg__")],
    )
    cc_library(
        name = name,
        hdrs = [":" + name + "_header"],
        strip_include_prefix = name + "_header",
        visibility = visibility,
    )
