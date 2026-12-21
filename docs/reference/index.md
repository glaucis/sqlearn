---
type: guide
tags: [api-reference, documentation, sqlearn, cpp-rewrite, docstrings, sphinx]
summary: "Index page of the sqlearn API reference, generated from docstrings, listing the public API groups that return as the C++ rewrite progresses."
related: [tests/public_api.txt]
mdindex: [type=83ca68, tags=57597c, summary=09d663, related=b6758c, qmd=3da4c2]
qmd: {metadata: {type: guide, tags: [api-reference, documentation, sqlearn, cpp-rewrite, docstrings, sphinx], archived: false}}
---
# Reference

The API of the sqlearn package, generated from its docstrings. It returns
group by group as the rewrite in C++ brings each back (ADR 0070); the names
listed here are the whole public API today, as `tests/public_api.txt` records
it.

```{eval-rst}
.. autofunction:: sqlearn.version
```

```{toctree}
config
errors
cols
fn
agg
model
```
