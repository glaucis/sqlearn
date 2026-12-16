---
type: adr
tags: [just, task-runner, bazel, build, tooling, justfile, testing]
summary: "ADR choosing just as the single task-runner entry point for formatting, checks, tests and docs, amended over time as the build moved from CMake to Bazel and the verify tiers were redefined."
mdindex: [type=0fc814, tags=878440, summary=a28cb2, related=a5fa23, qmd=88b4b6]
related: [docs/specs/archived/native-engine-phase-1.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/architecture/testing.md, docs/specs/archived/foundation.md, docs/plans/archived/2026-12-03-bazel.md]
qmd: {metadata: {type: adr, tags: [just, task-runner, bazel, build, tooling, justfile, testing], archived: false}}
---
# 0008: just as the task runner

Status: accepted (decided 2026-10-01 in the earlier attempt; carried over
2026-11-03). Amended by the
[Phase 1 spec](../specs/archived/native-engine-phase-1.md) (2026-11-21): `just`
stays the one entry point for the C++ too, and CMake, with Ninja, ccache and
presets, builds it under `just` (§3.2); `just done` runs each check on what
changed when work is done, and `just verify` runs everything in full, the
release tier (§3.1). Amended by
[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md) (2026-12-03):
Bazel replaces CMake under `just` at the cut-over, and `verify` runs only on
Tomas's word (below).
Amended at part 7 of the move to Bazel (2026-12-07): `just` runs Bazel, its
grammar kept (`just <task> <where> <what ...> [fast | deep | sweep]`); CMake
no longer builds sqlearn's own C++; `just verify local` is the by-change tier
and `just verify local deep` the full one. The earlier "only on Tomas's word"
now means `just verify local deep`; `just verify local` runs when work is
done. When each runs is the table "When each tier runs" of
[the testing page](../architecture/testing.md).

## Context

Formatting, checks, tests and the docs build each run several tools. People
and agents need one name for each job, the same on every machine.

## Decision

A `justfile` at the root holds every recipe. Recipes are small, one tool each,
and composites stack them: `check` on every commit, `verify` at every review,
merge and release. Recipes are added as the work needs them. The starting set
is in [specs/foundation.md](../specs/archived/foundation.md).

## Consequences

- Instructions and agents run `just <recipe>`, not the tools directly.
- What runs on every commit changes in the `justfile`, never in the git hook.

## Amended, 2026-12-03

[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md) moves the build and
the checks to Bazel, and `just` stays the one way in: at the cut-over (part 7 of
[the plan](../plans/archived/2026-12-03-bazel.md)) each recipe becomes a short
call of Bazel, and CMake no longer builds sqlearn's own C++. The checks run in
two tiers: by change at every commit, and in full only on Tomas's word. So
`verify` no longer runs at every review, merge and release by itself: an agent
asks for it. (Since part 7 that word is for `just verify local deep`;
`just verify local`, the by-change tier, runs when work is done.) Until the
cut-over the recipes run unchanged. One name for each job, and what a commit
runs changed in the justfile and never in the hook, still hold.
