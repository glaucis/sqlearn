"""The C++ tests that are not a group's own program
(docs/specs/bazel-inventory.md, §1.1): Bazel's form of
the must-not-compile cases and canaries, and of the fuzz targets and
replays, which CMake's build of our code once built.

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
  at hand and which sanitizers that flavour compiles it with or turns on
  in its environment, for canaries_test
  (engine/bazel/tests/canaries_test.bzl).
- sq_fuzz_target: a fuzz target's source compiled in every flavour (held by
  a build_test, since bazel test builds only what tests read), the replay of
  its kept corpus, and in the fuzzing flavour its libFuzzer program, the
  full tier's fuzz test and the merge run (engine/bazel/fuzz.bzl).
- sq_launched_test: a test that runs a program of ours through
  engine/bazel/sanitizer_env.sh, which puts the flavour's sanitizer options
  (flags.bzl's SQ_TEST_ENVIRONMENT) before the user's, with the program's
  .dSYM beside it and the symbolizer of the compiler in force. Every test
  program and canary of ours runs so (sq_group's too), as CMake's
  sq_test_environment gave every test of a preset its options. With
  `sanitized`, the program is of the sanitized DuckDB's configuration
  (engine/bazel/sanitize.bzl): its options and its symbolizer, the locked
  LLVM's, are that flavour's.
- sq_sanitized_canary_test: a canary of the sanitized DuckDB's build
  (`:canary_<name>_sanitized`, which sq_canary makes for each sanitizer that
  flavour carries, SQ_SANITIZED_CANARIES), run as its canary's test is.

Every test has CTest's timeout (300 s, `moderate`) and CTest's label as a
tag; none but the fuzz tests and the sanitized canaries' tests (`full`)
carries a tier's tag, so each other runs by change (docs/specs/bazel.md,
§5).
"""

load("@bazel_skylib//rules:build_test.bzl", "build_test")
load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_shell//shell:sh_test.bzl", "sh_test")
load(":compile_outcome_test.bzl", "sq_compile_outcome_test")
load(":copies_test.bzl", "sq_copies_test")
load(
    ":flags.bzl",
    "SQ_CANARY_COPTS",
    "SQ_COMPILER_INPUTS",
    "SQ_COPTS",
    "SQ_DEFINES",
    "SQ_LEAK_CHECK",
    "SQ_LINKOPTS",
    "SQ_PROGRAM_DEPS",
    "SQ_TEST_ENVIRONMENT",
    "SQ_TEST_PROGRAM_DEPS",
    "sq_sanitized_env",
    "sq_sanitizer_env",
    "sq_warning_off",
)
load(":fuzz.bzl", "SQ_FUZZING_ONLY", "sq_fuzz_merge")
load(":platforms.bzl", "SQ_NOT_ON_WINDOWS", "sq_by_compiler")
load(":sanitize.bzl", "sq_in_sanitize")

def sq_must_not_compile(name, src, warning, deps = [], diagnostic = None, same_fault = [], msvc_diagnostic = None, msvc_off = None):
    """A must-not-compile case, `:<name>`, and its control, `:<name>.control`.

    `:<name>` passes only when `src`, compiled with SQ_COPTS and SQ_DEFINES,
    fails with `diagnostic`; `:<name>.control` only when the same source,
    with `-Wno-<warning>` added (MSVC's `msvc_off`) and nothing else
    changed, compiles. A case with no `msvc_off` is not built on Windows, as
    CMake left it out under MSVC.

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
        msvc_diagnostic: The text cl's output must hold, under MSVC.
        msvc_off: The options MSVC's control adds (`/wd4244`), or None
            where MSVC has no such warning: then the case is not built on
            Windows.
    """
    if (msvc_off == None) != (msvc_diagnostic == None):
        fail("sq_must_not_compile(name = \"{}\"): msvc_off and msvc_diagnostic go together.\nFix: give both, MSVC's control and its diagnostic, or neither".format(name))
    off = sq_warning_off(warning, msvc = msvc_off)
    for w in same_fault:
        off += sq_warning_off(w)
    clang = diagnostic or "[-Werror,-W{}]".format(warning)
    message = sq_by_compiler(
        "the diagnostic of must_not_compile:" + name,
        apple = clang,
        llvm = clang,
        msvc = msvc_diagnostic,
    )
    compatible = [] if msvc_off else SQ_NOT_ON_WINDOWS
    tests = {
        name: struct(off = [], fails = True),
        name + ".control": struct(off = off, fails = False),
    }
    for test, case in tests.items():
        library = "{}_compiled".format(test.replace(".", "_"))
        cc_library(
            name = library,
            srcs = [src],
            additional_compiler_inputs = SQ_COMPILER_INPUTS,
            copts = SQ_COPTS + case.off,
            local_defines = SQ_DEFINES,
            deps = deps,
            # Compiled by the test's replay alone: a failing compile here
            # would fail `bazel build //...`.
            tags = ["manual"],
            target_compatible_with = compatible,
        )
        sq_compile_outcome_test(
            name = test,
            target = ":" + library,
            source = src,
            fails = case.fails,
            message = message if case.fails else "",
            carries = SQ_COPTS + case.off,
            defines = SQ_DEFINES,
            size = "small",
            timeout = "moderate",
            tags = ["must_not_compile"],
            target_compatible_with = compatible,
        )

# Each sanitizer's canary: its name in engine/tests/canary/, what it reports
#, where the report must say the
# fault is (its source's name: a report that found no debug information names
# an address, main+0x2dc, not the file and line) and the settings of
# engine/BUILD.bazel under which the flavour carries the sanitizer
# (engine/bazel/flags.bzl). A canary is built under those alone: in another
# flavour, its test would fail for the flavour, not the program. A key is the
# sanitizer's name in -fsanitize=, which canaries_test reads off the
# canary's own compile options, or the one an entry of SQ_TEST_ENVIRONMENT
# turns on (_FROM_ENVIRONMENT): a flavour that carries a sanitizer must
# build its canary, and one that does not must not
# (engine/bazel/tests/canaries_test.bzl).
#
# CMake builds the address and undefined canaries in dev alone; here the
# fuzzing flavour, which carries the same two sanitizers (with libFuzzer's
# coverage), builds them too, so that a fuzzing flavour whose sanitizers
# never reached the link fails a canary, not a fuzz run that found nothing.
# LeakSanitizer's is built in lsan and in dev wherever its leak check is on
# (//engine:dev_with_leak_check: the locked LLVM's dev, on macOS under
# --config=llvm and on Linux always). The sanitized DuckDB's flavour,
# sanitize, carries all three, as CMake's sqllogic-sanitize preset added
# them.
#
# On a Mac the canary's `where` alone is a weak guard of the .dSYM: Xcode's
# atos also finds a .dSYM anywhere Spotlight has indexed (~/.cache among
# them) by the program's UUID; //engine/bazel/tests:report_lines_test, which
# reads with the locked llvm-symbolizer at the runfiles path alone, is the
# guard here.
#
# On Windows MSVC's dev carries AddressSanitizer alone (its asan canary; no
# UndefinedBehaviorSanitizer, so ubsan's is Clang's dev alone,
# //engine:dev_under_clang), and its debug the debug heap's leak check,
# linked into every test program there (flags.bzl's SQ_TEST_PROGRAM_DEPS):
# its canary, msvc_leak, a Catch2 program of ours with our warnings, as
# CMake builds it. Its report
# lists blocks, not files, so it has no `where`.
_SANITIZERS = {
    "address": struct(
        canary = "asan",
        report = "ERROR: AddressSanitizer: heap-buffer-overflow",
        where = "asan.cpp:",
        settings = ["//engine:flavor_dev", "//engine:flavor_fuzzing", "//engine:flavor_sanitize"],
    ),
    "undefined": struct(
        canary = "ubsan",
        report = "runtime error: signed integer overflow",
        where = "ubsan.cpp:",
        settings = ["//engine:dev_under_clang", "//engine:flavor_fuzzing", "//engine:flavor_sanitize"],
    ),
    "msvc_leak": struct(
        canary = "msvc_leak",
        report = "sqlearn: the debug heap found blocks never freed",
        where = "",
        settings = ["//engine:debug_on_windows"],
        ours = True,
        deps = [
            SQ_LEAK_CHECK,
            Label("@catch2//:catch2_main"),
            Label("@catch2"),
        ],
    ),
    "leak": struct(
        canary = "lsan",
        report = "ERROR: LeakSanitizer: detected memory leaks",
        where = "lsan.cpp:",
        settings = ["//engine:flavor_lsan", "//engine:dev_with_leak_check", "//engine:flavor_sanitize"],
    ),
    "thread": struct(
        canary = "tsan",
        report = "WARNING: ThreadSanitizer: data race",
        where = "tsan.cpp:",
        settings = ["//engine:flavor_tsan"],
    ),
    "type": struct(
        canary = "tysan",
        report = "ERROR: TypeSanitizer: type-aliasing-violation",
        where = "tysan.cpp:",
        settings = ["//engine:flavor_tysan"],
    ),
}

# The sanitizers an entry of SQ_TEST_ENVIRONMENT turns on with no
# -fsanitize= of its own: AddressSanitizer's leak check, LeakSanitizer's
# finding inside dev's AddressSanitizer.
_FROM_ENVIRONMENT = {
    "ASAN_OPTIONS=detect_leaks=1": "leak",
}

# The checks a test program links in (flags.bzl's SQ_TEST_PROGRAM_DEPS),
# each by its library: MSVC's debug heap's leak check.
_FROM_PROGRAM_DEPS = {
    SQ_LEAK_CHECK: "msvc_leak",
}

# The names of -fsanitize= that are no sanitizer, so need no canary:
# fuzzing's libFuzzer coverage instrumentation, on every object for the
# fuzz targets' libFuzzer to read; the fuzz tests prove it (task 8 of part
# 5), and the flavour's sanitizers have their canaries.
_NOT_SANITIZERS = [
    "fuzzer-no-link",
]

# AddressSanitizer's symbolizer of the compiler in force
# (//engine/bazel/toolchain:symbolizer), each launched test's symbolizer.
# MSVC's AddressSanitizer reads the program's .pdb itself, through
# dbghelp: a test of MSVC's names no symbolizer.
_SYMBOLIZER = Label("//engine/bazel/toolchain:symbolizer")

# The variables each sanitizer's runtime reads its symbolizer from (the
# locked LLVM's runtimes name them): every launched test sets all five, so
# whichever sanitizer the flavour carries names file and line from the
# program's .dSYM.
_SYMBOLIZER_VARIABLES = [
    "ASAN_SYMBOLIZER_PATH",
    "LSAN_SYMBOLIZER_PATH",
    "TSAN_SYMBOLIZER_PATH",
    "TYSAN_SYMBOLIZER_PATH",
    "UBSAN_SYMBOLIZER_PATH",
]

# The launcher (engine/bazel/sanitizer_env.sh).
_LAUNCHER = Label("//engine/bazel:sanitizer_env.sh")

# The sanitized DuckDB's symbolizer: its compiler is the locked LLVM
# whatever the command's is (engine/bazel/sanitize.bzl).
_LOCKED_SYMBOLIZER = Label("@sq_locked_llvm//:symbolizer")

def sq_launched_test(name, run, programs, args = [], data = [], env = {}, sanitized = False, **kwargs):
    """A test, `:<name>`, that runs `run` through engine/bazel/sanitizer_env.sh.

    The launcher puts the flavour's entries of SQ_TEST_ENVIRONMENT before
    what the environment held (a --test_env of the user's), then runs `run`
    with `args`. Each of `programs` comes with its .dSYM (the toolchain
    makes one at each link on macOS; nothing on Linux, where the program
    holds its debug lines), in `:<name>_dsyms`, and every sanitizer's
    symbolizer variable names the symbolizer of the compiler in force, so a
    report names the fault's file and line.

    Args:
        name: The test's name.
        run: The program or script run, its first word.
        programs: The programs of ours it runs, whose .dSYM go with it.
        args: What follows `run` on its command line.
        data: What else it reads when it runs.
        env: Its other variables.
        sanitized: Whether `programs` are of the sanitized DuckDB's
            configuration (sq_in_sanitize targets, which forward their
            .dSYM): the options are that flavour's (sq_sanitized_env) and
            the symbolizer the locked LLVM's, whatever the command's
            flavour and compiler.
        **kwargs: The sh_test's other attributes (size, timeout, tags,
            target_compatible_with, which the .dSYM's filegroup takes too).
    """
    native.filegroup(
        name = name + "_dsyms",
        srcs = programs,
        output_group = "dsyms",
        testonly = True,
        # The test's data alone: a build of //engine/... reaches it through
        # its test, never by itself (a sanitized twin's would build the
        # sanitized DuckDB in a by-change command, engine/bazel/sql_test.bzl).
        tags = ["manual"],
        target_compatible_with = kwargs.get("target_compatible_with", []),
    )
    found = _LOCKED_SYMBOLIZER if sanitized else _SYMBOLIZER
    named = {v: "$(rootpath {})".format(found) for v in _SYMBOLIZER_VARIABLES}
    if sanitized:
        symbolizer, variables = [found], env | named
    else:
        symbolizer = sq_by_compiler("a launched test's symbolizer", apple = [found], llvm = [found], msvc = [])
        variables = sq_sanitizer_env(env) | sq_by_compiler(
            "a launched test's symbolizer variables",
            apple = named,
            llvm = named,
            msvc = {},
        )
    sh_test(
        name = name,
        srcs = [_LAUNCHER],
        args = ["$(rootpath {})".format(run)] + args,
        data = [run, ":{}_dsyms".format(name)] + symbolizer + [p for p in programs if p != run] + data,
        env = sq_sanitized_env(variables) if sanitized else variables,
        **kwargs
    )

# The canary of each sanitizer, by its name in -fsanitize=, for canaries_test.
SQ_CANARIES = {sanitizer: entry.canary for sanitizer, entry in _SANITIZERS.items()}

# The sanitized DuckDB's flavour, whose canaries sq_canary also builds there.
_SANITIZE = "//engine:flavor_sanitize"

# The canaries of the sanitized DuckDB's build, by name: those of the
# sanitizers its flavour carries (address, undefined and leak), each
# `//engine/tests/canary:canary_<name>_sanitized` (sq_sanitized_canary_test).
SQ_SANITIZED_CANARIES = [entry.canary for entry in _SANITIZERS.values() if _SANITIZE in entry.settings]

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

_FUZZ_SCRIPT = Label("//engine/bazel:fuzz.sh")

def _sanitizers_of(copts, environment, program_deps):
    """Return the sanitizers a flavour turns on: by -fsanitize= (MSVC's /fsanitize=) in its compile options, by an entry of its environment, or by a check its test programs link."""
    carried = []
    for option in copts:
        for prefix in ["-fsanitize=", "/fsanitize="]:
            if option.startswith(prefix):
                carried.extend([
                    s
                    for s in option.removeprefix(prefix).split(",")
                    if s and s not in _NOT_SANITIZERS
                ])
    carried.extend([_FROM_ENVIRONMENT[e] for e in environment if e in _FROM_ENVIRONMENT])
    carried.extend([_FROM_PROGRAM_DEPS[d] for d in program_deps if d in _FROM_PROGRAM_DEPS])
    return carried

def _flavours_impl(ctx):
    return [SqCanaryInfo(
        built = _INCOMPATIBLE not in [c.label for c in ctx.attr.constraints],
        canary = ctx.attr.canary,
        carried = _sanitizers_of(ctx.attr.copts, ctx.attr.environment, [d.label for d in ctx.attr.program_deps]),
        sanitizer = ctx.attr.sanitizer,
    )]

# Never incompatible itself: it reads the very constraints, options and
# environment the canary is given, so canaries_test sees a canary the
# flavour skips.
_canary_flavours = rule(
    implementation = _flavours_impl,
    doc = "A canary's constraints, compile options and sanitizer options, as they resolve in the flavour at hand.",
    attrs = {
        "canary": attr.string(mandatory = True),
        "constraints": attr.label_list(doc = "The canary's target_compatible_with."),
        "copts": attr.string_list(doc = "The canary's compile options."),
        "environment": attr.string_list(doc = "The flavour's entries of SQ_TEST_ENVIRONMENT, which its test runs with."),
        "program_deps": attr.label_list(doc = "What the flavour's test programs link beside their own (SQ_TEST_PROGRAM_DEPS)."),
        "sanitizer": attr.string(mandatory = True),
    },
)

def sq_canary(name, src, sanitizer):
    """A sanitizer's canary: the program `:canary_<name>` and its test `:<name>`.

    The test passes only when the program exits non-zero and its output
    holds the sanitizer's report and the fault's file (expect_finding.sh),
    run through the launcher with the flavour's sanitizer options
    (sq_launched_test). In a flavour without the sanitizer neither is
    built, as CMake added a canary to its sanitizer's presets alone; `bazel
    test //engine/...` skips them there. `:<name>_flavours` reads the two's
    constraints, the program's compile options and the flavour's sanitizer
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
        [(Label(setting), []) for setting in entry.settings] +
        [("//conditions:default", ["@platforms//:incompatible"])],
    ))
    ours = getattr(entry, "ours", False)
    cc_binary(
        name = "canary_" + name,
        srcs = [src],
        additional_compiler_inputs = SQ_COMPILER_INPUTS,
        # A canary of a check of ours (msvc_leak) is compiled as our sources
        # are, as CMake's sq_target_options gives it.
        copts = SQ_COPTS if ours else SQ_CANARY_COPTS,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        deps = getattr(entry, "deps", []) + SQ_PROGRAM_DEPS,
        target_compatible_with = compatible,
        # Read by report_lines_test and hook_loaded_test.
        visibility = ["//engine/bazel/tests:__pkg__"],
    )
    sq_launched_test(
        name = name,
        run = Label("//engine/tests/canary:expect_finding.sh"),
        programs = [":canary_" + name],
        args = ["$(rootpath :canary_{})".format(name)],
        env = {
            "REPORT": entry.report,
            "WHERE": entry.where,
        },
        target_compatible_with = compatible,
        size = "small",
        timeout = "moderate",
        tags = ["canary"],
    )
    if _SANITIZE in entry.settings:
        # The canary of the sanitized DuckDB's build (engine/bazel/
        # sanitize.bzl), for the SQL tests' sanitized twins (sq_sql_tests):
        # macOS alone, as that flavour.
        sq_in_sanitize(
            name = "canary_{}_sanitized".format(name),
            srcs = [":canary_" + name],
            tags = ["manual"],
            target_compatible_with = ["@platforms//os:macos"],
            visibility = ["//engine/extension:__pkg__"],
        )
    _canary_flavours(
        name = name + "_flavours",
        canary = name,
        constraints = compatible,
        copts = SQ_COPTS if ours else SQ_CANARY_COPTS,
        environment = SQ_TEST_ENVIRONMENT,
        program_deps = SQ_TEST_PROGRAM_DEPS,
        sanitizer = sanitizer,
        visibility = ["//engine/bazel/tests:__pkg__"],
    )

def sq_sanitized_canary_test(name, canary, **kwargs):
    """`:<name>`, the test of a canary of the sanitized DuckDB's build.

    The program `//engine/tests/canary:canary_<canary>_sanitized`, built in
    sanitize whatever the command names, must exit non-zero with its
    sanitizer's report and the fault's file, run with that flavour's
    options and the locked LLVM's symbolizer (sq_launched_test's
    `sanitized`), as its canary's test in a flavour of its own.

    Args:
        name: The test's name.
        canary: One of SQ_SANITIZED_CANARIES ("asan").
        **kwargs: The sh_test's other attributes (size, timeout, tags,
            target_compatible_with).
    """
    entry = [e for e in _SANITIZERS.values() if e.canary == canary]
    if canary not in SQ_SANITIZED_CANARIES or len(entry) != 1:
        fail("sq_sanitized_canary_test(name = \"{}\"): {} is no canary of the sanitized DuckDB's build.\nFix: one of {}".format(
            name,
            canary,
            ", ".join(SQ_SANITIZED_CANARIES),
        ))
    program = Label("//engine/tests/canary:canary_{}_sanitized".format(canary))
    sq_launched_test(
        name = name,
        run = Label("//engine/tests/canary:expect_finding.sh"),
        programs = [program],
        args = ["$(rootpath {})".format(program)],
        env = {
            "REPORT": entry[0].report,
            "WHERE": entry[0].where,
        },
        sanitized = True,
        **kwargs
    )

def sq_fuzz_target(name, groups, label, skip_flavors = {}):
    """A fuzz target's objects, program, fuzz test and merge run, and the replay of its corpus.

    The objects, `:fuzz_<name>_objects`, are fuzz_<name>.cpp compiled with
    our flags in every flavour, against the groups' development copies. In
    the fuzzing flavour alone they are linked with libFuzzer's main into
    `:fuzz_<name>`, which `:fuzz_<name>_test` (`full`) runs on a copy of
    corpus/<name>/, and `:merge_<name>` (bazel run alone) fuzzes and merges
    into the checkout's corpus (engine/bazel/fuzz.bzl). The replay,
    `:replay_<name>`, is replay_<name>.cpp linked with the development
    copies of `groups`, as every test program; its test,
    `:replay_<name>_test` (CTest's replay_<name>), runs it through the
    launcher (sq_launched_test) on every file of corpus/<name>/
    (`:corpus_<name>`): each is in its data, so a file added or edited
    reruns it, and the folder alone is on its command line, which the
    replay walks (replay_inputs.hpp): 500 files' paths would pass Windows'
    limit of 32,767 characters. The coverage gate (//engine:coverage_test,
    macOS alone) still names each file. `:replay_<name>_copies_test` holds
    that it links no module copy of them.

    Args:
        name: The target's name: fuzz_<name>.cpp, replay_<name>.cpp,
            <name>_property.hpp and corpus/<name>/ are its files.
        groups: The groups the property's header includes.
        label: CTest's label of the replay (its group), kept as a tag.
        skip_flavors: The flavours the replay's test leaves, each with why
            (as sq_group's: its groups' tests leave it).
    """
    header = name + "_property.hpp"
    cc_library(
        name = "fuzz_{}_objects".format(name),
        srcs = [
            "fuzz_{}.cpp".format(name),
            header,
        ],
        additional_compiler_inputs = SQ_COMPILER_INPUTS,
        copts = SQ_COPTS,
        local_defines = SQ_DEFINES,
        deps = groups,
        # Kept whole in fuzz_<name>, whose main (libFuzzer's) calls into it.
        alwayslink = True,
    )

    # No test reads the objects, and bazel test builds only what tests read
    # (.bazelrc's --build_tests_only): their compile is a test of its own,
    # so the source still cannot rot in the by-change tier.
    build_test(
        name = "fuzz_{}_objects_build_test".format(name),
        targets = [":fuzz_{}_objects".format(name)],
        size = "small",
    )
    corpus = native.glob(["corpus/{}/*".format(name)])
    if not corpus:
        fail("sq_fuzz_target(name = \"{}\"): corpus/{}/ holds no file.\nFix: keep the target's corpus there".format(name, name))

    # The kept corpus, which the replay's test and the C++ coverage gate
    # (//engine:coverage_test) run the replay on.
    native.filegroup(
        name = "corpus_" + name,
        srcs = corpus,
        visibility = ["//engine:__pkg__"],
    )

    # libFuzzer's program, in the fuzzing flavour alone (engine/bazel/fuzz.bzl):
    # the objects with libFuzzer's main, -fsanitize=fuzzer on the link alone,
    # as CMake's target_link_options; every object is kept, so the main
    # finds LLVMFuzzerTestOneInput in the objects' archive.
    cc_binary(
        name = "fuzz_" + name,
        deps = [":fuzz_{}_objects".format(name)] + SQ_PROGRAM_DEPS,
        linkopts = SQ_LINKOPTS + ["-fsanitize=fuzzer"],
        # The groups linked in, as every test program's.
        linkstatic = True,
        target_compatible_with = SQ_FUZZING_ONLY,
    )

    # libFuzzer on a copy of the kept corpus (engine/bazel/fuzz.sh), in the
    # fuzzing flavour alone, the full tier's. A run fuzzes afresh each time
    # (`no-cache`), so a hand command never answers from a cache.
    sq_launched_test(
        name = "fuzz_{}_test".format(name),
        run = _FUZZ_SCRIPT,
        programs = [":fuzz_" + name],
        args = ["test", "$(rootpath :fuzz_{})".format(name)] + ["$(rootpath {})".format(f) for f in corpus],
        data = corpus,
        size = "medium",
        timeout = "moderate",
        tags = ["full", "no-cache", label],
        target_compatible_with = SQ_FUZZING_ONLY,
    )

    program = "replay_" + name
    cc_binary(
        name = program,
        srcs = [
            "replay_{}.cpp".format(name),
            "replay_inputs.hpp",
            header,
        ],
        additional_compiler_inputs = SQ_COMPILER_INPUTS,
        copts = SQ_COPTS,
        local_defines = SQ_DEFINES,
        linkopts = SQ_LINKOPTS,
        deps = groups + SQ_PROGRAM_DEPS,
        # The groups linked into the program, as every test program's.
        linkstatic = True,
        testonly = True,
        # Read by report_lines_test and hook_loaded_test, and run by the
        # coverage gate (//engine:coverage_test).
        visibility = [
            "//engine:__pkg__",
            "//engine/bazel/tests:__pkg__",
        ],
    )
    sq_launched_test(
        name = "replay_{}_test".format(name),
        run = ":" + program,
        programs = [":" + program],
        # The corpus's folder, its path in the runfiles tree (the package's
        # own path: the corpus lies in the main repository).
        args = ["{}/corpus/{}".format(native.package_name(), name)],
        data = corpus,
        size = "small",
        timeout = "moderate",
        tags = [label],
        target_compatible_with = select(
            {Label("//engine:flavor_" + f): ["@platforms//:incompatible"] for f in skip_flavors} |
            {"//conditions:default": []},
        ),
    )

    # The run that fuzzes and merges into corpus/<name>/: bazel run alone.
    sq_fuzz_merge(
        name = "merge_" + name,
        target = name,
    )

    # The replay links the development copies alone, never a module's.
    sq_copies_test(
        name = "replay_{}_copies_test".format(name),
        copy = "dev",
        groups = [native.package_relative_label(g).name for g in groups],
        target = ":" + program,
    )
