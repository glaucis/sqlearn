---
type: spec
tags: [benchmarks, distributions, scipy, performance, float32, duckdb, sqlearn]
summary: "Benchmark plan comparing sqlearn's 64 native distribution functions against scipy on one thread and its float32 kernels against float64, with methodology, accuracy checks, run-cost forecast, and not-yet-run results."
related: [docs/specs/native-engine-phase-3b.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md, docs/adr/0071-fused-multiply-add-only-on-purpose.md, docs/adr/0053-sqlearn-ships-no-datasets.md, docs/adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md, validation/benchmarks/distributions.py, engine/bench/bench_dist.cpp]
mdindex: [type=d4f02e, tags=b72af3, summary=dc0e63, related=963311, qmd=ce08e5]
qmd: {metadata: {type: spec, tags: [benchmarks, distributions, scipy, performance, float32, duckdb, sqlearn], archived: false}}
---
# The distribution functions against scipy

The 64 distribution functions are DuckDB scalar functions in sqlearn's C++:
four families (the normal, Student's t, chi², F), eight kinds each (`pdf`,
`logpdf`, `cdf`, `logcdf`, `sf`, `logsf`, `ppf`, `isf`), in DOUBLE and in FLOAT
([the Phase 3b spec](../specs/native-engine-phase-3b.md), §4.1 and §4.5). Their
bar is at least scipy's speed on one thread. This page states whether they meet
it, and which of the float32 kernels earn their place.

**Not yet run.** The scripts are built and proven on 1,000 values; nothing has
been measured. Run them with `just bench local distributions deep` and
`just bench local bench_dist deep` (Tomas's go-ahead,
[ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), or with every due
benchmark on an idle machine, `just bench local all`
([ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md)).

Times measured on Windows x64 are to be read apart from the other places': the
functions fuse by `std::fma` alone
([ADR 0071](../adr/0071-fused-multiply-add-only-on-purpose.md)), and MSVC
without `/arch:AVX2` compiles it to the C runtime's software `fma`, correct but
slow.

## What is measured

**The functions**, by `validation/benchmarks/distributions.py`: each of the 64
over a column of 10,000,000 values against scipy's same function
(`scipy.stats.norm`, `t`, `chi2`, `f`) on the same values, FLOAT against scipy
on float32 input. Three timings each:

- **scipy**, one thread (it has no more);
- **sqlearn on one thread** (`SET threads = 1`), the like-for-like bar: a ratio
  sqlearn / scipy of at most 1;
- **sqlearn on every thread**, DuckDB's default, for what a user sees.

sqlearn's time is the whole query, `SELECT sum(sqlearn_norm_cdf(x, 0.5, 2.0))
FROM t` over an in-memory table; scipy's is the call over the numpy array of
the same column, its answer left in numpy. The values are made by the script
(sqlearn ships no datasets,
[ADR 0053](../adr/0053-sqlearn-ships-no-datasets.md)) from DuckDB's `hash`,
the same for every function of a family: for the forward kinds a value spread
over the family's range (the normal's −8 to 12 with mean 0.5 and standard
deviation 2, t's −8 to 8 with 7.5 degrees of freedom, chi²'s and F's 0 to 30
with 4.5, and 5.5 and 12), for `ppf` and `isf` a probability in (0, 1). Every
value is exact in a float, so the FLOAT column holds the DOUBLE column's values
and a FLOAT call is the DOUBLE call's same input.

**The float32 kernels**, by `engine/bench/bench_dist.cpp`: each kernel against
the float64 function with its answer rounded to float, over 200,000 float values
a call, on one thread, without DuckDB. The SQL FLOAT overloads are served by the
float64 function rounded until this shows a kernel faster (spec §4.1,
[ADR 0087](../adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md));
a kernel measured slower is removed after the run, the program's last column
naming which. The kernels are not reachable from SQL, which is why they are a
C++ program. It also holds each kernel's answers to the float64 function's,
rounded, within 8 float ULPs (each is within 4 of the exact value) before it
times anything.

Each (family, precision, method) of the script runs in an interpreter of its
own, timing its eight kinds: one warm-up and three runs, the median kept, with
the interpreter's peak memory. Every table is checked first.

## The check before the timing

sqlearn's answers are held to scipy's on the first 10,000 values of each table
before anything is timed: within 1e-6 of their size (1e-4 in FLOAT), or an
absolute 1e-9 (1e-6) for answers near 0. This is a sanity check, not a precision
one: scipy is less accurate than sqlearn's 4-ULP bar in places (its tails, the
`t` and `F` inverses), so a bound in ULPs would refuse right answers, and
sqlearn is checked against scipy's answers only to find a wrong one, off by
about its own size. The 4-ULP gate, against mpmath's values, is
`just validate local dist`. A refusal stops the run with the function named.

## The bar

At least scipy's speed on one thread, every function: the ratio sqlearn on one
thread / scipy at most 1, in the table's last column (`met` or `short`). A
shortfall is shown and ruled on by Tomas (spec §4.5). The 4-ULP bar is stricter
than scipy's accuracy and sqlearn pays for it (double-double steps, a
refinement), so some shortfall is a thing to expect, not to hide.

## What the run costs

Estimated from a trial, never from the benchmark: `python -m
validation.benchmarks.distributions --forecast` times one pass of the 64
functions at 1,000 and at 11,000 values (a few seconds), separates each
method's fixed cost from its cost a value, and scales it to 10,000,000 values,
four passes each (the warm-up and three runs).

- **Time**: the trial gave about 5e-5 s a value over the 64 functions for scipy,
  5e-4 s for sqlearn on one thread and 4e-4 s on every thread, which scale to
  about **38,000 s, 10 to 11 hours**. It is an upper bound: the trial ran on a
  Mac under a load of 22 to 35 on its 8 cores (2026-12-14), which slows every
  method and slows a one-thread method most, and a table of 10,000,000 values
  misses the cache a small one fits. On an idle machine, where the queue waits
  for the run to start (ADR 0081), expect well under that; how far under only
  the run shows. The C++ program is about 5 minutes (the trial's
  float64 function costs about 250 microseconds a value over the 32 functions, 6
  passes of 200,000 values).
- **Load**: the one-thread timings use one core, scipy's too; sqlearn on every
  thread uses all 8 cores for its third of the timing. The machine should be
  idle.
- **Memory**: each child holds the table, 10,000,000 rows of two DOUBLE and two
  FLOAT columns (240 MB), and scipy's the arrays of the two it times (160 MB)
  with their answers; a guess of under 2 GB until the run reads it. No disk
  beyond DuckDB's temporary files, which a sum over an in-memory table does not
  need.

If the time is more than Tomas wants, the value to change is `ROWS` in the
script (spec §4.5 says 10,000,000): the per-value costs above are the same at
1,000,000, a tenth of the time.

## Environment

Not yet run.

## Results

Not yet run.
