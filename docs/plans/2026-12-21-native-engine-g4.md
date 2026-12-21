---
type: task
tags: [native-engine, phase4, hand-over, models, feed, streaming, cpp, nanobind, duckdb]
summary: "Index plan for G4 of the native engine's Phase 4: the trial of batches without pyarrow, sq.Model and the numpy matrix, the other forms and predicting, training in pieces, in three parts."
related: [docs/specs/native-engine-g4-hand-overs.md, docs/plans/2026-12-21-native-engine-g4-part-1.md, docs/architecture/engine-inventory.md, engine/src/session/session.hpp, engine/src/bindings/session.hpp, docs/agents/background-work.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, hand-over, models, feed, streaming, cpp, nanobind, duckdb], archived: false}}
mdindex: [qmd=0d9c83]
---
# Native engine, G4: the hand-overs — index plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** The old `_model.py` and `_feed.py` rebuilt in C++ with thin bindings:
prepared rows reach an outside model in the form it takes, predictions come back
into DuckDB in batches, and sqlearn requires no package.

**Architecture:** One new DuckDB-linked library, `engine/src/feed` (`sq::feed`):
the numpy matrix, the batches and the predictions table, each on a
`duckdb::Connection`, no Python in it. `engine/src/bindings/feed.cpp` holds what
touches Python: the arrays, the frames, the model's calls. `sq.Model` is a
docstring class in `src/sqlearn/_model.py` over checks in C++.

**Tech Stack:** C++23, DuckDB 2.0's and duckdb-python's C++ (pinned submodules),
nanobind, Catch2 and RapidCheck, pytest and Hypothesis, Bazel under `just`;
scikit-learn in tests and validation only.

**Spec:**
[docs/specs/native-engine-g4-hand-overs.md](../specs/native-engine-g4-hand-overs.md)

## The parts

- [x] **Part 1, the trial, the matrix and `sq.Model`** (7 tasks):
  [2026-12-21-native-engine-g4-part-1.md](2026-12-21-native-engine-g4-part-1.md).
- [x] **Part 2, the other forms and predicting** (spec §4.3, §4.4, §4.7; 6
  tasks),
  [2026-12-21-native-engine-g4-part-2.md](2026-12-21-native-engine-g4-part-2.md):
  pandas, Polars and Arrow with their categories; the batches; the predictions
  table and the lazy relation over it; what a model returns; the model's code
  running inside a read.
- [ ] **Part 3, training in pieces and the close** (spec §4.5, §4.8, §5): the
  stream; the larger-than-memory test; the validation area `models`; ADR 0104
  finished, the glossary, the inventory, the old Python deleted, the spec and
  the plans archived.

Each later part's plan is written when the part before it is built, from the
code as it is. The work goes on the branch `g4-hand-overs`; merging and pushing
wait on Tomas's word.

## Global Constraints

- C++23 (ADR 0097). Flags only in `engine/bazel/flags.bzl`.
- The safety rules (ADR 0065): RAII, no raw `new` or `delete`, warnings as
  errors, clang-tidy, sanitizers, no crash reaching the user; every binding body
  inside `sq::bindings::guarded` (`engine/src/bindings/guard.hpp`).
- Features are float64, row-major; the values are DuckDB's
  `CAST(column AS DOUBLE)`, bit for bit; NULL is NaN (spec §4.2).
- No library code imports numpy, pandas, Polars or pyarrow except for a form the
  user asked for (spec §4.6). No `train` or `predict` is public (spec §2).
- Errors are `sq::core::UserError` (what, `Why:`, `Fix:`); a model's own
  exception passes unchanged (spec §4.7).
- No Python-holding value is dropped while holding a C++ lock a thread holding
  the GIL may wait for; the GIL is released while DuckDB runs.
- The bindings call only DuckDB core, header-inline members of duckdb-python,
  `ConnectionLockGuard`, `DuckDBPySeam::RegisterSource`, what the trial proves
  links under MSVC, and Python-level calls through nanobind
  (`docs/agents/traps.md`).
- Behaviour inside the library is tested in C++, behaviour seen through Python
  in Python (ADR 0070), test names in `GLOSSARY.md` terms, each test watched
  failing first. `old_python/` is read, never run or imported (ADR 0073).
- A new public name joins `tests/public_api.txt` in its commit; a target a place
  skips joins that place's skip lists in the same commit, a new C++ unit's
  include check `skipped_on_linux.txt` under `[change]` and `[dev]`, with
  `test__bazel_runs`' count.
- British English in prose, American spelling in identifiers. No AI attribution
  anywhere.
- No benchmark (ADR 0072). No `git stash`, no worktree, no push. One writer at a
  time. Background work ends with its task (`docs/agents/background-work.md`).
- At each commit: the hook and the tests of what it touches (`CLAUDE.md`,
  "Checks").
