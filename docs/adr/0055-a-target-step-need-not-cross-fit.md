---
type: adr
tags: [cross-fitting, feature-selection, target-encoding, pipeline, leakage, uses-target]
summary: "Decides that learning from the target and cross-fitting are separate step declarations, so feature selectors learn from the target once without cross-fitting while sq.encode.target keeps both."
related: [docs/specs/archived/library-feature-selection.md]
mdindex: [type=0fc814, tags=41555e, summary=95e522, related=41c143, qmd=372aa0]
qmd: {metadata: {type: adr, tags: [cross-fitting, feature-selection, target-encoding, pipeline, leakage, uses-target], archived: false}}
---
# 0055: A target step need not cross-fit

Status: accepted (2026-11-19), with the
[feature selection spec](../specs/archived/library-feature-selection.md). Chosen
by Tomas as option A on 2026-11-19; the alternatives are kept in
[#64](https://github.com/glaucis/sqlearn/issues/64).

## Context

A step that learns from the target (`uses_target`, preprocessing spec §6.2)
is cross-fitted: in `train` each row reaching later steps takes values learned
without its own inner fold, so the step has `cv` and `seed`, ends its run, and
its `apply` returns one DOUBLE. That is right for `sq.encode.target`, whose
output for a row is made from that row's own target, as scikit-learn's
`TargetEncoder.fit_transform` cross-fits.

A feature selector also learns from the target, but its output is which
columns exist. scikit-learn's `SelectKBest.fit` scores every column once on
the rows given; leakage is handled by the search, which fits the selector
again on each outer fold's training rows. Cross-fitting a selector would give
different rows different columns, which one table cannot hold.

## Decision

- **"Learns from the target" and "cross-fits" are two declarations.** A step
  may learn from the target without cross-fitting: no `cv` or `seed`, learned
  once on the rows given, and any output a step may give, dynamic or whole-row
  included.
- **`sq.encode.target` declares both,** and behaves, keys and saves as
  before.
- **The feature selectors of `sq.select` learn from the target and do not
  cross-fit,** as scikit-learn's.

## Consequences

- The step contract gains one declaration; the pipeline's learn path takes
  cross-fitting from it rather than from `uses_target`.
- Inside a search, a feature selector is learned on each outer fold's
  training rows, as `GridSearchCV` refits `SelectKBest`; the held-out rows
  never choose the columns.
- One's own step can learn from the target without cross-fitting.
