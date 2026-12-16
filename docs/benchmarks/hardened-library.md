---
type: note
tags: [benchmark, libc++, hardening, performance, cpp, safety]
summary: "Benchmark report measuring the runtime cost of libc++ hardening modes (none, fast, extensive) over six operations, with the ruling to keep fast in release and extensive in tests, and noting libstdc++/MSVC are unmeasured."
related: [docs/adr/0065-safety-rules-for-the-cpp.md, docs/specs/archived/native-engine-phase-1.md, docs/adr/0063-the-engines-compute-libraries.md, docs/adr/0071-fused-multiply-add-only-on-purpose.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0083-linux-and-windows-on-github-alone.md, engine/bench/bench_hardening.cpp, engine/bench/hardening_ops.hpp, engine/bench/hardening_none.cpp, engine/bench/hardening_fast.cpp, engine/bench/hardening_extensive.cpp]
mdindex: [type=edb465, tags=d5a4bf, summary=8b5683, related=77abfb, qmd=2dd1fb]
qmd: {metadata: {type: note, tags: [benchmark, libc++, hardening, performance, cpp, safety], archived: false}}
---
# The hardened standard library's cost

sqlearn's C++ is built with the standard library's own checks on, in every
build, release included, unless a benchmark proves a cost and an ADR accepts it
([ADR 0065](../adr/0065-safety-rules-for-the-cpp.md)). This page measures that
cost for libc++, the standard library of macOS, for Tomas to rule on. It
measures and recommends nothing. Measured once, on a machine a little above
the idle bound: see Environment.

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
[the Phase 1 spec](../specs/archived/native-engine-phase-1.md),
`engine/cmake/hardening.cmake`). On libstdc++ every flavour takes
`_GLIBCXX_ASSERTIONS`, and on MSVC `_MSVC_STL_HARDENING`.

## The question for Tomas

**Ruled (Tomas, 2026-12-02): "Keep it as is"**: libc++ `fast` in release,
`extensive` in tests, and `_GLIBCXX_ASSERTIONS` in every Linux flavour
([ADR 0065](../adr/0065-safety-rules-for-the-cpp.md)). The question as it was
put:

Does the release keep libc++'s **fast** mode, with the cost the table shows? Or
does it go to **extensive**, the mode the tests run, if its cost is as small, or
to **none**, which needs an ADR accepting the risk?

The Linux half of the ruling is open too: `_GLIBCXX_ASSERTIONS` is on in every
Linux flavour, release included. It is to be ruled either without numbers
(this program cannot measure it, see below) or after a runner measurement he
asks for. Only sqlearn's own sources take the mode: DuckDB's are built with
none in every flavour (the header of `engine/cmake/hardening.cmake`), so the
per-element cost here bounds only sqlearn's share of a real query, not the
whole of it.

**This program cannot price extensive's extra checks.** None of its six
operations reaches a check that extensive has and fast lacks (null arguments,
overlapping ranges, an argument outside a function's domain, allocator
mismatch): the fast and extensive objects hold identical traps. The extensive
column therefore equals fast's by construction, and a ratio near fast's is no
evidence that extensive costs nothing. Pricing extensive would need operations
that reach those checks; whether to add them is Tomas's to decide.

## What is measured

`engine/bench/bench_hardening.cpp`, with nanobench. Six operations, each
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
- **`at_positions`:** a gather, `values[positions[i]]` over doubles, the
  positions shuffled at run time, so the compiler cannot prove one in range;
- **`gather_integers`:** the same gather over `std::uint64_t`, whose adds take
  one cycle, so the check is not hidden behind a floating-point add;
- **`view_slices`:** a `std::string_view` walked in slices of 16 characters
  (its "per element" is per character),
  each read at its `front` and `back`, then `remove_prefix`;
- **`optional_values`:** the present values of a span of
  `std::optional<double>`, one in four missing, read through `*`.

### Which rows measure a check

The compiler removes a check it can prove always passes, so not every row
measures one. In the release build, every check of a mode that survives
compiles to one trap instruction (`brk` on Apple silicon), and the traps in
each function were counted on 2026-12-02 (Apple clang 21):

| Operation | none | fast | extensive | The check in release |
|---|---:|---:|---:|---|
| sum_indexed | 0 | 0 | 0 | removed: the loop is bounded by the size |
| sum_span | 0 | 0 | 0 | removed: the loop is bounded by the size |
| at_positions | 0 | 1 | 1 | kept, on each position |
| gather_integers | 0 | 1 | 1 | kept, on each position |
| view_slices | 0 | 0 | 0 | removed: each slice is proved non-empty |
| optional_values | 0 | 0 | 0 | removed: `*` follows `has_value()` |

How to read the ratios:

- **The four rows with no trap** measure no check. Their ratios should be 1
  up to noise; a ratio away from 1 there is noise or a change of code layout,
  not the cost of a check.
- **`at_positions`** keeps its check, but the check also stops the unroll by
  four that none gets (none's loop has five `fadd`, fast's one). Every mode
  adds the doubles in one serial chain, as sqlearn never lets the compiler
  reorder them ([ADR 0063](../adr/0063-the-engines-compute-libraries.md),
  [ADR 0071](../adr/0071-fused-multiply-add-only-on-purpose.md)), so the loop
  waits on each add's latency, and the check's cost mostly hides behind it.
- **`gather_integers`** is the row where a check's cost shows: integer adds
  are fast, and none may reorder them into several accumulators (ten `add`
  against fast's one). Its ratio is the cost of a check in a hot loop whose
  indexes the compiler cannot prove, lost unrolling included.

The counts can be redone once the release preset is built (in `engine/`,
`cmake --preset release && cmake --build build/release --target
bench_hardening`, with `tools/bin` first on the `PATH`), for each mode:

```sh
xcrun objdump -d --no-show-raw-insn \
  engine/build/release/bench/CMakeFiles/sq_hardening_modes.dir/hardening_fast.cpp.o \
  | awk '/^[0-9a-f]+ </{f=$2} /brk/{n[f]++} END{for(k in n) print n[k], k}'
```

It prints each function that holds a trap, by its mangled name, with its
count (the first function, `sum_indexed`, is labelled `ltmp0`).

The program prints one table: each operation's median time per element under
each mode (nanobench's time of one call over the 1,000,000 elements, divided by
them), and the ratios of fast and extensive to none. A Catch2 test
(`engine/tests/raw/test_hardening_modes.cpp`, in `just test local engine`)
proves the three modes give the same, exactly known answers, and that fast and
extensive stop an index past the end in both gathers. The program is built in
the release flavour, as sqlearn's wheel is; its own driver code takes the
flavour's mode.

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

2026-12-02, on this Mac: Apple M3, 8 cores, 16 GB, macOS 27.2.1, Xcode 27B52,
commit `2824eb9`. The load average was 2.1 when each run started, against the
queue's idle bound of 2.0 (a quarter of the cores, `validation/_load.py`): the
Claude app's own load, which did not fall in the queue's 30-minute wait. The
queue records such a run as loaded; it is published here on the agent's call, as
three runs agree (11:57 and 12:18, and the profile's run at 12:19, all loaded),
and is rerun on an idle machine with the group's rewrite (ADR 0072).

## Results

Median nanoseconds per element. A ratio over 1 means the hardened mode is slower
than none; read each row with the table of traps above. The extensive column
equals fast's by construction (see the question above), so it is not evidence
that extensive is free.

| Operation | none (ns/element) | fast (ns/element) | extensive (ns/element) | fast / none | extensive / none |
|---|---:|---:|---:|---:|---:|
| sum_indexed | 0.690 | 0.687 | 0.685 | 1.00 | 0.99 |
| sum_span | 0.691 | 0.687 | 0.685 | 0.99 | 0.99 |
| at_positions | 0.686 | 0.681 | 0.691 | 0.99 | 1.01 |
| gather_integers | 0.605 | 0.630 | 0.628 | 1.04 | 1.04 |
| view_slices | 0.050 | 0.050 | 0.050 | 1.00 | 1.00 |
| optional_values | 0.446 | 0.446 | 0.444 | 1.00 | 1.00 |

The run of 12:18. The profile's run (12:19) gave fast / none of 1.06 for
`gather_integers`, 0.99 for `at_positions`, and 0.94 to 1.01 for the four
rows whose check is removed: their spread is the noise. Where a check is kept,
it costs `gather_integers` 4 to 6 % and `at_positions` nothing measurable, its
cost hidden behind the additions' latency.
