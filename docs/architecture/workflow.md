---
type: architecture
tags: [workflow, specs, plans, adr, documentation, superpowers, branching, archiving]
summary: "Describes how work flows from spec to plan to branch to merge to clean, where each kind of document lives, the archiving rules, and the agents and skills that do the work."
mdindex: [type=4ca303, tags=792b52, summary=6756a4, related=bae67a, qmd=caebc2]
related: [docs/architecture/overview.md, docs/architecture/testing.md, docs/adr/0105-the-clean-after-a-merge.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0094-a-recorded-pass-lets-the-hooks-skip.md, docs/adr/index.md, docs/agents/issue-tracker.md, docs/agents/domain.md, docs/questions/agents-and-skills.md]
qmd: {metadata: {type: architecture, tags: [workflow, specs, plans, adr, documentation, superpowers, branching, archiving], archived: false}}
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
5. **Clean.** On his word, once the merge passed `just loop` on the three
   machines: `just clean merged` empties Bazel's disk caches and gives the
   machines' space back, `main`'s build kept
   ([ADR 0105](../adr/0105-the-clean-after-a-merge.md)).

Small work outside a plan runs on `main`, done by one agent.

What runs at each point, a commit, a push, a merge, the end of work, a full run
and a release, is [testing](testing.md)'s table "When each tier runs": two tiers
([ADR 0090](../adr/0090-the-build-and-the-checks-move-to-bazel.md)), by change
at every commit and in full only on Tomas's word, both run by Bazel, whose
caches are the only memory of results; the hooks' record of passed trees aside
([ADR 0094](../adr/0094-a-recorded-pass-lets-the-hooks-skip.md)), which no
command reads to skip a test.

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
