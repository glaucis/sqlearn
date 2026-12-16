---
type: adr
tags: [model-selection, cross-validation, fold-schemes, sql, kfold, search]
summary: "Decides that cross-validation fold schemes are objects implementing a Folds protocol (splits, key, numbered, training, held) expressed as SQL over rows, with KFold as the reference implementation and the learning store's fold key changing shape."
related: [docs/adr/0073-the-old-python-moves-to-old-python.md]
mdindex: [type=0fc814, tags=c59025, summary=019b55, related=29c3d5, qmd=b2c4a1]
qmd: {metadata: {type: adr, tags: [model-selection, cross-validation, fold-schemes, sql, kfold, search], archived: false}}
---
# 0040: Fold schemes as SQL over rows

Status: accepted (2026-11-07). Made during the model-selection build.
Amended by [ADR 0073](0073-the-old-python-moves-to-old-python.md): the
`sqlearn.model_selection.Folds` protocol it defines is in `old_python/`,
never run.

## Context

The search took a `KFold` and nothing else. Model selection adds stratified,
grouped, holdout and time schemes, which differ in how they number the rows
and in which rows a fold learns from and holds out. A search must take any
of them, and none may pull the data into Python to deal it.

## Decision

A fold scheme is any object with the members of `sqlearn.model_selection.Folds`
(spec section 6):

- `splits`: how many folds are scored.
- `key`: the scheme's settings as a tuple, stable across processes (for
  example `("kfold", 5, 0)`). The learning store's fold key becomes
  `(scheme key, k)`, replacing `(n, seed, k)`.
- `numbered(rel, name, target)`: every row, plus a column `name` and any
  helper columns whose names start with `name`.
- `training(name, k)` and `held(name, k)`: predicates over the numbered
  relation, true for the rows fold `k` learns from and holds out.

A scheme is SQL over rows: the numbering is one query, and each fold is two
filters. The search passes both predicates through the fold's query, so the
rows fitted and scored are the scheme's own, not inferred as "everything
else". Rows that fall in neither (a time scheme's gap) are used for neither.

`KFold` implements it: `splits == n`, `key == ("kfold", n, seed)`, training is
`name != k`, held is `name == k`. It deals by a hash of each row's values and
the seed, so identical rows share a fold and are never split between
training and held-out rows.

ADR 0038's folds, dealt by row position, stay inside the target encoder:
they are the encoder's inner folds, not a scheme a user chooses.

## Consequences

- The search's fold key changes shape; nothing stored survives a restart, so
  nothing migrates.
- A user's own scheme works in a search by providing the five members.
- Later schemes are added as classes, with a shortcut in `sq.folds`.
