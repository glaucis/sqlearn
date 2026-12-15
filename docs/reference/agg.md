---
type: note
tags: [api-reference, aggregates, sqlearn, python]
summary: "The API reference of sq.agg: the aggregates a step learns from a column, and Aggregate for building one's own, generated from their docstrings."
related: [docs/reference/index.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md, docs/adr/0078-how-aggregates-learn.md]
---
# sq.agg

% An aggregate's three attributes are written out here: the engine's
% properties carry only their signatures (engine/src/bindings/agg.cpp), which
% autodoc does not document.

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
   :special-members: __call__

   .. py:property:: name
      :type: str

      The name after ``sq.agg.``.

   .. py:property:: params
      :type: dict[str, object]

      The params set, defaults left out.

   .. py:property:: numeric_only
      :type: bool

      Whether the aggregate needs numbers.
```
