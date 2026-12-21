---
type: task
tags: [linalg, lapack, eigh, cholesky, duckdb, native-engine, benchmark, validation]
summary: "Task-by-task implementation plan for Phase 3a of the native engine: LAPACK-backed DuckDB scalar functions sqlearn_eigh, cholesky, solve and inv, with a linalg core, memory accounting, Linux build, fuzzing, validation and benchmarking."
related: [docs/specs/native-engine-phase-3a.md, docs/architecture/stores.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0063-the-engines-compute-libraries.md, docs/adr/index.md, docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/architecture/libraries.md, docs/architecture/validation.md, docs/benchmarks/index.md, docs/benchmarks/linalg.md, docs/adr/0089-the-linear-algebra-functions.md]
mdindex: [type=0ebb42, tags=a5e304, summary=dfebc9, related=47639d, qmd=a72f6c]
qmd: {metadata: {type: task, tags: [linalg, lapack, eigh, cholesky, duckdb, native-engine, benchmark, validation], archived: false}}
---
# Native engine Phase 3a: the linear algebra Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `sqlearn_eigh`, `sqlearn_cholesky`, `sqlearn_solve` and
`sqlearn_inv`, DuckDB scalar functions in C++ on LAPACK, as accurate as
LAPACK's best driver and at least as fast as single-threaded numpy.

**Architecture:** As Phase 2: a thin raw layer (`engine/src/raw/lapack.*`)
is the one place LAPACK's pointers and integers are seen; a pure C++ group,
`linalg` (`engine/src/linalg/`), checks a matrix and runs each decomposition
on caller-owned memory, knowing nothing of DuckDB; the extension
(`engine/extension/src/linalg_functions.*`) reads DuckDB's `DOUBLE[][]` into a
column-major block from the buffer manager's allocator, calls the core and
writes the result.

**Tech Stack:** C++23, CMake under `just`, DuckDB 2.0.1's scalar function
API, Accelerate's LAPACK (macOS), OpenBLAS v0.3.34 with `C_LAPACK` (Linux),
Catch2, RapidCheck, libFuzzer, sqllogictest, Python 3.12 (uv) with mpmath for
the validation runner and the benchmark.

**Spec:** `docs/specs/native-engine-phase-3a.md` (approved 2026-12-03).

## Global Constraints

- A matrix is `DOUBLE[][]`, a LIST of p LISTs of p; any numeric element type,
  computed as DOUBLE (§4.1).
- `sqlearn_eigh(a)` → `STRUCT(values DOUBLE[], vectors DOUBLE[][])`: values
  ascending, as computed (tiny negatives kept); `vectors[k]` the k-th
  eigenvector; each vector's entry of largest absolute value positive, the
  first on a tie (§4.1).
- `sqlearn_cholesky(a)` → `DOUBLE[][]`, L lower, upper triangle zeros.
- `sqlearn_solve(a, b)` → `STRUCT(x, rcond DOUBLE)`, b `DOUBLE[]` or
  `DOUBLE[][]` (each row one right-hand side), x of b's shape.
- `sqlearn_inv(a)` → `STRUCT(inv DOUBLE[][], rcond DOUBLE)`.
- NULL matrix → NULL. Refused with `Why:` and `Fix:`, stopping the query: not
  square, ragged or 0 × 0; a NULL, NaN or infinite element; not exactly
  symmetric (`eigh`, `cholesky`; `Fix:` names `(a + aᵀ) / 2`); not positive
  definite (`cholesky`, naming the leading minor; `Fix:` a ridge or `eigh`);
  exactly singular (`solve`, `inv`, naming the column; `Fix:` drop it or a
  ridge); b's length not p; more than 4,096 columns (§4.1).
- Drivers: `dsyevd` (MRRR `dsyevr` only by measurement, Task 8), `dpotrf`,
  `dgesvx`, `dgetrf` + `dgetri` + `dgecon` (§4.2).
- 32-bit LAPACK integers on both platforms, as `raw/blas.cpp`; no
  `ACCELERATE_LAPACK_ILP64` (§4.3).
- LAPACK single-threaded inside each DuckDB thread
  (`raw::single_threaded_blas`); Linux's OpenBLAS keeps `USE_THREAD=0` (§4.2).
- Workspace and copies from DuckDB's buffer manager allocator, so they count
  against `memory_limit`; a lower bound checked at bind when the width is
  known (§4.3).
- No `-ffast-math`, no FMA contraction (ADR 0063, 0071). Raw pointers only in
  `engine/src/raw/` (ADR 0065).
- No check runs a benchmark; the benchmark runs on Tomas's go-ahead (ADR 0072,
  0081). No push or GitHub run without his word.
- Tests and runners make their own matrices (ADR 0053).
- Every new runtime library joins `THIRD_PARTY.md` and `NOTICE` (ADR 0066);
  every build folder joins `docs/architecture/stores.md` (ADR 0082).
- British English in prose, American spelling in identifiers (ADR 0010).
- The work is on the branch `phase-3a-linalg` of this checkout (the
  pre-commit hook needs the built module; HANDOFF's trap), merged into
  `main` on Tomas's word.

## Review Focus

- **A matrix straight from `sqlearn_gram`** of a rank-deficient table (a
  column twice): `eigh` answers, with an eigenvalue near 0, possibly
  negative, not refused. Test in Task 3.
- **One row per group with matrices of different widths** (`GROUP BY` of
  grams over different column sets is impossible, but a table of literal
  matrices is not): each row is checked and decomposed on its own width.
  Test in Task 3.
- **A constant or dictionary-encoded LIST vector** (`sqlearn_eigh([[2.0, 1.0],
  [1.0, 2.0]])` with no `FROM`, or the same matrix on 3,000 rows): every row
  gets its answer. Test in Task 3.
- **Values near the limits** (entries of 1e300, whose squares overflow inside
  LAPACK; entries of 1e-300): no inf or NaN in a result without a refusal;
  `rcond` of 0 or NaN refused as singular. Test in Task 2.
- **A NULL inner list** (`[[1.0, 2.0], NULL]`), or a NULL inside `b`: refused
  as a NULL element, not read as zeros; a NULL `b` gives NULL, as every DuckDB
  scalar does (spec §4.1; the controller's ruling during Task 3). Test in
  Tasks 3 and 4.

---

### Task 1: LAPACK in the raw layer, and `eigh` in a `linalg` group (macOS)

**Files:**
- Create: `engine/src/raw/lapack.hpp`, `engine/src/raw/lapack.cpp`
- Create: `engine/src/linalg/matrix.hpp`, `engine/src/linalg/matrix.cpp`,
  `engine/src/linalg/eigh.hpp`, `engine/src/linalg/eigh.cpp`
- Test: `engine/tests/raw/test_lapack.cpp`, `engine/tests/linalg/test_eigh.cpp`
- Modify: `engine/CMakeLists.txt` (`raw` gains `lapack.cpp` under `SQ_BLAS`; a
  new `sq_add_group(linalg SOURCES ... DEPENDS core raw TESTS ...)` under
  `SQ_BLAS`, as `gram`)

**Interfaces:**
- Produces, in `sq::raw` (`raw/lapack.hpp`; every matrix column-major, each
  call returning LAPACK's `info`):

```cpp
namespace sq::raw {
struct Workspace { std::size_t doubles; std::size_t ints; };
Workspace syevd_workspace(std::size_t n);              // LAPACK's query
int syevd_upper(std::span<double> a, std::size_t n, std::span<double> w,
                std::span<double> work, std::span<int> iwork);
// Set Accelerate's threading for the calling thread; true if it took.
bool set_blas_threads(bool many) noexcept;
bool blas_threads_many() noexcept;                     // BLASGetThreading
}
```

- Produces, in `sq::linalg`:

```cpp
namespace sq::linalg {
inline constexpr std::size_t max_columns = 4096;
// A p × p matrix, column-major, a view over caller-owned values.
struct Square { std::span<const double> values; std::size_t order; };
// Throw core::Error (Why:, Fix:) per the spec's refusals. `function` is the
// SQL name the message starts with.
void require_order(std::size_t order, std::string_view function);
void require_finite(Square a, std::string_view function);
void require_symmetric(Square a, std::string_view function);  // exact
struct ScratchSize { std::size_t doubles; std::size_t ints; };
struct Scratch { std::span<double> doubles; std::span<int> ints; };
ScratchSize eigh_scratch(std::size_t order);  // the copy and LAPACK's workspace
// values ascending (order p); vectors p·p, vector k at [k·p, k·p + p),
// signs fixed by the rule.
void eigh(Square a, std::span<double> values, std::span<double> vectors,
          Scratch scratch);
}
```

- [ ] **Step 1: Write the failing tests**
  - `test_lapack.cpp`: `syevd_upper` of [[2, 1], [1, 2]] gives w = {1, 3}
    exactly; `syevd_workspace(0)` and `(1)` are what LAPACK reports;
    `TEST_CASE("BLAS threading is set per thread")`: thread A sets many,
    thread B reads single (`blas_threads_many()` false), A reads many. If it
    fails on this Mac, mark it `[!shouldfail]`, note it in the commit, and
    Task 8 drops Accelerate's threads (spec §4.2) and files the issue.
  - `test_eigh.cpp`: `TEST_CASE("the eigen-decomposition of [[2, 1], [1, 2]]")`:
    values {1, 3} within 2 ULPs; vectors {1/√2, −1/√2} then {1/√2, 1/√2}, each
    entry within 2 ULPs (the sign rule: both entries tie in |·|, so the first is
    positive); `1 × 1` gives {a}, {1}; a diagonal matrix gives its sorted
    diagonal and unit vectors; a repeated eigenvalue (identity of order 3) gives
    orthonormal vectors.
  - `rc::prop("A V = V Λ and Vᵀ V = I")`: random symmetric matrices of order
    1 to 60, entries in ±1e3: ‖A v − λ v‖∞ ≤ 64 · p · ε · ‖A‖∞ and
    |VᵀV − I| ≤ 64 · p · ε entry by entry; values ascending.
  - `rc::prop("the sign rule holds")`: in every vector the first entry of
    largest |·| is > 0.
  - `TEST_CASE("a rank-deficient Gram matrix keeps its tiny eigenvalue")`:
    xᵀx of columns (a, a, b) has an eigenvalue with |λ| ≤ 64 · ε · ‖A‖, any
    sign, returned unchanged.
  - Refusals, each checking `what()`, `why()`, `fix()` are non-empty and name
    the function: order 0, order 4,097; a NaN, an inf; a[0,1] = 1, a[1,0] =
    1 + ε (not exactly symmetric, `fix()` contains `(a + aᵀ) / 2`).
- [ ] **Step 2: Run them and see each fail.** Run: `just test local engine`.
  Expected: FAIL, `linalg/eigh.hpp` not found.
- [ ] **Step 3: Implement** `raw/lapack.*` over Accelerate (`dsyevd_` from
  `<Accelerate/Accelerate.h>` with `ACCELERATE_NEW_LAPACK`, 32-bit
  `__LAPACK_int`; the threading calls `BLASSetThreading`/`BLASGetThreading`),
  `linalg/matrix.*` (the checks) and `linalg/eigh.*`: copy a into scratch,
  `dsyevd` with jobz 'V', uplo 'U', then the sign rule. The scratch size
  includes the copy and LAPACK's queried workspace. Linux builds nothing new
  until Task 5 (`raw/lapack.cpp` and `linalg` behind an Apple-only condition,
  the manifest saying so).
- [ ] **Step 4: Run** `just test local engine` and
  `just preset=llvm-dev test local engine`. Expected: PASS.
- [ ] **Step 5: Check and commit**: `just fmt local all`,
  `just check local all`, `just test local python engine sql`;
  `feat: eigh of a symmetric matrix on LAPACK, in a linalg group (#81)`.

### Task 2: `cholesky`, `solve` and `inv` in the core

**Files:**
- Create: `engine/src/linalg/cholesky.*`, `engine/src/linalg/solve.*`
  (`solve` and `inv`, which share the LU and `rcond`)
- Modify: `engine/src/raw/lapack.*`
- Test: `engine/tests/linalg/test_cholesky.cpp`, `test_solve.cpp`, and
  `test_lapack.cpp`

**Interfaces:**
- Consumes: `Square`, `Scratch`, the `require_*` checks (Task 1).
- Produces, in `sq::raw`: `potrf_lower(a, n) -> int`; `gesvx_workspace(n)`,
  `gesvx(a, n, b, rhs, x, work, iwork) -> GesvxResult {int info; double rcond;}`
  (fact 'E', trans 'N'); `getrf(a, n, ipiv) -> int`,
  `getri(a, n, ipiv, work) -> int`, `gecon_one(lu, n, anorm, work, iwork)
  -> double`, `lange_one(a, n) -> double`, and their workspace queries.
- Produces, in `sq::linalg`:

```cpp
ScratchSize cholesky_scratch(std::size_t order);
void cholesky(Square a, std::span<double> lower, Scratch scratch);  // p·p, col-major, upper zeroed
ScratchSize solve_scratch(std::size_t order, std::size_t rhs);
// b and x column-major p × rhs: right-hand side k at [k·p, k·p + p).
double solve(Square a, std::span<const double> b, std::size_t rhs,
             std::span<double> x, Scratch scratch);   // returns rcond
ScratchSize inv_scratch(std::size_t order);
double inv(Square a, std::span<double> out, Scratch scratch);  // returns rcond
```

- [ ] **Step 1: Write the failing tests**
  - `cholesky` of [[4, 2], [2, 3]] is [[2, 0], [1, √2]] within 2 ULPs;
    `rc::prop("L Lᵀ = A")` over random SPD matrices (BᵀB + p·I, order 1 to
    60) within 64 · p · ε · ‖A‖∞; [[1, 2], [2, 1]] refused, `why()` naming
    leading minor 2, `fix()` naming a ridge and `sqlearn_eigh`; a
    non-symmetric matrix refused.
  - `solve` of [[2, 0], [0, 4]], b = {2, 4} gives {1, 1} exactly, rcond 0.5;
    `rc::prop("A x = b")` (random well-conditioned A, rhs 1 to 5): residual
    within 64 · p · ε · ‖A‖ · ‖x‖; [[1, 2], [2, 4]] refused as singular,
    `why()` naming column 2; the Hilbert matrix of order 12 answers with
    rcond < 1e-15, not refused; a matrix with columns scaled by 1 and 1e12
    answers with forward error ≤ 1e-10 (the equilibration's gain).
  - `inv` of [[2, 0], [0, 4]] is [[0.5, 0], [0, 0.25]], rcond 0.5;
    `rc::prop("A A⁻¹ = I")`; singular refused.
  - Values near the limits: an entry of 1e300 (products overflow) and of
    1e-300 in each function: either a finite answer within the property's
    bound or a refusal with `Why:`/`Fix:`; never an inf or NaN returned; an
    rcond of 0 or NaN is refused as singular.
- [ ] **Step 2: Run them and see each fail** (`just test local engine`;
  Expected: FAIL, headers not found).
- [ ] **Step 3: Implement** the raw calls and the three core functions.
  `info > 0` from `dpotrf` is the failing minor; from `dgesvx` with
  `info ≤ p` the zero pivot's column, `info = p + 1` is "rcond below ε",
  which is answered, not refused.
- [ ] **Step 4: Run** `just test local engine`, the `llvm-dev` preset too.
  Expected: PASS.
- [ ] **Step 5: Check and commit**:
  `feat: cholesky, solve and inv on LAPACK in the linalg group (#81)`.

### Task 3: The four SQL functions

**Files:**
- Create: `engine/extension/src/linalg_functions.hpp`,
  `engine/extension/src/linalg_functions.cpp`
- Modify: `engine/extension/src/sqlearn_extension.cpp` (register them),
  `engine/extension/CMakeLists.txt` (link `linalg`'s objects as `gram`'s)
- Test: `engine/extension/test/sql/sqlearn_eigh.test`, `sqlearn_cholesky.test`,
  `sqlearn_solve.test`, `sqlearn_inv.test`

**Interfaces:**
- Consumes: Tasks 1 and 2's `sq::linalg` functions and sizes.
- Produces: `void register_linalg(duckdb::ExtensionLoader&)`.

Bind: the argument types are LIST of LIST of a number (and for `solve`'s b, a
LIST of a number or LIST of LIST of a number); anything else is a
`BinderException` with `Why:`/`Fix:`, using `gram_function.cpp`'s `guarded`
and message form (move them to a shared header in the extension if both use
them). Execute: per row, through `UnifiedVectorFormat` (flat, constant,
dictionary), read the outer and inner LISTs, refuse NULL inner lists and
elements, ragged rows and the width, copy into a column-major block, call
the core, write the result. In this task the block is plain
`duckdb::Allocator` memory; Task 4 moves it to the buffer manager.

- [ ] **Step 1: Write the failing SQL tests** (`require sqlearn`):
  - `SELECT sqlearn_eigh([[2.0, 1.0], [1.0, 2.0]])` gives
    `{'values': [1.0, 3.0], 'vectors': [[0.7071067811865475,
    -0.7071067811865475], [0.7071067811865475, 0.7071067811865475]]}`
    (compared with a tolerance query, `abs(x - e) < 1e-15`); the STRUCT's
    names;
  - the same matrix as a column on 3,000 rows: 3,000 equal answers; a table
    of matrices of orders 1, 2 and 3: each answered on its own width;
  - `SELECT sqlearn_eigh((sqlearn_gram(a, a, b)).xtx) FROM t`: one query, an
    eigenvalue near 0 returned;
  - `GROUP BY g` of three groups: each row equals that group's own query;
  - NULL matrix gives NULL; `[[1.0, 2.0], NULL]`, `[[1.0, NULL], [2.0,
    3.0]]`, a NaN, an inf, `[[1.0, 2.0], [3.0]]`, `[]`, a non-symmetric
    matrix each `statement error` with `Why:` and `Fix:`; `sqlearn_eigh('a')`
    and `sqlearn_eigh([1.0, 2.0])` refused at bind;
  - integer elements (`[[2, 1], [1, 2]]`) answered as doubles;
  - `cholesky`, `solve` (vector b and matrix b), `inv`: the 2 × 2 cases of
    Task 2, their names, `rcond`; singular and not positive definite refused;
    b of the wrong length refused.
- [ ] **Step 2: Run** `just test local sql`. Expected: FAIL, no function
  `sqlearn_eigh`.
- [ ] **Step 3: Implement** `linalg_functions.*` and the registration.
- [ ] **Step 4: Run** `just test local sql engine`. Expected: PASS.
- [ ] **Step 5: Check and commit**:
  `feat: sqlearn_eigh, cholesky, solve and inv in SQL (#81)`.

### Task 4: Memory counted by DuckDB

**Files:**
- Modify: `engine/extension/src/linalg_functions.cpp`
- Test: `tests/engine/test_linalg_memory.py`, and the `.test` files

**Interfaces:**
- Consumes: the `*_scratch` sizes (Tasks 1, 2).

The block and the scratch come from
`BufferManager::GetBufferManager(context).GetBufferAllocator()` (counted
against `memory_limit`; confirm by the test below, and if it is not counted,
use what `gram_function.cpp` uses and say so). At bind, when the argument is
a constant whose width is known, the least bytes (block + scratch + result's
doubles) are checked against `memory_limit` with `require_memory`'s form
(`Why:` the estimate and the limit; `Fix:` a larger `memory_limit`).

- [ ] **Step 1: Write the failing tests**: under `SET memory_limit = '64MB'`,
  `sqlearn_eigh` of a 4,096-order identity built in SQL is refused with
  `Why:` naming `memory_limit`; under `'2GB'` it answers; DuckDB's
  `duckdb_memory()` in use is no higher after each query than before (the
  form of `tests/engine/test_gram_memory.py`).
- [ ] **Step 2: Run** `just test local python`. Expected: FAIL (the 64 MB
  call runs, the plain allocator not counted).
- [ ] **Step 3: Implement** the allocator change and the check at bind.
- [ ] **Step 4: Run** `just test local python sql engine`. Expected: PASS.
- [ ] **Step 5: Check and commit**:
  `feat: the linear algebra's memory counted against memory_limit (#81)`.

### Task 5: LAPACK on Linux

**Files:**
- Modify: `engine/cmake/blas.cmake` (drop `ONLY_CBLAS=1` and
  `BUILD_WITHOUT_LAPACK=ON`; add `C_LAPACK=ON`, `BUILD_LAPACK_DEPRECATED=OFF`,
  no LAPACK tests; its comment), `engine/CMakeLists.txt` (`lapack.cpp` and
  `linalg` on Linux too), `engine/src/raw/lapack.cpp` (OpenBLAS's
  `lapack.h`/prototypes, `static_assert` on `blasint`; the threading calls
  a no-op returning false)
- Modify: `THIRD_PARTY.md`, `NOTICE` (reference LAPACK, BSD-3-Clause, its
  text from the submodule's `lapack-netlib/LICENSE`),
  `docs/architecture/libraries.md`

- [ ] **Step 1: Ask Tomas** for the push and the Linux runs (what they start:
  the engine, SQL and package runs on x64 and arm64; about the length of
  Phase 2's runs).
- [ ] **Step 2: Declare** `lapack.cpp`, `linalg` and its tests for Linux
  alone, push, and run `just test linux engine sql`. Expected: FAIL, the
  link cannot find `dsyevd_` (OpenBLAS built without LAPACK).
- [ ] **Step 3: Implement** the build change. Measure the OpenBLAS build's
  added time on the runner and record it in the commit.
- [ ] **Step 4: Run** `just test linux engine sql` and
  `just check local licences`. Expected: PASS; `gh run list` before saying
  a run started or failed (HANDOFF's trap).
- [ ] **Step 5: Commit**:
  `build: OpenBLAS's LAPACK from C on Linux, for the linalg group (#81)`.

### Task 6: Fuzzing

**Files:**
- Create: `engine/fuzz/fuzz_linalg.cpp`, `engine/fuzz/replay_linalg.cpp`,
  `engine/fuzz/linalg_property.hpp`, `engine/fuzz/corpus/linalg/` (seeds:
  2 × 2, Hilbert 6, a NaN, a ragged shape)
- Modify: `engine/fuzz/CMakeLists.txt` (as `moments`: the fuzzer under the
  fuzz preset, `replay_linalg` in CTest under the label `linalg`)

The property: bytes → an order (1 to 64) and doubles (any bits: NaN, ±inf,
denormals, 1e±300); each of the four core functions either answers with every
output finite or throws `core::Error`; nothing else escapes, no sanitizer
finding.

- [ ] **Step 1: Write** the property and the replay; seed the corpus.
- [ ] **Step 2: Run** `just test local fuzz` for its default time. Expected:
  no crash; the replay passes in `just test local engine`.
- [ ] **Step 3: Fix** what it finds, each with a test in Task 1's or 2's
  files first, seen failing.
- [ ] **Step 4: Check and commit**:
  `test: fuzz the linear algebra's core (#81)`.

### Task 7: The validation runner

**Files:**
- Create: `validation/sqlearn/linalg/__init__.py`,
  `validation/sqlearn/linalg/validate_linalg.py`
- Modify: `validation/__main__.py` (`RUNNERS`), `just/validate.just`
  (`_validate-linalg`), `engine/CMakeLists.txt` (`VALIDATION validate_linalg`
  on the `linalg` group), `docs/architecture/validation.md`

The runner, in the form of `validate_gram` (`cases()`, results in
`validate_linalg.results.json`, skipped where not built): matrices made from
`_cases.SEED`: random SPD (orders 5, 20, 50, 100), Gram matrices of generated
columns (one with a duplicated column), Hilbert (orders 6 to 12), clustered
eigenvalues (1 ± 1e-10), a repeated eigenvalue, scaled by 1e150 and 1e-150.
Reference: mpmath at 50 digits (`mp.eigsy`, `mp.cholesky`, `mp.lu_solve`,
`mp.inverse`) on the same doubles. Each case's worst measure, as spec §4.4:
eigenvalues in ε · ‖A‖₂; residual and orthogonality; vectors directly only
where the gap to the nearest eigenvalue is above 1e-6 · ‖A‖₂ (sign-aligned by
the rule); solve's forward error over (1 / rcond) · ε; cholesky's and inv's
residuals. Orders 200 and 1,000: residual and orthogonality alone, in
float64 with `math.fsum`. Bounds from the first run here, the same on Linux
where possible; each written in the results' rules.

- [ ] **Step 1: Write** the runner with deliberately tight bounds (1 ULP
  scale) and **run** `just validate local linalg`. Expected: FAIL, the cases
  named with their measured worst.
- [ ] **Step 2: Set** the bounds from the measurement (the worst × 2, rounded
  up), each with its reason in the module's docstring.
- [ ] **Step 3: Break it on purpose**: drop the sign rule, and use `uplo
  'L'` on a matrix whose lower triangle differs: the runner fails each.
  Restore.
- [ ] **Step 4: Run** `just validate local linalg` here and
  `just validate linux linalg` (on Tomas's word, Task 5's). Expected: PASS
  on both.
- [ ] **Step 5: Check and commit**:
  `test: validate the linear algebra against mpmath (#81)`.

### Task 8: The benchmark, and the choices it settles

**Files:**
- Create: `validation/benchmarks/linalg.py`, `docs/benchmarks/linalg.md`
- Modify: `just/bench.just` (its line), `docs/benchmarks/index.md`, and
  per the results `engine/src/linalg/eigh.cpp`, `solve.cpp`

The script, in the form of `validation/benchmarks/gram.py`: spec §4.5's three
parts (each function against numpy at 10, 50, 200, 500, 1,000, 4,096
columns; PCA's learn end to end at 50, 200, 500 columns of 1,000,000 rows;
`GROUP BY` of 5 and 64), numpy on one thread (`threadpoolctl`) and at its
defaults, plus three measurements for the choices: `dsyevd` against
`dsyevr`; `dgesvx` against `dgesv` + `dgecon`; Accelerate's threads on and
off for one matrix of 1,000 and 4,096 (only if Task 1's per-thread test
passed). The variants are reached by an environment variable read only in
the benchmark build, never in the module users get.

- [ ] **Step 1: Write** the script and its dry run (`just dry=yes bench
  local linalg`).
- [ ] **Step 2: Ask Tomas** for the run: which (`just bench local linalg`),
  about how long (estimate from a dry run of the smallest sizes), how heavy
  (one core per call, all cores for `GROUP BY`, about 1 GB at 4,096), the
  Claude app closed for an idle machine. Run only on his go-ahead.
- [ ] **Step 3: Apply** the choices the numbers settle (spec §4.2):
  `dsyevr` where faster and Task 7's bounds still pass; Accelerate's threads
  for one large matrix where faster and within the bounds, set back after
  the call; `dgesvx`'s cost above 25 % with no gain in Task 7 brought to
  Tomas. Each with its test first, seen failing.
- [ ] **Step 4: Publish** the page with the load and the machine; a
  shortfall against numpy (one large matrix on Linux against threaded numpy
  is expected) shown, with the issue filed for a threaded OpenBLAS.
- [ ] **Step 5: Check and commit**:
  `docs: the linear algebra's benchmark (#81)`.

### Task 9: The documents and the close

**Files:**
- Create: `docs/adr/0089-the-linear-algebra-functions.md` (the next free
  number; check `docs/adr/`): a matrix is a LIST of rows; values ascending;
  vectors as rows with the sign rule; `rcond` returned, not acted on; exact
  symmetry required
- Modify: `docs/adr/0057-numpy-is-a-runtime-dependency.md` and
  `0063-the-engines-compute-libraries.md` ("Amended by" lines, spec §5),
  `docs/adr/index.md`, `docs/specs/native-engine.md` §4 (3a and 3b; ranks to
  G8), `docs/architecture/engine-inventory.md`, `GLOSSARY.md` (rcond),
  `docs/architecture/stores.md` if Task 5 added a folder, `HANDOFF.md`
- Move: the spec and this plan to `archived/` (`git mv`), links fixed

- [ ] **Step 1: Write** the ADR and the amendments; update the documents.
- [ ] **Step 2: Run** `just check local links` and `just verify local`.
  Expected: PASS.
- [ ] **Step 3: Fresh review** of the whole branch (superpowers:
  requesting-code-review) against the spec; fix what it finds, each with its
  test.
- [ ] **Step 4: Update** #81 with 3a's summary (3b still open on it) and the
  board (github-pm).
- [ ] **Step 5: Commit** `docs: Phase 3a done, the linear algebra (#81)`;
  ask Tomas before merging into `main` and before any push.
