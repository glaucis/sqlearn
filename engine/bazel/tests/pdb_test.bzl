"""pdb_test: a program MSVC links declares its .pdb, so a cached link brings it.

link.exe writes a program's debug information into `<program>.pdb` beside it
(`/debug`, every MSVC flavour's link line). Until part 8a's task 6 Bazel did not
know that file: a link served from the disk cache arrived without it, and the
tests that read the program's symbols failed when they ran afresh beside a
cached link, as the full tier runs them (runs 47651223628 and 47651226443: the
asan canary's report named no `asan.cpp:`, and crash_test's stack no function).
The toolchain's `generate_pdb_file` feature (engine/bazel/toolchain/msvc.bzl)
makes rules_cc declare `<stem>.pdb` as an output of the link, cached with the
program, and .bazelrc's `--remote_download_regex` fetches it beside the program
from the disk cache (no runfile names it; run 47653060942 failed so). The
full tier's Windows rows prove the fetch: every test runs afresh there beside
cached links, and //engine/bazel/tests:download_regex_test holds the line by
change. These tests hold the declaration on a group's program (test_core) and on
crash_test's (test_crash), on Windows alone (the Clang toolchains keep the debug
information elsewhere).
"""

load("@rules_testing//lib:analysis_test.bzl", "analysis_test")
load("@rules_testing//lib:truth.bzl", "matching")

def _declares(stem):
    def impl(env, target):
        env.expect.that_target(target).output_group("pdb_file").contains_predicate(
            matching.file_basename_equals(stem + ".pdb"),
        )

    return impl

def sq_pdb_test(name, target, stem):
    """That `target`, a program linked by MSVC, declares `<stem>.pdb`.

    Args:
      name: The test's name.
      target: The program's label.
      stem: The program's file name without `.exe`.
    """
    analysis_test(
        name = name,
        target = target,
        impl = _declares(stem),
        attr_values = {"target_compatible_with": ["@platforms//os:windows"]},
    )
