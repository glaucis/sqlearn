---
type: adr
tags: [duckdb, aggregate, gram-matrix, blas, pca, numerical-stability, memory-limit]
summary: "Decides that sqlearn_gram is a single-pass DuckDB C++ aggregate taking one argument per column, computing centred XtX with Chan merging, per-block dsyrk sums and a shift, with bind-time column and memory limits."
related: [docs/adr/archived/0058-a-gram-step-builds-xtx-in-numpy.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md, docs/questions/archived/phase-2-review.md, docs/specs/archived/native-engine-phase-2.md]
mdindex: [type=0fc814, tags=038bec, summary=40a482, related=cee820, qmd=cf5023]
qmd: {metadata: {type: adr, tags: [duckdb, aggregate, gram-matrix, blas, pca, numerical-stability, memory-limit], archived: false}}
---
# 0088: `sqlearn_gram` is an aggregate of one argument per column

Status: accepted (2026-12-03). Decided by Tomas on 2026-12-02 for the form
(one argument per column, "ok b"), the centring (one pass, inside, "b"), the
block's own cross-products ("Yes", option B), the shift ("maximum performance.
But not sacrifice accuracy"), the bind-time memory check ("Yes") and the bar
(DuckDB's own SQL, "fine, agreed"); the rest are the agent's calls, marked
below and listed for his review in
[Phase 2: what to review](../questions/archived/phase-2-review.md). Replaces
[ADR 0058](archived/0058-a-gram-step-builds-xtx-in-numpy.md), whose numpy Gram
step went with the old Python
([ADR 0073](0073-the-old-python-moves-to-old-python.md)). The spec is
[Phase 2](../specs/archived/native-engine-phase-2.md); issue
[#80](https://github.com/glaucis/sqlearn/issues/80).

## Context

XᵀX of centred columns is what PCA and linear regression learn from. Plain SQL
computes it one pair of columns at a time (`covar_pop`: 20,100 pairs at 200
columns); ADR 0058 summed it in numpy from batches DuckDB streamed, which read
the data twice or copied it through Python. The function had to be one DuckDB
aggregate in C++, so that it fuses into one query beside other aggregates, reads
each column where DuckDB holds it, and counts its memory against DuckDB's
`memory_limit`.

## Decision

- **An aggregate with one argument per column** (Tomas, "ok b"):
  `sqlearn_gram(x1, ..., xp)`, and `sqlearn_gram_target(y, x1, ..., xp)` with
  the target first (the agent's call). Not one list argument (a list built for
  every row, an extra copy of the data), not a table function (it cannot share
  a `SELECT` with other aggregates, so it cannot fuse). Every numeric type is
  accepted and computed as DOUBLE; anything else is refused at bind.
- **One pass, the centring inside** (Tomas, "b"): each state keeps a count,
  means and centred cross-products, and two states merge by Chan, Golub and
  LeVeque's formula, as DuckDB's `covar_pop` merges its own.
- **Each block's cross-products summed apart** (Tomas, "Yes", option B): a
  block of up to 2,048 rows gets its own p × p matrix (`cblas_dsyrk`, beta 0),
  added once to the state. Summing straight into the state let rounding build
  up on correlated columns.
- **A shift per state** (Tomas, "maximum performance. But not sacrifice
  accuracy"): the state keeps its first block's means as a fixed shift and its
  means as the shift plus the means of what is left. Without it, data with a
  mean of 1e9 and a spread of 1 lost the answer to the means' rounding.
- **The result is a STRUCT of LISTs** (the agent's call): `n`, `mean`, `xtx`
  (the whole matrix, not divided), and with a target `y_mean`, `xty`, `yty`.
  LIST, not fixed-size ARRAY: DuckDB allocates an ARRAY result for 2,048 rows
  at once, 655 MB at 200 columns.
- **No rows give NULL**, as `covar_pop` does (the agent's call).
- **NULL, NaN and infinite values stop the query** with `Why:` and `Fix:`
  (ADR 0046; the agent's call): skipping them pairwise would make a matrix
  whose entries count different rows.
- **At most 4,096 columns**, refused at bind (the agent's call): the state is
  p² doubles.
- **The memory is checked at bind for one thread** (Tomas, "Yes"; counting one
  thread is the agent's call): the least memory a call that reads one row needs,
  refused with `Why:` and `Fix:` when even that exceeds `memory_limit`. DuckDB
  knows neither the rows nor the threads at bind, so counting every thread
  refused queries that would run. Choosing threads and passes is the planner's
  ([ADR 0087](0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md),
  [#97](https://github.com/glaucis/sqlearn/issues/97)).
- **Also the agent's calls**: moving windows (`ROWS BETWEEN`) are refused;
  more than 512 threads is refused at bind (OpenBLAS crashes past 1,024); the
  BLAS libraries' own scratch (about 2 MiB a thread at 500 columns) is
  accepted outside `memory_limit`.
- **BLAS does the arithmetic**: Accelerate on macOS, OpenBLAS on Linux,
  single-threaded inside each DuckDB thread, picking its code per processor
  (Tomas, "a"), so answers agree within the validation's bound, not bit for
  bit (ADR 0043).

## Consequences

- One pass over the data, memory set by the columns and threads, never the
  rows; the function reaches users from SQL only until PCA returns with its
  group (G7).
- The widest call needs about 470 MB a thread, and wider ones wait for column
  batches (#97).
- Windows waits for [#89](https://github.com/glaucis/sqlearn/issues/89).
- The numpy Gram path no longer exists; ADR 0058 is archived.
