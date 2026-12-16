---
type: adr
tags: [cpp23, cpp26, compilers, msvc, clang, toolchain, build]
summary: "Decision to keep building sqlearn with C++23 until all three compilers (Apple clang, locked Clang on Linux, MSVC) support C++26 as a standard mode, while allowing std::mdspan and std::flat_map now."
related: [docs/specs/archived/native-engine-phase-1.md, docs/questions/archived/cpp-26.md, engine/bazel/flags.bzl]
mdindex: [type=0fc814, tags=dacb84, summary=79f494, related=88cd93, qmd=6be508]
qmd: {metadata: {type: adr, tags: [cpp23, cpp26, compilers, msvc, clang, toolchain, build], archived: false}}
---
# 0097: C++23 until every compiler has C++26

Status: accepted (2026-12-14). Tomas's rule: "If all compilers support 26 then
yes. 26"; told MSVC lacks it and what a later move would take, he confirmed:
"So stay 23. Better safe then sorry." The question it answers is archived:
[cpp-26.md](../questions/archived/cpp-26.md).

## Context

Tomas wanted C++26 on 2026-12-01; the C++23 rule of the Phase 1 spec (§3.8 of
`docs/specs/archived/native-engine-phase-1.md`) carried a condition of the
agent's ("once Apple clang has reflection and contracts"), and a rule against
`std::mdspan` and `std::flat_map` from GCC 14, which built the Linux wheels
then. sqlearn now builds with three compilers: Apple clang on macOS, the locked
Clang on Linux (ADR 0085, libstdc++ 16.2.0 from the lock), MSVC on Windows.

Tested on 2026-12-14:

- **Apple clang 21.0.0**: `-std=c++26` compiles and runs; `std::mdspan` and
  `std::flat_map` work; pack indexing and the `_` placeholder work; reflection
  (`<meta>`) and contracts (`pre(...)`) do not.
- **MSVC 19.52.37032 (arm64), Visual Studio 18 Build Tools**: `/std:c++26` is
  "ignoring unknown option" (D9002); only `/std:c++latest` builds, which
  Microsoft's documentation calls in-progress and experimental, "not fully
  implemented or fully conforming". `std::mdspan` and `std::flat_map` work
  under `/std:c++23`.
- **The locked Clang on Linux**: not compiled against; its libstdc++ is 16.2.0,
  past GCC 14, whose lack was the old rule's reason.

## Decision

- **C++23 stays**: `-std=c++23` (Clang) and `-std:c++23` (MSVC) in
  `engine/bazel/flags.bzl`, as today.
- **C++26 comes when every compiler has it as a standard mode**: MSVC's
  `/std:c++26` (not `c++latest`), and Apple clang's and the locked Clang's
  `-std=c++26`, each proven by a build and the tests on the five places. Then
  the mode moves for all at once; a C++26 feature is used only where all three
  compile it.
- **`std::mdspan` and `std::flat_map` are allowed now**: Apple clang's libc++
  and MSVC's library have both under C++23 (tested), and the Linux lock's
  libstdc++ 16.2.0 is past GCC 14. The first use of each builds on the five
  places before it merges.
- **No GCC**: it alone has reflection and contracts, but cannot compile
  Apple's frameworks (Accelerate's whole header, Metal), its macOS port is
  outside upstream and experimental, and clang-tidy, clangd and the fuzzing are
  LLVM's (the question's findings of 2026-12-01).

## Consequences

- Phase 4's groups are written in C++23, with `std::mdspan` for matrix views
  and `std::flat_map` where it fits.
- To look at again: MSVC shipping `/std:c++26`; Clang gaining reflection or
  contracts. Whoever finds one runs the trial build on the five places and
  brings it to Tomas.
