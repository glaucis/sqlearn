"""DuckDB built by Bazel's own rules (part 5 of the build loop,
docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md), loaded by
engine/bazel/third_party/duckdb_python.BUILD: DuckDB's src/ in unity groups,
one a folder as its CMake's add_library_unity groups them
(engine/bazel/duckdb/unity.bzl), the folders it compiles file by file
compiled file by file, and
its third-party libraries, each with DuckDB's own flags
(engine/bazel/flags.bzl's `SQ_DUCKDB_*`), never ours.

- `sq_duckdb_core(name)`: `<name>`, one `cc_library` of all of src/, as
  CMake's duckdb_static (GNU ld reads an archive once, and src/'s folders
  call each other in cycles), with the third-party libraries it links;
  `<name>_groups`, its groups (sq_duckdb_groups), for
  //engine/bazel/duckdb/tests:duckdb_groups_test. Its groups are found by
  pattern, one a folder of src/ with sources, each the folder's sources by
  name, so a new or moved file needs no edit here; the folders of
  `_PER_FILE`, which DuckDB's CMake compiles file by file, take one
  one-source wrapper a source instead; three folders are split (`_SPLIT`,
  the allocator), and two folders take their own definitions (`_DEFINES`,
  `_VERSION_GROUP`'s header). A group's name is `duckdb_` and its folder
  under src/ (`ub_<name>.cpp` its wrapper): near CMake's add_library_unity
  name, not always the same (src/function/table/version is CMake's
  duckdb_func_table_version, src/main/http its duckdb_common_http); a
  one-source unit's is the source's stem, short for Windows' paths.
- `sq_duckdb_third_party()`: one `cc_library` a compiled third-party
  library of DuckDB's (`duckdb_<library>`, CMake's names), each from its
  CMakeLists.txt's explicit list of sources, never a pattern: a file
  included as text (utf8proc's `utf8proc_data.cpp`) is never compiled
  alone. jemalloc is Linux's alone, as DuckDB enables it there alone.
  Header-only libraries (fast_float, tdigest, pcg, pdqsort, ...) compile
  nothing: their headers are among `duckdb_compile_includes`'.
- `sq_duckdb_compile_includes(name)`: DuckDB's include folders, as its
  CMakeLists.txt's include_directories gives them to every compile of its
  own, in that order, as `-I` (MSVC's `/I`), never as system folders: a
  CcInfo, which DuckDB's own libraries take as `implementation_deps`, so no
  dependent of theirs is compiled with them (ours take
  @duckdb_python//:duckdb_headers, as system folders).
- `sq_duckdb_version(name)`: `sq_duckdb_version.hpp`, the version group's
  definitions (src/function/table/version's CMakeLists.txt):
  DUCKDB_SOURCE_ID, the pinned commit's first ten characters in lower
  case, and DUCKDB_VERSION, the pinned tag, read from
  engine/cmake/pins.cmake by an action when it runs (one place for the
  pins), with the build identity's reader and checks (SQ_DUCKDB_PINS). A
  comment edit there reruns the action alone, whose header comes out byte
  for byte the same, so no compile of DuckDB's reruns.
- `sq_duckdb_extensions(core, includes, exclude)`: DuckDB's four built-in
  extensions, `core_functions`, `icu`, `json` and `parquet`, one
  `cc_library` (one archive) each, as CMake's lib<name>_extension.a: its
  sources found by pattern under extension/<name>/, each folder one unity
  group where its CMakeLists.txt makes it one (add_library_unity: the
  subfolders of core_functions and parquet) and otherwise one source a
  unit, as the archive compiles them; parquet's third-party sources by
  list; the unity groups (no visibility preset) and the describe file (C)
  compiled by libraries of their own whose objects the archive takes. The
  version source takes EXT_VERSION_<NAME> from a header and the describe
  file its versions from DuckDB's template, both filled from the pins by an
  action (DuckDB's normalized version), so a comment edit there reruns no
  compile either. Beside them src/'s own two archives, `httplib` and
  `loadable_extensions`, the sources sq_duckdb_core leaves out (`_SPLIT`).
  The generated src/main/extension/local_extension_repository.cpp (CMake's
  own STATIC archive, from a .cpp.in) is in neither: no pattern finds it,
  and the module links no such archive.

- `sq_duckdb_python(name, nanobind, core)`: duckdb-python's binding objects,
  `<name>`, one archive whose every object is kept (alwayslink: nothing
  calls into them by name), as CMake's eleven OBJECT libraries of
  src/**/CMakeLists.txt compile them, a source a unit (none is a unity
  group): its 41 sources found by pattern under src/, the seven of
  src/numpy with numpy's headers besides (a library of their own, whose
  objects the archive takes), each with duckdb-python's flags
  (SQ_DUCKDB_PYTHON_*); and `<nanobind>`, nanobind's static library as
  nanobind_build_library builds it (SQ_DUCKDB_NANOBIND_*), from the lock's
  wheel (//engine/bazel/python:nanobind_build_sources). The objects link
  `core` and nanobind after them.

- `sq_duckdb_runner(core, includes, exclude)`: DuckDB's SQL test runner
  but for its link, as DuckDB's test/CMakeLists.txt builds it: `test_helpers`
  (test/helpers, plain add_library: a source a unit, and
  extension_test_paths.cpp from its template, with no extension's test
  folder: no extension is loaded with LOAD_TESTS), and `runner_objects`,
  one archive whose every object is kept (alwayslink: nothing calls into
  them by name), of unittest.cpp, test/sqlite's unity group `test_sqlite`
  (add_library_unity) and test/extension/debug_fs's three sources (plain
  add_library), each part with its CMakeLists.txt's definitions and its
  flags (SQ_DUCKDB_RUNNER_*, SQ_DUCKDB_UNITTEST_COPTS). Sources found by
  pattern, by name. DUCKDB_ROOT_DIRECTORY and DUCKDB_BUILD_DIRECTORY,
  which CMake gives as the absolute source and build folders, are
  `_ROOT_DIRECTORY` and `_BUILD_DIRECTORY`, fixed relative values, so no
  object names a checkout (//engine/bazel/duckdb/tests:runner_paths_test).
  Not on Windows, where no SQL test runs.
- `sq_duckdb_lists(name)`: `<name>.json`, what the targets above build
  DuckDB from, for the check of DuckDB's lists at a version bump
  (validation/_duckdb_lists.py): each group's and each one-source unit's
  sources from their providers, as analysed at the place, and the lists and
  definitions of this file and of flags.bzl's SQ_DUCKDB_* through the
  filegroups and constants the targets themselves take, never a copy.

The version numbers DuckDB's CMake gives every compile
(DUCKDB_MAJOR_VERSION, DUCKDB_MINOR_VERSION, DUCKDB_PATCH_VERSION) are not
given: no C or C++ source reads them, only src/version.rc, the Windows
resource of DuckDB's shared library, which is not built.
"""

load("@bazel_skylib//lib:paths.bzl", "paths")
load("@bazel_skylib//rules:expand_template.bzl", "expand_template")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load(
    "//engine/bazel:flags.bzl",
    "SQ_DUCKDB_ARCHITECTURE",
    "SQ_DUCKDB_COPTS",
    "SQ_DUCKDB_C_COPTS",
    "SQ_DUCKDB_C_DEFINES",
    "SQ_DUCKDB_DEFINES",
    "SQ_DUCKDB_DESCRIBE_COPTS",
    "SQ_DUCKDB_EXTENSION_COPTS",
    "SQ_DUCKDB_EXTENSION_DEFINES",
    "SQ_DUCKDB_HIDDEN",
    "SQ_DUCKDB_NANOBIND_COPTS",
    "SQ_DUCKDB_NANOBIND_DEFINES",
    "SQ_DUCKDB_NO_WARNINGS",
    "SQ_DUCKDB_PYTHON_COPTS",
    "SQ_DUCKDB_PYTHON_DEFINES",
    "SQ_DUCKDB_RE2_COPTS",
    "SQ_DUCKDB_RE2_DEFINES",
    "SQ_DUCKDB_RE2_OWN_DEFINES",
    "SQ_DUCKDB_RUNNER_COPTS",
    "SQ_DUCKDB_RUNNER_DEFINES",
    "SQ_DUCKDB_SRC_DEFINES",
    "SQ_DUCKDB_THIRD_PARTY_COPTS",
    "SQ_DUCKDB_THIRD_PARTY_DEFINES",
    "SQ_DUCKDB_UNITTEST_COPTS",
)
load("//engine/bazel:identity.bzl", "SQ_DUCKDB_PINS")
load("//engine/bazel:platforms.bzl", "SQ_NOT_ON_WINDOWS", "sq_by_place", "sq_with_the_step")
load("//engine/bazel/duckdb:unity.bzl", "SqDuckdbGroupsInfo", "SqDuckdbUnityInfo", "sq_duckdb_groups", "sq_duckdb_unity")

# DuckDB, under duckdb-python's repository.
_DUCKDB = "external/duckdb/"

# The folder the wrappers' includes are relative to.
_INCLUDE_ROOT = "external/duckdb"

# What each split folder's group leaves to another target: the dynamic
# install and load of extensions to the loadable-extension archive, and
# httplib's client to its own (CMake's duckdb_loadable_extensions and
# duckdb_httplib, task 3 of part 5).
_SPLIT = {
    "src/main/extension": [
        "extension_install_dynamic.cpp",
        "extension_load_dynamic.cpp",
    ],
    "src/main/http": ["http_client_httplib.cpp"],
}

# The allocator, chosen by place as src/common/allocator/CMakeLists.txt
# chooses it: jemalloc's on Linux, where DuckDB enables jemalloc, the
# standard one elsewhere.
_JEMALLOC_ALLOCATOR = "allocator_jemalloc.cpp"
_STANDARD_ALLOCATOR = "allocator_standard.cpp"
_ALLOCATOR = "src/common/allocator"

# A group's own definitions, as its folder's CMakeLists.txt adds them:
# main/extension's default extension folder (EXTENSION_DIRECTORIES's
# default).
_DEFINES = {
    "src/main/extension": {"DUCKDB_EXTENSION_DIRECTORIES": "\"~/.duckdb/extensions\""},
}

# The folders DuckDB's CMake compiles file by file: their CMakeLists.txt
# make a plain add_library(... OBJECT ...), not add_library_unity
# (src/common/vector_operations/CMakeLists.txt and
# src/main/extension/CMakeLists.txt at v2.0.1). Each source is compiled
# alone, through a one-source wrapper, so it stays in the one library of
# src/ (a second cc_library would be a second archive, which GNU ld's one
# pass over src/'s cycles cannot take) and main/extension's definition
# stays a #define before any include, as `-D` is for CMake's compile.
# Task 7's version check compares add_library and add_library_unity for
# each folder at a bump, so a folder that changes kind is named.
_PER_FILE = [
    "src/common/vector_operations",
    "src/main/extension",
]

# The group whose definitions come from the pins, by sq_duckdb_version's
# header, and the definitions that header gives (_VERSION writes them, from
# this one list: the source id's, then the version's).
_VERSION_GROUP = "src/function/table/version"
_VERSION_DEFINES = ["DUCKDB_SOURCE_ID", "DUCKDB_VERSION"]

def _group_name(folder):
    """Return a folder's group name: duckdb_ and the folder under src/, near add_library_unity's, not always the same."""
    return "duckdb_" + folder.removeprefix("src/").replace("/", "_")

def sq_duckdb_core(name, version, includes, third_party):
    """DuckDB's src/ as one library of unity groups, and its groups for their test.

    Args:
        name: The library's name.
        version: The sq_duckdb_version target the version group includes.
        includes: The sq_duckdb_compile_includes target of DuckDB's include folders.
        third_party: The objects of the third-party libraries src/ links
            (sq_duckdb_third_party), taken into its archive.
    """
    by_folder = {}
    for source in native.glob([_DUCKDB + "src/**/*.cpp"]):
        relative = source.removeprefix(_DUCKDB)
        by_folder.setdefault(paths.dirname(relative), []).append(paths.basename(relative))

    groups = []
    units = []
    stems = {}
    for folder in sorted(by_folder):
        names = sorted(by_folder[folder])
        left = _SPLIT.get(folder, [])
        if folder == _ALLOCATOR:
            left = [_JEMALLOC_ALLOCATOR, _STANDARD_ALLOCATOR]
        for missing in [n for n in left if n not in names]:
            fail("sq_duckdb_core: {} has no {}, which its group leaves to another target.\nFix: read the folder's CMakeLists.txt at this DuckDB, and the part 5 plan's version check".format(folder, missing))
        srcs = [_DUCKDB + folder + "/" + n for n in names if n not in left]
        if folder == _ALLOCATOR:
            srcs = srcs + sq_by_place(
                "DuckDB's allocator",
                macos_arm64 = [_DUCKDB + folder + "/" + _STANDARD_ALLOCATOR],
                linux_x86_64 = [_DUCKDB + folder + "/" + _JEMALLOC_ALLOCATOR],
                linux_aarch64 = [_DUCKDB + folder + "/" + _JEMALLOC_ALLOCATOR],
                windows_x86_64 = [_DUCKDB + folder + "/" + _STANDARD_ALLOCATOR],
                windows_aarch64 = [_DUCKDB + folder + "/" + _STANDARD_ALLOCATOR],
            )
        group = _group_name(folder)
        if folder in _PER_FILE:
            if folder == _ALLOCATOR or folder == _VERSION_GROUP:
                fail("sq_duckdb_core: {} is both compiled file by file and chosen by place or versioned.\nFix: give it one kind in engine/bazel/third_party/duckdb_targets.bzl".format(folder))
            for source in srcs:
                # Named by the source's stem alone, short, for Windows'
                # 260 characters (the wrapper's path is under its
                # target's folder).
                unit = paths.basename(source).removesuffix(".cpp")
                if unit in stems:
                    fail("sq_duckdb_core: {} is the stem of sources in {} and {}, both compiled file by file.\nFix: name the one-source units by folder too in engine/bazel/third_party/duckdb_targets.bzl".format(unit, stems[unit], folder))
                stems[unit] = folder
                sq_duckdb_unity(
                    name = "{}_file_{}".format(name, unit),
                    srcs = [source],
                    defines = _DEFINES.get(folder, {}),
                    group = unit,
                    include_root = _INCLUDE_ROOT,
                )
                units.append(":{}_file_{}".format(name, unit))
            continue
        sq_duckdb_unity(
            name = "{}_{}".format(name, group.removeprefix("duckdb_")),
            srcs = srcs,
            defines = _DEFINES.get(folder, {}),
            group = group,
            include_root = _INCLUDE_ROOT,
            preamble = [version] if folder == _VERSION_GROUP else [],
        )
        groups.append(":{}_{}".format(name, group.removeprefix("duckdb_")))
    for folder in _PER_FILE:
        if folder not in by_folder:
            fail("sq_duckdb_core: {}, compiled file by file, has no source.\nFix: read its CMakeLists.txt at this DuckDB, and _PER_FILE in engine/bazel/third_party/duckdb_targets.bzl".format(folder))

    sq_duckdb_groups(
        name = name + "_groups",
        groups = groups,
        per_file = units,
    )

    # One archive, src/'s objects and its third-party libraries', as CMake's
    # duckdb_static holds them: mbedtls_wrapper calls back into src/
    # (duckdb::MD5Context), so GNU ld, which reads an archive until nothing
    # more resolves but never goes back to an earlier one, needs them in the
    # same archive (the Linux machine's module failed to load with
    # MD5Context undefined while they were archives of their own).
    cc_library(
        name = name,
        srcs = groups + units + third_party,
        copts = SQ_DUCKDB_COPTS,
        local_defines = SQ_DUCKDB_DEFINES,
        implementation_deps = groups + units + [includes],
        # Built in release (and sanitize) alone, through a transition: never
        # by a wildcard in the command's flavour.
        tags = ["manual"],
        target_compatible_with = sq_with_the_step("DuckDB's src/", on_windows = True),
    )

# Each compiled third-party library of DuckDB's, from its CMakeLists.txt:
# its sources, listed, its files included as text, whether its warnings are
# off (disable_target_warnings) and its symbols hidden
# (CMAKE_CXX_VISIBILITY_PRESET).
_THIRD_PARTY = {
    "fastpforlib": struct(
        folder = "fastpforlib",
        srcs = ["bitpacking.cpp"],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "fmt": struct(
        folder = "fmt",
        srcs = ["format.cc"],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "fsst": struct(
        folder = "fsst",
        srcs = ["libfsst.cpp"],
        textual = [],
        quiet = True,
        hidden = True,
    ),
    "hyperloglog": struct(
        folder = "hyperloglog",
        srcs = [
            "hyperloglog.cpp",
            "sds.cpp",
        ],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "mbedtls": struct(
        folder = "mbedtls",
        srcs = [
            "mbedtls_wrapper.cpp",
            "library/aes.cpp",
            "library/asn1parse.cpp",
            "library/asn1write.cpp",
            "library/base64.cpp",
            "library/bignum.cpp",
            "library/bignum_core.cpp",
            "library/cipher.cpp",
            "library/cipher_wrap.cpp",
            "library/constant_time.cpp",
            "library/gcm.cpp",
            "library/md.cpp",
            "library/oid.cpp",
            "library/pem.cpp",
            "library/pk.cpp",
            "library/pk_wrap.cpp",
            "library/pkparse.cpp",
            "library/platform.cpp",
            "library/platform_util.cpp",
            "library/rsa.cpp",
            "library/rsa_alt_helpers.cpp",
            "library/sha1.cpp",
            "library/sha256.cpp",
        ],
        textual = [],
        quiet = False,
        hidden = True,
    ),
    "miniz": struct(
        folder = "miniz",
        srcs = ["miniz.cpp"],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "re2": struct(
        folder = "re2",
        srcs = [
            "re2/bitmap256.cc",
            "re2/compile.cc",
            "re2/bitstate.cc",
            "re2/dfa.cc",
            "re2/filtered_re2.cc",
            "re2/mimics_pcre.cc",
            "re2/nfa.cc",
            "re2/onepass.cc",
            "re2/parse.cc",
            "re2/perl_groups.cc",
            "re2/prefilter.cc",
            "re2/prefilter_tree.cc",
            "re2/prog.cc",
            "re2/re2.cc",
            "re2/regexp.cc",
            "re2/set.cc",
            "re2/simplify.cc",
            "re2/stringpiece.cc",
            "re2/tostring.cc",
            "re2/unicode_casefold.cc",
            "re2/unicode_groups.cc",
            "util/rune.cc",
            "util/strutil.cc",
        ],
        textual = [],
        quiet = True,
        hidden = True,
    ),
    "skiplistlib": struct(
        folder = "skiplist",
        srcs = ["SkipList.cpp"],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "utf8proc": struct(
        folder = "utf8proc",
        srcs = [
            "utf8proc.cpp",
            "utf8proc_wrapper.cpp",
        ],
        # utf8proc.cpp includes its data as text.
        textual = ["utf8proc_data.cpp"],
        quiet = False,
        hidden = False,
    ),
    "yyjson": struct(
        folder = "yyjson",
        srcs = ["yyjson.cpp"],
        textual = [],
        quiet = True,
        hidden = False,
    ),
    "zstd": struct(
        folder = "zstd",
        srcs = [
            "compress/zstd_compress_superblock.cpp",
            "compress/zstdmt_compress.cpp",
            "compress/zstd_double_fast.cpp",
            "compress/zstd_fast.cpp",
            "compress/zstd_compress_sequences.cpp",
            "compress/zstd_ldm.cpp",
            "compress/hist.cpp",
            "compress/zstd_compress.cpp",
            "compress/zstd_lazy.cpp",
            "compress/zstd_compress_literals.cpp",
            "compress/huf_compress.cpp",
            "compress/zstd_opt.cpp",
            "compress/fse_compress.cpp",
            "decompress/zstd_ddict.cpp",
            "decompress/huf_decompress.cpp",
            "decompress/zstd_decompress.cpp",
            "decompress/zstd_decompress_block.cpp",
            "common/entropy_common.cpp",
            "common/fse_decompress.cpp",
            "common/debug.cpp",
            "common/xxhash.cpp",
            "common/pool.cpp",
            "common/threading.cpp",
            "common/zstd_common.cpp",
            "common/error_private.cpp",
            "dict/cover.cpp",
            "dict/divsufsort.cpp",
            "dict/fastcover.cpp",
            "dict/zdict.cpp",
            "deprecated/zbuff_common.cpp",
            "deprecated/zbuff_decompress.cpp",
            "deprecated/zbuff_compress.cpp",
        ],
        textual = [],
        quiet = True,
        hidden = False,
    ),
}

# jemalloc's C sources (third_party/jemalloc/CMakeLists.txt's
# JEMALLOC_C_FILES; its jemalloc_cpp.cpp only with OVERRIDE_NEW_DELETE, off).
_JEMALLOC = [
    "jemalloc.c",
    "arena.c",
    "background_thread.c",
    "base.c",
    "batcher.c",
    "bin.c",
    "bin_info.c",
    "bitmap.c",
    "buf_writer.c",
    "cache_bin.c",
    "ckh.c",
    "counter.c",
    "ctl.c",
    "decay.c",
    "div.c",
    "ecache.c",
    "edata.c",
    "edata_cache.c",
    "ehooks.c",
    "emap.c",
    "eset.c",
    "exp_grow.c",
    "extent.c",
    "extent_dss.c",
    "extent_mmap.c",
    "fxp.c",
    "san.c",
    "san_bump.c",
    "hook.c",
    "hpa.c",
    "hpa_hooks.c",
    "hpdata.c",
    "inspect.c",
    "large.c",
    "log.c",
    "malloc_io.c",
    "mutex.c",
    "nstime.c",
    "pa.c",
    "pa_extra.c",
    "pai.c",
    "pac.c",
    "pages.c",
    "peak_event.c",
    "prof.c",
    "prof_data.c",
    "prof_log.c",
    "prof_recent.c",
    "prof_stats.c",
    "prof_sys.c",
    "psset.c",
    "rtree.c",
    "safety_check.c",
    "sc.c",
    "sec.c",
    "stats.c",
    "sz.c",
    "tcache.c",
    "test_hooks.c",
    "thread_event.c",
    "ticker.c",
    "tsd.c",
    "util.c",
    "witness.c",
    "zone.c",
]

# Linux's alone: jemalloc is DuckDB's allocator there, and nowhere else.
_ON_LINUX = sq_by_place(
    "jemalloc, DuckDB's allocator on Linux",
    macos_arm64 = ["@platforms//:incompatible"],
    linux_x86_64 = [],
    linux_aarch64 = [],
    windows_x86_64 = ["@platforms//:incompatible"],
    windows_aarch64 = ["@platforms//:incompatible"],
)

def sq_duckdb_third_party(includes):
    """One cc_library a compiled third-party library of DuckDB's, `duckdb_<library>`, and jemalloc's.

    Args:
        includes: The sq_duckdb_compile_includes target of DuckDB's include folders.

    Returns:
        The labels of the objects of the libraries src/ links
        (`duckdb_<library>_compiled`, each library's compilation outputs),
        as CMake's DUCKDB_LINK_LIBS lists them, jemalloc's on Linux alone:
        src/'s archive takes them, as CMake's duckdb_static does.
    """
    libraries = []
    for library, entry in _THIRD_PARTY.items():
        folder = _DUCKDB + "third_party/" + entry.folder + "/"

        # Its sources, for the check of DuckDB's lists (sq_duckdb_lists).
        native.filegroup(
            name = "duckdb_{}_sources".format(library),
            srcs = [folder + s for s in entry.srcs],
        )
        copts = SQ_DUCKDB_THIRD_PARTY_COPTS
        if entry.quiet:
            copts = copts + SQ_DUCKDB_NO_WARNINGS
        if entry.hidden:
            copts = copts + SQ_DUCKDB_HIDDEN
        defines = SQ_DUCKDB_THIRD_PARTY_DEFINES
        if library == "re2":
            copts = copts + SQ_DUCKDB_RE2_COPTS
            defines = defines + SQ_DUCKDB_RE2_DEFINES
        cc_library(
            name = "duckdb_" + library,
            srcs = [folder + s for s in entry.srcs],
            textual_hdrs = [folder + t for t in entry.textual],
            copts = copts,
            local_defines = defines,
            implementation_deps = [includes],
            tags = ["manual"],
            target_compatible_with = sq_with_the_step("DuckDB's " + library, on_windows = True),
        )
        libraries.append(":duckdb_{}_compiled".format(library))

    native.filegroup(
        name = "duckdb_jemalloc_sources",
        srcs = [_DUCKDB + "third_party/jemalloc/src/" + s for s in _JEMALLOC],
    )
    cc_library(
        name = "duckdb_jemalloc",
        srcs = [":duckdb_jemalloc_sources"],
        copts = SQ_DUCKDB_C_COPTS,
        local_defines = SQ_DUCKDB_C_DEFINES,
        implementation_deps = [includes],
        tags = ["manual"],
        target_compatible_with = _ON_LINUX,
    )
    for library in list(_THIRD_PARTY) + ["jemalloc"]:
        native.filegroup(
            name = "duckdb_{}_compiled".format(library),
            srcs = [":duckdb_" + library],
            output_group = "compilation_outputs",
            tags = ["manual"],
        )
    return libraries + sq_by_place(
        "the libraries DuckDB's src/ links",
        macos_arm64 = [],
        linux_x86_64 = [":duckdb_jemalloc_compiled"],
        linux_aarch64 = [":duckdb_jemalloc_compiled"],
        windows_x86_64 = [],
        windows_aarch64 = [],
    )

# DuckDB's include folders, in its CMakeLists.txt's order: src/include, then
# each third-party library's; on Linux jemalloc's after them.
_INCLUDE_FOLDERS = [
    "src/include",
    "third_party/fsst",
    "third_party/fmt/include",
    "third_party/hyperloglog",
    "third_party/fastpforlib",
    "third_party/skiplist",
    "third_party/ska_sort",
    "third_party/fast_float",
    "third_party/re2",
    "third_party/miniz",
    "third_party/utf8proc/include",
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
]

# The kinds of file the folders' headers are.
_HEADER_KINDS = [
    "h",
    "hh",
    "hpp",
    "inc",
    "ipp",
]

def _includes_impl(ctx):
    headers = ctx.files.hdrs
    if not headers:
        fail("sq_duckdb_compile_includes(name = \"{}\") was given no header.\nFix: give it DuckDB's headers".format(ctx.label.name))
    first = headers[0]
    root = paths.join(first.root.path, first.owner.workspace_root, ctx.attr.root)
    context = cc_common.create_compilation_context(
        headers = depset(headers),
        includes = depset([paths.join(root, folder) for folder in ctx.attr.folders]),
    )
    return [CcInfo(compilation_context = context)]

_compile_includes = rule(
    implementation = _includes_impl,
    doc = "DuckDB's include folders, as -I, and the headers in them, for DuckDB's own compiles.",
    attrs = {
        "folders": attr.string_list(
            doc = "The include folders, relative to `root`, in order.",
            mandatory = True,
        ),
        "hdrs": attr.label_list(
            doc = "The headers the folders hold.",
            allow_files = True,
            mandatory = True,
        ),
        "root": attr.string(
            doc = "DuckDB's folder in its repository.",
            mandatory = True,
        ),
    },
    provides = [CcInfo],
)

def sq_duckdb_compile_includes(name, exclude):
    """DuckDB's include folders, for its own compiles: src/include's headers and its third-party ones.

    Args:
        name: The target's name.
        exclude: Patterns of files that are no header of a compile (git's,
            Finder's, and the test framework's folders).
    """
    _compile_includes(
        name = name,
        hdrs = native.glob(
            [_DUCKDB + folder + "/**/*." + kind for folder in ["src/include", "third_party"] for kind in _HEADER_KINDS],
            # Not every kind is in each folder.
            allow_empty = True,
            exclude = exclude,
        ),
        folders = _INCLUDE_FOLDERS + sq_by_place(
            "jemalloc's include folder",
            macos_arm64 = [],
            linux_x86_64 = ["third_party/jemalloc/include"],
            linux_aarch64 = ["third_party/jemalloc/include"],
            windows_x86_64 = [],
            windows_aarch64 = [],
        ),
        root = _INCLUDE_ROOT,
    )

# The pins as DuckDB's CMakeLists.txt reads its version: the tag and the
# commit are read, and refused, by SQ_DUCKDB_PINS, as the build identity
# reads them; the commit is also refused, as DuckDB's CMakeLists.txt refuses
# it, when it is not 10 to 64 hexadecimal digits. It sets source_id, the
# commit's first ten characters in lower case (GIT_COMMIT_HASH), and
# normalized, DUCKDB_NORMALIZED_VERSION: the tag, or source_id for a
# -dev<N> tag. Needs `pins` set.
_PINNED = SQ_DUCKDB_PINS + r"""
case "$commit" in
  *[!0-9a-fA-F]*)
    echo "SQ_DUCKDB_COMMIT \"$commit\" is not a commit's hexadecimal digits." >&2
    echo "Fix: give the commit DuckDB's submodule is checked out at" >&2
    exit 1
    ;;
esac
if [ ${#commit} -lt 10 ] || [ ${#commit} -gt 64 ]; then
  echo "SQ_DUCKDB_COMMIT \"$commit\" has ${#commit} digits, not 10 to 64." >&2
  echo "Fix: give the commit DuckDB's submodule is checked out at" >&2
  exit 1
fi
source_id=$(printf '%s' "$commit" | cut -c1-10 | tr 'ABCDEF' 'abcdef')
normalized=$tag
case "$tag" in
  *-dev[0-9]*)
    if [ -z "$(printf '%s' "${tag##*-dev}" | tr -d '0123456789')" ]; then
      normalized=$source_id
    fi
    ;;
esac
"""

# $1 pins.cmake, $2 the header: _VERSION_DEFINES, the commit's and the tag's.
_VERSION = r"""
set -eu
pins=$1 out=$2
""" + _PINNED + r"""
printf '#define """ + _VERSION_DEFINES[0] + r""" "%s"\n#define """ + _VERSION_DEFINES[1] + r""" "%s"\n' "$source_id" "$tag" > "$out"
"""

def _version_impl(ctx):
    out = ctx.actions.declare_file("sq_duckdb_version.hpp")
    ctx.actions.run_shell(
        outputs = [out],
        inputs = [ctx.file._pins],
        command = _VERSION,
        arguments = [ctx.file._pins.path, out.path],
        mnemonic = "SqDuckdbVersion",
        progress_message = "Writing DuckDB's version definitions %{output}",
    )
    return [DefaultInfo(files = depset([out]))]

_version = rule(
    implementation = _version_impl,
    doc = "`sq_duckdb_version.hpp`: DUCKDB_SOURCE_ID and DUCKDB_VERSION, from the pins.",
    attrs = {
        "_pins": attr.label(
            allow_single_file = True,
            default = Label("//engine:cmake/pins.cmake"),
        ),
    },
)

def sq_duckdb_version(name):
    """`sq_duckdb_version.hpp`, the version group's definitions, read from the pins.

    Args:
        name: The target's name.
    """
    _version(name = name)

# $1 pins.cmake, $2 the output, $3 the extension, $4 DuckDB's describe
# template, or nothing for the EXT_VERSION_<NAME> header. Both carry the
# normalized version, as DuckDB's CMake gives an in-tree extension
# (register_extension's EXTENSION_VERSION, duckdb_add_extension_describe's
# API_VERSION).
_EXTENSION_VERSION = r"""
set -eu
pins=$1 out=$2 extension=$3 template=${4:-}
""" + _PINNED + r"""
if [ -z "$template" ]; then
  upper=$(printf '%s' "$extension" | tr 'abcdefghijklmnopqrstuvwxyz' 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')
  printf '#define EXT_VERSION_%s "%s"\n' "$upper" "$normalized" > "$out"
else
  sed -e "s|@NAME@|$extension|g" \
      -e "s|@ENTRY_DECLARATION@|void ${extension}_duckdb_cpp_init(void *loader);|" \
      -e "s|@ENTRY_FIELD@|entry_cpp|" \
      -e "s|@ENTRY_NAME@|${extension}_duckdb_cpp_init|" \
      -e "s|@EXTENSION_VERSION@|\"$normalized\"|" \
      -e "s|@API_VERSION@|\"$normalized\"|" \
      "$template" > "$out"
fi
"""

# An extension's name is part of C identifiers and of its definition's.
_EXTENSION_NAME = "abcdefghijklmnopqrstuvwxyz0123456789_"

def _extension_version_impl(ctx):
    extension = ctx.attr.extension
    if not extension or extension[0].isdigit() or [c for c in extension.elems() if c not in _EXTENSION_NAME]:
        fail("{}: \"{}\" is no extension name a C identifier holds.\nFix: lower-case letters, digits and underscores, not starting with a digit".format(ctx.label, extension))
    template = ctx.file.template
    out = ctx.actions.declare_file(ctx.label.name + (".c" if template else ".hpp"))
    ctx.actions.run_shell(
        outputs = [out],
        inputs = [ctx.file._pins] + ([template] if template else []),
        command = _EXTENSION_VERSION,
        arguments = [ctx.file._pins.path, out.path, extension] + ([template.path] if template else []),
        mnemonic = "SqDuckdbExtensionVersion",
        progress_message = "Writing the %s extension's version %%{output}" % extension,
    )
    return [DefaultInfo(files = depset([out]))]

_extension_version = rule(
    implementation = _extension_version_impl,
    doc = "`<name>.hpp`, an extension's EXT_VERSION_<NAME> definition, or with `template` `<name>.c`, its describe file: DuckDB's normalized version, from the pins.",
    attrs = {
        "extension": attr.string(
            doc = "The extension's name.",
            mandatory = True,
        ),
        "template": attr.label(
            doc = "DuckDB's extension_describe.c.in, for the describe file; none, the header.",
            allow_single_file = True,
        ),
        "_pins": attr.label(
            allow_single_file = True,
            default = Label("//engine:cmake/pins.cmake"),
        ),
    },
)

# DuckDB's four built-in extensions, as duckdb-python's
# cmake/duckdb_loader.cmake lists them, each from its CMakeLists.txt
# (extension/<name>/): its version source (set_extension_version_sources,
# the one source CMake gives EXT_VERSION_<NAME>), its include folders
# (include_directories, under extension/<name>/ or DuckDB's), whether its
# subfolders are unity groups (add_library_unity) or compiled by the
# archive itself (json's json_functions is a unity group no archive takes:
# libjson_extension.a compiles each of its sources itself), its warnings off
# (NO_WARNINGS), headers of its own beyond DuckDB's kinds, its third-party
# sources (parquet's, listed as its
# CMakeLists.txt lists them: snappy-stubs-internal.cc is not among them) and
# the libraries it links beside DuckDB (target_link_libraries).
_EXTENSIONS = {
    "core_functions": struct(
        version = "core_functions_extension.cpp",
        folders = ["extension/core_functions/include"],
        unity = True,
        quiet = False,
        third_party = [],
        headers = [],
        links = [],
    ),
    "icu": struct(
        version = "icu_extension.cpp",
        # Its CMakeLists.txt names zstd's include folder too, under the
        # project's own folder (CMAKE_SOURCE_DIR): DuckDB's step's, where no
        # such folder is; DuckDB's own is among every compile's.
        folders = [
            "extension/icu/include",
            "extension/icu/collation/include",
            "extension/icu/datetime/include",
        ],
        unity = False,
        quiet = True,
        third_party = [],
        headers = [],
        # zstd's own library beside the core, as icu's CMakeLists.txt links
        # duckdb_zstd: harmless though the core's archive holds zstd's
        # objects too, since neither archive is kept whole (no alwayslink):
        # the link takes a member only for a symbol still undefined, so each
        # object of zstd's is taken once, from whichever archive comes first.
        links = [":duckdb_zstd"],
    ),
    "json": struct(
        version = "json_extension.cpp",
        folders = ["extension/json/include"],
        unity = False,
        quiet = False,
        third_party = [],
        headers = [],
        links = [],
    ),
    "parquet": struct(
        version = "parquet_extension.cpp",
        folders = [
            "extension/parquet/include",
            "third_party/lz4",
            "third_party/parquet",
            "third_party/thrift",
            "third_party/snappy",
            "third_party/brotli/include",
        ],
        unity = True,
        quiet = False,
        third_party = [
            "parquet/parquet_types.cpp",
            "thrift/thrift/protocol/TProtocol.cpp",
            "thrift/thrift/transport/TTransportException.cpp",
            "thrift/thrift/transport/TBufferTransports.cpp",
            "snappy/snappy.cc",
            "snappy/snappy-sinksource.cc",
            "lz4/lz4.cpp",
            "brotli/enc/dictionary_hash.cpp",
            "brotli/enc/backward_references_hq.cpp",
            "brotli/enc/histogram.cpp",
            "brotli/enc/memory.cpp",
            "brotli/enc/entropy_encode.cpp",
            "brotli/enc/compound_dictionary.cpp",
            "brotli/enc/compress_fragment_two_pass.cpp",
            "brotli/enc/block_splitter.cpp",
            "brotli/enc/command.cpp",
            "brotli/enc/encode.cpp",
            "brotli/enc/encoder_dict.cpp",
            "brotli/enc/cluster.cpp",
            "brotli/enc/backward_references.cpp",
            "brotli/enc/utf8_util.cpp",
            "brotli/enc/compress_fragment.cpp",
            "brotli/enc/fast_log.cpp",
            "brotli/enc/brotli_bit_stream.cpp",
            "brotli/enc/bit_cost.cpp",
            "brotli/enc/static_dict.cpp",
            "brotli/enc/literal_cost.cpp",
            "brotli/enc/metablock.cpp",
            "brotli/common/dictionary.cpp",
            "brotli/common/constants.cpp",
            "brotli/common/transform.cpp",
            "brotli/common/platform.cpp",
            "brotli/common/shared_dictionary.cpp",
            "brotli/common/context.cpp",
            "brotli/dec/state.cpp",
            "brotli/dec/decode.cpp",
            "brotli/dec/huffman.cpp",
            "brotli/dec/bit_reader.cpp",
        ],
        # thrift's template definitions, which its headers include: of a
        # kind no other compile of DuckDB's reads.
        headers = ["third_party/thrift/**/*.tcc"],
        links = [],
    ),
}

def _extension(name, entry, core, includes, exclude):
    """One extension's archive, `<name>`, and what it is made of.

    Args:
        name: The extension's name, its archive's target.
        entry: Its _EXTENSIONS entry.
        core: The duckdb_core target, which it links after it.
        includes: The sq_duckdb_compile_includes target of DuckDB's include folders.
        exclude: Patterns of files that are no source or header.
    """
    root = _DUCKDB + "extension/" + name + "/"
    sources = native.glob([root + "**/*.cpp"], exclude = exclude)
    native.filegroup(
        name = name + "_sources",
        srcs = sources,
    )
    native.filegroup(
        name = name + "_third_party_sources",
        srcs = [_DUCKDB + "third_party/" + s for s in entry.third_party],
    )
    _compile_includes(
        name = name + "_includes",
        hdrs = native.glob(
            [root + "**/*." + kind for kind in _HEADER_KINDS] + [_DUCKDB + h for h in entry.headers],
            allow_empty = True,
            exclude = exclude,
        ),
        folders = entry.folders,
        root = _INCLUDE_ROOT,
    )
    _extension_version(
        name = name + "_ext_version",
        extension = name,
    )
    _extension_version(
        name = name + "_describe",
        extension = name,
        template = ":" + _DUCKDB + "extension/loader/extension_describe.c.in",
    )

    by_folder = {}
    for source in sources:
        relative = source.removeprefix(_DUCKDB)
        by_folder.setdefault(paths.dirname(relative), []).append(paths.basename(relative))
    top = "extension/" + name
    if entry.version not in by_folder.get(top, []):
        fail("sq_duckdb_extensions: {} has no {}, the source its CMakeLists.txt gives EXT_VERSION_{}.\nFix: read set_extension_version_sources in extension/{}/CMakeLists.txt at this DuckDB".format(top, entry.version, name.upper(), name))
    groups = []
    units = []
    stems = {}
    for folder in sorted(by_folder):
        names = sorted(by_folder[folder])
        srcs = [_DUCKDB + folder + "/" + n for n in names]
        if entry.unity and folder != top:
            target = "{}_group_{}".format(name, folder.removeprefix(top + "/").replace("/", "_"))
            sq_duckdb_unity(
                name = target,
                srcs = srcs,
                group = "duckdb_" + folder.removeprefix("extension/").replace("/", "_"),
                include_root = _INCLUDE_ROOT,
            )
            groups.append(":" + target)
            continue
        for source in srcs:
            unit = paths.basename(source).removesuffix(".cpp")
            if unit in stems:
                fail("sq_duckdb_extensions: {} is the stem of sources in {} and {}, both compiled by {}'s archive.\nFix: name its one-source units by folder too in engine/bazel/third_party/duckdb_targets.bzl".format(unit, stems[unit], folder, name))
            stems[unit] = folder
            sq_duckdb_unity(
                name = "{}_file_{}".format(name, unit),
                srcs = [source],
                group = unit,
                include_root = _INCLUDE_ROOT,
                preamble = [":{}_ext_version".format(name)] if folder == top and paths.basename(source) == entry.version else [],
            )
            units.append(":{}_file_{}".format(name, unit))
    if entry.unity and not groups:
        fail("sq_duckdb_extensions: {} has no unity group, and its CMakeLists.txt makes its subfolders ones.\nFix: read extension/{}/CMakeLists.txt at this DuckDB".format(top, name))

    sq_duckdb_groups(
        name = name + "_groups",
        groups = groups,
        per_file = units,
    )

    compatible = sq_with_the_step("DuckDB's " + name + " extension", on_windows = True)
    quiet = SQ_DUCKDB_NO_WARNINGS if entry.quiet else []
    implementation = [includes, ":" + name + "_includes"]

    # The parts compiled with other flags than the archive's own sources,
    # whose objects the archive takes (cc_library's srcs take objects), so
    # each extension is one archive, as CMake's: its unity groups (OBJECT
    # libraries: no visibility preset, /bigobj) and its describe file (C).
    objects = []
    if groups:
        cc_library(
            name = name + "_unity",
            srcs = groups,
            copts = SQ_DUCKDB_COPTS,
            local_defines = SQ_DUCKDB_EXTENSION_DEFINES,
            implementation_deps = groups + implementation,
            tags = ["manual"],
            target_compatible_with = compatible,
        )
        objects.append(name + "_unity")
    cc_library(
        name = name + "_describe_objects",
        srcs = [":" + name + "_describe"],
        copts = SQ_DUCKDB_DESCRIBE_COPTS + quiet,
        local_defines = SQ_DUCKDB_C_DEFINES,
        implementation_deps = implementation,
        tags = ["manual"],
        target_compatible_with = compatible,
    )
    objects.append(name + "_describe_objects")
    for library in objects:
        native.filegroup(
            name = library + "_compiled",
            srcs = [":" + library],
            output_group = "compilation_outputs",
            tags = ["manual"],
        )

    cc_library(
        name = name,
        srcs = units + [":" + name + "_third_party_sources"] + [":{}_compiled".format(o) for o in objects],
        copts = SQ_DUCKDB_EXTENSION_COPTS + quiet,
        local_defines = SQ_DUCKDB_EXTENSION_DEFINES,
        implementation_deps = units + implementation,
        # Built in release (and sanitize) alone, through a transition.
        tags = ["manual"],
        target_compatible_with = compatible,
        deps = entry.links + [core],
    )

def sq_duckdb_extensions(core, includes, exclude):
    """DuckDB's four built-in extensions, and src/'s two archives beside them.

    Each extension `<name>` (core_functions, icu, json, parquet) is one
    archive, as CMake's lib<name>_extension.a: its sources found by pattern
    under extension/<name>/, each folder either one unity group
    (add_library_unity) or compiled a source a unit, as its CMakeLists.txt
    compiles it, its version source through a wrapper that includes
    `<name>_ext_version.hpp` (EXT_VERSION_<NAME>, from the pins) first, its
    third-party sources by list, and its describe file `<name>_describe.c`,
    DuckDB's template filled from the pins. Beside each: `<name>_sources`,
    `<name>_groups` (for their test) and `<name>_unity`, the groups' library.
    `httplib` and `loadable_extensions` are src/'s own archives
    (duckdb_httplib, duckdb_loadable_extensions), the sources sq_duckdb_core
    leaves out, with src/'s flags. Each links `core` after it.

    Args:
        core: The duckdb_core target.
        includes: The sq_duckdb_compile_includes target of DuckDB's include folders.
        exclude: Patterns of files that are no source or header.
    """
    for name, entry in _EXTENSIONS.items():
        _extension(name, entry, core, includes, exclude)
    for name, folder in [("httplib", "src/main/http"), ("loadable_extensions", "src/main/extension")]:
        native.filegroup(
            name = name + "_sources",
            srcs = [_DUCKDB + folder + "/" + s for s in _SPLIT[folder]],
        )
        cc_library(
            name = name,
            srcs = [":" + name + "_sources"],
            copts = SQ_DUCKDB_COPTS,
            local_defines = SQ_DUCKDB_DEFINES,
            implementation_deps = [includes],
            tags = ["manual"],
            target_compatible_with = sq_with_the_step("DuckDB's " + name, on_windows = True),
            deps = [core],
        )

# duckdb-python's own include folder, and the seven of DuckDB's its objects
# are given (cmake/duckdb_loader.cmake), each plain (-I), as its CMake gives
# them.
_PYTHON_DUCKDB_FOLDERS = [
    "src/include",
    "third_party",
    "third_party/re2",
    "third_party/fast_float",
    "third_party/utf8proc/include",
    "third_party/libpg_query/include",
    "third_party/fmt/include",
]

# The folder of duckdb-python's objects that takes numpy's headers.
_NUMPY = "src/numpy/"

def sq_duckdb_python(name, nanobind, core, exclude):
    """duckdb-python's binding objects, `name`, and nanobind's static library, `nanobind`.

    Args:
        name: The objects' library.
        nanobind: nanobind's library.
        core: The duckdb_core target, which the objects link after them.
        exclude: Patterns of files that are no source or header.
    """
    compatible = sq_with_the_step("duckdb-python's objects", on_windows = True)
    python_headers = Label("//engine/bazel/python:headers")

    _compile_includes(
        name = nanobind + "_python_includes",
        hdrs = native.glob(["src/include/**/*.hpp"], exclude = exclude) + native.glob(
            [_DUCKDB + folder + "/**/*." + kind for folder in _PYTHON_DUCKDB_FOLDERS for kind in _HEADER_KINDS],
            allow_empty = True,
            exclude = exclude + [
                _DUCKDB + "third_party/catch/**",
                _DUCKDB + "third_party/imdb/**",
            ],
        ),
        folders = ["src/include"] + ["external/duckdb/" + folder for folder in _PYTHON_DUCKDB_FOLDERS],
        root = "",
    )
    cc_library(
        name = nanobind,
        srcs = [Label("//engine/bazel/python:nanobind_build_sources")],
        copts = SQ_DUCKDB_NANOBIND_COPTS,
        local_defines = SQ_DUCKDB_NANOBIND_DEFINES,
        implementation_deps = [
            python_headers,
            Label("//engine/bazel/python:nanobind_build_headers"),
        ],
        # Built in release (and sanitize) alone, through a transition.
        tags = ["manual"],
        target_compatible_with = compatible,
    )

    sources = native.glob(["src/**/*.cpp"], exclude = exclude)

    # Every source of the objects, for the check of DuckDB's lists
    # (sq_duckdb_lists).
    native.filegroup(
        name = name + "_sources",
        srcs = sources,
    )
    numpy = [s for s in sources if s.startswith(_NUMPY)]
    if not numpy:
        fail("sq_duckdb_python: duckdb-python has no source under {}, whose objects take numpy's headers.\nFix: read src/numpy/CMakeLists.txt at this duckdb-python".format(_NUMPY))
    implementation = [
        ":" + nanobind + "_python_includes",
        python_headers,
        Label("//engine/bazel/python:nanobind_plain_headers"),
    ]
    cc_library(
        name = name + "_numpy",
        srcs = numpy,
        copts = SQ_DUCKDB_PYTHON_COPTS,
        local_defines = SQ_DUCKDB_PYTHON_DEFINES,
        implementation_deps = [Label("//engine/bazel/python:numpy_headers")] + implementation,
        tags = ["manual"],
        target_compatible_with = compatible,
    )
    native.filegroup(
        name = name + "_numpy_compiled",
        srcs = [":" + name + "_numpy"],
        output_group = "compilation_outputs",
        tags = ["manual"],
    )
    cc_library(
        name = name,
        srcs = [s for s in sources if not s.startswith(_NUMPY)] + [":" + name + "_numpy_compiled"],
        copts = SQ_DUCKDB_PYTHON_COPTS,
        local_defines = SQ_DUCKDB_PYTHON_DEFINES,
        implementation_deps = implementation,
        tags = ["manual"],
        target_compatible_with = compatible,
        deps = [
            core,
            ":" + nanobind,
        ],
        # Nothing calls into them by name: a plain archive would give the
        # link none of them.
        alwayslink = True,
    )

# DuckDB's test runner's folders, as its CMake gives them: the source folder
# (DUCKDB_ROOT_DIRECTORY), the default of --test-dir, which the SQL tests
# always give (engine/bazel/sql_test.sh), and the build folder
# (DUCKDB_BUILD_DIRECTORY), where a test's {BUILD_DIRECTORY} and the local
# extension repository of autoloading lie, which no SQL test of sqlearn's
# uses. Each the folder the runner works in, ".", relative, never a
# checkout's path, so the runner's objects are the same in every checkout
# and Bazel's caches serve them all. Each a C string: its quotes escaped, as
# Bazel splits a definition as the shell does.
_ROOT_DIRECTORY = "DUCKDB_ROOT_DIRECTORY=\\\".\\\""
_BUILD_DIRECTORY = "DUCKDB_BUILD_DIRECTORY=\\\".\\\""

# The include folders test/CMakeLists.txt gives every compile of its tree,
# after DuckDB's own: Catch's, SQLite's (a folder DuckDB 2.0.1 no longer
# has, given as CMake gives it), the tests' own headers and debug_fs's.
_RUNNER_FOLDERS = [
    "third_party/catch",
    "third_party/sqlite/include",
    "test/include",
    "test/extension/debug_fs/include",
]

def sq_duckdb_runner(core, includes, exclude):
    """DuckDB's SQL test runner, `runner_objects`, and its test helpers, `test_helpers`.

    Args:
        core: The duckdb_core target, which both link after them.
        includes: The sq_duckdb_compile_includes target of DuckDB's include folders.
        exclude: Patterns of files that are no source or header.
    """
    compatible = sq_with_the_step("DuckDB's test runner", on_windows = True) + SQ_NOT_ON_WINDOWS
    test = _DUCKDB + "test/"
    _compile_includes(
        name = "runner_includes",
        # The folders' headers, and test/sqlite's and test/'s own, which
        # their sources include by their own folder ("result_helper.hpp",
        # "sqlite/catch_test_reporter.hpp").
        hdrs = native.glob(
            [_DUCKDB + "third_party/catch/**/*.hpp"] + [
                test + folder + "/**/*." + kind
                for folder in ["include", "extension/debug_fs/include", "sqlite"]
                for kind in _HEADER_KINDS
            ],
            allow_empty = True,
            exclude = exclude,
        ),
        folders = _RUNNER_FOLDERS,
        root = _INCLUDE_ROOT,
    )

    # unittest's own: tools/cpp, which the C++ API's library it links
    # (duckdb_cpp_api) gives it, as CMake gives it.
    _compile_includes(
        name = "unittest_includes",
        hdrs = native.glob([_DUCKDB + "tools/cpp/*.hpp"], exclude = exclude),
        folders = ["tools/cpp"],
        root = _INCLUDE_ROOT,
    )
    implementation = [includes, ":runner_includes"]

    # test/helpers' extension_test_paths.cpp, its template filled as CMake
    # fills it when no extension is loaded with LOAD_TESTS: no folder.
    expand_template(
        name = "extension_test_paths",
        out = "sq_runner/extension_test_paths.cpp",
        substitutions = {"@EXT_TEST_PATH_INITIALIZER@": ""},
        tags = ["manual"],
        template = test + "helpers/extension_test_paths.cpp.in",
    )

    # The runner's sources compiled a source a unit, each part's, by name:
    # its parts take them, and so does the check of DuckDB's lists
    # (sq_duckdb_lists).
    for part, pattern in [
        ("test_helpers", "helpers/*.cpp"),
        ("runner_debug_fs", "extension/debug_fs/*.cpp"),
        ("runner_unittest", "unittest.cpp"),
    ]:
        native.filegroup(
            name = part + "_sources",
            srcs = sorted(native.glob([test + pattern], exclude = exclude)),
        )
    cc_library(
        name = "test_helpers",
        srcs = [":test_helpers_sources", ":extension_test_paths"],
        copts = SQ_DUCKDB_RUNNER_COPTS,
        local_defines = SQ_DUCKDB_RUNNER_DEFINES + [_ROOT_DIRECTORY, _BUILD_DIRECTORY],
        implementation_deps = implementation,
        # Built in release (and sanitize) alone, through a transition.
        tags = ["manual"],
        target_compatible_with = compatible,
        deps = [core],
    )

    sq_duckdb_unity(
        name = "runner_sqlite_group",
        srcs = sorted(native.glob([test + "sqlite/*.cpp"], exclude = exclude)),
        group = "test_sqlite",
        include_root = _INCLUDE_ROOT,
    )

    # The parts of runner_objects compiled with other definitions than
    # unittest.cpp, whose objects the archive takes, so the runner is one
    # archive, as the CMake step's was: test/sqlite's group (its folder's
    # two directories) and debug_fs (test/extension's build directory).
    parts = {
        "runner_sqlite": struct(
            srcs = [":runner_sqlite_group"],
            deps = [":runner_sqlite_group"],
            defines = [_ROOT_DIRECTORY, _BUILD_DIRECTORY],
        ),
        "runner_debug_fs": struct(
            srcs = [":runner_debug_fs_sources"],
            deps = [],
            defines = [_BUILD_DIRECTORY],
        ),
    }
    for part, entry in parts.items():
        cc_library(
            name = part,
            srcs = entry.srcs,
            copts = SQ_DUCKDB_RUNNER_COPTS,
            local_defines = SQ_DUCKDB_RUNNER_DEFINES + entry.defines,
            implementation_deps = entry.deps + implementation,
            tags = ["manual"],
            target_compatible_with = compatible,
        )
        native.filegroup(
            name = part + "_compiled",
            srcs = [":" + part],
            output_group = "compilation_outputs",
            tags = ["manual"],
        )

    cc_library(
        name = "runner_objects",
        srcs = [":runner_unittest_sources"] + [":{}_compiled".format(part) for part in parts],
        copts = SQ_DUCKDB_UNITTEST_COPTS,
        # unittest's: its root folder, and its stack traces on a fatal
        # signal, which test/CMakeLists.txt gives on Linux (but musl's) and
        # macOS, every place the runner is built.
        local_defines = SQ_DUCKDB_RUNNER_DEFINES + [
            _ROOT_DIRECTORY,
            "DUCKDB_UNITTEST_CRASH_STACKTRACE",
        ],
        implementation_deps = implementation + [":unittest_includes"],
        tags = ["manual"],
        target_compatible_with = compatible,
        deps = [
            ":test_helpers",
            core,
        ],
        # Nothing calls into them by name: a plain archive would give the
        # link none of them.
        alwayslink = True,
    )

def _relative(file):
    """Return a file's path in duckdb-python's repository, less DuckDB's folder for DuckDB's own."""
    path = file.short_path
    if path.startswith("../"):
        path = path.split("/", 2)[2]
    return path.removeprefix(_DUCKDB)

def _lists_impl(ctx):
    lists = {}

    def add(key, paths):
        lists.setdefault(key, [])
        lists[key] += paths

    def unit_of(info, kind):
        sources = [_relative(source) for source in info.sources]
        folder = paths.dirname(sources[0])
        add("{}:{}".format(kind, folder), sources)
        if kind == "unity":
            lists["name:" + folder] = [info.group]

    for target in ctx.attr.groups:
        if SqDuckdbGroupsInfo in target:
            for info in target[SqDuckdbGroupsInfo].groups:
                unit_of(info, "unity")
            for info in target[SqDuckdbGroupsInfo].per_file:
                for source in info.sources:
                    add("file:" + paths.dirname(_relative(source)), [_relative(source)])
        else:
            unit_of(target[SqDuckdbUnityInfo], "unity")
    for target, key in ctx.attr.files.items():
        for file in target[DefaultInfo].files.to_list():
            path = _relative(file)
            if key in ["file", "python"]:
                add("{}:{}".format(key, paths.dirname(path)), [path])
            else:
                add(key, [path])
    for key, values in ctx.attr.values.items():
        add(key, values)

    out = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.write(out, json.encode_indent(lists, indent = "  ") + "\n")
    return [DefaultInfo(files = depset([out]))]

_lists = rule(
    implementation = _lists_impl,
    doc = "`<name>.json`: what DuckDB's targets are built from, a list of paths or names a key.",
    attrs = {
        "files": attr.label_keyed_string_dict(
            doc = "Filegroups of sources and their key: `file` and `python` by folder, any other as given.",
            allow_files = True,
        ),
        "groups": attr.label_list(
            doc = "sq_duckdb_groups and sq_duckdb_unity targets: `unity:<folder>`, `name:<folder>` and `file:<folder>`.",
            providers = [[SqDuckdbGroupsInfo], [SqDuckdbUnityInfo]],
        ),
        "values": attr.string_list_dict(
            doc = "Keys whose lists are names or paths given as they are.",
        ),
    },
)

def sq_duckdb_lists(name, visibility = None):
    """`<name>.json`: what DuckDB's targets build it from, for the check of its lists at a version bump.

    Its keys, each a list (validation/_duckdb_lists.py reads them):
    `unity:<folder>` a unity group's sources and `name:<folder>` its name;
    `file:<folder>` the sources compiled a source a unit; `chosen:<folder>`
    the sources a place chooses (the allocator's, all places');
    `archive:<name>` src/'s archives of their own; `third_party:<library>`;
    `extension:<name>` an extension's third-party sources; `extensions`;
    `python:<folder>` duckdb-python's objects; `define:<folder>` the
    definitions a folder of src/ adds (`define:src`, src/'s own); and
    `architecture:<place>`, DuckDB's architecture flags there. Paths are
    DuckDB's, from its root, but duckdb-python's, from its own.

    Args:
        name: The target's name.
        visibility: Who may read it.
    """
    repository = "@duckdb_python//:"
    files = {
        repository + "duckdb_{}_sources".format(library): "third_party:" + library
        for library in list(_THIRD_PARTY) + ["jemalloc"]
    }
    files.update({
        repository + "{}_third_party_sources".format(extension): "extension:" + extension
        for extension in _EXTENSIONS
    })
    files.update({
        repository + "{}_sources".format(archive): "archive:" + archive
        for archive in ["httplib", "loadable_extensions"]
    })
    files.update({
        repository + part + "_sources": "file"
        for part in ["test_helpers", "runner_debug_fs", "runner_unittest"]
    })
    files[repository + "duckdb_python_objects_sources"] = "python"
    values = {
        "chosen:" + _ALLOCATOR: [_ALLOCATOR + "/" + s for s in [_JEMALLOC_ALLOCATOR, _STANDARD_ALLOCATOR]],
        "define:" + _VERSION_GROUP: _VERSION_DEFINES,
        "define:src": SQ_DUCKDB_SRC_DEFINES,
        "define:third_party/re2": SQ_DUCKDB_RE2_OWN_DEFINES[""],
        "define:third_party/re2 if WIN32": SQ_DUCKDB_RE2_OWN_DEFINES["WIN32"],
        "extensions": list(_EXTENSIONS),
    }
    for folder, defines in _DEFINES.items():
        values["define:" + folder] = list(defines)
    for place, flags in SQ_DUCKDB_ARCHITECTURE.items():
        values["architecture:" + place] = flags
    _lists(
        name = name,
        files = files,
        groups = [repository + "duckdb_core_groups", repository + "runner_sqlite_group"] + [
            repository + extension + "_groups"
            for extension in _EXTENSIONS
        ],
        values = values,
        visibility = visibility,
    )
