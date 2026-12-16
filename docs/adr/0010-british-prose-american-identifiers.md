---
type: adr
tags: [spelling, conventions, style, british-english, identifiers]
summary: Decision to write prose in British English while keeping code identifiers in American spelling to match scientific-Python conventions.
mdindex: [type=0fc814, tags=df4dad, summary=bdc446]
---
# 0010: British prose, American identifiers

Status: accepted (decided 2026-10-01 in the earlier attempt; carried over
2026-11-03)

## Context

The project's text needs one spelling convention, and its code should match
the scientific-Python ecosystem it sits beside.

## Decision

- Prose (docs, docstrings' text, comments, the site) is written in British
  English: "optimise", "behaviour", "licence" (noun).
- Identifiers (names in code, parameters, file names) use American spelling,
  as scikit-learn, numpy and Python do: `normalize`, `color`, `fit_transform`.
- `typos` checks spelling at locale `en`, which accepts both.

## Consequences

- A reviewer corrects American spelling in prose and British spelling in
  identifiers.
