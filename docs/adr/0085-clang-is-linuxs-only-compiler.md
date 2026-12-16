---
type: adr
tags: [clang, gcc, linux, libstdcxx, toolchain, compiler, wheel, sanitizers]
summary: "Decides that Clang on libstdc++ becomes the only compiler on Linux, replacing GCC 14 and libc++, with the wheel statically holding libstdc++/libgcc and its speed not benchmarked against GCC."
related: [docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/questions/archived/tool-pinning.md]
mdindex: [type=0fc814, tags=df2b2f, summary=856b58, related=ed13ac, qmd=4835d4]
qmd: {metadata: {type: adr, tags: [clang, gcc, linux, libstdcxx, toolchain, compiler, wheel, sanitizers], archived: false}}
---
# 0085: Clang is Linux's only compiler

Status: accepted (2026-12-01), built. Decided by Tomas
on 2026-12-01, who asked why two compilers where others live with one. Amends
[ADR 0084](0084-the-tools-are-locked-by-pixi.md) and the Phase 1 spec's §3.8.

## Context

On Linux GCC 14 built the wheel, the tests, `dev` and `tsan`; LLVM built `lsan`,
and our toolchain file made it use libc++, which conda-forge does not have for
arm64. Five ways to find a libc++ were tried before the line that asked for one
was questioned. Clang on libstdc++, Linux's usual library, passed on x64 and
arm64: each sanitizer build that Linux runs, fuzzing and coverage, DuckDB, the
engine's tests, and the wheel, which loads in manylinux_2_28 ([the
results](../questions/archived/tool-pinning.md), "Linux with Clang alone").

## Decision

- **Clang alone compiles on Linux**: the version pixi locks, the one that checks
  the code on the Mac.
- **On libstdc++**, conda-forge's, with its glibc 2.28 headers, from the same
  lock. Nothing asks for libc++ on Linux.
- **The wheel holds libstdc++ and libgcc**, linked in (allowed by name, ADR
  0066), and needs neither on the user's machine. Its floor stays
  manylinux_2_28.
- **macOS and Windows do not change**: Apple clang ships and LLVM checks; MSVC.

## Consequences

- GCC no longer reads the code: what only GCC warns of goes unseen, and the code
  is compiled by Clang (Apple's and LLVM's) and MSVC alone.
- `<flat_map>` and `<mdspan>`, which GCC 14 lacks, are there on Linux.
- TypeSanitizer stays off on Linux: one or two of its tests failed there.
- **The release wheel switches without its speed being measured** against GCC's:
  ruled by Tomas on 2026-12-01 ("no"), who was shown a plan for that benchmark.
  This page first made it a condition, the agent's. What is not known by it: a
  query that Clang's code runs slower would be seen by no test. Built and first
  run on 2026-12-01 (46761090785, 46761086217).
- **On arm64 the last digits of a float64 sum may differ** from the GCC wheel's:
  contraction is off in sqlearn's own C++ alone (ADR 0071), and the two
  compilers fuse DuckDB's differently. The bounds of ADR 0043 allow it.
- DuckDB's own test suite was not run on this build.
