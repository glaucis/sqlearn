---
type: spec
tags: [sqlearn, cols, selector, api-reference, autodoc]
summary: "API reference page documenting the sq.cols column-selection helper, its private _ColsGroup class and call syntax, and the Selector object that step cols= arguments accept."
mdindex: [type=d4f02e, tags=f286c7, summary=cb40ac, qmd=0a8bdb]
qmd: {metadata: {type: spec, tags: [sqlearn, cols, selector, api-reference, autodoc], archived: false}}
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
