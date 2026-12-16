---
type: adr
tags: [cpp, memory-safety, sanitizers, fuzzing, static-analysis, compiler-warnings, hardened-stdlib, testing]
summary: "ADR setting the binding safety rules for sqlearn's C++ engine: Core Guidelines, strict warnings, static analysis, hardened standard library, sanitizers, fuzzing, C++ and SQL tests, and no crash reaching the user."
related: [docs/specs/native-engine.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, docs/specs/archived/native-engine-phase-1.md, docs/benchmarks/hardened-library.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/archived/0067-how-computation-moves-to-the-engine.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/adr/0016-validation-method.md, docs/adr/0043-repeatable-within-rounding.md, docs/specs/archived/bazel.md]
mdindex: [type=0fc814, tags=d3beeb, summary=333523, related=0bcd8c, qmd=5ca8f1]
qmd: {metadata: {type: adr, tags: [cpp, memory-safety, sanitizers, fuzzing, static-analysis, compiler-warnings, hardened-stdlib, testing], archived: false}}
---
# 0065: Safety rules for the C++

Status: accepted (2026-11-21). Decided by Tomas on 2026-11-21 with the
[native engine spec](../specs/native-engine.md) (§3.6). Revised before merging
(2026-11-21), with the spec's revision: the C++ library's own tests.
Amended by [ADR 0070](0070-sqlearn-is-rewritten-in-cpp.md) (2026-11-27):
behaviour inside the library is tested in C++, behaviour seen through `sq.`
in Python; ADR 0067's Python tests are no fixed contract.
Amended by the [Phase 1 spec](../specs/archived/native-engine-phase-1.md)
(2026-11-21): ownership is a tree, and a pointer back up is `weak_ptr` or
plainly non-owning, so no `shared_ptr` cycle keeps objects alive (§3.2); the
compiler also warns with `-Wshadow`, `-Wold-style-cast`,
`-Wnon-virtual-dtor` and `-Wdocumentation` (§3.2; the full list is in
`engine/cmake/warnings.cmake`); no CI runs by itself before `1.0.0`, so the
sanitizers, fuzzing and static analysis run in `just verify` and in
workflows started by hand (§3.5).
Ruled by Tomas (2026-12-02), on Phase 1's measurement
([the hardened library's page](../benchmarks/hardened-library.md)): "Keep it
as is". That was his answer to the agent's recommendation to keep libc++
`fast` in release and `extensive` in tests, and `_GLIBCXX_ASSERTIONS` in
every Linux flavour. Where the compiler keeps a check, it costs a tight
integer gather 4 to 6 %, and nothing measurable elsewhere. libstdc++'s cost
is unmeasured. A kernel whose benchmark shows a real cost may still be
exempted by an ADR of its own, as the rule below says.
Amended by [ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md)
(2026-12-03): the release proofs run in the full tier, only on Tomas's word
(below).
Amended at part 7 of the move to Bazel (2026-12-07): the warnings are the
rows of `engine/bazel/flags.bzl` (`_WARNINGS`, `_MSVC_WARNINGS`), not
`engine/cmake/warnings.cmake`, which is gone; the sanitizers, fuzzing and
the static analysis are Bazel test targets, the sanitizers and fuzzing in the
full tier (`just verify local deep`, and `bazel.yml`'s `tier=full` started by
hand).

## Context

Memory safety is Tomas's main worry about C++. The engine runs inside the user's
Python process (see [ADR 0060](0060-a-native-engine-in-cpp-inside-duckdb.md)),
so a crash in it kills their notebook.

The rules bind from the first commit.

## Decision

- **Coding:** the C++ Core Guidelines. No raw `new` or `delete`
  (`unique_ptr`, RAII). `std::span` and `std::vector`, never C arrays. Raw
  memory (DuckDB's vectors, Metal buffers) lives only in one thin, named
  layer, reviewed hardest.
- **Compiler:** `-Wall -Wextra -Wconversion -Werror`, and the MSVC
  equivalent. No `-ffast-math`.
- **Static analysis:** clang-tidy (`bugprone-*`, `cppcoreguidelines-*`,
  `performance-*`) and the Clang static analyser in CI. A finding fails the
  build.
- **Hardened standard library** (libc++ hardening, or
  `_GLIBCXX_ASSERTIONS`) in every build, release included, unless a
  benchmark proves a cost and an ADR accepts it. Phase 1 measures the cost;
  Tomas rules.
- **Sanitizers on every CI run:** AddressSanitizer with
  UndefinedBehaviorSanitizer, and ThreadSanitizer as a separate run,
  wherever the tools exist: all three on Linux (glibc) and macOS,
  AddressSanitizer on Windows (MSVC has no others). The same code is
  sanitized there, and every other build is built and tested (the agent's
  call).
- **Fuzzing:** libFuzzer on each function's pure core (random, NaN, ±inf,
  empty and huge inputs), in CI.
- **C++ tests** of the C++ library's internals, beside the Python tests that
  check its behaviour
  ([ADR 0067](archived/0067-how-computation-moves-to-the-engine.md)); the
  framework is Phase 1's choice (a permissive one,
  [ADR 0066](0066-permissive-licences-never-copyleft.md)).
- **SQL-level tests:** DuckDB sqllogictest files for every function.
- **Numerics:** the [ADR 0016](0016-validation-method.md) method (exact
  values from mpmath or `Fraction`, bounds in ULPs per
  [ADR 0043](0043-repeatable-within-rounding.md)), run from Python against the
  built engine.
- **No crash reaches the user:** every entry point catches exceptions and
  returns a DuckDB error worded with sqlearn's `Why:` and `Fix:` lines.

## Consequences

- Phase 1 sets up a CI job for each rule.
- Phase 1's spec names the thin layer for raw memory.
- Phase 1 measures the cost of the hardened standard library, and Tomas
  rules on it. Done on 2026-12-02: it stays as it was (above).

## Amended, 2026-12-03

[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md) puts the release
proofs in the full tier, run only on Tomas's word: every sanitizer, the leak
check, fuzzing, mutation and coverage. A data race, a leak or a fuzzing find is
then caught at the next full run, not at the commit that brought it; until the
cut-over to Bazel the full run is `just verify local`.
[The spec](../specs/archived/bazel.md) keeps AddressSanitizer with
UndefinedBehaviorSanitizer in the by-change tier, as the flavour the C++ tests
run in (§5, the agent's call). Every rule above still holds.
