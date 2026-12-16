---
type: question
tags: [front-end, framework, svelte, react, vue, applications]
summary: "Open question on which browser front-end framework (Svelte, React, or Vue) the locally served applications should use, with the Sphinx documentation site excluded from the choice."
related: [docs/architecture/overview.md, docs/adr/0006-local-and-offline.md, docs/adr/0009-sphinx-documentation-site.md]
mdindex: [type=1f5087, tags=5ce405, summary=72d964, related=74f902, qmd=4ec897]
qmd: {metadata: {type: question, tags: [front-end, framework, svelte, react, vue, applications], archived: false}}
---
# Which front end do the applications use?

The applications ([overview 3.6 and 3.7](../architecture/overview.md)) are
browser front ends served locally
([ADR 0006](../adr/0006-local-and-offline.md)).

Candidates: Svelte (Tomas's candidate), React, Vue.

The documentation site stays Sphinx and takes no framework
([ADR 0009](../adr/0009-sphinx-documentation-site.md)).

Decided by Tomas, in the exploratory data analysis spec.
