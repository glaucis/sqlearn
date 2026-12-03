---
type: note
tags: [benchmarks, performance, gram, duckdb, numpy, sqlearn]
summary: "Times sqlearn_gram against DuckDB's own SQL for the same count, means and XᵀX (and the old numpy method, for context) at 50, 200 and 500 columns of 1,000,000 rows, and once over Parquet four times DuckDB's memory_limit; the tables are empty until the benchmark is run on Tomas's go-ahead."
related: [docs/benchmarks/index.md, docs/specs/native-engine-phase-2.md, docs/benchmarks/gram-batches.md, docs/adr/archived/0058-a-gram-step-builds-xtx-in-numpy.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md]
---
# sqlearn_gram against DuckDB's SQL

`sqlearn_gram(x1, ..., xp)` is a DuckDB aggregate in sqlearn's C++ that
returns the count, the means and XᵀX of the centred columns in one pass
([the Phase 2 spec](../specs/native-engine-phase-2.md), §4.5). Its bar is to be
faster than DuckDB's own SQL for the same answer at every width. This page
states whether it is.

**Not run yet.** The benchmark is built and its tables below are empty: it runs
only on Tomas's go-ahead
([ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md),
[ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md)).
Run it with `just bench local gram deep`, or with every due benchmark on an
idle machine, `just bench local all`. It runs only where sqlearn_gram is built:
on macOS, with Accelerate, and on Linux, with OpenBLAS; elsewhere it says so
and measures nothing.

**Expected to take** about 10 minutes on this Mac (Apple M3, 8 cores, 16 GB),
estimated from first principles, not timed: about two of them making the data
and writing the Parquet file, about three for numpy's runs, at most a minute
for DuckDB's SQL (its cap), well under one for sqlearn_gram's, and the rest
for the check against the exact values (seconds) and the larger-than-memory
run (a few minutes, most of it numpy's spilled table). Every core is busy for
most of it; the memory peaks at about 6 GB (numpy's temporary table at 500
columns), and up to 10 GB of disk is used in the system's temporary folder,
removed at the end.

## What is measured

- **Data**, made in SQL (sqlearn ships no datasets,
  [ADR 0053](../adr/0053-sqlearn-ships-no-datasets.md)): column k of row i is
  `(hash(i * 4096 + k) % 2048) / 16`, multiples of 1/16 in [0, 128), mean about
  64, columns uncorrelated (the largest correlation between two columns,
  measured on the first 131,072 rows: 0.0075 at 20 columns, 0.0087 at 50).
  `hash(i, k)` was tried first and rejected: it combines its arguments so weakly
  that some columns are another's mirror image. Each width's rows are written
  once into a DuckDB file: 1,000,000 rows, and a sample of the first 131,072.
- **Methods**, each giving the count, the means and XᵀX:
  - *sqlearn_gram*: `SELECT sqlearn_gram(x0, ..., xp) FROM data`;
  - *DuckDB's SQL*: `count(*)`, `avg` of every column and `covar_pop` of
    every pair in one `SELECT`, the matrix assembled from it (`covar_pop`
    times n): at 500 columns, 125,250 `covar_pop` and 500 `avg`. No other SQL
    form replaces it: a two-pass or batched form would be another, slower
    method, not DuckDB's own answer;
  - *numpy*, for context: the old method of a Gram step
    ([ADR 0058](../adr/archived/0058-a-gram-step-builds-xtx-in-numpy.md), as
    [the batches' page](gram-batches.md) measured it), rebuilt in the script
    alone: the means in SQL, the centred rows numbered into a temporary table,
    fetched in batches of about 100 MB with `fetchnumpy`, numpy summing each
    batch's `bᵀb`.
- **Each method in an interpreter of its own**, which attaches the file
  read-only and answers one request at a time. A run is timed inside it, from
  the query to the answer in Python.
- **The cap**: DuckDB's SQL may take ten times sqlearn_gram's median at the same
  width, and at least 60 s, on the sample's check as on the timed runs. The
  floor is the agent's call after the first run: at 1 column sqlearn_gram took
  0.001 s, and a cap of 10 ms measured the child's process (its pipe and the
  query's setup), not DuckDB's work, so every width came out not finished. The
  cap is there so a statement of 125,250 aggregates cannot run for hours. Past
  it, its interpreter is killed (a statement DuckDB is still
  binding cannot be interrupted from within) and the run is recorded as *not
  finished*, counting as beaten. numpy has a guard of its own, 600 s a run,
  not part of the bar.
- **Out of memory**: a reference that DuckDB stops with its out-of-memory error
  is recorded as *out of memory*: DuckDB's SQL counts as beaten, as past the
  cap; numpy says only that. sqlearn_gram out of memory is a failure that stops
  the run. Each width's line is printed as soon as the width is done, so a later
  failure loses none of the times taken.
- **Same answers first.** Before a method is timed, its answer on the sample is
  measured against the exact values with the validation runner's own measures
  (`validation/sqlearn/gram/validate_gram.py`: a mean in its own ULPs, an entry
  of XᵀX in ULPs of its plain scale, sqrt(xtx_ii xtx_jj), since Phase 2's Task
  8c). The data make the exact values cheap: times 16 every value is an integer
  below 2,048, so the sums of values and of products are exact in doubles in any
  order. sqlearn_gram is refused past the runner's bounds (diagonal,
  off-diagonal and xty 16, mean 2). DuckDB's SQL and numpy are references, as in
  the runner: past four times those bounds each is reported as an *anomaly*, and
  the run goes on; past the worst case of a plain sum over the sample's rows
  (n + 1 ULPs of the scale, Higham's (n − 1)u with the products' own rounding),
  it is refused. Measured while the script was written (answers only, no
  timing), on this data: the sample, its first 131,072 rows, at 20 and at 50
  columns, on DuckDB's default threads, each method's worst entry against the
  exact values, in ULPs of the merged scale the runner used then (on this data
  about 4.5 times the plain scale on the diagonal: a mean of 64 beside a spread
  of 37). sqlearn_gram: 0.75 ULPs on the diagonal at both widths, and 0.005 and
  0.006 off it. DuckDB's SQL: 27.0 and 27.75 on the diagonal, 0.27 off it,
  Welford's update row by row. numpy: 37.75 on the diagonal at both widths, 1.17
  off it at 20 columns and 51.5 at 50, the sample in one batch through numpy's
  matrix product. Both references are therefore expected among the anomalies.
  The count must be exact for all. A refusal stops the run before that method is
  timed; the widths already done are printed. A sample on a part of the data
  past the cap is past it on all of it: that method is recorded as not finished
  without being run on the full data.
- **Times**: at each width, each method runs once as a warm-up and five
  times; the median is kept, on DuckDB's default threads.
- **Larger than memory**: 200 columns of 2,686,976 rows written to Parquet
  uncompressed, 4.3 GB, four times a `memory_limit` of 1 GiB. Row groups of
  8,192 rows bound the scan's buffers: in Phase 2's memory test DuckDB's
  default threads ran even a plain `sum` out of memory under a small limit
  with larger row groups, as each thread holds a row group's buffers. Here a
  thread's row group is 13 MB of doubles, so the default threads (8 here) fit
  in the limit, with room for each method's own memory, and the run measures
  the methods rather than the scan. numpy's temporary table spills to a
  folder beside the file. Each method runs once as a warm-up (the file then
  in the system's cache for all three alike) and once timed, the peak memory
  of its interpreter (`ru_maxrss`) beside the time. The others' answers are
  held to sqlearn_gram's as the sample's are to the exact values, its own
  bound added; every count must be the file's rows.

The machine's load before and after the run is recorded by the benchmark
queue ([ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), and a run
on a busy machine is marked as such.

## Environment

Not run yet.

## Results

Not run yet. Times in seconds; a ratio is a method's time over sqlearn_gram's,
so over 1 means sqlearn_gram is faster.

| Columns | sqlearn_gram (s) | DuckDB's SQL (s) | numpy (s) | SQL / sqlearn_gram | numpy / sqlearn_gram |
|---|---|---|---|---|---|
| 50 | | | | | |
| 200 | | | | | |
| 500 | | | | | |

Over Parquet, 200 columns of 2,686,976 rows, `memory_limit` 1 GiB:

| Method | Seconds | Peak memory (MB) |
|---|---|---|
| sqlearn_gram | | |
| DuckDB's SQL | | |
| numpy | | |

Anomalies, as the validation runner records them: not run yet.
