---
type: guide
tags: [sqlearn, agg, aggregates, api-reference, sphinx, documentation]
summary: "API reference page for the sqlearn.agg module, using Sphinx autodoc directives to document aggregate functions such as mean, median, std, quantile and the Aggregate class."
related: [docs/reference/index.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md, docs/adr/0078-how-aggregates-learn.md]
mdindex: [type=83ca68, tags=0ca19a, summary=cc9362, related=41de4a, qmd=f113ec]
qmd: {metadata: {type: guide, tags: [sqlearn, agg, aggregates, api-reference, sphinx, documentation], archived: false}}
---
# sq.agg

```{eval-rst}
.. automodule:: sqlearn.agg
   :members:
   :exclude-members: Aggregate

.. autodata:: sqlearn.agg.approx_quantile
   :no-value:

.. autodata:: sqlearn.agg.count
   :no-value:

.. autodata:: sqlearn.agg.distinct
   :no-value:

.. autodata:: sqlearn.agg.iqr
   :no-value:

.. autodata:: sqlearn.agg.max
   :no-value:

.. autodata:: sqlearn.agg.maxabs
   :no-value:

.. autodata:: sqlearn.agg.mean
   :no-value:

.. autodata:: sqlearn.agg.median
   :no-value:

.. autodata:: sqlearn.agg.min
   :no-value:

.. autodata:: sqlearn.agg.mode
   :no-value:

.. autodata:: sqlearn.agg.quantile
   :no-value:

.. autodata:: sqlearn.agg.range
   :no-value:

.. autodata:: sqlearn.agg.std
   :no-value:

.. autodata:: sqlearn.agg.var
   :no-value:

.. autoclass:: sqlearn.agg.Aggregate
   :members: name, params, numeric_only
   :special-members: __call__
```
