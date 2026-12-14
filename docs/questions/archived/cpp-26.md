---
type: question
tags: [cpp, cpp26, gcc, compilers, contracts, reflection]
summary: "Whether sqlearn moves to C++26, and whether GCC can build it on every platform: how the C++23 rule was written, what was tested on 2026-12-01, and what would change the answer."
related: [docs/adr/0097-cpp23-until-every-compiler-has-cpp26.md, docs/specs/archived/native-engine-phase-1.md, docs/adr/0062-apple-silicon-first.md, docs/questions/archived/tool-pinning.md]
---
# C++26, and GCC on every platform

Answered 2026-12-14, archived: C++23 stays until every compiler has C++26 as a
standard mode (Tomas: "If all compilers support 26 then yes. 26"); MSVC 19.52
has no `/std:c++26`. `std::mdspan` and `std::flat_map` are allowed. The answer
and the tests:
[ADR 0097](../../adr/0097-cpp23-until-every-compiler-has-cpp26.md).

Raised by Tomas on 2026-12-01: he wanted C++26, and was told Apple clang
does not support it. The spec's §3.8 quotes him ("23 for now"); its reason and
its condition ("once Apple clang has reflection and contracts") were the agent's
and were repeated to him as his ruling. He does not hold them as his.

## Tested on this Mac, 2026-12-01

GCC 16.2.0 (Homebrew), Apple clang 21, LLVM 23.1.6, macOS 27.2.

- Reflection, expansion statements and contracts: work in GCC, in neither clang.
- Our engine's groups (`release`, `dev`): build and pass with GCC in C++23 and
  in C++26. Apple clang in C++26: `test_parse_version.cpp` does not compile.
- GCC on macOS: `cblas_new.h` and linking Accelerate work; the whole Accelerate
  header, and Metal and Foundation in Objective-C++, do not compile. Address and
  undefined sanitizers work; there is no thread sanitizer, and the leak
  sanitizer reported nothing. libstdc++ can be linked in whole. The matrix
  unit's intrinsics: a first try did not link.
- clang-tidy cannot read a file with contracts or `<meta>`.
- DuckDB itself with GCC on macOS was not built.

## Read in official sources, 2026-12-01 (a researcher's; not looked at again)

- macOS arm64 is not in upstream GCC: Homebrew applies an outside branch, which
  calls itself experimental. A wrong-code bug is open there (PR126723).
- Windows arm64: exceptions are still in review. Windows x64: possible; nanobind
  steps back to GCC 15.2 in its own tests.
- GCC calls its C++26 mode experimental, and its manual says it "will almost
  certainly change in incompatible ways". PR128909: preconditions dropped
  silently with precompiled headers.
- manylinux_2_28 has GCC 14 and is to move to 16 on 2027-01-03
  (manylinux #1878).
- Clang, Apple clang and MSVC give no date for reflection or contracts.
- clang-tidy, clangd, IWYU, libFuzzer and Mull are LLVM's, with no GCC equal.

## To look at again

manylinux's move to GCC 16; Clang gaining reflection or contracts; GCC 17.
