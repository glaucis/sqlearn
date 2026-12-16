---
type: question
tags: [benchmarks, performance, comparison, scope, hardware]
summary: "Open question on the scope of the benchmarks: which libraries are compared, on what machine, and at which data sizes including where each other library stops."
mdindex: [type=1f5087, tags=df93f2, summary=596917, related=3d8346, qmd=7a99b6]
related: [docs/architecture/overview.md]
qmd: {metadata: {type: question, tags: [benchmarks, performance, comparison, scope, hardware], archived: false}}
---
# What do the benchmarks compare, and on what machine?

Benchmarks ([overview 3.9](../architecture/overview.md)) compare speed, memory
and sizes past memory. Open:

- Which libraries are compared (scikit-learn, pandas, Polars, Spark, others).
- On what machine; the machine is described alongside the committed results.
- At what data sizes, including the size at which each other library stops.

Decided by Tomas, in the benchmarks spec.
