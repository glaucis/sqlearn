---
type: question
tags: [applications, repository-layout, monorepo, frontend, licensing]
summary: "Open question on whether the browser-based exploratory data analysis app and workflow editor live in this repository or a separate one, noting paid editions must be separate repos from the first commit."
mdindex: [type=1f5087, tags=01710a, summary=1463e7, related=06c475, qmd=e6bbf5]
related: [docs/adr/0004-apache-2-licence.md]
qmd: {metadata: {type: question, tags: [applications, repository-layout, monorepo, frontend, licensing], archived: false}}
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
