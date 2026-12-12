"""DuckDB's static-extension contract, rendered by Bazel from DuckDB's own
templates (external/duckdb/extension/loader/, exported by @duckdb_python), as
DuckDB's extension_build_tools.cmake renders them: what lets sqlearn's
extension be compiled apart from DuckDB's own (docs/specs/bazel.md §6.5).

- `sq_extension_describe(name, extension)`: `<name>.c`, from
  extension_describe.c.in, the function duckdb_extension_<extension>_describe
  for a C++ extension (duckdb_add_extension_describe's CPP kind): its entry
  <extension>_duckdb_cpp_init in the field entry_cpp, its version sqlearn's,
  the flag //engine:version's (engine/bazel/identity.bzl),
  and the DuckDB it is built against, DuckDB's tag read from
  engine/cmake/pins.cmake when the action runs (one place for the pins).
- `sq_static_extension_loader(name, extensions)`: `<name>.c`, from
  static_extension_loader.c.in, duckdb_register_static_extensions, which
  registers `extensions` in the order given, their load order
  (duckdb_write_static_extension_loader).
- `sq_static_extension_registration(name, extensions)`: the library a
  program links to register `extensions` when it loads: the loader and
  DuckDB's static_extension_autoregister.cpp, as the module and the SQL
  tests' program take them.

The two files are C sources for a program's link: compiled as third-party
code (SQ_THIRD_PARTY_COPTS), since the text is DuckDB's.
"""

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("//engine/bazel:flags.bzl", "SQ_THIRD_PARTY_COPTS")
load("//engine/bazel:identity.bzl", "SQ_PIN_READER", "SQ_VERSION", "sq_version")

_LOADER = "@duckdb_python//:external/duckdb/extension/loader/"

# An extension's name is part of C identifiers (its describe function and
# its entry): lower-case letters, digits and underscores, as DuckDB's own.
_NAME_CHARACTERS = "abcdefghijklmnopqrstuvwxyz0123456789_"

def _check_name(rule, name, extension):
    if not extension or extension[0].isdigit() or [c for c in extension.elems() if c not in _NAME_CHARACTERS]:
        fail("{}(name = \"{}\"): \"{}\" is no extension name a C identifier holds.\nFix: lower-case letters, digits and underscores, not starting with a digit".format(rule, name, extension))

# $1 the template, $2 pins.cmake, $3 the describe file, $4 the extension, $5
# its version. DuckDB's tag is refused, as the build identity refuses it,
# when a C string literal cannot hold it as it is.
_DESCRIBE = r"""
set -eu
template=$1 pins=$2 out=$3 name=$4 version=$5
""" + SQ_PIN_READER + r"""
tag=$(pin SQ_DUCKDB_TAG)
if [ -z "$tag" ]; then
  echo "$pins has no SQ_DUCKDB_TAG line of the form set(NAME \"value\")." >&2
  echo "Fix: keep each pin as one set(NAME \"value\") line" >&2
  exit 1
fi
case "$tag" in
  *'"'* | *'\'* | *'|'* | *'&'*)
    echo "\"$tag\" is no value a C string literal holds as it is." >&2
    echo "Fix: give it no quote, backslash, bar or ampersand" >&2
    exit 1
    ;;
esac
sed -e "s|@NAME@|$name|g" \
    -e "s|@ENTRY_DECLARATION@|void ${name}_duckdb_cpp_init(void *loader);|" \
    -e "s|@ENTRY_FIELD@|entry_cpp|" \
    -e "s|@ENTRY_NAME@|${name}_duckdb_cpp_init|" \
    -e "s|@EXTENSION_VERSION@|\"$version\"|" \
    -e "s|@API_VERSION@|\"$tag\"|" \
    "$template" > "$out"
"""

def _describe_impl(ctx):
    _check_name("sq_extension_describe", ctx.label.name, ctx.attr.extension)
    version = sq_version(ctx)
    out = ctx.actions.declare_file(ctx.label.name + ".c")
    ctx.actions.run_shell(
        outputs = [out],
        inputs = [ctx.file._template, ctx.file._pins],
        command = _DESCRIBE,
        arguments = [
            ctx.file._template.path,
            ctx.file._pins.path,
            out.path,
            ctx.attr.extension,
            version,
        ],
        mnemonic = "SqExtensionDescribe",
        progress_message = "Writing the describe file of the %s extension %%{output}" % ctx.attr.extension,
    )
    return [DefaultInfo(files = depset([out]))]

sq_extension_describe = rule(
    implementation = _describe_impl,
    doc = "`<name>.c`: the describe function of a C++ static extension, from DuckDB's template.",
    attrs = {
        "extension": attr.string(
            doc = "The extension's name, as its entry DUCKDB_CPP_EXTENSION_ENTRY(<name>, ...) gives it.",
            mandatory = True,
        ),
        "_pins": attr.label(
            allow_single_file = True,
            default = Label("//engine:cmake/pins.cmake"),
        ),
        "_template": attr.label(
            allow_single_file = True,
            default = Label(_LOADER + "extension_describe.c.in"),
        ),
        # The extension's version, as duckdb_extensions() shows it.
        "_version": attr.label(default = SQ_VERSION),
    },
)

def _loader_impl(ctx):
    extensions = ctx.attr.extensions
    if not extensions:
        fail("sq_static_extension_loader(name = \"{}\"): no extension given.\nFix: name the extensions the program links, in their load order".format(ctx.label.name))
    seen = {}
    twice = []
    for extension in extensions:
        _check_name("sq_static_extension_loader", ctx.label.name, extension)
        if extension in seen and extension not in twice:
            twice.append(extension)
        seen[extension] = True
    if twice:
        fail("sq_static_extension_loader(name = \"{}\"): {} given more than once.\nFix: name each extension once, in its place in the load order".format(ctx.label.name, ", ".join(twice)))

    # The three lists as duckdb_write_static_extension_loader writes them:
    # the names on one line, then one declaration and one registration an
    # extension, with no line break after the last.
    out = ctx.actions.declare_file(ctx.label.name + ".c")
    ctx.actions.expand_template(
        template = ctx.file._template,
        output = out,
        substitutions = {
            "@DESCRIBE_DECLARATIONS@": "\n".join([
                "int32_t duckdb_extension_{}_describe(duckdb_extension_descriptor *descriptor);".format(e)
                for e in extensions
            ]),
            "@DESCRIBE_REGISTRATIONS@": "\n".join([
                "\tif (duckdb_register_static_extension(duckdb_extension_{}_describe) != 0) {{\n\t\tresult = 1;\n\t}}".format(e)
                for e in extensions
            ]),
            "@LINK_EXTENSION_LIST@": " ".join(extensions),
        },
    )
    return [DefaultInfo(files = depset([out]))]

sq_static_extension_loader = rule(
    implementation = _loader_impl,
    doc = "`<name>.c`: duckdb_register_static_extensions over `extensions`, from DuckDB's template.",
    attrs = {
        "extensions": attr.string_list(
            doc = "The extensions the program links, in their load order.",
            mandatory = True,
        ),
        "_template": attr.label(
            allow_single_file = True,
            default = Label(_LOADER + "static_extension_loader.c.in"),
        ),
    },
)

def sq_static_extension_registration(name, extensions, **kwargs):
    """A library that registers `extensions` when the program loads.

    The loader over `extensions` (`<name>_loader`) and DuckDB's
    static_extension_autoregister.cpp, which calls it before main: DuckDB's
    text, so compiled as third-party code, and every object kept, since
    nothing calls either by name. The module and the SQL tests' program
    each link one.

    Args:
        name: The library's name.
        extensions: The extensions the program links, in their load order.
        **kwargs: Common attributes, as `tags`.
    """
    sq_static_extension_loader(
        name = name + "_loader",
        extensions = extensions,
        visibility = ["//visibility:private"],
    )
    cc_library(
        name = name,
        srcs = [
            ":" + name + "_loader",
            Label(_LOADER + "static_extension_autoregister.cpp"),
        ],
        copts = SQ_THIRD_PARTY_COPTS,
        # DuckDB linked statically, as CMake compiles both files: sources of
        # _duckdb (duckdb_loader.cmake), which takes _duckdb_dependencies'
        # DUCKDB_STATIC_BUILD (duckdb-python's CMakeLists.txt). On Windows
        # without it duckdb.h's DUCKDB_C_API is __declspec(dllimport), and
        # the module's link warned LNK4217 (runs 47681015704, 47681019787);
        # elsewhere duckdb.h reads it on _WIN32 alone, so no object changes.
        local_defines = ["DUCKDB_STATIC_BUILD"],
        alwayslink = True,
        tags = kwargs.pop("tags", []) + ["manual"],
        visibility = kwargs.pop("visibility", ["//visibility:private"]),
        deps = [Label("@duckdb_python//:duckdb_headers")],
        **kwargs
    )
