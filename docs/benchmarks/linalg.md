---
type: guide
tags: [benchmarks, linalg, lapack, numpy, eigh, performance, duckdb, pca]
summary: "Describes the benchmark plan comparing sqlearn's LAPACK-based linear algebra functions (eigh, cholesky, solve, inv) against numpy, including methodology, LAPACK driver variants, and the pass bar; results have not been run yet."
related: [docs/specs/native-engine-phase-3a.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md, docs/adr/0053-sqlearn-ships-no-datasets.md, validation/benchmarks/linalg.py, engine/bench/bench_linalg.cpp]
mdindex: [type=83ca68, tags=60378f, summary=ff022e, related=64cc40, qmd=d56639]
qmd: {metadata: {type: guide, tags: [benchmarks, linalg, lapack, numpy, eigh, performance, duckdb, pca], archived: false}}
---
# The linear algebra against numpy

`sqlearn_eigh`, `sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` are
DuckDB scalar functions in sqlearn's C++ over LAPACK, one matrix a row
([the Phase 3a spec](../specs/native-engine-phase-3a.md), §4.1 and §4.5).
Their bar is at least numpy's speed on one thread at every size. This page
states whether they meet it.

**Not yet run.** The script and the program are built; nothing has been
measured. Run them with `just bench local linalg deep` and
`just bench local bench_linalg deep` (Tomas's go-ahead,
[ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), or with every
due benchmark on an idle machine, `just bench local all`
([ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md)).
They run only where LAPACK is built: on macOS, with Accelerate, and on Linux,
with OpenBLAS; elsewhere the script says so and measures nothing.

## What is measured

The script, `validation/benchmarks/linalg.py`, has three parts.

- **The functions**, each against numpy's (`numpy.linalg.eigh`, `cholesky`,
  `solve`, `inv`) on the same matrix, at 10, 50, 200, 500, 1,000 and 4,096
  columns. The matrix is made by numpy's random generator (sqlearn ships no
  datasets, [ADR 0053](../adr/0053-sqlearn-ships-no-datasets.md)): entries
  uniform in ±1, mirrored so it is exactly symmetric, the diagonal raised by
  p + 1, so it is positive definite and well conditioned and all four
  functions take it. sqlearn's time is the whole SQL call over a table of one
  row, `SELECT (sqlearn_eigh(a)).values[1] FROM m` and its like: the LIST
  read into LAPACK's column-major block and the answer written back as LISTs,
  one entry fetched. numpy's time is the call alone, its answer left in numpy.
- **PCA's learn end to end**, at 50, 200 and 500 columns of 1,000,000 rows,
  Phase 2's sizes and data (gram's `hash` columns): sqlearn in one query,
  `sqlearn_eigh((sqlearn_gram(x0, ...)).xtx)`, against two steps,
  `sqlearn_gram` fetched into numpy, then numpy's `eigh`.
- **Many matrices at once**: the same per group, `GROUP BY` of 5 and of 64
  groups at 200 columns, against the groups' Gram matrices fetched and numpy's
  `eigh` in a loop; and 5 and 64 stored matrices of order 500 against
  numpy's `eigh` in a loop. A table of 64 rows is one row group, which one
  DuckDB thread scans, so its 64 calls would run one after another: each
  matrix is stored in a row group of its own (122,880 rows, the others
  NULL), and DuckDB hands its threads row groups, so the calls are shared
  among its threads, each on one core. Whether the `GROUP BY` spreads its
  groups' calls over the threads as well is for the run to show.

numpy is measured twice: on **one thread**, the bar, since each sqlearn call
runs on one core inside DuckDB's threads; and at **its defaults**, threaded,
for what a numpy user sees. On macOS numpy's library is Accelerate, which
`threadpoolctl` cannot see: one thread is set by `VECLIB_MAXIMUM_THREADS=1`
before numpy loads it (and `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS`,
`MKL_NUM_THREADS` for the other libraries), then held with
`threadpoolctl.threadpool_limits(1)`; the script prints what `threadpoolctl`
found. Threaded numpy and sqlearn run with every one of those variables
removed from their environment, so a shell that sets one cannot hold them to
one thread unseen; the script prints the variables each ran with.

Each method runs in an interpreter of its own, on files the script writes once.
Before any method is timed its answer is checked: sqlearn's residuals (A V − V
Λ, Vᵀ V − I, L Lᵀ − A, A x − b, A X − I) within the linalg group's test bounds,
64 · p · ε times the norms, before its runs; for PCA, the groups and the stored
matrices, every method's eigenvalues taken once, untimed, and held to sqlearn's
before any method is timed. A refusal stops the run. Then each runs once as a
warm-up and five times; the median is kept, with the interpreter's peak memory.

### The variants

What spec §4.2 leaves to measurement is timed by a C++ program,
`engine/bench/bench_linalg.cpp`, on the linalg group's core without DuckDB:

- `dsyevd` (the divide and conquer, numpy's and sqlearn's driver) against
  `dsyevr` (MRRR), at every size above;
- `dgesvx` (the expert driver, sqlearn's) against `dgesv` with `dgecon` for
  the rcond (numpy's `solve`, plus the rcond sqlearn returns), at every size;
- Accelerate's own threads on and off for one matrix of 1,000 and of 4,096,
  each function.

The variants exist only in a preset's build (the `SQ_LINALG_VARIANTS`
definition, set under `SQ_ENGINE_ONLY`), never in the module users get. Their
answers are held to the same bounds as sqlearn's by the linalg group's tests
(clustered and repeated eigenvalues among them, MRRR's weak point), and by
the program itself before each variant is timed, at the size and threading it
is timed at: the full Vᵀ V − I and A V − V Λ, L Lᵀ − A, A x − b, A X − I. A
wrong answer stops the program before any time of it is taken. The program's
matrices are made like the script's (symmetric, the diagonal raised by
p + 1) but by C++'s generator, not numpy's: the two tables are not on the
same inputs. On Linux the threaded variant is skipped: OpenBLAS is built
without threads of its own.

**dsyevr is not eligible, and dsyevd stays sqlearn's driver.** dsyevr misses
the orthogonality bound on some matrices. A random symmetric matrix of order
35 (RapidCheck seed 7800733060965781254 in the linalg tests) gives two of its
vectors, whose eigenvalues are 5.2 apart (no cluster), a
|v₁₂ᵀ v₁₃| of 8.4e-13, against the bound 64 · p · ε = 5.0e-13. dsyevd gives
1.8e-15 on the same matrix. Spec §4.2 takes dsyevr only where it passes the same
bounds, and it does not pass them in general. The program still times it, for
context, wherever its answer passes; where it misses, it prints "Not timed" with
the miss and goes on. Each size is five calls after a warm-up from order 500,
eleven epochs of at least 20 ms below it.

## The bar

At least single-threaded numpy's speed at every size, each function (a ratio
sqlearn / numpy one thread at most 1). Against threaded numpy, many matrices at
once should win (DuckDB's threads, one matrix a core), and one large matrix on
Linux is expected to lose (one core): that gap is shown and ruled on by Tomas.

## Environment

Not yet run.

## Results

Not yet run.
