---
type: question
tags: [repository-layout, applications, monorepo, frontend, licensing]
summary: Open question on whether the exploratory data analysis app and workflow editor live in this repository or in a separate one depending on the published library.
mdindex: [type=1f5087, tags=ff8d51, summary=42c81d, related=06c475]
related: [docs/adr/0004-apache-2-licence.md]
---
# Where do the applications live?

The exploratory data analysis application and the workflow editor (overview
3.6 and 3.7) bring a browser front end.

Options:

- Inside this repository. Cheap to undo: `git subtree split` carries a folder
  out with its history.
- A repository of its own, depending on the published library.

Fixed either way: a paid edition is a repository of its own from its first
commit, since a public repository has no private folder
([ADR 0004](../adr/0004-apache-2-licence.md)). The library stays at
`src/sqlearn/` whatever is chosen, so the foundation does not wait on this.

Decided by Tomas, when the first application starts.
