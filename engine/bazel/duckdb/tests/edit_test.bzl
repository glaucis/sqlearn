"""sq_unrelated_edit_test: an analysis test that an edit outside DuckDB
rebuilds nothing of it (review focus 1 of part 5 of the build loop): no
compile of DuckDB's, of duckdb-python's or of nanobind's, as Bazel builds
them in @duckdb_python (engine/bazel/third_party/duckdb_targets.bzl), takes
among its inputs or on its command line what DuckDB's CMake step took and
DuckDB's own build does not need.

- The pins, engine/cmake/pins.cmake: the versions reach DuckDB through
  actions that read the pins and write headers byte-identical after a
  comment edit (sq_duckdb_version, sq_duckdb_ext_version), so a compile
  names the header, never the pins.
- sqlearn's own flags, engine/bazel/flags.bzl's families other than
  `SQ_DUCKDB_*`: a flag a compile of ours alone carries (OWN_FLAGS, below)
  on a DuckDB compile would mean that a change to our flags recompiles
  DuckDB. A comment in flags.bzl reaches no action at all: Bazel keys an
  action on its command line, not on the file it was written in.
- The Python packages: no Python source (`.py`, `.pyi`) is an input, nor
  any file of sqlearn's own packages under src/, nor of a package of
  @sqlearn_pypi but nanobind's, whose sources duckdb-python's binding
  compiles, and numpy's C headers, which duckdb-python's src/numpy objects
  alone read (`<name>_numpy`), as CMake's src/numpy took them. A numpy bump
  recompiles those seven objects, rightly; Python's own headers are the
  binding's to read.

It reads every action under the target under test along the C++ libraries'
`deps` and `implementation_deps`, `srcs` and a unity group's `preamble`,
across their transitions. A compile's inputs are those Bazel gives it at
analysis (its source, a unity wrapper, additional inputs; on Windows every
header) and the headers its own and its libraries' compilation contexts
declare, which Clang's input discovery adds only when the action runs on
macOS and Linux. It fails naming each compile and what it took, and if it
finds no DuckDB compile at all (an archive handed over whole would hide
every input).
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

# The attributes along which the compiles are gathered: those of
# action_lines.bzl, which reads the same programs.
_ALONG = [
    "deps",
    "implementation_deps",
    "srcs",
    "preamble",
]

# Flags of sqlearn's own families in flags.bzl that no DuckDB compile carries:
# our language, our warnings, our floating point and our hardening, on
# Clang and on MSVC. DuckDB's flags that ours share (-O3, -DNDEBUG,
# -fPIC, -fvisibility=hidden, -ffunction-sections, the sanitized DuckDB's
# -fsanitize=address,undefined) are left out: they are its own too.
OWN_FLAGS = [
    "-std=c++23",
    "-Werror",
    "-Wall",
    "-Wextra",
    "-Wconversion",
    "-Wunsafe-buffer-usage",
    "-ffp-contract=off",
    "-D_FORTIFY_SOURCE=3",
    "-fstack-protector-strong",
    "-mbranch-protection=standard",
    "-fstack-clash-protection",
    "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE",
    "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST",
    "-D_GLIBCXX_ASSERTIONS",
    "-std:c++23",
    "/fp:precise",
    "/guard:cf",
    "/D_MSVC_STL_HARDENING=1",
]

_CompilesInfo = provider(
    doc = "DuckDB's compiles under a target, and what each took that it must not.",
    fields = {
        "compiles": "A depset of DuckDB's compiles, one entry an action: its owner and its first output.",
        "faults": "A depset of lines, one a fault: the compile's owner and what it took.",
    },
)

def _of_duckdb(label):
    """Whether a target is one of @duckdb_python's, DuckDB's code Bazel builds."""
    return label.repo_name.endswith("duckdb_python")

def _input_fault(file, owner):
    """Return why a compile of `owner` may not read `file`, or None."""
    if file.basename == "pins.cmake":
        return "the pins (engine/cmake/pins.cmake)"
    if file.extension in ("py", "pyi"):
        return "a Python source"
    repo = file.owner.repo_name if file.owner else ""
    if "pypi" in repo and "nanobind" not in repo:
        if "numpy" in repo and "/_core/include/" in file.short_path and owner.name.endswith("_numpy"):
            return None
        return "a file of a Python package of @sqlearn_pypi other than nanobind's (and numpy's C headers, which duckdb-python's src/numpy objects alone read)"
    if file.is_source and repo == "" and file.short_path.startswith("src/"):
        return "sqlearn's own Python packages (src/)"
    return None

def _headers(attr):
    """Return the depsets of headers the C++ libraries in `attr` give a compile."""
    return [
        dep[CcInfo].compilation_context.headers
        for dep in attr or []
        if type(dep) == "Target" and CcInfo in dep
    ]

def _aspect_impl(target, ctx):
    compiles = []
    faults = []
    if _of_duckdb(target.label):
        # What a compile may read: the inputs Bazel gives it at analysis
        # (its source, a unity group's wrapper, additional inputs; on
        # Windows every header too), and the headers its own and its
        # libraries' compilation contexts declare, which Clang's input
        # discovery adds only when the action runs.
        declared = depset(transitive = _headers(getattr(ctx.rule.attr, "deps", None)) +
                                       _headers(getattr(ctx.rule.attr, "implementation_deps", None)) +
                                       ([target[CcInfo].compilation_context.headers] if CcInfo in target else []))
        for action in target.actions:
            if action.mnemonic != "CppCompile":
                continue
            compiles.append("{} {}".format(target.label, action.outputs.to_list()[0].short_path))
            for file in depset(transitive = [action.inputs, declared]).to_list():
                why = _input_fault(file, target.label)
                if why:
                    faults.append("{} compiles with {} among its inputs: {}".format(target.label, file.short_path, why))
            for flag in action.argv:
                if flag in OWN_FLAGS:
                    faults.append("{} compiles with {}, a flag of sqlearn's own (engine/bazel/flags.bzl)".format(target.label, flag))
    under = [
        dep[_CompilesInfo]
        for attribute in _ALONG
        for dep in getattr(ctx.rule.attr, attribute, None) or []
        if type(dep) == "Target" and _CompilesInfo in dep
    ]
    return [_CompilesInfo(
        compiles = depset(compiles, transitive = [info.compiles for info in under]),
        faults = depset(faults, transitive = [info.faults for info in under]),
    )]

_compiles_aspect = aspect(
    implementation = _aspect_impl,
    attr_aspects = _ALONG,
)

def _impl(ctx):
    env = analysistest.begin(ctx)
    target = analysistest.target_under_test(env)
    info = target[_CompilesInfo]
    compiles = info.compiles.to_list()
    if not compiles:
        analysistest.fail(env, "{} reaches no compile of @duckdb_python: its DuckDB is an archive handed over whole, whose inputs this test cannot read.\nFix: name the targets of engine/bazel/duckdb/BUILD.bazel that forward the libraries @duckdb_python builds".format(target.label))
    for fault in info.faults.to_list():
        analysistest.fail(env, fault + "\nFix: an edit there would recompile DuckDB; give DuckDB what it needs through its own family (SQ_DUCKDB_* in engine/bazel/flags.bzl) or a header an action writes byte-identical after a comment edit (engine/bazel/third_party/duckdb_targets.bzl)")
    return analysistest.end(env)

sq_unrelated_edit_test = analysistest.make(
    _impl,
    extra_target_under_test_aspects = [_compiles_aspect],
)
