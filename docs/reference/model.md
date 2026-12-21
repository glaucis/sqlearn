---
type: guide
tags: [model, api-reference, sqlearn, feed, hand-over, autodoc]
summary: "API reference page that auto-documents sqlearn.Model, a model from another library with the form its data is handed over in, via a Sphinx autodoc directive."
related: [docs/reference/index.md, docs/adr/0017-models-from-other-libraries.md, docs/adr/0041-the-hand-over.md]
qmd: {metadata: {type: guide, tags: [model, api-reference, sqlearn, feed, hand-over, autodoc], archived: false}}
mdindex: [qmd=d85b7f]
---
# sq.Model

```{eval-rst}
.. autoclass:: sqlearn.Model
```

Training a model wrapped this way comes with the pipeline, which the rewrite
in C++ has not brought back yet.
