---
type: adr
tags: [search, defaults, warnings, hyperparameters, cross-validation]
summary: "Decides that DefaultsUsedWarning fires only when the params (what to search) argument is omitted, while default method or folds are recorded in used_ without warning. Archived, superseded by ADR 0077."
related: [docs/adr/archived/0022-one-search-with-pluggable-methods.md, docs/adr/0077-the-search.md]
mdindex: [type=0fc814, tags=c26c9a, summary=98b648, related=1cfe96, qmd=a3d1e1]
qmd: {metadata: {type: adr, tags: [search, defaults, warnings, hyperparameters, cross-validation], archived: true}}
---
# 0031: The defaults warning is about what to search

Status: accepted (2026-11-05). Made during the core build, reviewed after it.
Archived (2026-11-27): superseded by [ADR 0077](../0077-the-search.md), which
states the search in full.

## Context

[ADR 0022](0022-one-search-with-pluggable-methods.md) lets `Search` run with
defaults: a default space of settings for known models, a grid, and
`KFold(5, seed=0)`. It hints when a default was used. Most searches leave the
method and folds alone, so warning on every default would warn on almost every
search.

## Decision

`DefaultsUsedWarning` fires only when `params` (what to search) is left out:

```python
sq.Search(pipe).train("t")  # warns: searched the default space
sq.Search(pipe, params={"model__C": [0.1, 1]})  # no warning
```

A default method or folds is recorded in `used_` and not warned about. With no
default space for the model, the warning says it ran one trial with the
model's own settings.

## Consequences

- `search.used_` says what was defaulted, warned or not.
