---
type: spec
tags: [sqlearn, cols, selectors, api-reference, autodoc, sphinx]
summary: "API reference page for sq.cols, a callable singleton instance of the private _ColsGroup class used to select columns, documented via Sphinx autodoc directives."
related: [docs/reference/index.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md]
mdindex: [type=d4f02e, tags=fd773d, summary=644c86, related=97a786, qmd=16bdb5]
qmd: {metadata: {type: spec, tags: [sqlearn, cols, selectors, api-reference, autodoc, sphinx], archived: false}}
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

## The selector

What `sq.cols` and its methods return, and what a step's `cols=` takes.

```{eval-rst}
.. autoclass:: sqlearn.Selector
   :members:
```
