---
type: adr
tags: [pipeline, steps, column-selectors, planner, defaults, cols]
summary: "Archived ADR deciding that a step with cols=None operates on every column reaching it, forcing the planner to treat it as depending on all earlier steps; superseded by ADR 0074."
related: [docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0020-column-selectors.md]
mdindex: [type=0fc814, tags=e6e430, summary=0a21bf, related=fbabac, qmd=6d5958]
qmd: {metadata: {type: adr, tags: [pipeline, steps, column-selectors, planner, defaults, cols], archived: true}}
---
# 0026: A step without `cols=` works on every column

Status: accepted (2026-11-05). Made during the core build, reviewed after it.
Archived (2026-11-27): superseded by
[ADR 0074](../0074-how-a-pipeline-learns.md), which states how a pipeline learns
in full.

## Context

[ADR 0020](../0020-column-selectors.md) says what `cols=` takes, not what a step
does when it is left out. The built-in steps give a default (`Scale` and
`Impute` default to `sq.numeric()`), but `sq.Step` and a user's subclass
default to `cols=None`:

```python
class Clip(sq.Step):
    def apply(self, x, learned):
        return duckdb.FunctionExpression("greatest", x, duckdb.ConstantExpression(0))


sq.Pipeline([("clip", Clip())])  # which columns does it clip?
```

## Decision

- `cols=None` means every column reaching the step, in schema order.
- The planner treats such a step as reading columns it cannot know in
  advance, so it depends on every step before it, as
  [ADR 0018](0018-runs-follow-the-chains-between-steps.md) does for unknown
  inputs. A step after a dynamic one waits for it, and its store key holds
  every earlier step ([ADR 0024](0024-store-keys-follow-what-a-step-reads.md)).

## Consequences

- `Clip()` clips every column, columns created by earlier steps included.
- Such a step relearns whenever any earlier step changes; naming its columns
  narrows that.
