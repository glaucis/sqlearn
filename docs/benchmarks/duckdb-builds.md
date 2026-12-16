---
type: note
tags: [benchmarks, duckdb, performance, build, sqlearn]
summary: "Benchmark report comparing sqlearn's own DuckDB 2.0.1 build against the official duckdb 2.0.1 package on sqlearn's typical SQL workload, finding the two level within noise."
related: [docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/architecture/crash-reports.md, docs/architecture/stores.md, docs/adr/0071-fused-multiply-add-only-on-purpose.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, validation/_load.py]
mdindex: [type=edb465, tags=6338cc, summary=70dddc, related=682cd6, qmd=35ffa1]
qmd: {metadata: {type: note, tags: [benchmarks, duckdb, performance, build, sqlearn], archived: false}}
---
# sqlearn's DuckDB against the official one

sqlearn runs on its own DuckDB build: DuckDB 2.0.1 compiled from its source with
sqlearn's C++ in the same binary
([ADR 0061](../adr/0061-sqlearn-ships-its-own-duckdb-build.md)). This page
states what that build costs or saves against the official `duckdb` 2.0.1
package, on the SQL sqlearn's steps send. It measures and recommends nothing.
Measured once, on a machine a little above the idle bound: see
Environment.

## Why the comparison is fair

DuckDB's release is built unchanged: the submodules are never edited, and the
configure refuses one with local edits
([crash reports](../architecture/crash-reports.md)). The two builds therefore
run the same DuckDB code. What differs is the compiler, its options, and what
sqlearn links beside it. Each build runs in an interpreter of its own, so
nothing of sqlearn's is on the official one's path:

- sqlearn's: `uv run --locked python -I`;
- the official: `uv run --isolated --no-project --with duckdb==2.0.1 python
  -I`.

The environment of the second is a temporary folder uv removes itself. Its
wheel is downloaded once into uv's cache (`uv cache dir`), which is the "uv's
cache, the rest" row of [the stores](../architecture/stores.md): no store is
added.

## What is measured

The workload is the SQL sqlearn's steps send DuckDB. The choice is the
agent's, and Tomas may change it.

- **Data:** `range(10_000_000)` turned by `hash` into eight DOUBLE columns and
  one VARCHAR category of 1,000 values, so both builds see the same rows.
- **Queries**, in the order they run:
  1. *learn a scaler*: per column `avg`, `stddev_samp`, `min`, `max`, and
     `count(*)`;
  2. *learn a robust scaler*: `quantile_cont` at 0.25, 0.5 and 0.75 for each
     column;
  3. *learn the categories*: `GROUP BY` the category with `count(*)`;
  4. *apply*: a projection of `(x - mean) / sd` and a `CASE` on the category
     into a new table, then a count and a sum of the `CASE` as the answer;
  5. *save and read*: the table written to Parquet in a temporary folder, read
     back with a count and a compensated sum of absolute values.
- **Same answers first:** before any time is taken, each build answers every
  query over the same rows on one thread (so the order of a sum cannot differ);
  the rows must match: integers and strings exactly, floats within 1e-9 of the
  larger (1e-12 apart near zero). The bound is not exact bits because the
  official wheel's compiler may fuse a multiply and an add into one instruction
  where sqlearn's never does
  ([ADR 0071](../adr/0071-fused-multiply-add-only-on-purpose.md)), so `avg` and
  `stddev_samp` can end some bits apart with neither wrong. A difference stops
  the run and names the query; the widest distance seen between the builds'
  floats is printed in ULPs, for this page.
- **Times:** each query runs once as a warm-up, then five times, the two
  builds alternating, on DuckDB's default threads. The median is kept. The
  fourth and fifth times include the one extra query that returns the answer.
- **Versions:** both builds must report DuckDB 2.0.1; another version stops the
  run.

The machine's load before and after the run is recorded by the benchmark
queue ([ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)), and a
run on a busy machine is marked as such.

Reproduce, on Tomas's go-ahead, with `just bench local duckdb_builds deep`.
The first run downloads the official wheel from PyPI.

## Environment

2026-12-02, on this Mac: Apple M3, 8 cores, 16 GB, macOS 27.2.1, Xcode 27B52,
commit `2824eb9`. The load average was 2.1 when each run started, against the
queue's idle bound of 2.0 (a quarter of the cores, `validation/_load.py`): the
Claude app's own load, which did not fall in the queue's 30-minute wait. The
queue records such a run as loaded; it is published here on the agent's call, as
three runs agree (11:37, 12:06 and 12:29, all loaded), and is rerun on an idle
machine with the group's rewrite (ADR 0072). Widest distance between the builds'
floats: 0 ULPs, in every run.

## Results

Times are in seconds. A ratio under 1 means sqlearn's build is faster.

| Query | sqlearn's build (s) | The official build (s) | Ratio |
|---|---|---|---|
| learn a scaler | 0.176 | 0.173 | 1.02 |
| learn a robust scaler | 1.594 | 1.582 | 1.01 |
| learn the categories | 0.020 | 0.020 | 1.00 |
| apply | 0.291 | 0.274 | 1.06 |
| save and read | 0.483 | 0.491 | 0.98 |

The run of 12:29. The two earlier runs gave ratios within the same band, `apply`
the widest: 1.08 at 11:37 and 0.87 at 12:06. The two builds are level within
the noise of a loaded machine.
