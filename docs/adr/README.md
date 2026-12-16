---
type: guide
tags: [adr, architecture-decisions, documentation, conventions, naming, archiving]
summary: "README for the ADR directory explaining the one-file-per-decision convention, naming scheme, immutability after acceptance, and archiving of superseded records."
mdindex: [type=83ca68, tags=39ceb4, summary=aefe1e, related=9fd740, qmd=6fc7db]
related: [docs/adr/index.md, docs/adr/archived/README.md]
qmd: {metadata: {type: guide, tags: [adr, architecture-decisions, documentation, conventions, naming, archiving], archived: false}}
---
Architecture decision records: one file per decision, `NNNN-short-title.md`,
never edited after acceptance (supersede instead). Superseded, or its subject
gone, it moves to `archived/` with its number, its status line saying why.
