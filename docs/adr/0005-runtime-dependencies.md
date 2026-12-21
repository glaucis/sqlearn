---
type: adr
tags: [dependencies, packaging, duckdb, numpy, licensing, runtime]
summary: "ADR 0005 keeps sqlearn's runtime dependencies to as little as possible (none since ADR 0104: DuckDB is built in, and numpy is the user's), requires a written justification and permissive licence for each, and allows any tooling in unpublished dev groups."
related: [docs/adr/0104-the-hand-overs-in-cpp.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0002-sql-on-duckdb-execution-engine.md, docs/adr/0004-apache-2-licence.md]
mdindex: [type=0fc814, tags=c142ba, qmd=363872, summary=5f6f65, related=1d09c6]
qmd: {metadata: {type: adr, tags: [dependencies, packaging, duckdb, numpy, licensing, runtime], archived: false}}
---
# 0005: Runtime dependencies, each one justified

Status: accepted (2026-11-03, from the earlier attempt's blueprint). Amended by
[ADR 0061](0061-sqlearn-ships-its-own-duckdb-build.md) (2026-11-21): sqlearn's
own DuckDB build replaces `duckdb` from PyPI. Amended by
[ADR 0104](0104-the-hand-overs-in-cpp.md) (2026-12-21): sqlearn requires no
package; numpy, a runtime dependency from 2026-11-20
([ADR 0057](archived/0057-numpy-is-a-runtime-dependency.md), archived), is one
no longer.

## Context

What `pip install sqlearn` or `conda install sqlearn` pulls in is what every
user lives with. The point of sqlearn is to work without the NumPy-based stack
([ADR 0002](0002-sql-on-duckdb-execution-engine.md)).

## Decision

- The installed package depends on as little as possible: on nothing, since
  DuckDB is built into the wheel (ADR 0061) and numpy is needed only for a form
  made with it ([ADR 0104](0104-the-hand-overs-in-cpp.md)). Nothing
  NumPy-shaped (numpy, pandas, pyarrow) is a dependency.
- Every runtime dependency is justified in writing, as a comment beside it in
  `pyproject.toml`, and is permissively licensed
  ([ADR 0004](0004-apache-2-licence.md)).
- The tools used to build, test, validate, benchmark and document the project
  are free to use anything, numpy and scikit-learn included, in dependency
  groups that are never published.

## Consequences

- Tests may compare against scikit-learn or numpy; the library may not import
  them.
- Adding a runtime dependency is a decision with a written reason, reviewed
  like an API change.
