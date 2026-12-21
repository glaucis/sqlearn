---
type: guide
tags: [workflow, collaboration, agents, process, handoff, adr, documentation]
summary: "Guide describing how AI agents should work with Tomas on sqlearn: explain design questions with concrete examples, track state in HANDOFF.md and issues, work on one branch with one writer, ask before moving past what was approved, and keep everything in repo files."
related: [HANDOFF.md, CLAUDE.md, docs/adr/index.md, tools/fetch.sh]
mdindex: [type=83ca68, tags=2f8f98, summary=39ee6c, related=c1c98c, qmd=316cf7]
qmd: {metadata: {type: guide, tags: [workflow, collaboration, agents, process, handoff, adr, documentation], archived: false}}
---
# Working with Tomas

Tomas makes sqlearn's decisions himself. These are the habits that let him do
that, learned over the sessions so far.

## Explain with examples

- When a design question is abstract, lead with a small concrete example: a
  pipeline such as impute, scale, one-hot, the SQL it produces, or the code a
  step writes. Then a short table of the options with what each costs, a
  recommendation, and one plain question.
- Say what the thing is for before the trade-off: who uses it (users, the
  docs, the tests, the applications) and when it matters.
- Use his definitions exactly (static and dynamic steps; learn, apply, train,
  predict). Play his words back unchanged before adding anything, and mark
  your own additions as yours. Twice his terms were muddled by mapping them
  onto earlier attempts' meanings.
- Measure before claiming a cost or a speed-up, and say when a number is an
  estimate or the machine was loaded. Never start a benchmark without his
  go-ahead: his machine runs other projects (ADR 0072).
- Explain as to a child when he asks: a plain analogy, a concrete example,
  then the options with their costs. Say plainly what is built and what is
  only planned; he once believed coverage-based selection was done because
  it was not said.
- Do not anchor on the code that exists: he would rather rewrite than keep
  something for its own sake (ADR 0070). When a rule only protects today's
  code, say so and propose dropping it.

## Keep track in one place

- The current state is `HANDOFF.md`; the work is GitHub issues. Status is not
  scattered over many files: before creating a doc, say which issue or
  handoff item it belongs to, update that in the same commit, and prefer
  extending an existing file.
- One ADR per real decision is fine; ADRs stay flat and numbered, and
  `docs/adr/index.md` groups them by topic.
- Rulings made during a build are put to him with their costs; his answers
  go on the issue and, when they set a rule, into an ADR.

## One branch, one writer

Tomas, 2026-12-17: "no, better all in branch. as worktrees i am afraid might
not work well with bazel... isolation". Work goes on plain branches in the
main checkout, never in git worktrees (the locked LLVM's wrapper and run
path differ per checkout, so a worktree shares no Linux or sanitized
compile, and needs `bash tools/fetch.sh` first). So one agent writes code at
a time, in order; agents that only read (reviewers, research) may overlap.
A plan's tasks are written to run one after another.

## A yes covers what was asked

Tomas, 2026-12-21, after G4 Part 2 was started when he had answered only a
question about merging Part 1: "Did I ask for that?". A yes to a merge is a yes
to the merge alone: not to the next part, its plan or a push. The rule that an
approved design is carried out without asking again holds inside a part; at the
end of each part (a merge, a push, a new plan), stop and ask. Say what comes
next, then wait.

## Everything in files, nothing in memory

Nothing is kept in an agent's private memory. What a later session needs is
written into the repository: rules in `CLAUDE.md` and the ADRs, the state of
work in `HANDOFF.md`, decisions on the issues, habits on this page. Web
sessions and other contributors see only the repository.
