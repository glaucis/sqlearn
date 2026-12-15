---
type: note
tags: [api-reference, selectors, columns, sqlearn, python]
summary: "The API reference of sq.cols: choosing columns by name or by kind, and combining choices, generated from the docstrings."
related: [docs/reference/index.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md]
---
# sq.cols

```{eval-rst}
.. autodata:: sqlearn.cols
   :no-value:
```

## Calling `sq.cols`

`sq.cols` is the one instance of the class below, which is private: call it
as `sq.cols("a", "b")`, and its methods as `sq.cols.numeric()`.

```{eval-rst}
.. autoclass:: sqlearn._selectors._ColsGroup
   :no-index:
   :members:
   :special-members: __call__
```
