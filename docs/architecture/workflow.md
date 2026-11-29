---
type: architecture
tags: [workflow, process, documentation, agents, skills, release]
summary: "Describes how work flows from spec to merge, the checks run at each stage, where each document kind lives, and the agents and skills used."
mdindex: [type=4ca303, tags=0d54e7, summary=4dde3d, related=c25794]
related: [docs/architecture/overview.md, docs/architecture/testing.md, docs/agents/issue-tracker.md, docs/agents/domain.md, GLOSSARY.md, docs/adr/index.md, docs/questions/agents-and-skills.md, docs/agents/]
---
# How work runs

How a part of [the overview](overview.md) goes from idea to merged code, where
each kind of document goes, and which agents and skills do the work.

## From idea to merge

1. **Spec.** Every part becomes a spec through `superpowers:brainstorming`,
   saved in `docs/specs/`. Tomas approves it.
2. **Plan.** The spec becomes a plan through `superpowers:writing-plans`,
   saved in `docs/plans/`.
3. **Branch.** The plan runs on its own branch, in a worktree
   (`superpowers:using-git-worktrees`), through
   `superpowers:subagent-driven-development`: an implementer and a reviewer
   per task, then a final review.
4. **Merge.** Tomas approves the merge
   (`superpowers:finishing-a-development-branch`).

Small work outside a plan runs on `main`, done by one agent.

What runs at each point:

| When | Recipe |
|---|---|
| A commit | the pre-commit hook: `just pre-commit` over the files committed |
| A push | none: a push runs no suite |
| A merge to `main` | the pre-merge-commit hook runs what the pre-commit hook runs; `just done` on `main` runs nothing for a tree that passed |
| Work is done | `just done`: `check-lockfile` (first: a stale lock exits at once, even for a passed tree), `check-no-devdata`, then each check on what changed (`format`, `lint`, `links`, `docstrings`, `types`, `tidy`, `test`, `sql`, `validate`, `docs`), then the tree is remembered |
| A release | `just verify` on this Mac: the same two, each check with `just full` (`validate` as `validate-all`), `audit-groups`, `check-licences` and `test-python-versions` (`verify-checks`: the C++ groups' tests for `test`, and the Python tests once, on 3.12 with coverage, then on the other versions), then the C++ tools in full (`sanitize`, `leaks-engine`, `fuzz 60`, `coverage-engine`: `verify-engine`) and `mutate-engine` (`verify-mutate`), by hand before `1.0.0`. The release workflow, `.github/workflows/release-tier.yml`, started by hand from the Actions tab, runs those three parts as macOS jobs, `just verify-linux` on Linux x86_64 and arm64, CodeQL, and builds each platform's wheel and linker map, and ends with a job that deletes the stale Actions caches; given a `vX.Y.0` tag, it attaches them to a GitHub Release |

`just done` remembers each tree that passed in `sqlearn-passed`, in the git
common directory (the 50 newest, shared by worktrees), with the place it passed
in (Python, platform, machine): in a new place it runs again. Only a committed
tree
counts, the checks' own outputs aside, so a fast-forward or a `--no-ff` merge of
a passed tree runs nothing. Each check runs only on what changed since it
passed, and `just done` runs every one even when one fails:
[testing](testing.md), "How each check finds what changed".

## Where things go

| What | Where |
|---|---|
| Decisions that shape the system | `docs/adr/`, one file each, `NNNN-short-title.md` |
| How the system works now | `docs/architecture/` |
| What to build: one spec per part or feature | `docs/specs/` |
| How to build it: implementation plans | `docs/plans/` |
| Open questions | `docs/questions/`; answered, the answer moves to the right doc and the question to `archived/` |
| Bugs, requests and tasks | GitHub Issues on `glaucis/sqlearn` ([docs/agents/issue-tracker.md](../agents/issue-tracker.md)) |
| Domain vocabulary | `GLOSSARY.md` at the root, created when the first term is settled ([docs/agents/domain.md](../agents/domain.md)) |

What is done is archived, never deleted: it moves with `git mv` to an
`archived/` folder beside it. A plan moves to `docs/plans/archived/` in the
last commit of the work it plans; a spec to `docs/specs/archived/` when what
it describes is built or replaced; a question to `docs/questions/archived/`
when it is answered, its answer moved into the right doc; an ADR to
`docs/adr/archived/` when it is superseded or its subject is gone, with its
status line saying why and its entry under "Archived" in
[the index](../adr/index.md). ADR numbers and file names never change, and
several ADRs on one subject are consolidated by a new ADR that supersedes
them, never by renumbering. An archived file is not edited, except its status
line and any link a move broke; `just links` checks that every link and
`related:` path still names a file.

The superpowers skills default to `docs/superpowers/specs/` and
`docs/superpowers/plans/`. In this repository they use `docs/specs/` and
`docs/plans/` instead.

## Agents and skills

What exists today, installed for the user rather than in this repository:

- **Method:** the superpowers skills (brainstorming, writing-plans,
  subagent-driven-development, test-driven-development,
  systematic-debugging, code review, verification-before-completion).
- **Planning and tickets:** the Matt Pocock skills (`/to-spec`, `/to-tickets`,
  `/triage`, `/grill-with-docs`, `/domain-modeling`), configured in
  [`docs/agents/`](../agents/).
- **Commits:** the `commit-message` skill, with the rules in `CLAUDE.md`.
- **DuckDB:** the `duckdb-skills` (query, read files, search the DuckDB docs).
- **Finding things:** CodeGraph for code, the docs index (`qmd`) for docs.
- **Agent types:** the built-in general-purpose, Explore and Plan agents.

The rule for adding more (proposed): an agent is created when a kind of work
recurs and needs its own rules; a skill when a method has to be written down to
be repeated. Agents and skills that belong to sqlearn are committed under
`.claude/`. The candidates are listed in
[questions/agents-and-skills.md](../questions/agents-and-skills.md).
