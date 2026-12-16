---
type: adr
tags: [steps, dynamic, static, custom-steps, declaration, planner]
summary: "Archived ADR (superseded) letting a user's step class declare itself dynamic or static via class attributes, trusted by the planner, with conflicting declarations raising StepError."
related: [docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/archived/0019-custom-steps-and-failure-feedback.md]
mdindex: [type=0fc814, tags=08ca23, summary=5e1dd5, related=f9ed8e, qmd=0b686e]
qmd: {metadata: {type: adr, tags: [steps, dynamic, static, custom-steps, declaration, planner], archived: true}}
---
# 0027: A user's step may declare itself dynamic

Status: accepted (2026-11-05). Made during the core build, reviewed after it.
Archived (2026-11-27): superseded by
[ADR 0075](../0075-the-contract-of-a-users-own-step.md), which states the
contract of a user's own step in full.

## Context

[ADR 0019](0019-custom-steps-and-failure-feedback.md) detects whether a user's
step is static or dynamic, lets the user declare it, and its error message
advises "or set dynamic=True". The first build supported only `static`, so the
advice named an attribute that did nothing.

## Decision

A step class may declare either:

```python
class Bucket(sq.Step):
    dynamic = True  # its output columns depend on what it learns


class Double(sq.Step):
    static = True  # one expression per column, whatever it learns
```

The declaration is trusted, as `static` is: sqlearn does not call `apply` with
placeholders to find out. `static = False` means the same as `dynamic = True`.
Declaring `static = True` and `dynamic = True` together is a `StepError`.

## Consequences

- A step that detection would misjudge can say what it is.
- A step declared `static = True` whose `apply` returns new columns is not
  caught yet: the planner believes the declaration (parked, issue #8).
