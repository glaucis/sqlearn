"""The C++ tests that are not a group's own program
(docs/specs/bazel-inventory.md, §1.1): Bazel's form of
engine/tests/CMakeLists.txt's must-not-compile cases
and canaries, and of engine/fuzz/CMakeLists.txt's fuzz targets and replays.

- sq_must_not_compile: a source that breaks one of our warnings must fail to
  compile with that warning's diagnostic, and its control, the same source
  with the warning off, must compile. Both replay the real compile action
  of a `manual` library (sq_compile_outcome_test,
  engine/bazel/compile_outcome_test.bzl), with our flags in full, the
  hardening define included, and insist that the line carries them. A
  compile that fails for another reason (an unknown option, a missing
  header) fails the control too, so the case cannot pass for the wrong
  reason, as the prototype's first one did.
- sq_canary: a program holding the one fault a sanitizer finds must exit
  non-zero with that sanitizer's report in its output. Each canary also
  gives `:<name>_flavours`, which says whether it is built in the flavour
  at hand and which sanitizers that flavour compiles it with, for
  canaries_test (engine/bazel/tests/canaries_test.bzl).
- sq_fuzz_target: a fuzz target's source compiled in every flavour, and the
  replay of its kept corpus.

Every test has CTest's timeout (300 s, `moderate`) and CTest's label as a
tag; none carries a tier's tag, so each runs by change (docs/specs/bazel.md,
§5).
"""

load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:cc_test.bzl", "cc_test")
load("@rules_shell//shell:sh_test.bzl", "sh_test")
load(":compile_outcome_test.bzl", "sq_compile_outcome_test")
load(":copies_test.bzl", "sq_copies_test")
load(":flags.bzl", "SQ_CANARY_COPTS", "SQ_COPTS", "SQ_DEFINES", "SQ_LINKOPTS", "sq_warning_off")

def sq_must_not_compile(name, src, warning, deps = [], diagnostic = None, same_fault = []):
    """A must-not-compile case, `:<name>`, and its control, `:<name>.control`.

    `:<name>` passes only when `src`, compiled with SQ_COPTS and SQ_DEFINES,
    fails with `diagnostic`; `:<name>.control` only when the same source,
    with `-Wno-<warning>` added and nothing else changed, compiles.

    Args:
        name: The case's name, CTest's must_not_compile.<name>.
        src: The source that breaks the one warning.
        warning: The warning's name without `-W` ("implicit-fallthrough").
        deps: The groups whose headers the source includes.
        diagnostic: The text the compiler's output must hold; by default
            "[-Werror,-W<warning>]". Give it when Clang names the
            diagnostic by a member of the warning's group.
        same_fault: Other warnings of ours that refuse the same fault, off
            in the control too, as CMake's control turns them off: one
            fault, found twice, is still the file's one fault.
    """
    off = []
    for w in [warning] + same_fault:
        off += sq_warning_off(w)
    tests = {
        name: struct(off = [], fails = True),
        name + ".control": struct(off = off, fails = False),
    }
    for test, case in tests.items():
        library = "{}_compiled".format(test.replace(".", "_"))
        cc_library(
            name = library,
            srcs = [src],
            copts = SQ_COPTS + case.off,
            local_defines = SQ_DEFINES,
            deps = deps,
            # Compiled by the test's replay alone: a failing compile here
            # would fail `bazel build //...`.
            tags = ["manual"],
        )
        sq_compile_outcome_test(
            name = test,
            target = ":" + library,
            source = src,
            fails = case.fails,
            message = (diagnostic or "[-Werror,-W{}]".format(warning)) if case.fails else "",
            carries = SQ_COPTS + case.off,
            defines = SQ_DEFINES,
            size = "small",
            timeout = "moderate",
            tags = ["must_not_compile"],
        )

# Each sanitizer's canary: its name in engine/tests/canary/, what it reports
# (engine/tests/CMakeLists.txt), where the report must say the fault is (its
# source's name: a report that found no debug information names an address,
# main+0x2dc, not the file and line) and the flavours that carry the sanitizer
# (engine/bazel/flags.bzl). A canary is built in those alone: in another, its
# test would fail for the flavour, not the program. A key is the sanitizer's
# name in -fsanitize=, which canaries_test reads off the canary's own compile
# options: a flavour that carries a sanitizer must build its canary, and one
# that does not must not (engine/bazel/tests/canaries_test.bzl). Task 5 of
# part 5 adds leak, thread and type with their flavours. On a Mac the
# canary's `where` alone is a weak guard of the .dSYM: Xcode's atos also
# finds a .dSYM anywhere Spotlight has indexed (~/.cache among them) by the
# program's UUID; //engine/bazel/tests:report_lines_test, which reads with
# the locked llvm-symbolizer at the runfiles path alone, is the guard here.
_SANITIZERS = {
    "address": struct(canary = "asan", report = "ERROR: AddressSanitizer: heap-buffer-overflow", where = "asan.cpp:", flavors = ["dev"]),
    "undefined": struct(canary = "ubsan", report = "runtime error: signed integer overflow", where = "ubsan.cpp:", flavors = ["dev"]),
}

# AddressSanitizer's symbolizer of the compiler in force
# (//engine/bazel/toolchain:symbolizer), each canary's and replay's
# ASAN_SYMBOLIZER_PATH.
_SYMBOLIZER = Label("//engine/bazel/toolchain:symbolizer")

# The canary of each sanitizer, by its name in -fsanitize=, for canaries_test.
SQ_CANARIES = {sanitizer: entry.canary for sanitizer, entry in _SANITIZERS.items()}

SqCanaryInfo = provider(
    doc = "Whether a canary is built in the flavour at hand, and which sanitizers it is compiled with there.",
    fields = {
        "built": "Whether the canary's program and test are compatible here.",
        "canary": "The canary's name, as `:canary_<canary>` and its test `:<canary>`.",
        "carried": "The sanitizers its compile options turn on here, each as -fsanitize= names it.",
        "sanitizer": "The sanitizer it is the canary of.",
    },
)

_INCOMPATIBLE = Label("@platforms//:incompatible")

def _sanitizers_of(copts):
    """Return the sanitizers a list of compile options turns on, as -fsanitize= names them."""
    carried = []
    for option in copts:
        if option.startswith("-fsanitize="):
            carried.extend([s for s in option.removeprefix("-fsanitize=").split(",") if s])
    return carried

def _flavours_impl(ctx):
    return [SqCanaryInfo(
        built = _INCOMPATIBLE not in [c.label for c in ctx.attr.constraints],
        canary = ctx.attr.canary,
        carried = _sanitizers_of(ctx.attr.copts),
        sanitizer = ctx.attr.sanitizer,
    )]

# Never incompatible itself: it reads the very constraints and options the
# canary is given, so canaries_test sees a canary the flavour skips.
_canary_flavours = rule(
    implementation = _flavours_impl,
    doc = "A canary's constraints and compile options, as they resolve in the flavour at hand.",
    attrs = {
        "canary": attr.string(mandatory = True),
        "constraints": attr.label_list(doc = "The canary's target_compatible_with."),
        "copts": attr.string_list(doc = "The canary's compile options."),
        "sanitizer": attr.string(mandatory = True),
    },
)

def sq_canary(name, src, sanitizer):
    """A sanitizer's canary: the program `:canary_<name>` and its test `:<name>`.

    The test passes only when the program exits non-zero and its output
    holds the sanitizer's report (expect_finding.sh). In a flavour without
    the sanitizer neither is built, as CMake adds a canary to its
    sanitizer's presets alone; `bazel test //engine/...` skips them there.
    `:<name>_flavours` reads the two's constraints and the program's compile
    options in the flavour at hand, for canaries_test.

    Args:
        name: The canary's name, CTest's canary.<name>; _SANITIZERS names
            it for its sanitizer.
        src: The program, holding the one fault the sanitizer finds.
        sanitizer: The sanitizer, a key of _SANITIZERS ("address").
    """
    if sanitizer not in _SANITIZERS:
        fail("sq_canary(name = \"{}\"): no canary for the sanitizer {}.\nFix: one of {}".format(name, sanitizer, ", ".join(_SANITIZERS)))
    entry = _SANITIZERS[sanitizer]
    if name != entry.canary:
        fail("sq_canary(name = \"{}\"): the canary of {} is named {} in _SANITIZERS.\nFix: name it so, or rename it there (engine/bazel/compile_test.bzl)".format(name, sanitizer, entry.canary))
    compatible = select(dict(
        [(Label("//engine:flavor_" + f), []) for f in entry.flavors] +
        [("//conditions:default", ["@platforms//:incompatible"])],
    ))
    cc_binary(
        name = "canary_" + name,
        srcs = [src],
        copts = SQ_CANARY_COPTS,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        target_compatible_with = compatible,
        # Read by report_lines_test, for its .dSYM.
        visibility = ["//engine/bazel/tests:__pkg__"],
    )

    # The program's .dSYM, which the toolchain makes at its link on macOS
    # (engine/bazel/toolchain/BUILD.bazel, generate_dsym_file), and nothing
    # on Linux, where the program holds its own debug lines.
    native.filegroup(
        name = "canary_{}_dsym".format(name),
        srcs = [":canary_" + name],
        output_group = "dsyms",
        target_compatible_with = compatible,
    )
    sh_test(
        name = name,
        srcs = [Label("//engine/tests/canary:expect_finding.sh")],
        args = ["$(rootpath :canary_{})".format(name)],
        # The .dSYM beside the program, and the symbolizer that reads it: the
        # report names the fault's file and line (WHERE).
        data = [
            ":canary_" + name,
            ":canary_{}_dsym".format(name),
            _SYMBOLIZER,
        ],
        env = {
            "ASAN_SYMBOLIZER_PATH": "$(rootpath {})".format(_SYMBOLIZER),
            "REPORT": entry.report,
            "WHERE": entry.where,
        },
        target_compatible_with = compatible,
        size = "small",
        timeout = "moderate",
        tags = ["canary"],
    )
    _canary_flavours(
        name = name + "_flavours",
        canary = name,
        constraints = compatible,
        copts = SQ_CANARY_COPTS,
        sanitizer = sanitizer,
        visibility = ["//engine/bazel/tests:__pkg__"],
    )

def sq_fuzz_target(name, groups, label):
    """A fuzz target's objects, `:fuzz_<name>_objects`, and its replay, `:replay_<name>`.

    The objects are fuzz_<name>.cpp compiled with our flags in every
    flavour, against the groups' development copies, and linked into
    nothing: libFuzzer's program comes with the fuzzing flavour (part 5).
    The replay is replay_<name>.cpp linked with the development copies of
    `groups`, as every test program, and run on every file of
    corpus/<name>/: each is in its data and on its command line.
    `:replay_<name>_copies_test` holds that it links no module copy of them.

    Args:
        name: The target's name: fuzz_<name>.cpp, replay_<name>.cpp,
            <name>_property.hpp and corpus/<name>/ are its files.
        groups: The groups the property's header includes.
        label: CTest's label of the replay (its group), kept as a tag.
    """
    header = name + "_property.hpp"
    cc_library(
        name = "fuzz_{}_objects".format(name),
        srcs = [
            "fuzz_{}.cpp".format(name),
            header,
        ],
        copts = SQ_COPTS,
        local_defines = SQ_DEFINES,
        deps = groups,
    )
    corpus = native.glob(["corpus/{}/*".format(name)])
    if not corpus:
        fail("sq_fuzz_target(name = \"{}\"): corpus/{}/ holds no file.\nFix: keep the target's corpus there".format(name, name))
    cc_test(
        name = "replay_" + name,
        srcs = [
            "replay_{}.cpp".format(name),
            header,
        ],
        copts = SQ_COPTS,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        args = ["$(rootpath {})".format(f) for f in corpus],
        data = corpus + [_SYMBOLIZER],
        env = {"ASAN_SYMBOLIZER_PATH": "$(rootpath {})".format(_SYMBOLIZER)},
        deps = groups,
        # The groups linked into the program, as every test program's.
        linkstatic = True,
        size = "small",
        timeout = "moderate",
        tags = [label],
        # Read by report_lines_test, for its .dSYM.
        visibility = ["//engine/bazel/tests:__pkg__"],
    )

    # The replay links the development copies alone, never a module's.
    sq_copies_test(
        name = "replay_{}_copies_test".format(name),
        copy = "dev",
        groups = [native.package_relative_label(g).name for g in groups],
        target = ":replay_" + name,
    )
