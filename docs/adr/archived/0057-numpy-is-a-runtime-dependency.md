---
type: adr
tags: [numpy, dependencies, runtime, linear-algebra, licensing, duckdb]
summary: "Archived decision to make numpy a required runtime dependency for solving small p×p matrices (PCA, ridge/linear regression), with later amendments narrowing its role as the native engine takes over linear algebra; replaced by ADR 0104, sqlearn requires no package."
related: [docs/specs/archived/library-decomposition.md, docs/adr/0005-runtime-dependencies.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0089-the-linear-algebra-functions.md, docs/adr/0104-the-hand-overs-in-cpp.md]
mdindex: [type=0fc814, tags=69bf02, summary=50387a, related=61fb09, qmd=38a8ad]
qmd: {metadata: {type: adr, tags: [numpy, dependencies, runtime, linear-algebra, licensing, duckdb], archived: false}}
---
# 0057: numpy is a runtime dependency

Status: replaced (2026-12-21) by [ADR 0104](../0104-the-hand-overs-in-cpp.md):
sqlearn requires no package, and numpy is used only when the user asks for a
form made with it. Accepted on 2026-11-20, with the
[decomposition spec](../../specs/archived/library-decomposition.md). Chosen by
Tomas on 2026-11-20. Amends [ADR 0005](../0005-runtime-dependencies.md). Amended
by [ADR 0061](../0061-sqlearn-ships-its-own-duckdb-build.md) (2026-11-21): numpy
stays until the engine's linear algebra (Phase 3), when this is decided again.
Amended by [ADR 0066](../0066-permissive-licences-never-copyleft.md): numpy's
0BSD and CC0-1.0 licences are allowed for numpy alone until it leaves the
runtime. Amended by [ADR 0060](../0060-a-native-engine-in-cpp-inside-duckdb.md):
Python is bindings without logic, so no library code in Python imports numpy;
the bindings hand numpy arrays over without copying. Amended by
[ADR 0089](../0089-the-linear-algebra-functions.md) (2026-12-03), the agent's
proposal awaiting Tomas's word: the engine's linear algebra (Phase 3a) is built,
so no library computation uses numpy; it stays a runtime dependency only for
what the bindings hand to outside models, which Phase 4's hand-over group
decides again.

## Context

ADR 0005 kept the package to `duckdb` and "nothing NumPy-shaped". PCA, and
later linear and ridge regression, learn from a small matrix: the p × p
covariance or XᵀX of p columns. SQL computes the parts of that matrix, but
DuckDB has no function for its eigenvectors or for solving it.

Measured on 2026-11-20 (load average about 32, so estimates), solving a
p × p system:

| Columns | Pure Python | numpy |
|---|---|---|
| 10 | 0.07 ms | 0.09 ms |
| 50 | 1.3 ms | 1.3 ms |
| 200 | 75 ms | 2.3 ms |
| 500 | 1.75 s | 4 ms |

Pure Python is fine to about 100 columns and too slow beyond. No lighter
library is faster: numpy calls LAPACK and has no dependency of its own;
scipy, jax, torch and numba are heavier; Polars and pyarrow have no linear
algebra.

## Decision

- **numpy is a runtime dependency**, beside `duckdb`. Its licence is BSD-3,
  permissive as ADR 0004 asks. Its reason is written beside it in
  `pyproject.toml`.
- **It is required, not optional:** one code path, one set of results to
  validate.
- **What computes stays the same otherwise:** passes over the data are SQL
  in DuckDB; numpy works on what SQL hands it (ADR 0058 says how).

## Consequences

- ADR 0005's "nothing NumPy-shaped" no longer holds; its other rules do:
  every further dependency needs a written reason and a permissive licence.
- Most users already have numpy through their model library, so the
  install grows little for them.
- The library may import numpy; scikit-learn stays a test-only reference.
