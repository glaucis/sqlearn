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
  non-zero with that sanitizer's report in its output.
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
load(":copies_test.bzl", "sq_tested_copies_test")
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

# What each sanitizer's canary reports (engine/tests/CMakeLists.txt), and the
# flavours that carry it (engine/bazel/flags.bzl). A canary is built in those
# alone: in another, its test would fail for the flavour, not the program.
_SANITIZERS = {
    "address": struct(report = "ERROR: AddressSanitizer: heap-buffer-overflow", flavors = ["dev"]),
    "undefined": struct(report = "runtime error: signed integer overflow", flavors = ["dev"]),
}

def sq_canary(name, src, sanitizer):
    """A sanitizer's canary: the program `:canary_<name>` and its test `:<name>`.

    The test passes only when the program exits non-zero and its output
    holds the sanitizer's report (expect_finding.sh). In a flavour without
    the sanitizer neither is built, as CMake adds a canary to its
    sanitizer's presets alone; `bazel test //engine/...` skips them there.

    Args:
        name: The canary's name, CTest's canary.<name>.
        src: The program, holding the one fault the sanitizer finds.
        sanitizer: The sanitizer, a key of _SANITIZERS ("address").
    """
    if sanitizer not in _SANITIZERS:
        fail("sq_canary(name = \"{}\"): no canary for the sanitizer {}.\nFix: one of {}".format(name, sanitizer, ", ".join(_SANITIZERS)))
    entry = _SANITIZERS[sanitizer]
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
    )
    sh_test(
        name = name,
        srcs = [Label("//engine/tests/canary:expect_finding.sh")],
        args = ["$(rootpath :canary_{})".format(name)],
        data = [":canary_" + name],
        env = {"REPORT": entry.report},
        target_compatible_with = compatible,
        size = "small",
        timeout = "moderate",
        tags = ["canary"],
    )

def sq_fuzz_target(name, groups, label, tested_copies = []):
    """A fuzz target's objects, `:fuzz_<name>_objects`, and its replay, `:replay_<name>`.

    The objects are fuzz_<name>.cpp compiled with our flags in every
    flavour, against the plain groups, and linked into nothing: libFuzzer's
    program comes with the fuzzing flavour (part 5). The replay is
    replay_<name>.cpp linked with the tests' copies of `groups`, as every
    test program, and run on every file of corpus/<name>/: each is in its
    data and on its command line.

    Args:
        name: The target's name: fuzz_<name>.cpp, replay_<name>.cpp,
            <name>_property.hpp and corpus/<name>/ are its files.
        groups: The groups the property's header includes.
        label: CTest's label of the replay (its group), kept as a tag.
        tested_copies: The groups, by name ("raw"), whose tests' copy the
            replay links and no other copy of (sq_tested_copies_test): every
            group it links that has a tests' copy of its own (core's is an
            alias of core).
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
    tested = [g + "_tested" if ":" in g else "{}:{}_tested".format(g, g.rpartition("/")[2]) for g in groups]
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
        data = corpus,
        deps = tested,
        # The groups linked into the program, as every test program's.
        linkstatic = True,
        size = "small",
        timeout = "moderate",
        tags = [label],
    )

    # The replay links the tests' copies alone, never a plain one beside.
    if tested_copies:
        sq_tested_copies_test(
            name = "replay_{}_links_tested_copies_test".format(name),
            groups = tested_copies,
            target = ":replay_" + name,
        )
