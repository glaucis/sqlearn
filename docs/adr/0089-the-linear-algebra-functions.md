---
type: adr
tags: [linear-algebra, lapack, duckdb, eigh, cholesky, accuracy, pca, openblas]
summary: "Decides the four DuckDB scalar functions sqlearn_eigh, sqlearn_cholesky, sqlearn_solve and sqlearn_inv: their matrix form, return shapes, refusal rules, LAPACK drivers, libraries and memory handling."
related: [docs/specs/native-engine-phase-3a.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0063-the-engines-compute-libraries.md, docs/adr/0088-sqlearn-gram-is-an-aggregate-of-one-argument-per-column.md, docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/benchmarks/linalg.md, engine/fuzz/corpus/linalg/eigenvalues_out_of_order]
mdindex: [type=0fc814, tags=4df3b3, summary=bde35b, qmd=8d4234, related=dd74d7]
qmd: {metadata: {type: adr, tags: [linear-algebra, lapack, duckdb, eigh, cholesky, accuracy, pca, openblas], archived: false}}
---
# 0089: The linear algebra functions

Status: accepted (2026-12-03). The spec that sets the functions' form,
[Phase 3a](../specs/native-engine-phase-3a.md), was approved by Tomas on
2026-12-03 ("Yes"); the forms below are the agent's calls written in it. The
rulings made while it was built are the agent's too, marked below, for his
review. Issue [#81](https://github.com/glaucis/sqlearn/issues/81). Amends
[ADR 0057](archived/0057-numpy-is-a-runtime-dependency.md) (a proposal, below,
decided since by [ADR 0104](0104-the-hand-overs-in-cpp.md): sqlearn requires no
package) and
[ADR 0063](0063-the-engines-compute-libraries.md) (32-bit indices).
Amended at part 7 of the move to Bazel (2026-12-07): the other drivers
(`SQ_LINALG_VARIANTS`) are in the groups' development copies Bazel builds for
the tests and for the benchmark programs (`engine/bench/`, built in the
`release` and `profile` flavours alone), not in CMake's preset builds, which
are gone; still never in the module or the wheel.

## Context

PCA learns from the eigenvalues and eigenvectors of the p × p matrix
`sqlearn_gram` returns
([ADR 0088](0088-sqlearn-gram-is-an-aggregate-of-one-argument-per-column.md));
linear and ridge regression, later, solve with it. DuckDB has none of this, and
the old Python called numpy (ADR 0057). In the engine, as functions DuckDB runs,
PCA's whole learn is one query:

```sql
SELECT sqlearn_eigh((sqlearn_gram(a, b, c)).xtx) FROM t;
```

Tomas's brief (2026-12-03): "squeeze maximum performance. But accuracy is
priority."

## Decision

- **Four DuckDB scalar functions, one matrix a row:** `sqlearn_eigh(a)`,
  `sqlearn_cholesky(a)`, `sqlearn_solve(a, b)` and `sqlearn_inv(a)`, so a
  `GROUP BY` of grams gives one answer a group, each row decomposed on its own
  width.
- **A matrix is a LIST of rows**, `DOUBLE[][]`, p lists of p, the form
  `sqlearn_gram`'s `xtx` has (LIST, not ARRAY: ADR 0088). Every numeric element
  type is accepted and computed as DOUBLE.
- **`sqlearn_eigh`** returns `STRUCT(values DOUBLE[], vectors DOUBLE[][])`:
  - `values` ascending, as LAPACK and numpy give them (sqlearn sorts the pairs
    where LAPACK returns them unsorted with info 0, as the fuzzer found on
    Accelerate's `dsyevd`, `f924519`, `engine/fuzz/corpus/linalg/
    eigenvalues_out_of_order`; on such a matrix the order differs from
    numpy-on-Accelerate's), and as computed: a
    rank-deficient Gram matrix gives tiny negatives where the exact value is 0,
    returned, not clamped (PCA clamps them, as variance);
  - `vectors[k]` is the k-th eigenvector, a row (numpy's are columns);
  - each vector's sign is fixed so that its entry of largest absolute value is
    positive, the first such entry on a tie: scikit-learn's PCA rule, so the
    sign is the same on every platform whenever the largest entry is clear by
    more than rounding.
- **`sqlearn_cholesky`** returns L, lower triangular, with A = L Lᵀ and the
  upper triangle zeros.
- **`sqlearn_solve`** returns `STRUCT(x, rcond DOUBLE)`, for any square A. `b`
  is a vector (`DOUBLE[]`) or a matrix of right-hand sides (`DOUBLE[][]`, each
  row one right-hand side, as `vectors`); x has b's shape. Its `rcond` is that
  of the matrix as LAPACK equilibrates it, the one that bounds its own answer's
  error.
- **`sqlearn_inv`** returns `STRUCT(inv DOUBLE[][], rcond DOUBLE)`; its `rcond`
  is A's.
- **`rcond` is returned, not acted on.** A SQL function cannot warn: the step
  that calls it warns with a `Fix:` line below its own threshold
  ([ADR 0046](0046-sqlearn-warns-the-user-chooses.md)), and the user sees the
  number.
- **Exact symmetry is required** of `eigh` and `cholesky`: LAPACK reads one
  triangle, and using it silently would answer a different question. `Fix:`
  names `(a + aᵀ) / 2` when the difference is rounding. `sqlearn_gram`'s `xtx`
  is exactly symmetric by construction.
- **A NULL matrix gives NULL**, and so does a NULL `b` (the agent's ruling
  during the build: the spec ties NULL to "as every DuckDB scalar does"). A NULL
  row or element inside either is refused.
- **Refused, with `Why:` and `Fix:`, stopping the query:** not square, ragged
  or 0 × 0; a NULL, NaN or infinite element; not exactly symmetric (`eigh`,
  `cholesky`); not positive definite (`cholesky`, naming the leading minor;
  `Fix:` a ridge or `eigh`); exactly singular (`solve`, `inv`, naming the
  column; `Fix:` drop it or a ridge); b's length not p; more than 4,096
  columns, as `sqlearn_gram`; an answer past a double's range though the matrix
  is finite (an eigenvalue, found by the fuzzing; a solution; an entry of the
  inverse; `Fix:` names scaling); a Cholesky factor with a NaN, an infinity
  or a pivot not positive, though LAPACK answered it (OpenBLAS's own `dpotrf`
  takes a NaN pivot as positive, so a finite matrix whose factor overflows
  came back with NaN; `Fix:` names scaling); a matrix whose 1-norm is past a
  double (`inv`, whose `rcond` cannot then be estimated; `Fix:` names
  scaling); an `rcond` outside (0, 1 + 4ε], a NaN or infinite one among them
  (Linux's `dgecon` returns an infinite one without a word); an inverse with
  a subnormal entry, which cannot hold its digits (the agent's ruling, so
  macOS and Linux agree: a matrix whose inverse has a subnormal entry, as
  `[[1, 1e-310], [0, 1]]`'s, is refused by `inv` for that reason).
- **Threads:** more than 512 (`raw::max_calling_threads`) are refused at
  bind, as `sqlearn_gram` refuses them: OpenBLAS keeps a work buffer per
  calling thread and stops the process past 1,024 (ADR 0065).
- **An ill-conditioned matrix is answered**, with its `rcond`, as scipy's
  `solve` answers and warns. So is the Cholesky factor of a rank-deficient
  matrix that rounding left positive definite, as LAPACK and numpy answer it
  (the agent's ruling: a pivot threshold would be a departure, put to Tomas).
- **The drivers:** `dsyevd` (divide and conquer, numpy's own); `dpotrf`;
  `dgesvx` (equilibration, LU with partial pivoting, one refinement, `rcond`);
  `dgetrf`, `dgetri` and `dgecon`. MRRR (`dsyevr`) was measured and is not
  taken: on a random matrix of order 35 its eigenvectors' orthogonality missed
  the bound by 1.7 times (8.4e-13 against 5.0e-13; `dsyevd` 1.8e-15). Other
  drivers exist only in the preset builds' benchmark variants
  (`SQ_LINALG_VARIANTS`), never in the wheel.
- **The libraries:** Accelerate's LAPACK on macOS (`ACCELERATE_NEW_LAPACK`),
  OpenBLAS v0.3.34's LAPACK built from C on Linux (where OpenBLAS has no
  routine of its own, the C translation it ships of several LAPACK versions:
  3.7.0's for every routine called, 3.7.1's for `dsyevr`, though its Fortran
  is 3.12.0's), with **32-bit indices on both**:
  at most 4,096 columns is 16.8 million entries, far inside them. LAPACK runs
  single-threaded inside each DuckDB thread (ADR 0063); a test proves that
  Accelerate's threading is set per thread.
- **Memory:** the column-major copies and LAPACK's workspace come from DuckDB's
  buffer allocator and count against `memory_limit`, refused with `Why:` and
  `Fix:` before any work: at bind when the width is known, else at the first
  row of that width. Not counted: the result's LISTs and the libraries' own
  scratch inside a call.
- **numpy (ADR 0057):** no library computation uses numpy after this. Whether
  it stays required for what the bindings hand to outside models
  ([ADR 0060](0060-a-native-engine-in-cpp-inside-duckdb.md)) was left to Phase
  4's hand-over group, which decided that it does not
  ([ADR 0104](0104-the-hand-overs-in-cpp.md), 2026-12-21).

## Consequences

- PCA's learn needs no numpy and no second trip: gram and eigh in one query,
  once PCA returns with its group (G7). No `sq.` API until then.
- Answers are validated against mpmath at 50 digits (`validate_linalg`), on
  macOS and on Linux x64 and arm64; macOS and Linux differ by rounding within
  its bounds, not bit for bit.
- Whether the functions meet numpy's speed is not yet known: the benchmark
  (`docs/benchmarks/linalg.md`) waits for Tomas's go-ahead (ADR 0072), and
  so does the choice of Accelerate's threads for one large matrix on macOS
  (spec §4.2), which it measures.
- Open for Tomas: a pivot threshold for `cholesky`, and with it a difference
  between the platforms: OpenBLAS's own `dpotrf` on Linux may refuse a
  rank-deficient matrix that Accelerate's answers (or the reverse), and
  `validate_linalg` records only the answer on macOS; reference LAPACK's exact
  licence name (SPDX's `BSD-3-Clause-Open-MPI`, recorded as `BSD-3-Clause`
  until ADR 0066 allows it by name).
- Windows waits for [#89](https://github.com/glaucis/sqlearn/issues/89).
