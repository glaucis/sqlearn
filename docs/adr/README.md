---
type: guide
tags: [adr, documentation, conventions, decision-records]
summary: "Conventions for architecture decision records: file naming, immutability after acceptance, and archiving of superseded decisions."
mdindex: [type=83ca68, tags=684abe, summary=16f0d0]
related: [docs/adr/index.md, docs/adr/archived/README.md]
---
Architecture decision records: one file per decision, `NNNN-short-title.md`,
never edited after acceptance (supersede instead). Superseded, or its subject
gone, it moves to `archived/` with its number, its status line saying why.
