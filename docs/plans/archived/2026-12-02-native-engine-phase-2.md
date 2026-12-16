---
type: task
tags: [gram, duckdb, blas, aggregate, c++, validation, benchmark, fuzzing]
summary: "Implementation plan for Phase 2 of the native engine: building the sqlearn_gram and sqlearn_gram_target DuckDB aggregates in C++ with BLAS, covering moments, extension, OpenBLAS on Linux, fuzzing, memory tests, validation and benchmarking."
related: [docs/specs/archived/native-engine-phase-2.md, engine/src/raw/blas.hpp, engine/src/gram/moments.hpp, engine/extension/src/gram_function.cpp, engine/extension/src/sqlearn_extension.cpp, validation/sqlearn/gram/validate_gram.py, validation/benchmarks/gram.py, THIRD_PARTY.md, docs/architecture/stores.md, docs/architecture/validation.md, docs/specs/native-engine.md, docs/architecture/engine-inventory.md]
mdindex: [type=0ebb42, tags=d11bfb, related=e71fe4, qmd=346e06, summary=eaf878]
qmd: {metadata: {type: task, tags: [gram, duckdb, blas, aggregate, c++, validation, benchmark, fuzzing], archived: true}}
---
# Native engine Phase 2: `sqlearn_gram` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [x]`) syntax for tracking.

**Goal:** Build `sqlearn_gram(x1, ..., xp)` and
`sqlearn_gram_target(y, x1, ..., xp)`, DuckDB aggregates in C++ that return the
count, the means and XᵀX of the centred columns in one pass, faster than
DuckDB's own `covar_pop` SQL.

**Architecture:** A pure C++ group, `gram`, holds the moments: a view over
caller-owned doubles, updated a block of rows at a time with BLAS (`dsyrk`)
and merged by Chan's formula; it knows nothing of DuckDB. The BLAS calls live
in the raw layer (`engine/src/raw/blas.*`), the one place a pointer is passed.
The sqlearn extension registers the two aggregates: bind checks the arguments
and sizes the state from the width (DuckDB 2.0.1's `state_size` takes the bind
data), so the moments live in DuckDB's own state memory; update writes each
chunk's centred values into a scratch block from DuckDB's arena and folds them
in; finalize returns a STRUCT.

**Tech Stack:** C++23, CMake under `just`, DuckDB 2.0.1's aggregate API,
Accelerate (macOS), OpenBLAS (Linux), Catch2, RapidCheck, libFuzzer,
sqllogictest, Python 3.12 (uv) for the validation runner and the benchmark.

**Spec:** `docs/specs/archived/native-engine-phase-2.md` (approved 2026-12-02).

## Global Constraints

- One pass over the rows; the centring is inside the function (spec §3).
- One argument per column; `sqlearn_gram_target` takes the target first
  (§4.1).
- Result: STRUCT with `n` BIGINT, `mean` DOUBLE[p], `xtx` DOUBLE[p][p]
  (Σ (x − mean)(x − mean)ᵀ, not divided, both triangles); with a target also
  `y_mean` DOUBLE, `xty` DOUBLE[p], `yty` DOUBLE (§4.1). ARRAY where it binds
  cleanly, else LIST (§6).
- No rows: NULL. A NULL, NaN or infinite value in any argument: the query
  stops with `Why:` and `Fix:` lines. A non-numeric argument: refused at bind.
  At most 4,096 columns, refused above at bind (§4.1).
- Memory counted by DuckDB: the moments in DuckDB's aggregate state (sized from
  the bind data), the scratch block from `AggregateInputData`'s arena; never
  the heap directly (§4.2).
- Accelerate on macOS, single-threaded per DuckDB thread (`BLASSetThreading`);
  OpenBLAS on Linux, static, single-threaded, its dynamic CPU dispatch on
  (Tomas, 2026-12-02: "a"); the same C++ on both (§4.3). Windows is not built
  (it follows #89).
- No `-ffast-math`, no FMA contraction in sqlearn's code (ADR 0063, 0071).
  Raw pointers only in `engine/src/raw/` (ADR 0065).
- Errors of `xtx` measured in ULPs of sqrt(xtx_ii · xtx_jj); `n`, `mean` and the
  diagonal in their own ULPs (§4.4).
- No check runs a benchmark; it runs on Tomas's go-ahead (ADR 0072, 0081). No
  push or GitHub run without his word.
- sqlearn ships, generates and fetches no datasets: tests and runners make
  their rows (ADR 0053); nothing fetched on the user's machine (ADR 0006,
  0061).
- Every new runtime library joins `THIRD_PARTY.md` and `NOTICE` (ADR 0066);
  every cache or build folder joins `docs/architecture/stores.md` (ADR 0082).
- British English in prose, American spelling in identifiers (ADR 0010).

## Review Focus

- **A constant or dictionary vector** (`SELECT sqlearn_gram(a, 1.0) FROM t`, or
  a Parquet column read dictionary-encoded): its values must enter the block
  like any flat vector's. Test in Task 2 (constant column, xtx zero for it).
- **Two calls in one `SELECT`** (`sqlearn_gram(a, b), sqlearn_gram(b, c)`) and
  beside DuckDB's own aggregates: each has its own state and width. Test in
  Task 2.
- **A chunk smaller than 2,048 rows**, and a table of one row (`n` 1, `xtx`
  zero): the last chunk and the merge of a one-row part. Test in Tasks 1 and 2.
- **A value that is huge but finite** (1e300): its square overflows to
  infinity inside BLAS. The result must not be a silent inf; refuse with
  `Why:`/`Fix:` (the column's values too large for their products, scale them
  first). Test in Task 2.
- **`GROUP BY` with a group whose every row is in one thread and another
  spread over all**: combine of a fresh and a full state. Test in Task 2.

---

### Task 1: The moments, and BLAS in the raw layer (macOS)

**Files:**
- Create: `engine/src/raw/blas.hpp`, `engine/src/raw/blas.cpp`
- Create: `engine/src/gram/moments.hpp`, `engine/src/gram/moments.cpp`
- Test: `engine/tests/gram/test_moments.cpp`, `engine/tests/raw/test_blas.cpp`
- Modify: `engine/CMakeLists.txt` (`raw` gains `blas.cpp` and Accelerate on
  macOS; a new `sq_add_group(gram SOURCES ... DEPENDS core raw TESTS ...)`)

**Interfaces:**
- Produces, in `sq::raw` (`raw/blas.hpp`) and `sq::gram` (`gram/moments.hpp`):

```cpp
namespace sq::raw {
// c (columns x columns, column-major) += block^T block, upper triangle;
// block column-major, rows x columns, leading dimension rows.
void syrk_upper(std::span<const double> block, std::size_t rows,
                std::size_t columns, std::span<double> c);
// c += alpha x x^T, upper triangle.
void rank_one_upper(double alpha, std::span<const double> x,
                    std::span<double> c);
// out += block^T y.
void gemv_transposed(std::span<const double> block, std::size_t rows,
                     std::size_t columns, std::span<const double> y,
                     std::span<double> out);
// Accelerate's BLASSetThreading to single on macOS, called once at
// extension load; a no-op where the library is built without threads.
void single_threaded_blas();
}

namespace sq::gram {
struct Shape { std::size_t columns; bool target; };
inline constexpr std::size_t max_columns = 4096;
inline constexpr std::size_t block_rows = 2048;
// The doubles a state needs: the means, the p x p matrix, the target's
// terms. The row count is a std::uint64_t of its own, beside them.
std::size_t state_doubles(Shape shape);
// block_rows * (columns + target).
std::size_t scratch_doubles(Shape shape);

class Moments {  // a view over the state's memory, not an owner
public:
    Moments(Shape shape, std::uint64_t &count, std::span<double> memory);
    // values column-major: the columns, then the target if any; centred
    // inside, into scratch.
    void add_block(std::span<const double> values, std::size_t rows,
                   std::span<double> scratch);
    void merge(const Moments &other);
    std::uint64_t count() const;
    std::span<const double> mean() const;
    double xtx(std::size_t i, std::size_t j) const;  // either triangle
    double y_mean() const;
    double xty(std::size_t i) const;
    double yty() const;
};
}
```

The block update: the block's own count m and means b̄, the centred block
written to `scratch`, its cross-products by `syrk_upper` into a block-local
matrix carved from `scratch`'s tail or a second scratch region (the builder's
layout, by measured speed), then merged into the running state by Chan's
formula: n′ = n + m, δ = b̄ − mean, mean′ = mean + δ m / n′,
M′ = M + M_b + δ δᵀ n m / n′ (`rank_one_upper`). The target's terms follow the
same formula with `gemv_transposed` and scalars.

- [x] **Step 1: Write the failing tests** (`test_moments.cpp`, Catch2 and
  RapidCheck)
  - `TEST_CASE("the moments of three rows are the exact ones")`: columns
    a = {1, 2, 4}, b = {2, 0, 1}: count 3, means {7/3, 1}, xtx_aa 14/3,
    xtx_ab −1, xtx_bb 2, each within 4 ULPs (scale: sqrt(xtx_ii xtx_jj)).
  - `TEST_CASE("one row gives zero cross-products")`: count 1, xtx all 0.
  - `TEST_CASE("a constant column has zero cross-products with every column")`.
  - `TEST_CASE("centring survives a mean of 1e9 with a spread of 1")`:
    a = 1e9 + {0, 1, 2, 3}: xtx_aa = 5 within 4 ULPs.
  - `rc::prop("any split of the rows merges to the whole")`: random rows
    (1 to 5,000, 1 to 20 columns, values in ±1e3 around an offset up to 1e6),
    split at random points into blocks of at most `block_rows`, added to two
    states in different orders and merged: count equal, means and xtx within
    64 ULPs of the single-pass state (scale as above).
  - `rc::prop("the target's terms agree with treating y as one more column")`:
    xty and yty equal the last column's entries of the plain moments of
    (x..., y) within 64 ULPs.
  - `test_blas.cpp`: `syrk_upper` of a 3 × 2 block equals its hand-computed
    upper triangle exactly; `rank_one_upper` likewise.
- [x] **Step 2: Run them and see each fail**
  Run: `just test local engine`
  Expected: FAIL, `gram/moments.hpp` not found (the group not declared yet).
- [x] **Step 3: Implement** `raw/blas.*` over Accelerate's CBLAS
  (`#include <Accelerate/Accelerate.h>`, `ACCELERATE_NEW_LAPACK`), linked with
  `-framework Accelerate` on Apple only; `gram/moments.*`; the `gram` group.
  On Linux this task builds `raw/blas.cpp` against nothing yet: guard with a
  CMake option so the Linux build is untouched until Task 4 (the `gram` group
  and its tests are Apple-only until then; the manifest says so).
- [x] **Step 4: Run** `just test local engine`; Expected: PASS, the sanitizer
  presets too (`just preset=llvm-dev test local engine`).
- [x] **Step 5: Check and commit**: `just fmt local all`,
  `just check local all`, `just test local python engine sql`;
  `feat: the moments of centred columns, merged by Chan's formula (#80)`.

### Task 2: `sqlearn_gram` in the extension

**Files:**
- Create: `engine/extension/src/gram_function.hpp`,
  `engine/extension/src/gram_function.cpp`
- Modify: `engine/extension/src/sqlearn_extension.cpp` (register it; call
  `sq::raw::single_threaded_blas()` once), `engine/extension/CMakeLists.txt`
  (link the `gram` and `raw` objects into the archive as `core` is)
- Test: `engine/extension/test/sql/sqlearn_gram.test`

**Interfaces:**
- Consumes: `sq::gram::Moments`, `Shape`, `state_doubles`, `scratch_doubles`,
  `max_columns`, `block_rows` (Task 1).
- Produces: `void register_gram(duckdb::ExtensionLoader&)` in
  `gram_function.hpp`, registering `sqlearn_gram` (varargs DOUBLE) and, in
  Task 3, `sqlearn_gram_target`.

Bind: at least one argument, at most `max_columns`; every argument numeric
(cast to DOUBLE by setting the arguments' types); anything else is a
`BinderException` with `Why:` and `Fix:`. The bind data holds the `Shape`;
`state_size` returns the count and `state_doubles` doubles, so DuckDB owns the
state's memory. Update reads each argument through `UnifiedVectorFormat`
(flat, constant and dictionary alike), checks validity and finiteness, writes
the chunk column-major into a scratch block taken once per update call from
`AggregateInputData::allocator`, and calls `add_block`. Combine calls `merge`.
Finalize writes the STRUCT, or NULL when the count is 0; an inf or NaN in the
result (finite inputs whose products overflow) is an
`InvalidInputException` with `Why:`/`Fix:`.

- [x] **Step 1: Write the failing SQL tests** (`sqlearn_gram.test`,
  `require sqlearn`):
  - the three-row table of Task 1: `SELECT sqlearn_gram(a, b) FROM t` gives
    `n` 3, `mean` [2.3333333333333335, 1.0], `xtx` [[4.666666666666667, -1.0],
    [-1.0, 2.0]] (compared with a tolerance query, `abs(x - e) < 1e-12`);
  - the STRUCT's field names `n`, `mean`, `xtx`;
  - an empty table gives NULL;
  - a NULL, a NaN, an `'inf'::DOUBLE` and a 1e300 value each `statement error`
    with `Why:` and `Fix:` in the message;
  - `sqlearn_gram('a')` and `sqlearn_gram()` refused at bind;
  - 4,097 arguments refused, 4,096 accepted (built with `repeat`/a generated
    statement, or a smaller constant exposed for tests: the builder's call);
  - a constant argument: its row and column of `xtx` are 0;
  - `GROUP BY g` over three groups equals each group's own ungrouped result;
  - `SELECT sqlearn_gram(a, b), sqlearn_gram(b), avg(a) FROM t` returns all
    three;
  - 100,000 rows from `range()` (several threads, `SET threads = 4`): within
    1e-9 relative of `covar_pop(a, b) * count(*)` for the off-diagonal.
- [x] **Step 2: Run** `just test local sql`; Expected: FAIL, no function
  `sqlearn_gram`.
- [x] **Step 3: Implement** `gram_function.*` and the registration.
- [x] **Step 4: Run** `just test local sql engine`; Expected: PASS.
- [x] **Step 5: Check and commit**:
  `feat: sqlearn_gram, XᵀX of centred columns in one pass (#80)`.

### Task 3: `sqlearn_gram_target`

**Files:**
- Modify: `engine/extension/src/gram_function.cpp`
- Test: `engine/extension/test/sql/sqlearn_gram_target.test`

**Interfaces:**
- Consumes: `register_gram`, `Moments` with `Shape{.target = true}`.
- Produces: `sqlearn_gram_target(y, x1, ..., xp)`: the STRUCT of Task 2 plus
  `y_mean`, `xty`, `yty`.

- [x] **Step 1: Write the failing SQL tests**: on the three-row table with y =
      {1, 3, 2}: `y_mean` 2, `xty` [1.0, -2.0] (a: Σ(a − 7/3)(y − 2) = 1; b: Σ(b
      − 1)(y − 2) = −2), `yty` 2; the target alone (`sqlearn_gram_target(y)`)
      refused at bind (no column); a NULL target refused like a NULL column.
- [x] **Step 2: Run** `just test local sql`; Expected: FAIL, no function.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local sql engine`; Expected: PASS.
- [x] **Step 5: Check and commit**:
  `feat: sqlearn_gram_target, with Xᵀy for regression (#80)`.

### Task 4: OpenBLAS on Linux

**Files:**
- Modify: `engine/CMakeLists.txt`, `engine/cmake/` (a `blas.cmake` choosing
  Accelerate or OpenBLAS), the pin's home (`tools/pixi.toml` and
  `tools/pixi.lock`, or `.gitmodules` and a submodule: the builder's call within
  spec §4.3), `THIRD_PARTY.md`, `NOTICE`, `docs/architecture/libraries.md`,
  `docs/architecture/stores.md` (if a folder is added)
- Test: the Task 1 to 3 tests, unchanged, on Linux

**Interfaces:**
- Consumes: `raw/blas.*` (Task 1): the same functions, OpenBLAS's CBLAS behind
  them.

OpenBLAS static, a pinned release with its checksum, built without threads
(or with `openblas_set_num_threads(1)` in `single_threaded_blas`), dynamic
architecture on (`DYNAMIC_ARCH=1`), its licence row in `THIRD_PARTY.md` with
the licence file's SHA-256 so `just build local package`'s check covers it.
The Apple-only guards of Task 1 come off.

- [x] **Step 1:** Remove the Apple-only guard and see the Linux build fail on
  GitHub (`just test linux engine`, on Tomas's word: one run, minutes):
  undefined `cblas_dsyrk`.
- [x] **Step 2: Implement** the pin and `blas.cmake`; the licence rows.
- [x] **Step 3: Run** `just build local package` (the licence check, macOS),
  then on Tomas's word `just test linux engine sql` and
  `just build linux package`; Expected: PASS, the licence check naming
  OpenBLAS in the Linux wheel.
- [x] **Step 4: Check and commit**:
  `build: OpenBLAS under sqlearn_gram on Linux (#80)`; the lock or submodule
  move in its own commit first (ADR 0086).

### Task 5: Fuzzing the moments

**Files:**
- Create: `engine/fuzz/fuzz_moments.cpp`, `engine/fuzz/corpus/moments/`
- Modify: `engine/fuzz/CMakeLists.txt`

**Interfaces:**
- Consumes: `Moments`, `add_block`, `merge` (Task 1).

The fuzzer reads a width (1 to 16), a row count and doubles from its input;
splits them into blocks; adds and merges. It asserts: no crash or sanitizer
finding; on all-finite inputs whose products stay finite, the count is the
rows and the means lie within [min, max] of each column. NaN, ±inf, denormals
and empty inputs are fed through the caller's checks (the fuzzer models the
extension's refusal: such inputs never reach `add_block`).

- [x] **Step 1:** Write the harness and a seed corpus of four inputs; run
  `just test local fuzz` (time-boxed, `seconds=60`); Expected: it runs and
  finds nothing, or a real fault to fix with a test first.
- [x] **Step 2: Check and commit**:
      `test: fuzz the moments of centred columns (#80)`.

### Task 6: Larger than memory

**Files:**
- Create: `tests/engine/test_gram_memory.py`

**Interfaces:**
- Consumes: `sqlearn_gram` through sqlearn's `duckdb` module.

- [x] **Step 1: Write the test**:
  `test_gram_streams_data_larger_than_the_memory_limit(tmp_path)`: write
  Parquet of 8 DOUBLE columns from `range()` sized about 4 times a
  `memory_limit` of 64 MB; `SET memory_limit = '64MB'`; run
  `sqlearn_gram` over it; assert it returns, `n` equals the rows, and the
  process's peak memory rose by less than the limit (`resource.getrusage`,
  or DuckDB's `duckdb_memory()`), measured at two sizes, the larger twice the
  smaller: the rise does not double.
- [x] **Step 2: Run**
      `uv run --locked pytest tests/engine/test_gram_memory.py -v`; Expected:
      PASS (a FAIL here is a design fault: report it, do not loosen).
- [x] **Step 3: Check and commit**:
      `test: sqlearn_gram holds only its states (#80)`.

### Task 7: The validation runner

**Files:**
- Create: `validation/sqlearn/gram/validate_gram.py`,
  `validation/sqlearn/gram/gram.results.json` (written by the run)
- Modify: `validation/__main__.py` (`RUNNERS`), `engine/CMakeLists.txt`
  (`VALIDATION` of the `gram` group), `docs/architecture/validation.md`
  ("The runners")

**Interfaces:**
- Consumes: `validation/_cases.py` (`DIGITS`, the case machinery; read
  `docs/architecture/validation.md`), `sqlearn_gram` and
  `sqlearn_gram_target` through sqlearn's `duckdb`.

Each case: one entry (n, a mean, a diagonal, an off-diagonal, xty, yty) on one
dataset. Canonical value in `Fraction`; sqlearn's value; DuckDB's `covar_pop` ×
n and `avg` as the plain-SQL reference, and the same on one thread. Distance in
ULPs: own ULPs for n, means, the diagonal and yty; ULPs of
sqrt(xtx_ii · xtx_jj) (or sqrt(xtx_ii · yty) for xty) for the off-diagonals.
Datasets the runner makes from seed 0: the project's `small`, `medium`,
`large`, plus `offset` (mean 1e9, spread 1), `uncorrelated` (two independent
columns, the off-diagonal near zero), `wide` (200 columns, 10,000 rows).
Bounds set from the first measurement, each with its reason.

Ruled in Task 1 (2026-12-02): a Chan merge in doubles carries each mean's
rounding into its correction to first order, so where DuckDB merges threads'
states (`offset` above all) the off-diagonal error is measured against
sqrt(xtx_ii · xtx_jj) + sqrt(n)(|mean_i| sqrt(xtx_jj) + |mean_j| sqrt(xtx_ii)),
the scale `merged_scale` in `engine/tests/gram/test_moments.cpp` uses, and
the diagonal likewise against xtx_ii + 2 sqrt(n) |mean_i| sqrt(xtx_ii). Report
both scales' ULPs; the bound is on this one.

- [x] **Step 1:** Write the runner; run it alone (validation.md's
  one-runner command); Expected: every case computed, results written.
- [x] **Step 2:** Set the bounds from the run, rerun; Expected: all pass.
- [x] **Step 3:** `just validate local all`; Expected: PASS.
- [x] **Step 4: Check and commit**:
      `test: validate sqlearn_gram against exact values (#80)`. Linux's run is
      on GitHub, on Tomas's word.

### Task 8: The benchmark (built, not run)

**Files:**
- Create: `validation/benchmarks/gram.py`, `docs/benchmarks/gram.md`
  (in `docs/benchmarks/index.md`'s toctree)
- Modify: `just/bench.just` (the type `gram`), `tests/checks/test_justfile.py`
  (if its bench list needs it), `docs/specs/justfile.md` §6.7
- Test: `tests/validation/test_gram_benchmark.py`

**Interfaces:**
- Consumes: the page-script contract of `validation/_bench.py` (`PAGE`,
  `GROUPS`; see `validation/benchmarks/duckdb_builds.py`).
- Produces: `PAGE = "docs/benchmarks/gram.md"`, `GROUPS = ("gram",)`.

Three methods at 50, 200 and 500 columns of 1,000,000 rows made in SQL:
`sqlearn_gram`; DuckDB's SQL (`count`, `avg`, `covar_pop` of every pair in one
`SELECT`), with a cap of ten times `sqlearn_gram`'s time, a run past it
recorded as not finished; numpy summing XᵀX from batches DuckDB streams, for
context. Plus one run over Parquet four times a `memory_limit`, its peak
memory recorded. Before timing, the three agree within the validation's
bounds.

- [x] **Step 1: Write the failing tests**: the script names its page and
  group; the SQL builder for p columns makes p(p + 1)/2 `covar_pop` terms; the
  agreement check refuses two results 1e-6 apart; the cap marks a run as not
  finished (a fake slow method).
- [x] **Step 2: Run**
      `uv run --locked pytest tests/validation/test_gram_benchmark.py -v`;
      Expected: FAIL, module missing.
- [x] **Step 3: Implement** the script and the empty page.
- [x] **Step 4: Run** the tests and `just dry=yes bench local all`; Expected:
  PASS, `gram` listed as never run.
- [x] **Step 5: Check and commit**:
      `test: benchmark sqlearn_gram against DuckDB's SQL (#80)`.

### Task 8b: Each block's own cross-products, and the memory check at bind

Added after Task 8 (Tomas, 2026-12-02: "Yes"; spec §4.1 "Memory checked at
bind", §4.2 "The block's own cross-products").

**Files:**
- Modify: `engine/src/gram/moments.{hpp,cpp}` (`add_block` sums the block's
  cross-products, and the target's, into scratch of their own, beta 0, then
  adds them to the state; `scratch_doubles` grows by p² + p),
  `engine/extension/src/gram_function.cpp` (the estimate and the refusal at
  bind), `validation/sqlearn/gram/validate_gram.py` (a `correlated` dataset),
  the memory tests where the measured limits move
- Test: `engine/tests/gram/test_moments.cpp`,
  `engine/extension/test/sql/sqlearn_gram.test`, the validation runner

- [x] **Step 1: Write the failing tests**:
  - `TEST_CASE("mirror-image columns over many blocks keep their cross-products")`:
    a = 131,072 rows of grid values (integers / 16), b = −a: exact xtx_ab =
    −xtx_aa; assert |xtx_ab + xtx_aa| within 8 ULPs of the merged scale (today
    about 1,776: see it fail), and a duplicate column likewise.
  - SQL: with `SET memory_limit` small and `SET threads` known, a call whose
    estimate exceeds the limit is refused at bind with `Why:` naming the
    estimate and the limit and `Fix:` naming `memory_limit`, `threads` and
    the columns; one just under it passes the bind; the message is the same
    for `sqlearn_gram_target`.
- [x] **Step 2: Run** `just test local engine sql`; Expected: FAIL as above.
- [x] **Step 3: Implement** both; the estimate in one named function with its
  terms documented (per thread: the state's moments with the arena's rounding,
  the block's own cross-products, the block; then the merged state and the
  result).
- [x] **Step 4:** the validation's `correlated` dataset (a duplicate, a mirror,
  correlation about 0.999; grid and normal doubles; at least 131,072 rows over
  several row groups; default threads and one): measure, set its bounds with
  their reasons, rerun all datasets (the old bounds may tighten); rerun the
  memory tests and move their measured limits if the change moves them, each
  with its reason.
- [x] **Step 5: Check and commit**: `just fmt local all`,
      `just check local all`, `just test local python engine sql sanitize`,
      `just validate local all`;
      `feat: sqlearn_gram sums each block apart, and checks memory at bind (#80)`.

### Task 8c: A shift per state

Added after Task 8b (Tomas, 2026-12-02: "Yes. Try it all. I want maximum
performance. But not sacrifice accuracy"). A Chan merge rounds each running
mean and carries that rounding into the cross-products to first order (the
term the error scale gained after Task 1). Each state takes its first block's
mean as a fixed shift and keeps its mean as the shift plus a small mean of the
shifted values, so the numbers it rounds are near the spread, not near the
offset. No second read; p more numbers per state.

**Files:**
- Modify: `engine/src/gram/moments.{hpp,cpp}` (the shift, the merge of two
  states with different shifts), `gram_function.cpp` only if the state's size
  is fixed there, `validation/sqlearn/gram/validate_gram.py` (the bounds)
- Test: `engine/tests/gram/test_moments.cpp`

- [x] **Step 1: Write the failing tests**: a = 1e9 + {0, 1, 2, 3} split 1 + 3
  and merged: xtx_aa = 5 within 4 ULPs of the plain scale
  (sqrt(xtx_ii xtx_jj)); the split property at offsets up to 1e9 within 64
  ULPs of the plain scale (today it needs `merged_scale`): see both fail.
- [x] **Step 2: Implement**; merge of two states with different shifts by
  Chan's formula on the shifted means.
- [x] **Step 3:** rerun the validation; where the measured errors allow,
  return the bounds to the plain scale (the plan's first, ruled out after
  Task 1), each with its reason; keep `merged_scale` only where measurement
  still needs it, and say so.
- [x] **Step 4: Check and commit**: `just fmt local all`,
      `just check local all`, `just test local python engine sql sanitize`,
      `just validate local all`;
      `feat: each sqlearn_gram state keeps a shift of its own (#80)`.

### Task 9: The documents, the run and the close

- [x] **Step 1:** An ADR for the function's form and its one-pass centring
  (the next number in `docs/adr/`, linked from `docs/adr/index.md`); ADR 0058
  archived as superseded by ADR 0073 (`git mv` to `docs/adr/archived/`, its
  status line saying why); `docs/specs/native-engine.md` §4 and its phase
  table pointing at the Phase 2 spec; `docs/architecture/engine-inventory.md`
  "Phase 2 first" likewise; issue #80's text (on Tomas's word).
- [x] **Step 2:** On Tomas's go-ahead, `just bench local gram`, on an idle
  machine; the page filled from it.
- [x] **Step 3:** `just fmt local all`, `just check local all`,
  `just test local python engine sql`, `just verify local`; the plan archived;
  `HANDOFF.md` updated; the spec archived as built; #80 closed with its
  summary on his word; commit `docs: Phase 2 done, sqlearn_gram (#80)`.
