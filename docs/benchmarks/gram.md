---
type: note
tags: [benchmark, sqlearn-gram, duckdb, performance, numpy, gram-matrix, memory]
summary: "Benchmark results comparing the sqlearn_gram C++ aggregate against DuckDB's own SQL and numpy for computing count, means and XᵀX at widths 1 to 500 columns, plus a larger-than-memory Parquet run, with method, environment and numerical anomalies."
related: [docs/specs/archived/native-engine-phase-2.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md, docs/adr/0053-sqlearn-ships-no-datasets.md, docs/adr/archived/0058-a-gram-step-builds-xtx-in-numpy.md, docs/benchmarks/gram-batches.md, docs/benchmarks/duckdb-builds.md, docs/benchmarks/hardened-library.md, validation/sqlearn/gram/validate_gram.py, validation/_load.py]
mdindex: [type=edb465, tags=5f1965, summary=7a7fde, related=2f9cca, qmd=b6f921]
qmd: {metadata: {type: note, tags: [benchmark, sqlearn-gram, duckdb, performance, numpy, gram-matrix, memory], archived: false}}
---
# sqlearn_gram against DuckDB's SQL

`sqlearn_gram(x1, ..., xp)` is a DuckDB aggregate in sqlearn's C++ that returns
the count, the means and XᵀX of the centred columns in one pass
([the Phase 2 spec](../specs/archived/native-engine-phase-2.md), §4.5). Its bar
is to be faster than DuckDB's own SQL for the same answer at every width. This
page states whether it is.

Measured once, on 2026-12-03, on a machine that was never idle: see
Environment. Rerun it with `just bench local gram deep` (Tomas's go-ahead,
[ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), or with every
due benchmark on an idle machine, `just bench local all`
([ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md)).
It runs only where sqlearn_gram is built: on macOS, with Accelerate, and on
Linux, with OpenBLAS; elsewhere it says so and measures nothing. The run took
380 s.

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

2026-12-03, on this Mac: Apple M3, 8 cores, 16 GB, macOS 27.2.1, BLAS from
Accelerate, commit `99bbdae`, `just bench local gram deep`, 380 s. The machine
was never idle: the Claude app and background agents were running, and the load
averages at the end were 5.03 (1 minute), 9.54 (5 minutes) and 9.28
(15 minutes), against the queue's idle bound of 2.0 (a quarter of the cores,
`validation/_load.py`). The times are therefore under load, as on the
[DuckDB builds](duckdb-builds.md) and
[hardened library](hardened-library.md) pages; the queue records the run as
loaded and keeps the benchmark due, for a rerun on an idle machine
([ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md)).

## Results

Times in seconds, as the script printed them: each the median of five runs
after a warm-up. A ratio is a method's time over sqlearn_gram's, so over 1 means
sqlearn_gram is faster.

| Columns | sqlearn_gram (s) | DuckDB's SQL (s) | numpy (s) | SQL / sqlearn_gram | numpy / sqlearn_gram |
|---|---|---|---|---|---|
| 1 | 0.001 | 0.001 | 0.007 | 1.0 | 4.7 |
| 2 | 0.002 | 0.004 | 0.014 | 1.7 | 6.5 |
| 5 | 0.005 | 0.015 | 0.032 | 2.9 | 6.1 |
| 10 | 0.008 | 0.050 | 0.061 | 6.0 | 7.3 |
| 20 | 0.018 | 0.178 | 0.200 | 9.8 | 11.0 |
| 50 | 0.040 | 1.061 | 0.614 | 26.5 | 15.3 |
| 200 | 0.286 | 18.387 | 1.805 | 64.3 | 6.3 |
| 500 | 1.240 | not finished | 7.352 | beaten | 5.9 |

Over Parquet, 200 columns of 2,686,976 rows, 4.31 GB, `memory_limit` 1 GiB (one
run after a warm-up; the peak is the child interpreter's `ru_maxrss`):

| Method | Seconds | Peak memory (MB) |
|---|---|---|
| sqlearn_gram | 0.998 | 938 |
| duckdb_sql | out of memory | 1604 |
| numpy | 25.140 | 2103 |

What it shows:

- At 1 column the two are level (1.0): one `covar_pop` and sqlearn_gram both
  take about a millisecond. From 2 columns sqlearn_gram is faster, 1.7 times,
  and the gap grows with the width, as the SQL keeps a state for every pair:
  26.5 times at 50 columns and 64.3 times at 200.
- At 500 columns DuckDB's SQL, 125,250 `covar_pop` in one statement, did not
  finish within its cap (ten times sqlearn_gram's 1.24 s, at least 60 s):
  beaten.
- Over the Parquet file, under a limit of 1 GiB, DuckDB's SQL ran out of memory,
  while sqlearn_gram ran in 1.0 s at a peak of 938 MB.
- numpy's old method, for context, is 4.7 to 15.3 times slower than
  sqlearn_gram, and 25.1 s over the Parquet file at 2,103 MB.

**The bar** (spec §4.5: faster than the SQL at every width) is met at every
width from 2 columns; at 1 column the two are equal (1.0), not faster. Whether
that meets the bar is Tomas's ruling.

### Anomalies

An anomaly is a reference (DuckDB's SQL or numpy) further from the exact value
than four times sqlearn_gram's bound for that kind of entry. It is reported,
never a failure; sqlearn_gram itself stayed within its bounds, or the run would
have stopped. As printed:

- at 2 columns, numpy: diagonal xtx[0][0] is 330 ULPs off (anomaly line 64)
- at 5 columns, numpy: diagonal xtx[0][0] is 330 ULPs off (anomaly line 64)
- at 10 columns, numpy: diagonal xtx[1][1] is 1.68e+04 ULPs off (anomaly line
  64)
- at 10 columns, numpy: off-diagonal xtx[0][8] is 141 ULPs off (anomaly line 64)
- at 20 columns, duckdb_sql: diagonal xtx[18][18] is 108 ULPs off (anomaly line
  64)
- at 20 columns, numpy: diagonal xtx[6][6] is 151 ULPs off (anomaly line 64)
- at 50 columns, duckdb_sql: diagonal xtx[42][42] is 111 ULPs off (anomaly line
  64)
- at 50 columns, numpy: diagonal xtx[6][6] is 151 ULPs off (anomaly line 64)
- at 50 columns, numpy: off-diagonal xtx[3][46] is 206 ULPs off (anomaly line
  64)
- at 200 columns, duckdb_sql: diagonal xtx[163][163] is 157 ULPs off (anomaly
  line 64)
- at 200 columns, numpy: diagonal xtx[16][16] is 160 ULPs off (anomaly line 64)
- at 200 columns, numpy: off-diagonal xtx[62][178] is 121 ULPs off (anomaly line
  64)
- at 500 columns, numpy: diagonal xtx[56][56] is 158 ULPs off (anomaly line 64)
- over the Parquet file, numpy: diagonal xtx[38][38] is 185 ULPs off (anomaly
  line 80)
