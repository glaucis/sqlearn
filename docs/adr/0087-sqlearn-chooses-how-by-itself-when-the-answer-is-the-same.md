---
type: adr
tags: [planner, memory-limit, execution-strategy, gram-matrix, gpu, validation, auto-selection]
summary: "Accepted decision that sqlearn automatically chooses how a computation runs (threads, passes, kernel) when every option yields the same answer within validation bounds, warning when the chosen way is much costlier than the default."
related: [docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0064-the-gpu-runs-by-itself-only-when-the-answer-is-the-same.md, docs/specs/archived/native-engine-phase-2.md]
mdindex: [type=0fc814, tags=d67ef9, summary=020123, related=cf2640, qmd=caf0ea]
qmd: {metadata: {type: adr, tags: [planner, memory-limit, execution-strategy, gram-matrix, gpu, validation, auto-selection], archived: false}}
---
# 0087: sqlearn chooses how by itself, when the answer is the same

Status: accepted (2026-12-02). Decided by Tomas on 2026-12-02 ("By itself"),
after Phase 2's `sqlearn_gram` showed that its p × p state per thread cannot
fit every width at every `memory_limit`
([#97](https://github.com/glaucis/sqlearn/issues/97)).

## Context

ADR 0046: sqlearn never changes on its own what the user asked; it keeps the
default, warns with a `Fix:` line, and the user opts in. ADR 0064 made one
exception: a kernel runs on the GPU by itself when its answer is bit for bit
the CPU's.

XᵀX of p columns needs p² numbers per working thread in one pass over the
data. When that does not fit `memory_limit`, the same answer can still be had in
other ways: one pass on fewer threads (memory falls with the threads, the time
grows), or bands of the matrix, one pass per band (memory falls with the band,
the data is read once per band). Refusing leaves the user to rerun by hand
what sqlearn could have planned.

## Decision

- **sqlearn chooses by itself how a computation runs**: the threads it uses,
  how many passes it makes, which kernel. It reads what it can see before
  starting (the `memory_limit`, the threads, the columns and their types, the
  rows when known, whether the input can be read again) and picks the
  cheapest way that fits.
- **Only where every way gives the same answer within the validation's
  bounds** for that computation. A way that gives a different answer (float32
  for float64, an approximation, dropped columns or rows) is never chosen by
  itself: ADR 0046 holds for it.
- **It warns when the way it chose costs much more than the default would**
  (several passes over the data, a fraction of the threads), naming what it
  did, why, and a `Fix:` line to avoid it (a larger `memory_limit`, fewer
  columns).
- **Every way is validated and benchmarked** like any kernel (ADR 0072, 0081),
  and the planner's choice is tested at its edges.
- **A way that must read the input again** is chosen only where the input can
  be read again with the same rows (a table or files); otherwise the call is
  refused with `Why:`/`Fix:` (materialise the input first).

## Consequences

- The planner is its own piece of work, with its own spec, built when the
  steps that consume XᵀX (PCA, regression: group G7) are designed; #97 holds
  the ways to weigh. Phase 2 ships one way (one pass, every thread) and its
  bind-time estimate, which this planner reuses.
- ADR 0046 still holds for everything that changes the answer.
- ADR 0064's condition for the GPU still stands (Tomas, 2026-12-03: "I want
  bit for bit if possible"), until he rules otherwise:
  a kernel moves to the GPU by itself only when its answer is bit for bit the
  CPU's, not merely within the validation's bounds. A GPU kernel that matches
  within bounds alone (the Ozaki scheme, weighed on
  [#84](https://github.com/glaucis/sqlearn/issues/84)) needs that ruling
  first. This ADR amends ADR 0046 and ADR 0064 (their status lines say so).
