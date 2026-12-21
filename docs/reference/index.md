---
type: guide
tags: [reference, api, docs, sqlearn, cpp-rewrite]
summary: "Index page of the sqlearn API reference, generated from docstrings, listing the public API groups that currently exist during the C++ rewrite."
related: [tests/public_api.txt]
mdindex: [type=83ca68, tags=91c929, summary=fcdbdc, related=b6758c, qmd=4e4d8c]
qmd: {metadata: {type: guide, tags: [reference, api, docs, sqlearn, cpp-rewrite], archived: false}}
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
