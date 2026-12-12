# duckdb-python and the DuckDB under it (external/duckdb), from their git
# submodules at the commits engine/cmake/pins.cmake names, never edited:
# the step's sources, DuckDB's headers, the templates of its static
# extensions and DuckDB's Python packages (docs/specs/bazel.md §6.5).

load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@sqlearn//engine/bazel/duckdb:unity.bzl", "sq_duckdb_unity")
load(
    "@sqlearn//engine/bazel/third_party:duckdb_targets.bzl",
    "sq_duckdb_compile_includes",
    "sq_duckdb_core",
    "sq_duckdb_extensions",
    "sq_duckdb_python",
    "sq_duckdb_runner",
    "sq_duckdb_third_party",
    "sq_duckdb_version",
)

package(default_visibility = ["//visibility:public"])

# Not the step's inputs: git's own files, and what a Python or Finder leaves.
_NOT_SOURCES = [
    ".git",
    "**/.git",
    "**/.git/**",
    "**/.DS_Store",
    "**/__pycache__/**",
    "**/*.pyc",
]

# Every file of duckdb-python and of DuckDB under it: DuckDB's step's input,
# opaque to Bazel, so any change in either reruns it.
filegroup(
    name = "sources",
    srcs = glob(
        ["**"],
        exclude = _NOT_SOURCES,
    ),
)

_DUCKDB = "external/duckdb/"

# DuckDB's headers, from the seven include folders duckdb-python's
# cmake/duckdb_loader.cmake gives whatever links DuckDB (its third-party
# headers leak through DuckDB's own).
_DUCKDB_INCLUDES = [
    "src/include",
    "third_party",
    "third_party/re2",
    "third_party/fast_float",
    "third_party/utf8proc/include",
    "third_party/libpg_query/include",
    "third_party/fmt/include",
]

cc_library(
    name = "duckdb_headers",
    # DuckDB's own headers, which must be there (a moved layout fails here),
    # and every header-like file of the seven folders, of whatever kind each
    # third-party library uses.
    hdrs = glob(
        [_DUCKDB + "src/include/duckdb.hpp"],
    ) + glob(
        [_DUCKDB + folder + "/**/*." + kind for folder in _DUCKDB_INCLUDES for kind in [
            "h",
            "hh",
            "hpp",
            "inc",
            "ipp",
        ]],
        allow_empty = True,
        # DuckDB's test framework and its IMDB data lie under third_party/
        # too, but no compile of sqlearn's reads them and the wheel holds
        # neither (THIRD_PARTY.md, "Not compiled in"): undeclared, a compile
        # that reached for one would fail, and the licence check reads
        # every declared header.
        exclude = _NOT_SOURCES + [
            _DUCKDB + "src/include/duckdb.hpp",
            _DUCKDB + "third_party/catch/**",
            _DUCKDB + "third_party/imdb/**",
        ],
    ),
    includes = [_DUCKDB + folder for folder in _DUCKDB_INCLUDES],
)

# The probe of DuckDB's unity groups (engine/bazel/duckdb/unity.bzl), part
# 5's first task: one folder's group, src/common/types, compiled by Bazel
# (//engine/bazel/duckdb/tests:unity_compiles_test). Its sources in the
# order its CMakeLists.txt lists them, the order CMake's add_library_unity
# writes them in.
filegroup(
    name = "unity_probe_sources",
    srcs = [_DUCKDB + "src/common/types/" + source for source in [
        "batched_data_collection.cpp",
        "bit.cpp",
        "blob.cpp",
        "cast_helpers.cpp",
        "conflict_manager.cpp",
        "conflict_info.cpp",
        "data_chunk.cpp",
        "date.cpp",
        "decimal.cpp",
        "hash.cpp",
        "hugeint.cpp",
        "uhugeint.cpp",
        "uuid.cpp",
        "hyperloglog.cpp",
        "interval.cpp",
        "list_segment.cpp",
        "selection_vector.cpp",
        "string_heap.cpp",
        "string_type.cpp",
        "timestamp.cpp",
        "type_manager.cpp",
        "time.cpp",
        "validity_mask.cpp",
        "value.cpp",
        "bignum.cpp",
        "vector_buffer.cpp",
        "vector.cpp",
        "vector_cache.cpp",
        "vector_constants.cpp",
        "geometry.cpp",
        "geometry_crs.cpp",
    ]],
)

sq_duckdb_unity(
    name = "unity_probe",
    srcs = [":unity_probe_sources"],
    group = "duckdb_common_types",
    include_root = "external/duckdb",
)

# The include folders DuckDB's CMakeLists.txt gives its own sources
# (include_directories), beyond :duckdb_headers' seven, whose headers that
# target declares.
cc_library(
    name = "unity_probe_headers",
    includes = [_DUCKDB + folder for folder in [
        "third_party/fsst",
        "third_party/hyperloglog",
        "third_party/fastpforlib",
        "third_party/skiplist",
        "third_party/ska_sort",
        "third_party/miniz",
        "third_party/concurrentqueue",
        "third_party/pcg",
        "third_party/pdqsort",
        "third_party/tdigest",
        "third_party/mbedtls/include",
        "third_party/httplib",
        "third_party/jaro_winkler",
        "third_party/vergesort",
        "third_party/yyjson/include",
        "third_party/zstd/include",
    ]],
    deps = [":duckdb_headers"],
)

# DuckDB built by Bazel (part 5 of the build loop,
# engine/bazel/third_party/duckdb_targets.bzl): its include folders for its
# own compiles, its version group's definitions from the pins, its
# third-party libraries (duckdb_<library>), all of src/ in unity groups,
# :duckdb_core, and its extensions. Each is compiled in release alone (sanitize's on macOS),
# through the transition: never in the command's flavour.
sq_duckdb_compile_includes(
    name = "duckdb_compile_includes",
    # DuckDB's test framework and its IMDB data are no compile's.
    exclude = _NOT_SOURCES + [
        _DUCKDB + "third_party/catch/**",
        _DUCKDB + "third_party/imdb/**",
    ],
)

sq_duckdb_version(name = "duckdb_version")

sq_duckdb_core(
    name = "duckdb_core",
    includes = ":duckdb_compile_includes",
    third_party = sq_duckdb_third_party(includes = ":duckdb_compile_includes"),
    version = ":duckdb_version",
)

# Its four built-in extensions (:core_functions, :icu, :json, :parquet), one
# archive each, and src/'s two archives beside them (:httplib,
# :loadable_extensions), each linking :duckdb_core after it.
sq_duckdb_extensions(
    core = ":duckdb_core",
    exclude = _NOT_SOURCES,
    includes = ":duckdb_compile_includes",
)

# duckdb-python's binding objects (:duckdb_python_objects) and the nanobind
# they link (:nanobind), each compiled in release alone (sanitize's on
# macOS), through the transition.
sq_duckdb_python(
    name = "duckdb_python_objects",
    core = ":duckdb_core",
    exclude = _NOT_SOURCES,
    nanobind = "nanobind",
)

# DuckDB's SQL test runner but for its link (:runner_objects) and its test
# helpers (:test_helpers), each compiled in release alone (sanitize's on
# macOS), through the transition; not on Windows.
sq_duckdb_runner(
    core = ":duckdb_core",
    exclude = _NOT_SOURCES,
    includes = ":duckdb_compile_includes",
)

# Every source under DuckDB's src/, which the wrappers of its groups
# include: the longest path one reaches on Windows is held under MSVC's
# limit (//engine/bazel/duckdb/tests:unity_paths_test).
filegroup(
    name = "unity_src_sources",
    srcs = glob(
        [_DUCKDB + "src/**/*.cpp"],
        exclude = _NOT_SOURCES,
    ),
)

# duckdb-python's own headers (src/include), for sqlearn's bindings.
cc_library(
    name = "binding_headers",
    hdrs = glob(
        ["src/include/**/*.hpp"],
        exclude = _NOT_SOURCES,
    ),
    includes = ["src/include"],
    deps = [":duckdb_headers"],
)

# The templates of DuckDB's static-extension contract, and its
# autoregistration, which the module and the SQL tests' program compile.
exports_files([
    _DUCKDB + "extension/loader/extension_describe.c.in",
    _DUCKDB + "extension/loader/static_extension_autoregister.cpp",
    _DUCKDB + "extension/loader/static_extension_loader.c.in",
])

# The licence files THIRD_PARTY.md's rows link, which the licence check
# reads (tests/validation/BUILD.bazel).
filegroup(
    name = "licences",
    srcs = glob([
        "LICENSE",
        _DUCKDB + "LICENSE",
        _DUCKDB + "third_party/**/LICENSE",
    ]),
)

# DuckDB's Python packages, installed beside sqlearn/ in the wheel
# (engine/cmake/duckdb_package.cmake).
filegroup(
    name = "python_packages",
    srcs = glob(
        [
            "duckdb/**",
            "adbc_driver_duckdb/**",
            "_duckdb-stubs/**",
        ],
        exclude = _NOT_SOURCES,
    ),
)

# The CMake files the check of DuckDB's lists at a version bump reads
# (//tests/validation:test__duckdb_lists): duckdb-python's, and DuckDB's of
# src/, its extensions, its third-party libraries and its tests, its
# CMakeLists.txt and its scripts' .cmake files.
filegroup(
    name = "cmake_lists",
    srcs = glob(
        [
            "CMakeLists.txt",
            "cmake/*.cmake",
            "src/**/CMakeLists.txt",
            _DUCKDB + "CMakeLists.txt",
            _DUCKDB + "extension/*.cmake",
            _DUCKDB + "extension/**/CMakeLists.txt",
            _DUCKDB + "scripts/*.cmake",
            _DUCKDB + "src/**/CMakeLists.txt",
            _DUCKDB + "test/**/CMakeLists.txt",
            _DUCKDB + "third_party/*/CMakeLists.txt",
        ],
        exclude = _NOT_SOURCES,
    ),
)

# What a user's own extension is built with (tests/engine/test_extension.py):
# DuckDB's headers, and the files of its metadata footer's CMake script.
filegroup(
    name = "extension_kit",
    srcs = glob(
        [_DUCKDB + "src/include/**"],
        exclude = _NOT_SOURCES,
    ) + [
        _DUCKDB + "scripts/append_metadata.cmake",
        _DUCKDB + "scripts/null.txt",
    ],
)
