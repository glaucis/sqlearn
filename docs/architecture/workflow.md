---
type: architecture
tags: [workflow, process, docs-layout, checks, release, agents]
summary: "Describes how work flows from spec to merge, where each document kind lives, the check tiers per change, archiving rules, and the agents and skills used."
mdindex: [type=4ca303, tags=940949, summary=4014ce, related=b142bb]
related: [docs/architecture/overview.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/2026-12-03-bazel.md, docs/specs/archived/github-actions.md, docs/architecture/testing.md, docs/agents/issue-tracker.md, docs/agents/domain.md, docs/adr/index.md]
---
# How work runs

How a part of [the overview](overview.md) goes from idea to merged code, where
each kind of document goes, and which agents and skills do the work.

> **Until the cut-over to Bazel.** What this page says of the checks holds
> until the move to Bazel cuts over
> ([ADR 0090](../adr/0090-the-build-and-the-checks-move-to-bazel.md), part 7 of
> [the plan](../plans/2026-12-03-bazel.md)), and is rewritten then.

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

What runs at each point (two tiers, ADR 0090: by change at every commit, and in
full only on Tomas's word):

| When | Recipe |
|---|---|
| A commit | the pre-commit hook: `just pre-commit` over the files committed; and the tests of what the commit touches: `just test local engine` for the C++, `just test local sql` for the extension, `just test local python` for the Python and the tooling, the Bazel targets of a Bazel file. A docs-only commit needs the hook alone |
| A push | none: a push runs no suite |
| A merge to `main` | the pre-merge-commit hook runs what the pre-commit hook runs; `just verify local` on `main` runs nothing for a tree that passed |
| Work is done | `just check local all` and every test type the work touches, each command that ran and passed named |
| A full run, on Tomas's word | `just verify local`: the lockfile (first: a stale lock exits at once, even for a passed tree), then every type of `check`, `test`, `validate` and `build`, each on what changed, then the tree is remembered. Asked for, with its cost, before a group or a phase merges, before a release, and after a change to flags, toolchains or tools |
| A release | `just verify local deep` on this Mac, on Tomas's word: the same, nothing skipped and every Python, by hand before `1.0.0`. `release.yml`, started by hand on a `vX.Y.0` tag: everything verified everywhere at sweep, its wheels compiled from source alone, and CodeQL; then the wheels and their maps on a GitHub Release. The pieces are [the actions' spec](../specs/archived/github-actions.md)'s; on each push the checks that need no build run by themselves (`checks.yml`), and `just verify everywhere` starts the rest |

`just verify local` remembers each tree that passed in `sqlearn-passed`, in the
git common directory (the 50 newest, shared by worktrees), with the place it
passed in (Python, platform, machine, tools): in a new place it runs again. Only
a committed tree counts, the checks' own outputs aside, so a fast-forward or a
`--no-ff` merge of a passed tree runs nothing. Each check runs only on what
changed since it passed, and `just verify local` runs every one even when one
fails: [testing](testing.md), "How each check finds what changed".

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
`archived/` folder beside it. A plan moves to `docs/plans/archived/` in the last
commit of the work it plans; a spec to `docs/specs/archived/` when what it
describes is built or replaced; a question to `docs/questions/archived/` when it
is answered, its answer moved into the right doc; an ADR to `docs/adr/archived/`
when it is superseded or its subject is gone, with its status line saying why
and its entry under "Archived" in [the index](../adr/index.md). ADR numbers and
file names never change, and several ADRs on one subject are consolidated by a
new ADR that supersedes them, never by renumbering. An archived file is not
edited, except its status line and any link a move broke;
`just check local links` checks that every link and `related:` path still names
a file.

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
