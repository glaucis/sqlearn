---
type: adr
tags: [bazel, build-system, testing, ci, cmake, verification, tooling]
summary: "Accepted decision to move the build and all checks from CMake and custom tooling to Bazel, splitting checks into a by-change tier at every commit and a full tier run only on request, to cut a 17-minute verify loop."
related: [docs/adr/archived/0080-the-engine-stays-on-cmake-for-now.md, docs/specs/archived/bazel.md, docs/architecture/testing.md, docs/adr/0093-duckdb-is-built-by-bazel.md, docs/questions/archived/before-phase-4.md]
mdindex: [type=0fc814, tags=f07937, summary=52f98f, related=7e28a6, qmd=919981]
qmd: {metadata: {type: adr, tags: [bazel, build-system, testing, ci, cmake, verification, tooling], archived: false}}
---
# 0090: The build and the checks move to Bazel

Status: accepted (2026-12-03). Decided by Tomas on 2026-12-03. Supersedes
[ADR 0080](archived/0080-the-engine-stays-on-cmake-for-now.md). The design is
[the spec](../specs/archived/bazel.md), the agent's; issue
[#106](https://github.com/glaucis/sqlearn/issues/106).
Amended at part 7 of the move to Bazel (2026-12-07): the cut-over is built;
the consequence "until the cut-over the old commands run" closed that day.
The two tiers run as the table "When each tier runs" of
[the testing page](../architecture/testing.md) says, its one wording.
Amended by [ADR 0093](0093-duckdb-is-built-by-bazel.md) (2026-12-12): DuckDB,
which this record left a CMake build that Bazel starts, is built by Bazel's own
rules.

## Context

ADR 0080 kept the engine on CMake with a selection of sqlearn's own, and named
three signs to look again. On 2026-12-03 two of them held: Phase 4 was about
to start, and the selection's own code had become a burden. Until then the
criterion had been accuracy and not speed. That day the waiting became one
too, in Tomas's words: "I am so tired of all the time waiting".

Measured the same day
([the question](../questions/archived/before-phase-4.md)): after three changed
lines of one C++ test, `just verify local` took 17.4 minutes. The C++ tests
took 9 s; the release proofs 47 %; the Python tests, run twice, 43 %, and 2,032
of those 2,209 test the tooling; seven pieces saying "unchanged" 8 %. The rule
before each commit cost 5.6 to 6.7 minutes after an engine edit.

Three ways were put to him: the tiers on today's tools with Bazel parked (A);
the tiers first, then a proof of Bazel on the parts nobody had tried, the
whole move only if it passed (B, the agent's recommendation); everything to
Bazel now (C).

## Decision

- **The build and the checks move to Bazel now**, before Phase 3b and Phase 4
  (Tomas: "C"; "i suggest lets move it all to bazel... i had enough of all of
  this... bazel will be beneficial in long term").
- **The checks run in two tiers** (Tomas: "all I want all is just based on
  changes to maximum. Why we have to check or test and etc same over and over
  again"; "all full runs we would do only when it is requested by me"):
  - **by change**, at every commit: everything the change touches, and
    nothing that passed on the same inputs;
  - **full**, only on his word: everything, the release proofs included
    (every sanitizer, the leak check, fuzzing, mutation, coverage, the wheel).
- This replaces the agreement of 2026-11-30 that `verify` always means
  everything (the justfile spec's §7 and §7.1).

The agent's calls, written in the spec and open to his correction: the parts
nobody tried go first, each with a pass mark, and a missed mark is brought to
him at once; DuckDB stays a CMake build that Bazel starts; `just` stays the
one way in (ADR 0008); the tools stay locked by pixi, Bazel among them (ADR
0084); `main` stays green, the CMake build deleted in the part that cuts over.

## Consequences

- No library work until the move is done: an estimate of three to five weeks,
  not measured.
- The selection of our own goes (about 4,900 lines of `validation/` and 4,800
  of its tests), and about 3,300 lines of tests are rewritten for Bazel. Of
  `validation/` and `tests/` together (39,879 lines) about a quarter is
  deleted and 8 % rewritten; the tooling does not go.
- A data race, a leak, a surviving mutant or coverage under the floor is
  found at the next full run, not at the commit that brought it.
- "By change" has limits the spec names: every Python test that imports
  sqlearn depends on the one binary; a test that reads a file it does not
  declare is not rerun when that file changes.
- Until the cut-over the old commands run, under a lighter rule: at a commit,
  the hook and the tests of what the commit touches; `just verify local`, which
  still holds the release proofs, on his word.
- Bazel's stores (its output base, its disk cache) get an owner, a bound and
  a cleaner (ADR 0082).

## What would change the answer

A pass mark of the spec's first parts missed with no way round it: DuckDB's
step rebuilding at each small change, our flags not the only ones on our code,
or a daily loop slower than today's. Each is brought to Tomas when it is found.
