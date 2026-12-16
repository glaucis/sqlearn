---
type: spec
tags: [native-engine, duckdb, gram-matrix, pca, blas, cpp, aggregate, numerics]
summary: "Archived, as-built spec for Phase 2 of the native engine: the sqlearn_gram and sqlearn_gram_target DuckDB aggregates computing XtX in one pass with inline centring, via Accelerate/OpenBLAS, with memory, validation and benchmark rules."
related: [docs/specs/native-engine.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/benchmarks/engine-profile.md, docs/architecture/stores.md, docs/architecture/validation.md, docs/architecture/engine-inventory.md, docs/architecture/libraries.md, docs/benchmarks/gram.md, docs/questions/archived/phase-2-review.md, tests/engine/test_gram_memory.py, engine/extension/src/gram_function.cpp, THIRD_PARTY.md]
mdindex: [type=d4f02e, tags=586763, related=ddbcd4, qmd=d4c009, summary=1b3dc9]
qmd: {metadata: {type: spec, tags: [native-engine, duckdb, gram-matrix, pca, blas, cpp, aggregate, numerics], archived: true}}
---
# Native engine, Phase 2: `sqlearn_gram`

Status: approved by Tomas (2026-12-02: "Approve it"); built, and archived as
built (2026-12-03). Issue [#80](https://github.com/glaucis/sqlearn/issues/80).
It revises Phase 2 of the [native engine spec](../native-engine.md) (§4) for
[ADR 0073](../../adr/0073-the-old-python-moves-to-old-python.md): the old Python
no longer runs, so there is no PCA step to move onto the function and no Python
to compare it with.

## 1. Why

sqlearn runs a scikit-learn-like library as SQL inside DuckDB, so it works on
data larger than memory and a whole pipeline can run as one query. Where DuckDB
lacks something, sqlearn adds a C++ function of its own; where DuckDB has it,
sqlearn uses it, or replaces it only where a benchmark shows its own faster
(ADR 0002, 0060).

XᵀX of centred columns is the first such function. It is what PCA learns from,
and later linear and ridge regression; plain SQL computes it one pair of
columns at a time (`covar_pop`, 20,100 pairs at 200 columns), which profiling
of the old Python showed to be its heaviest path (27 to 37 % of PCA's learn was
Python's share, `docs/benchmarks/engine-profile.md`).

It is built first, before the rebuild's groups (Tomas, 2026-12-02: "Kernel
first", then "ok agreed"), because it needs no pipeline and tests what is most
likely to go wrong: a parallel DuckDB aggregate in C++, Accelerate and
OpenBLAS, float64 results against exact values, the hardened library on a real
loop, memory under DuckDB's limit, and a benchmark that means something. G1 and
the groups after it are then designed around a real user of them.

## 2. Goals, non-goals, anti-goals

**Goals**

- `sqlearn_gram(a, b, ...)`, a DuckDB aggregate: one pass over the rows, the
  centring done inside, returning the count, the means and XᵀX of the centred
  columns. `sqlearn_gram_target(y, a, b, ...)` also returns Xᵀy and the
  target's own sums.
- Faster than DuckDB's own SQL for the same result, at every width measured.
- Within a measured ULP bound of the exact answer on every platform built.
- Memory set by the number of columns, never by the number of rows, counted
  against DuckDB's `memory_limit`.

**Non-goals**

- PCA, or any `sq.` API: PCA returns with its group (G7), its `eigh` with
  Phase 3. The function is reached from SQL until then.
- A GPU version: float64 runs on the CPU (ADR 0063), and Apple's GPUs have no
  float64 arithmetic.
- Windows: it follows [#89](https://github.com/glaucis/sqlearn/issues/89), the
  MSVC build. Until then the function is built for macOS and Linux.
- Weights, sparse input, decimals kept as decimals, and many-group use (below).

**Anti-goals** (a failure even if it works)

- A second read of the data.
- Memory that grows with the rows, or memory DuckDB does not see.
- A row with a missing value dropped without a word (ADR 0046).
- A result further from the exact answer than its bound.
- Slower than the plain SQL it replaces.

## 3. Approaches

**How the data enters the function** (Tomas, 2026-12-02: "ok b"):

- **A. One list argument, `sqlearn_gram([a, b, c])`**, the form the native
  engine spec sketched. DuckDB builds a list for every row, which the function
  then unpacks: an extra copy of all the data, against DuckDB's own pattern.
- **B. One argument per column, `sqlearn_gram(a, b, c)`. Chosen.** DuckDB's
  own aggregates take their columns so (`covar_pop(a, b)`): each column's
  vector is read where DuckDB holds it, and the call shares a `SELECT` with
  other aggregates, so it fuses into one query.
- **C. A table function, `FROM sqlearn_gram('data')`.** Dropped: it cannot
  share a `SELECT` with other aggregates, so it cannot fuse.

**Who removes the means** (Tomas, 2026-12-02: "b"):

- **Two passes:** the means by one query, then `sqlearn_gram(a - 1.5, ...)`.
  Simple, but it reads the data twice.
- **One pass, centring inside. Chosen.** Each thread keeps a running count,
  means and centred sums, and two partial results merge exactly by Chan's
  pairwise formula, as DuckDB's own `covar_pop` merges its states.

**What it must beat** (Tomas, 2026-12-02: "fine, agreed"): DuckDB's own SQL for
the same result is the bar; the old numpy method, rebuilt as a benchmark-only
script, is reported beside it for context.

## 4. Decisions

### 4.1 The functions

- **`sqlearn_gram(x1, ..., xp)`**: p ≥ 1 arguments, each a number. Every
  numeric type is accepted and computed as DOUBLE (DuckDB casts it at bind).
  Anything else (text, a list, a date) is refused when the query is bound, with
  `Why:` and `Fix:` lines.
- **`sqlearn_gram_target(y, x1, ..., xp)`**: the same, with the target first
  (the agent's call: a separate name says which argument is the target, where
  a convention on one name would not).
- **Result** (the agent's call): a STRUCT, so each part is named in the SQL:
  - `n` BIGINT, the rows;
  - `mean` DOUBLE[] (a LIST of p), each column's mean;
  - `xtx` DOUBLE[][] (a LIST of p LISTs of p), Σ (x − mean)(x − mean)ᵀ, not
    divided by n or n − 1,
    so each caller picks its divisor; the whole matrix, both triangles equal;
  - with a target, also `y_mean` DOUBLE, `xty` DOUBLE[] (a LIST of p),
    Σ (x − mean)(y − y_mean), and `yty` DOUBLE, Σ (y − y_mean)²: what linear
    regression and R² need, and nearly free once the rest is summed.
  - LIST, not DuckDB's fixed-size ARRAY (the builder's measurement, Task 2):
    DuckDB allocates an ARRAY result for 2,048 rows at once, 655 MB at 200
    columns, 275 GB at 4,096.
- **No rows**: the result is NULL, as DuckDB's `covar_pop` gives (the agent's
  call).
- **A missing value** (NULL or NaN) or an infinite one in any argument stops
  the query with `Why:` (the matrix is of every row's values; a dropped row
  would change it silently, ADR 0046) and `Fix:` (filter the rows, or impute
  first). Not skipped, as `covar_pop` skips NULL pairs: a pairwise skip makes a
  matrix whose entries count different rows (the agent's call).
- **Width**: at most 4,096 columns, refused above at bind with `Why:` (the
  state is p² doubles per thread, 128 MB at 4,096) and `Fix:` (fewer columns,
  or a feature selection first). The constant is the agent's call, named in the
  code and tested at its edge.
- **Memory checked at bind** (Tomas, 2026-12-02: "Yes"): from DuckDB's
  `memory_limit`, the function estimates the least memory a call that reads
  at least one row needs, on one thread (its state's moments, with the arena's
  rounding, the block's own cross-products and the block), and refuses at
  bind, before a row is read, when even that exceeds the limit, with `Why:`
  (the estimate and the limit) and `Fix:` (a `memory_limit` above it, or fewer
  columns). It changes nothing itself (ADR 0046). It is a lower bound, never
  refusing a call that would run (the agent's call, after Task 8b's review):
  DuckDB knows at bind neither the rows nor how many threads will work (a
  table smaller than a row group scans on one), a `GROUP BY`'s groups nor the
  query's other operators, so DuckDB's own refusal at the limit stays the
  guard; the merged state is allocated after the blocks are freed and the
  result is not counted by DuckDB, so neither adds to the peak. Statements
  that only bind (`PREPARE`, `CREATE VIEW`, `EXPLAIN`) are refused alike. A
  call over input that turns out empty would have run; bind cannot know it.
  Choosing threads and passes from memory is the planner's (ADR 0087). The
  ceiling stays 4,096; raising it waits for column batches (#97).
- **`GROUP BY`** works, one state per group, meant for a few groups: the folds
  of a cross-validation, a handful of segments. It is tested with a few groups;
  a query with very many groups fails cleanly at `memory_limit` (below), not by
  exhausting the machine.

### 4.2 Inside: one DuckDB aggregate

A standard DuckDB aggregate (`AggregateFunction`), registered in the sqlearn
extension beside `sqlearn_version`, of four parts:

| Part | What it does |
|---|---|
| state | n, a shift per column and the means past it, the p × p centred cross-products (and the target's) |
| update | each chunk (up to 2,048 rows) of every argument's vector: its values copied into a block, the chunk's own count and means, its centred values written into a second block, the block's cross-products by `cblas_dsyrk` into a p × p matrix of the block's own (beta 0), and with a target its Xᵀy by `cblas_dgemv`, then added to the state by Chan's formula |
| combine | two states merged by the same formula: a rank-1 correction of XᵀX by `cblas_dsyr`, and of the target's cross terms by a scaled sum in sqlearn's own C++ (`add_scaled`) |
| finalize | the STRUCT; the lower triangle filled from the upper |

- **The merge** (Chan, Golub and LeVeque, 1979): for parts a and b,
  n = n_a + n_b, δ = mean_b − mean_a, mean = mean_a + δ n_b / n, and
  M = M_a + M_b + δ δᵀ n_a n_b / n.
- **A shift per state** (Tomas, 2026-12-02: "maximum performance. But not
  sacrifice accuracy", Task 8c): a state keeps its first block's means as a
  fixed shift s and its means as s plus the means of x − s, δ between two
  states as (s_b − s_a) + (r_b − r_a), and centres a block as (x − s) − c̄.
  Kept as one double near the offset, a mean was rounded there, and each
  merge's correction carried that rounding into M to first order: 1.2e6 to
  8.2e6 ULPs of sqrt(xtx_ii · xtx_jj) on a mean of 1e9 with a spread of 1,
  9.1 with the shift. No second read; p (+ 1) doubles more a state, O(p) more
  work a block and a merge, and one subtraction more a value in the centring
  pass.
- **The blocks**: two copies of the chunk, column after column, each at most
  2,048 × p doubles (3.3 MB at 200 columns): its values as read, then its
  centred values. DuckDB's vectors are read-only and shared, and the centred
  values are new numbers that must be written somewhere; the values are copied
  first so that every one is checked (NULL, NaN, infinity) before any state
  changes, and so that the rows of a `GROUP BY` are gathered state by state.
  Both, with the block's own cross-products below, are taken for each update
  slice from DuckDB's counted allocator (the allocator under the aggregate's
  arena) and given back when the slice is added (`update_slice` in
  `engine/extension/src/gram_function.cpp`). Constant and dictionary vectors
  are read through DuckDB's unified format; their values are written into the
  block like any other.
- **The block's own cross-products** (Tomas, 2026-12-02: "Yes", option B):
  summing each block straight into the state let rounding build up over every
  row on correlated columns (1,776 ULPs off the diagonal at 131,072 rows on
  mirror-image columns, measured in Task 8). Each block's cross-products are
  summed into a p × p matrix of their own, then added once, so the state takes
  one addition per 2,048 rows. It costs one more p × p per working thread
  (2 MB at 500 columns, 128 MiB at 4,096), in the per-slice working memory,
  not per group, and well under 1 % of the arithmetic. A strongly correlated
  dataset joins the validation.
- **Memory through DuckDB**: the state's matrices and block come from DuckDB's
  allocator (the aggregate's `ArenaAllocator` or the buffer manager), never the
  heap directly, so they count against `memory_limit` and a query that would
  exceed it is refused by DuckDB with its own error.
- **No copy of the data otherwise**: an ungrouped aggregate streams. DuckDB
  reads a chunk, the update folds it in, the chunk is freed. 20 GB of Parquet
  under a 2 GB limit holds only the states and each working thread's slice:
  about 7.2 MB per thread at 200 columns (899,800 doubles: the values' block,
  409,600; the centred block and the block's own p × p, 449,600,
  `scratch_doubles`; the state's moments and merge memory, 40,600), as
  `least_bytes` counts one thread.
- **Raw memory** lives in `engine/src/raw/` (ADR 0065): the block and the
  matrices as spans over it; the BLAS calls take pointers only there.
- **The C++ layout** follows Phase 1's groups (`sq_add_group`): a group for the
  function's pure core (the state, the merge, the block, testable without
  DuckDB) and its registration in the extension. Names and files are the
  builder's.

### 4.3 The maths libraries

- **macOS: Accelerate** (`cblas_dsyrk`, `cblas_dsyr`, `cblas_dgemv`), the
  system's, nothing to ship. It uses the matrix units of Apple silicon itself.
  Single-threaded inside each DuckDB thread (`BLASSetThreading`), so DuckDB's
  threads are the only parallelism (ADR 0063).
- **Linux: OpenBLAS** (BSD-3-Clause), linked statically into the module,
  single-threaded (a build without its own threads, or set to one at load), a
  row in `THIRD_PARTY.md` with its licence's SHA-256, checked by
  `just build local package` (ADR 0066). Its source and pin are the builder's
  call within the rules: a pinned release with a checksum (the pixi lock, or a
  submodule built by CMake), its folder on `docs/architecture/stores.md`
  (ADR 0082), and nothing fetched on the user's machine (ADR 0006, 0061).
- **OpenBLAS picks its code per processor** (Tomas, 2026-12-02: "a"): its
  dynamic dispatch stays on, so each Linux machine (Intel, AMD, Arm) runs the
  version tuned for it, and results agree across machines within the
  validation's bound, not bit for bit. A fixed baseline version for every
  machine would give the same bits several times slower, a sameness sqlearn
  does not have anyway: DuckDB already merges threads in the order they
  finish (ADR 0043). This is the run-time choice ADR 0062 allows, the tests
  proving the answers.
- **The same C++ everywhere**: only the library under `cblas_*` differs, chosen
  by the build.
- **The libraries' own scratch** (the agent's call, after Task 4's review):
  OpenBLAS keeps a work buffer per calling thread for the life of the process,
  outside DuckDB's `memory_limit` (mapped lazily; about 2 MiB resident a
  thread at 500 columns, about 9 MiB at 4,096, measured from its source), and
  Accelerate has comparable scratch of its own, undocumented. It is accepted as
  a bounded exception to "memory DuckDB does not see": it grows with the
  threads and the width, never with the rows, and avoiding it would mean
  patching the library. More than 512 threads is refused at bind, as OpenBLAS
  stops past 1,024 calling threads; the setting is read at bind, so a
  statement prepared before `SET threads` is raised, or several connections
  at once, are not counted.
- **Numerics**: no `-ffast-math`, no FMA contraction in sqlearn's own code
  (ADR 0063, 0071); what the library does inside is the library's, and the
  validation bound covers it. Results are repeatable within rounding across
  runs, as DuckDB merges threads in the order they finish (ADR 0043), and
  Accelerate and OpenBLAS may differ in their last digits.

### 4.4 Tests and validation

- **C++ tests** (Catch2, RapidCheck) of the core without DuckDB: the merge of
  any split of the rows equals the whole within the bound, in any order; a
  chunk of one row; constant columns (xtx zero); huge offsets with a small
  spread, where centring matters (mean 1e9, spread 1); the width at its edge.
- **SQL tests** (sqllogictest, `engine/extension/test/sql/`): the result's
  shape and names; NULL, NaN and infinite values refused with `Why:` and
  `Fix:`; text refused at bind; no rows giving NULL; `GROUP BY` of a few groups;
  the target's form; a `SELECT` with `sqlearn_gram` beside other aggregates.
- **Fuzzing** (libFuzzer, ADR 0065): the core's update and merge over random
  chunks: NaN, ±inf, denormals, huge and empty inputs; no crash, the refusals
  as specified.
- **Sanitizers and the hardened library** in the presets that have them, as
  every group (ADR 0065).
- **Memory**: a test over data larger than a small `memory_limit` (rows from
  `range()`, ADR 0053), checked by DuckDB's own accounting, not a process's
  peak (which moves by more than a leak between identical runs): under one
  48 MB limit, the same call runs over 32 MB of doubles and over eight times
  as many rows, counting every row, and DuckDB's memory in use is no higher
  after each query than before it (`tests/engine/test_gram_memory.py`).
- **Validation runner** (`validate_gram`, `docs/architecture/validation.md`):
  the canonical value exact, in `Fraction` (every entry is rational), against
  sqlearn's value, on datasets the runner makes, including the ill-conditioned
  ones above. Each entry's error is measured against the scale of its row and
  column, in ULPs of sqrt(xtx_ii · xtx_jj) (the agent's call): an entry whose
  exact value is near zero, for two columns nearly uncorrelated, has no bound in
  its own ULPs, as cancellation leaves it any size, and this is the scale
  standard error analysis bounds it by. The means, n and the diagonal are
  measured in their own ULPs; DuckDB's `covar_pop` × n measured beside it as the
  plain-SQL reference, and on one thread to place any drift. Bounds set from
  measurement; loosening one needs a written reason. On macOS here and on Linux
  on GitHub's runners.

### 4.5 The benchmark

A page, `docs/benchmarks/gram.md`, and its script under
`validation/benchmarks/`, run only on Tomas's go-ahead (ADR 0072, 0081):

- **sqlearn_gram** against **DuckDB's SQL for the same result**: `count`,
  `avg` and `covar_pop` of every pair in one `SELECT`, the whole matrix
  assembled from it. At 50, 200 and 500 columns of 1,000,000 rows (the sizes
  the old engine profile measured), made in SQL.
- **The old numpy method** for context, rebuilt in the script alone: DuckDB
  streams batches and numpy sums XᵀX, as ADR 0058's step did.
- **Larger than memory**: one run over Parquet several times DuckDB's
  `memory_limit`, recording the peak memory beside the time.
- At 500 columns the SQL is 125,250 `covar_pop` and 500 `avg` in one
  statement, which may take very long to bind or run: it gets a time cap of
  ten times sqlearn_gram's own time and at least 60 s (the agent's call after
  the first run: a cap of milliseconds measured the process, not the query),
  and a run that does not finish within it
  is recorded as such, counting as beaten (the agent's call). No other SQL
  form replaces it: a two-pass or batched form would be a different, slower
  method, not DuckDB's own answer.
- The bar: faster than the SQL at every width. Recorded with the load and the
  machine, as every page.

## 5. What changes elsewhere

- `docs/specs/native-engine.md` §4: Phase 2 points here; its row in the phase
  table says what it now is.
- `docs/architecture/engine-inventory.md` "Phase 2 first": the same.
- An ADR for the function's form and its one-pass centring (B, inside), and
  ADR 0058's status: its numpy Gram step is gone with the old Python (ADR
  0073), so it is archived as superseded by it.
- `THIRD_PARTY.md` and `NOTICE` (OpenBLAS); `docs/architecture/libraries.md`
  (its row); `docs/architecture/stores.md` (its folder, if any).
- Issue #80's text, and `HANDOFF.md`.

## 6. Left to the builder

- The files, groups and names inside the C++, within §4.2.
- ARRAY or LIST for the result's fixed-width parts, by what binds cleanly in
  DuckDB 2.0.1.
- How OpenBLAS is obtained and pinned, within §4.3's rules.
- The block's layout (column-major or not) and the BLAS arguments, by measured
  speed, keeping the results within the bound.
- The datasets of the validation runner and their bounds, by measurement.
- The plan's order of tasks, written with superpowers:writing-plans.

## 7. Done when

- Both functions answer as §4.1 says, in sqlearn's DuckDB on macOS and Linux.
- The C++ tests, SQL tests, fuzzing, sanitizers and the memory test pass;
  `validate_gram` passes on macOS and on Linux.
- The benchmark page is published from a run on Tomas's go-ahead, faster than
  the SQL at every width, or the shortfall shown and ruled on by Tomas.
- §5's documents updated; `just verify local` passes; #80 closed with its
  summary.

Met (2026-12-03). The benchmark's first run (under load) is level with
DuckDB's SQL at one column, about 1 ms per million rows with sqlearn_gram's
answer the more accurate, and faster from two columns up; Tomas ruled the tie
accepted ("on first we are same speed, but better accuracy, then ours: simple
as"). He kept every ruling the agent made during the build
(`docs/questions/archived/phase-2-review.md`: "All rulings good"), and ADR
0064's bit-for-bit rule for the GPU ("I want bit for bit if possible").
