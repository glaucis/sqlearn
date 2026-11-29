---
type: adr
tags: [caches, build-folders, cleaning, process, architecture-decision]
summary: "Every cache and build folder has an owner, a bound and a rule that removes it, listed on the stores page; a new one joins the page in the commit that creates it."
related: [docs/architecture/stores.md, docs/specs/archived/actions-and-caches.md]
---
# 0082: Every store has an owner and a cleaner

Status: accepted (2026-11-29). Decided by Tomas on 2026-11-29 ("nothing is
stored just to be stored; we clean as we go").

## Context

[Issue #90](https://github.com/glaucis/sqlearn/issues/90) measured what the
caches and build folders hold. On GitHub, 3.1 GB of 6.88 GB of cache storage
was stale: build caches of earlier keys, CodeQL's cache of each commit
scanned, and uv's caches of an earlier `uv.lock`. On the Mac, two stale build
folders hid the failure of `54a0bba`. Nothing removed either.

## Decision

- **Every store has an owner, a bound and a rule that removes it.** A store
  is a cache or a build folder, on GitHub or on a machine. They are listed
  on [the stores page](../architecture/stores.md).
- **A new store joins the page in the commit that creates it.**
- **Cleaning runs by a recipe or a workflow step**, never by hand-picked
  commands: a check says a store is stale, and a recipe removes it.

## Consequences

- The stores page is kept up to date with the work: a commit that adds or
  changes a cache or build folder changes the page too.
- A store nothing cleans is named on the page as one that is not, with who
  owns it.
