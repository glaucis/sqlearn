---
type: spec
tags: [linear-algebra, lapack, eigh, cholesky, duckdb, accuracy, performance, pca]
summary: "Approved spec for Phase 3a of the native engine: four DuckDB SQL functions (sqlearn_eigh, sqlearn_cholesky, sqlearn_solve, sqlearn_inv) on LAPACK, with accuracy validation against mpmath and benchmarks against numpy."
related: [docs/adr/0089-the-linear-algebra-functions.md, docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/benchmarks/linalg.md, engine/fuzz/corpus/linalg/eigenvalues_out_of_order, THIRD_PARTY.md, NOTICE, docs/architecture/libraries.md, docs/architecture/stores.md, GLOSSARY.md, HANDOFF.md]
mdindex: [type=d4f02e, tags=f64d41, summary=1c8b78, related=ad1977, qmd=1f8aa7]
qmd: {metadata: {type: spec, tags: [linear-algebra, lapack, eigh, cholesky, duckdb, accuracy, performance, pca], archived: false}}
---
# Native engine, Phase 3a: the linear algebra

Status: approved by Tomas (2026-12-03: "Yes"); built (2026-12-03, ADR
[0089](../adr/0089-the-linear-algebra-functions.md)) except the benchmark run
(§4.5), which waits for his go-ahead, and with it the choice of Accelerate's
threads for one large matrix (§4.2). `dsyevr` was measured and not taken. Issue
[#81](https://github.com/glaucis/sqlearn/issues/81). It is the first half of
Phase 3 of the [native engine spec](native-engine.md) (§4); the distribution
functions are Phase 3b, with a spec of their own.

## 1. Why

PCA learns from the p × p matrix `sqlearn_gram` returns (Phase 2): it needs
that matrix's eigenvalues and eigenvectors. Linear and ridge regression, later,
need to solve with it. DuckDB has none of this, and in the old Python numpy did
it (`np.linalg.eigh`, ADR 0057). The rewrite puts it in the engine, as
functions DuckDB runs, so PCA's whole learn becomes one query:

```sql
SELECT sqlearn_eigh((sqlearn_gram(a, b, c)).xtx) FROM t;
```

Phase 3 is split in two (Tomas, 2026-12-03: "Split as you want"; the agent's
call): **3a**, the linear algebra on LAPACK, which PCA waits for; **3b**, the
normal, t, chi² and F distributions on Boost.Math, which the p-value selectors
wait for. They share no code and add different libraries. Spearman's average
ranks leave Phase 3: they belong to the exploration group (G8, Phase 4), where
profiling decides whether they become a kernel.

His brief for it (2026-12-03): "squeeze maximum performance. But accuracy is
priority. So if you can make Sqlearn faster just do it."

## 2. Goals, non-goals, anti-goals

**Goals**

- Four SQL functions in sqlearn's DuckDB: `sqlearn_eigh`, `sqlearn_cholesky`,
  `sqlearn_solve`, `sqlearn_inv`, taking the matrices `sqlearn_gram` returns.
- Their answers as accurate as LAPACK's best driver for each gives in float64,
  shown against mpmath at high precision, on macOS and Linux.
- As fast as numpy's same function on the same machine, or faster, at every
  size measured (the bar: numpy was the old engine's way, ADR 0057).

**Non-goals**

- No `sq.` API: PCA's step returns with its group (G7, Phase 4), as
  `sqlearn_gram` waited for it.
- No SVD, least squares, QR or general (non-symmetric) eigenvalues: nothing
  in the inventory needs them yet.
- No GPU: these are float64 (ADR 0063).
- Windows waits for #89, as Phase 2 did.

**Anti-goals** (a failure even if it runs)

- An answer that is fast and wrong: a silently used triangle of a matrix that
  is not symmetric, a singular system solved into huge numbers without a word,
  a value changed behind the caller's back (a tiny negative eigenvalue is
  LAPACK's honest answer for a rank-deficient matrix; PCA, not `eigh`, clamps
  it to 0 as variance).
- Different answers on macOS and Linux beyond the validation's bounds, or an
  eigenvector whose sign depends on the platform where the rule can decide it.
- A matrix allocated outside DuckDB's `memory_limit`.

## 3. Approaches

Three ways were weighed (the agent's call, from Tomas's brief):

| | What | Trade-off |
|---|---|---|
| **A. LAPACK under SQL functions** (chosen) | Accelerate's LAPACK on macOS, OpenBLAS's LAPACK compiled from C on Linux, behind four DuckDB scalar functions | The libraries numpy itself calls, so its speed and accuracy at least; one more piece of OpenBLAS's build on Linux |
| B. Our own kernels | A Jacobi eigensolver and blocked Cholesky in C++ | Jacobi has higher relative accuracy for small eigenvalues of a positive-definite matrix, but is several times slower than divide and conquer at 200 columns and up; years of LAPACK's tuning redone |
| C. Internal C++ only, no SQL | Functions the steps call from C++ | PCA's learn becomes two trips (gram, then eigh) instead of one query, and nobody can try them from SQL; nothing saved |

B's one advantage, relative accuracy of tiny eigenvalues, does not reach PCA:
the matrix it decomposes is already rounded to eps · ‖A‖ when `sqlearn_gram`
sums it, so no solver can recover more than that. If the validation shows a
case where it would, that is a finding for Tomas, not a silent switch.

## 4. Decisions

### 4.1 The functions

All four are DuckDB scalar functions, evaluated once per row: one matrix in,
one answer out. A matrix is `DOUBLE[][]`, a LIST of p LISTs of p, the form
`sqlearn_gram`'s `xtx` has (LIST, not ARRAY: ADR 0088 and Phase 2's Task 2).
Every numeric element type is accepted and computed as DOUBLE.

- **`sqlearn_eigh(a)`**: the eigen-decomposition of a symmetric matrix.
  Returns `STRUCT(values DOUBLE[], vectors DOUBLE[][])`:
  - `values` in ascending order, as LAPACK and numpy give them, except that
    sqlearn sorts the pairs where LAPACK returns them unsorted with info 0
    (found by the fuzzer on Accelerate's `dsyevd`, `f924519`, input
    `engine/fuzz/corpus/linalg/eigenvalues_out_of_order`), so on such a matrix
    its order differs from numpy-on-Accelerate's (the agent's
    call: the order anyone reading `eigh` expects; PCA reverses it), as
    computed: a rank-deficient Gram matrix gives tiny negatives where the
    exact value is 0, and they are returned, not clamped (the agent's call:
    the caller knows whether the matrix is positive semi-definite; PCA clamps,
    as the old step did);
  - `vectors[k]` is the k-th eigenvector, a row (the agent's call: in SQL
    `vectors[k]` is then one vector; numpy's are columns, and the docs say so);
  - each vector's sign fixed so its entry of largest absolute value is
    positive, the first such entry on a tie: scikit-learn's PCA rule
    (`svd_flip` on the components), so the sign is the same on every platform
    whenever the largest entry is clear by more than rounding.
- **`sqlearn_cholesky(a)`**: L with A = L Lᵀ, lower triangular, the upper
  triangle zeros. Returns `DOUBLE[][]`.
- **`sqlearn_solve(a, b)`**: x with A x = b, for a square A (any, not only
  symmetric). `b` is a vector (`DOUBLE[]`) or a matrix of right-hand sides
  (`DOUBLE[][]`, each row one right-hand side, the agent's call to match
  `vectors`); x has b's shape. Returns `STRUCT(x ..., rcond DOUBLE)`.
- **`sqlearn_inv(a)`**: A⁻¹ of a square A. Returns
  `STRUCT(inv DOUBLE[][], rcond DOUBLE)`.

`rcond` is LAPACK's estimate of the reciprocal condition number (1 is
perfect, near 2.2e-16 means about no digit is right). It is returned rather
than acted on because a SQL function cannot warn: the step that calls it warns
with a `Fix:` line when it is below its own threshold (ADR 0046), and the user
sees the number.

**Refused, with `Why:` and `Fix:` lines, stopping the query:**

- not a matrix: ragged rows, rows not p long, or 0 × 0;
- a NULL, NaN or infinite element (a NULL matrix gives NULL, as every DuckDB
  scalar does);
- for `eigh` and `cholesky`, a matrix that is not exactly symmetric: LAPACK
  reads one triangle, and using it silently would answer a different question.
  `Fix:` names `(a + aᵀ) / 2` when the difference is rounding. `sqlearn_gram`'s
  `xtx` is exactly symmetric by construction (Phase 2, §4.1);
- for `cholesky`, a matrix that is not positive definite: `Why:` names the
  first leading minor that fails; `Fix:` names a ridge (A + αI) or `eigh`;
- for `solve` and `inv`, an exactly singular matrix (a zero pivot, after
  equilibration in `solve`; `inv` does not equilibrate): `Why:` says which
  column, `Fix:` names dropping it or a ridge. An ill-conditioned matrix is
  answered with its `rcond`, as scipy's `solve` answers and warns;
- for `solve` and `inv`, an `rcond` outside (0, 1 + 4ε], a NaN or infinite
  one among them; for `inv`, a matrix whose 1-norm is past a double (its
  `rcond` cannot be estimated), and a matrix whose inverse has a subnormal
  entry, which cannot hold its digits (as built, ADR
  [0089](../adr/0089-the-linear-algebra-functions.md));
- in `solve`, b's length not p;
- an answer past a double's range though the matrix is finite: an eigenvalue
  (`[[max, max], [max, max]]`'s is 2 · max, found by the fuzzing), a solution
  or an entry of the inverse; and a Cholesky factor with a NaN, an infinity
  or a pivot not positive though LAPACK answered it (OpenBLAS's own `dpotrf`
  takes a NaN pivot as positive); `Fix:` names scaling the matrix;
- more than 4,096 columns, as `sqlearn_gram` (Phase 2, §4.1);
- more than 512 threads, at bind, as `sqlearn_gram` (as built: OpenBLAS stops
  the process past 1,024 calling threads).

Open for Tomas (as built): a pivot threshold for `cholesky`, which would
refuse a rank-deficient matrix that rounding left positive definite; with it,
OpenBLAS's own `dpotrf` on Linux may refuse such a matrix where Accelerate's
answers it (or the reverse), and `validate_linalg` records only the answer on
macOS.

### 4.2 The algorithms

Accuracy first, then speed, each choice by measurement within these:

- **`eigh`**: LAPACK's divide and conquer (`dsyevd`), numpy's own driver. The
  builder also measures MRRR (`dsyevr`), often faster, and takes it only where
  it is faster and passes the same bounds on both platforms; the choice per
  size is sqlearn's by itself (ADR 0087).
- **`cholesky`**: `dpotrf`.
- **`solve`**: LAPACK's expert driver (`dgesvx`): equilibration, LU with
  partial pivoting, one refinement in working precision (`dgerfs`), and
  `rcond`. Its gain over numpy's `dgesv` is the equilibration, which helps
  when columns differ in scale by orders of magnitude (a Gram matrix of
  unscaled columns), and a componentwise backward error near eps; refinement
  in working precision does not cut the forward error of an ill-conditioned
  system, which only extra precision would (`dgesvxx` with XBLAS, which
  neither library ships). If `dgesvx`'s cost measures above 25 % of `dgesv`
  plus `dgecon` at some size and the validation shows no gain there, the
  builder brings the numbers to Tomas.
- **`inv`**: `dgetrf` then `dgetri`, with `dgecon` for `rcond`.
- **Threads.** LAPACK runs single-threaded inside each DuckDB thread (ADR
  0063), so many matrices (a `GROUP BY` of folds) use every core. One large
  matrix on one row would use one core: on macOS the builder measures
  Accelerate's threads for that case and, where it is faster and within the
  bounds, the function turns them on for that call by itself (ADR 0087),
  then back to single-threaded. This holds only if `BLASSetThreading` acts on
  the calling thread alone, as Phase 2's per-thread call assumes: the builder
  proves it with a test first, and if it is process-wide, this part is
  dropped and filed as an issue. On Linux OpenBLAS has no threads of its own
  (`USE_THREAD=0`) and stays so in 3a; a threaded OpenBLAS for one large
  matrix reopens ADR 0063's reasoning and is filed as an issue if the
  benchmark shows the gap (§4.5).

### 4.3 The libraries

- **macOS**: Accelerate's LAPACK through its current interface
  (`ACCELERATE_NEW_LAPACK`), with 32-bit indices as `raw/blas.cpp` already
  uses (the agent's call: at most 4,096 columns is 16.8 million entries, far
  inside a 32-bit index, and Linux's OpenBLAS is built without `INTERFACE64`;
  one integer kind on both platforms). ADR 0063's "64-bit indices" is amended
  to say so.
- **Linux**: the same OpenBLAS submodule (v0.3.34), its build changed:
  `ONLY_CBLAS` and `BUILD_WITHOUT_LAPACK` go, `C_LAPACK=ON` comes (LAPACK from
  C, no Fortran), its tests stay out. What runs is reference LAPACK (as built:
  the C translation OpenBLAS ships, 3.7.0's for the routines called) except
  where OpenBLAS puts its own (`dpotrf`, `dgetrf`, `dgetrs`, `dlaswp`,
  `dtrtri`, `dlauum`, among others), so the Linux and macOS answers differ by
  rounding, which the validation's bounds cover. Reference LAPACK's licence
  (BSD-3-Clause) joins `THIRD_PARTY.md` and `NOTICE`.
- **One thin layer** in `engine/src/raw/`, beside `blas.cpp`: the LAPACK calls
  with their workspace queries, the only code that sees LAPACK's raw pointers
  and integer kinds (ADR 0065).
- **Memory** (the agent's call, as Phase 2 did): the workspace and the
  column-major copies are allocated through DuckDB's buffer manager, so they
  count against `memory_limit` (a scalar function's default allocator is not
  counted, `gram_function.cpp` says so), and the function checks at bind a
  lower bound from the width when it is known, refusing with `Why:` and
  `Fix:` before any work. Not counted, and said so in the docs: the result's
  LISTs (DuckDB does not count a result's vectors; 134 MB for `inv` at 4,096
  columns), and the libraries' own scratch inside a call (Accelerate's,
  OpenBLAS's buffers).
- A matrix is copied once from DuckDB's LIST into a column-major block for
  LAPACK, and once back; nothing else is copied.

### 4.4 Tests and validation

- **C++ tests** (Catch2, RapidCheck) of the core without DuckDB: properties
  that hold for any input: A V = V Λ and Vᵀ V = I within bounds; L Lᵀ = A;
  A x = b; A A⁻¹ = I; the sign rule; 1 × 1; diagonal; repeated eigenvalues;
  a rank-deficient Gram matrix (eigenvalues of exactly 0 coming out as tiny
  negatives); every refusal in §4.1.
- **SQL tests** (sqllogictest): each function's shape and names; NULL in,
  NULL out; every refusal's text; `sqlearn_eigh((sqlearn_gram(...)).xtx)` in
  one query; a `GROUP BY` of a few groups.
- **Fuzzing** (libFuzzer, ADR 0065): the matrix reader and each function over
  random shapes and values: NaN, ±inf, denormals, 1e±300, ragged rows; no
  crash, only the refusals of §4.1.
- **Sanitizers and the hardened library**, as every group.
- **Memory**: a call at 4,096 columns under a `memory_limit` too small for
  its counted workspace is refused cleanly, and one under a large enough limit
  runs; DuckDB's memory in use is no higher after each query than before.
- **Validation runner** (`validate_linalg`, beside `validate_gram`): against
  mpmath at 50 digits (`mp.eigsy`, `mp.cholesky`, `mp.lu_solve`,
  `mp.inverse`), on matrices the runner makes: random symmetric positive
  definite ones; Gram matrices of generated columns; Hilbert matrices
  (condition up to about 1e13); clustered and repeated eigenvalues;
  rank-deficient; scaled by 1e±150. Measured as LAPACK's error analysis bounds
  them, not entry by entry: eigenvalues in units of eps · ‖A‖₂; the residual
  ‖A v − λ v‖ and ‖Vᵀ V − I‖; eigenvectors compared directly only where their
  eigenvalue is separated from the rest; solve's forward error against
  `rcond`. The bounds are set from measurement, the same on both platforms
  where possible; loosening one needs a written reason. mpmath's sizes are
  capped by its time (about 100 columns); larger sizes are checked by the
  residual and orthogonality alone, in float64 with compensated sums. On
  macOS here and on Linux on GitHub's runners.

### 4.5 The benchmark

A page, `docs/benchmarks/linalg.md`, and its script under
`validation/benchmarks/`, run only on Tomas's go-ahead (ADR 0072, 0081):

- each function against numpy's (`eigh`, `cholesky`, `solve`, `inv`) on the
  same matrices, at 10, 50, 200, 500, 1,000 and 4,096 columns; sqlearn's time
  is the whole SQL call, the LIST conversion included;
- PCA's learn end to end, `sqlearn_eigh((sqlearn_gram(...)).xtx)`, against the
  same in two steps through numpy, at 50, 200 and 500 columns of 1,000,000
  rows, the sizes Phase 2 measured;
- many matrices at once: a `GROUP BY` of 5 and of 64 groups, against numpy in
  a loop.
- numpy measured twice: on one thread (`threadpoolctl` or the libraries'
  thread variables), the like-for-like bar, since each sqlearn call is one
  core inside DuckDB's threads; and at its defaults, threaded, recorded beside
  it for what a numpy user sees.
- The bar: at least single-threaded numpy's speed at every size. Against
  threaded numpy, many matrices at once should win (every core), and one
  large matrix on Linux is expected to lose (one core); that gap is shown and
  ruled on by Tomas, with the issue of §4.2.

## 5. What changes elsewhere

- `docs/specs/native-engine.md` §4: Phase 3 split into 3a and 3b; ranks moved
  to G8. `docs/architecture/engine-inventory.md`: the same.
- An ADR for the four functions' form (a matrix is a LIST of rows; values
  ascending; vectors as rows with the sign rule; `rcond` returned, not acted
  on; exact symmetry required).
- **ADR 0057, numpy's place** (the agent's proposal, for Tomas to correct): no
  library computation uses numpy after this; it stays a runtime dependency
  only for what the bindings hand to outside models (ADR 0060), which the
  hand-over group (Phase 4) decides again. An "Amended by" line, no new rule
  until then. Decided since (2026-12-21): sqlearn requires no package (ADR
  0104, which replaces 0057).
- ADR 0063: an "Amended by" line, 32-bit indices on both platforms.
- `THIRD_PARTY.md`, `NOTICE` (LAPACK); `docs/architecture/libraries.md`;
  `docs/architecture/stores.md` if the build adds a folder.
- `GLOSSARY.md`: rcond, if the docs use it.
- Issue #81's text (3a here, 3b next), and `HANDOFF.md`.

## 6. Left to the builder

- The C++ files, groups and names, within §4.3.
- The workspace and copy layout, by measured speed within the bounds.
- `dsyevd` or `dsyevr` per size, and Accelerate's threads for one large
  matrix, by measurement (§4.2).
- The validation's datasets and bounds, by measurement.
- The plan's order of tasks, written with superpowers:writing-plans.

## 7. Done when

- The four functions answer as §4.1 says, in sqlearn's DuckDB on macOS and
  Linux.
- The C++ tests, SQL tests, fuzzing, sanitizers and the memory test pass;
  `validate_linalg` passes on macOS and on Linux.
- The benchmark page is published from a run on Tomas's go-ahead, at least
  numpy's speed at every size, or the shortfall shown and ruled on by Tomas.
- §5's documents updated; `just verify local` passes; #81 updated with 3a's
  summary.
