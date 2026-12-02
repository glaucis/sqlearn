---
type: note
tags: [benchmarks, performance, hardening, libcxx, safety, sqlearn]
summary: "Measures what libc++'s hardening modes none, fast and extensive cost on five small operations over 1,000,000 elements, for Tomas to rule on the hardened standard library (ADR 0065); the table is empty until the benchmark is run on his go-ahead."
related: [docs/benchmarks/index.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/specs/native-engine-phase-1.md]
---
# The hardened standard library's cost

sqlearn's C++ is built with the standard library's own checks on, in every
build, release included, unless a benchmark proves a cost and an ADR accepts it
([ADR 0065](../adr/0065-safety-rules-for-the-cpp.md)). This page measures that
cost for libc++, the standard library of macOS, for Tomas to rule on. It
measures and recommends nothing. **Not yet run:** the table below is empty, and
no number on this page is a measurement.

## What each mode checks

libc++ chooses its checks per translation unit with `_LIBCPP_HARDENING_MODE`
(libc++'s Hardening documentation). A failed check ends the process: on this
Mac's libc++ (Apple clang 21) a trap, `SIGTRAP`, with no message.

- **none:** no checks. An index past the end reads whatever memory is there.
- **fast:** the checks that guard memory safety and cost little: an element
  access in range (`operator[]`, `front`, `back` of `vector`, `span`,
  `string_view`, `*` of an empty `optional`) and a valid input range. libc++
  meant it for production.
- **extensive:** fast's checks and more of the cheap ones that catch undefined
  behaviour without being security-critical: null arguments, overlapping
  ranges, an argument outside a function's domain, allocators that do not
  match.
- **debug**, not measured: every check, internal ones too, some of which change
  an algorithm's complexity. It is not meant for a release.

libstdc++, Linux's standard library, has one switch, `_GLIBCXX_ASSERTIONS`:
its bounds and precondition checks, much as libc++'s fast mode
(`_GLIBCXX_DEBUG` changes the ABI and is never used).

## Today's choice

`release` and `profile` build with **fast**; `dev`, `debug`, the sanitizer
flavours, `coverage` and `mutate` with **extensive** (spec §3.9 of
[the Phase 1 spec](../specs/native-engine-phase-1.md),
`engine/cmake/hardening.cmake`). On libstdc++ every flavour takes
`_GLIBCXX_ASSERTIONS`, and on MSVC `_MSVC_STL_HARDENING`.

## The question for Tomas

Does the release keep libc++'s **fast** mode, with the cost the table shows? Or
does it go to **extensive**, the mode the tests run, if its cost is as small, or
to **none**, which needs an ADR accepting the risk?

## What is measured

`engine/bench/bench_hardening.cpp`, with nanobench. Five operations, each
written once (`engine/bench/hardening_ops.hpp`) and compiled three times, once
under each mode, one translation unit each (`hardening_none.cpp`,
`hardening_fast.cpp`, `hardening_extensive.cpp`). Each file sets its mode
itself, before any header, and the build takes the flavour's mode off those
files alone, so their mode is the only one. Mixing modes in one program is
sound under libc++: every function it hides from the ABI carries the mode in
its symbol's tag, so the three copies never merge
(`engine/cmake/hardening.cmake`). The operations, each over 1,000,000
elements:

- **`sum_indexed`:** a `std::vector<double>` summed by `operator[]`;
- **`sum_span`:** the same through a `std::span<const double>`;
- **`at_positions`:** a gather, `values[positions[i]]`, the positions shuffled
  at run time, so the compiler cannot prove one in range;
- **`view_slices`:** a `std::string_view` walked in slices of 16 characters,
  each read at its `front` and `back`, then `remove_prefix`;
- **`optional_values`:** the present values of a span of
  `std::optional<double>`, one in four missing, read through `*`.

In the two loops bounded by the container's size the compiler proves the
index in range and drops the check: a release build's `fast` object holds
one trap, in `at_positions`. So the first two rows are expected near 1, and
`at_positions` is where a cost shows.

The program prints one table: each operation's median time per element under
each mode, and the ratios of fast and extensive to none. A Catch2 test
(`engine/tests/raw/test_hardening_modes.cpp`, in `just test local engine`)
proves the three modes give the same answers and that fast and extensive stop
an index past the end. The program is built in the release flavour, as
sqlearn's wheel is; the program's own driver code takes the flavour's mode.

The machine's load before and after the run is recorded by the benchmark queue
([ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), and a run on a
busy machine is marked as such.

Reproduce, on Tomas's go-ahead, with `just bench local bench_hardening deep`.

## Unmeasured: libstdc++ and Windows

The program, its three modes and their test are built only where the standard
library is libc++ (`SQ_STDLIB_IS_LIBCXX`, `engine/bench/CMakeLists.txt`), so
the cost of `_GLIBCXX_ASSERTIONS` on Linux, and of MSVC's STL hardening on
Windows, is not measured here, for two reasons:

- **One program cannot hold both modes there.** libstdc++ tags nothing with
  its mode: an inline function compiled with `_GLIBCXX_ASSERTIONS` in one file
  and without it in another is one symbol, and the linker keeps either copy, so
  a mode per file would not measure what it says (and breaks the one-definition
  rule). MSVC's STL is the same. Measuring them takes a program built twice,
  once with the switch and once without.
- **No machine here runs Linux or Windows.** They are built and tested on
  GitHub's runners alone
  ([ADR 0083](../adr/0083-linux-and-windows-on-github-alone.md)), and `bench`
  runs locally alone (the justfile's grammar). A shared runner's timings are
  noisy; measuring there is Tomas's to ask for.

## Environment

Not yet run.

## Results

Median nanoseconds per element. A ratio over 1 means the hardened mode is
slower than none.

| Operation | none (ns) | fast (ns) | extensive (ns) | fast / none | extensive / none |
|---|---:|---:|---:|---:|---:|
| sum_indexed | | | | | |
| sum_span | | | | | |
| at_positions | | | | | |
| view_slices | | | | | |
| optional_values | | | | | |
