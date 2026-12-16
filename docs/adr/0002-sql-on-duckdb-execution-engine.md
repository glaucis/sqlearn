---
type: adr
tags: [duckdb, sql, execution-engine, architecture, preprocessing, pipeline]
summary: "Decision that every sqlearn step is expressed as SQL and executed by DuckDB, with pipelines composing into single queries, and later amendments adding numpy Gram steps and a native C++ engine."
related: [docs/adr/archived/0058-a-gram-step-builds-xtx-in-numpy.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0013-learn-apply-train-predict.md, docs/questions/multi-engine-support.md, docs/questions/archived/fit-execution-model.md]
mdindex: [type=0fc814, tags=595a58, summary=48c673, related=275c22, qmd=b1c910]
qmd: {metadata: {type: adr, tags: [duckdb, sql, execution-engine, architecture, preprocessing, pipeline], archived: false}}
---
# 0002: SQL on DuckDB as the execution engine

Status: accepted (2026-11-03); amended by
[ADR 0058](archived/0058-a-gram-step-builds-xtx-in-numpy.md) (2026-11-20): a
Gram step builds XᵀX in numpy from streamed batches. Amended by
[ADR 0060](0060-a-native-engine-in-cpp-inside-duckdb.md) (2026-11-21): sqlearn
becomes a C++ library embedding DuckDB and Python its bindings; its functions
join DuckDB's own. Amended by [ADR 0013](0013-learn-apply-train-predict.md): the
verbs are `learn`, `apply`, `train` and `predict`, not `fit` and `transform`.

## Context

DataFrame-based ML preprocessing has two recurring problems:

- pandas keeps data in RAM, so large datasets fail or need workarounds.
- Polars has eager and lazy modes that execute the same steps differently.

## Decision

Every sqlearn step is expressed as SQL and executed by DuckDB. Steps compose
by composing SQL, so a whole pipeline can become one query that runs in one go.

DuckDB is the only supported engine for now. Supporting other engines later
is an open question:
[questions/multi-engine-support.md](../questions/multi-engine-support.md).

## Consequences

- No step may fall back to pulling data into Python to compute something.
  If a step can't be written in SQL, that is a design problem to solve, not a
  place for an exception.
- DuckDB handles memory, streaming and spilling to disk, so dataset size is
  limited by disk rather than RAM.
- The generated SQL is a first-class output that users can inspect and run.
- Learning statistics (`fit`) and applying them (`transform`) are both SQL,
  but they may need separate queries. See
  [questions/fit-execution-model.md](../questions/archived/fit-execution-model.md).
