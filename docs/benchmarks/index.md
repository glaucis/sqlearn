---
type: note
tags: [benchmarks, performance, index, python, cpp, documentation]
summary: "Index page for sqlearn's benchmark documentation, listing active benchmark pages and archived ones that measured only the old Python implementation, noting reruns when groups are rewritten in C++."
mdindex: [type=edb465, tags=42be2d, summary=28828d, related=727de1, qmd=e54838]
related: [docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md]
qmd: {metadata: {type: note, tags: [benchmarks, performance, index, python, cpp, documentation], archived: false}}
---
# Benchmarks

How fast sqlearn runs, measured against the libraries it imitates. The pages
measured the old Python, now in `old_python/`
([ADR 0073](../adr/0073-the-old-python-moves-to-old-python.md)), and those
[ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md) names are rerun
when their group is rewritten in C++.

```{toctree}
:maxdepth: 1

onehot-second-run
standard-deviation
median-reach
gram-batches
gram-streaming
explore-correlations
explore-larger-than-memory
engine-profile
duckdb-builds
hardened-library
gram
linalg
distributions
```

## Archived

Pages that measured only the old Python, which nothing reruns.

```{toctree}
:maxdepth: 1

archived/category-lookup
archived/generators-on-many-threads
```
