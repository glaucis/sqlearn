---
type: note
tags: [api-reference, sqlearn, docstrings, python]
summary: "The API reference of the sqlearn package as the C++ rewrite brings it back, generated from its docstrings: sq.errors, sq.cols, sq.fn and sq.agg so far."
related: [docs/reference/errors.md, docs/reference/cols.md, docs/reference/fn.md, docs/reference/agg.md, tests/public_api.txt]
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
errors
cols
fn
agg
```
