---
type: architecture
tags: [caches, build-folders, cleaning, github-actions, stores]
summary: "Every cache and build folder of sqlearn, on GitHub and on the Mac, with where it is, what creates it, its key, its bound and what removes it."
related: [docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/specs/actions-and-caches.md, docs/architecture/setup.md]
---
# The stores

Every cache and build folder ("store") has an owner, a bound and a rule that
removes it ([ADR 0082](../adr/0082-every-store-has-an-owner-and-a-cleaner.md)).
A new store joins this page in the commit that creates it. `just stores`
prints the Mac's rows with their sizes and ages; `just stores-stale` prints
the folders `just clean-stale` would remove, and `just done` shows that
warning. A folder's age is its `.sq-last-used` marker's, which the recipes
that use it touch (`build-engine`, `fuzz`, `test-python-versions`,
`audit-groups`, the C++ test runner); without one, its newest direct child's.

A row marked "planned" describes what a task of the
[actions and caches spec](../specs/actions-and-caches.md) (§4) will make
true; until then, the row says what removes it today.

## GitHub

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| Build caches | Actions cache | the setup action | platform, job, hash | two per platform, job and hash (planned) | GitHub: 365 days unused, or 50 GB; the `clean-caches` job of the release tier deletes the stale ones (`just clean-github-caches`) |
| CodeQL's caches | Actions cache | `codeql-action` | the commit | none | not created (`trap-caching: false`) |
| uv's caches | Actions cache | `setup-uv` | `uv.lock` | one per `uv.lock` | GitHub: 365 days; planned: not created, if no slower |
| Artifacts | the run | the `wheels` job | the run | three a run | 7 days (`retention-days`) |
| Runs and logs | the run | each run | the run | none | GitHub: 90 days |

## The Mac

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| `build/` | the checkout | `uv sync`, `audit-groups` | one folder a Python and a flavour | this Python's two folders and the audit's | `clean-stale` (another Python's), `clean` |
| `engine/build/` | the checkout | `build-engine`, the presets | one folder a preset | one folder a preset | `clean-stale` (14 days unused), `clean` |
| `.venvs/` | the checkout | `test-python-versions`, `audit-groups` | one a Python, one for coverage | one a Python, one for coverage | `clean-stale` (14 days unused), `clean` |
| `.venv/` | the checkout | `uv sync` | none | one | nothing; `uv sync` remakes it |
| ccache | shared, `ccache --get-config cache_dir` | every build | the command | 5 GiB | ccache, at its limit |
| uv's sqlearn wheels | shared, in `uv cache dir` | `uv sync`, one a commit | the commit | none | `clean-stale`, which runs `uv cache clean sqlearn` (what that removes is not yet established) |
| uv's cache, the rest | shared, `uv cache dir`, less the sqlearn wheels | every project | uv's | none | nothing; Tomas runs `uv cache prune` |
| the checks' records | `sqlearn-checks` in git's common directory (`sqlearn-passed` and `sqlearn-validation` sit beside it) | each check | each check's | each keeps its newest few | the checks |

The Mac's table names each store as `stores()` in `validation/_stores.py`
does: its first column is that name.
