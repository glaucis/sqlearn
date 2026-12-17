---
type: task
tags: [native-engine, phase4, steps, compositor, planner, cpp, nanobind, duckdb]
summary: "Index plan for G3 of the native engine's Phase 4: the step contract, the compositor on DuckDB's trees, the planner, steps usable alone with learned values under .learned, the API's naming rules, and scale.standard, impute and encode.onehot, in four parts."
related: [docs/specs/native-engine-g3-steps.md, docs/plans/2026-12-17-native-engine-g3-part-1.md, docs/architecture/engine-inventory.md, engine/src/expr/tree.hpp, engine/src/bindings/inputs.hpp, engine/src/bindings/session.hpp, tests/public_api.txt, engine/bazel/skipped_on_windows.txt, docs/agents/background-work.md, GLOSSARY.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, compositor, planner, cpp, nanobind, duckdb], archived: false}}
mdindex: [qmd=685587]
---
# Native engine, G3: steps, the compositor and the planner — index plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** G3's six old modules rebuilt in C++ with thin bindings: a step
works alone (`learn`, `apply`, `.learned`), a user's step is written with
`to_learn` and `to_apply`, the compositor builds DuckDB's own statement trees,
the planner counts runs and passes, and `sq.scale.standard`, `sq.impute` and
`sq.encode.onehot` are validated alone and as one chain against scikit-learn.

**Architecture:** As G1 and G2 drew it. Two new DuckDB-linked libraries
beside `engine/src/expr`: `engine/src/step` (the C++ contract: what a step
learns and applies, the learned values, the placeholders) and
`engine/src/compose` (the compositor and, from Part 3, the planner: chains of
steps into DuckDB's `SelectStatement` trees, run on a `duckdb::Connection`).
sqlearn's built-in steps are C++ classes implementing the contract, in
`engine/src/steps`. The bindings (`engine/src/bindings`) hold what touches
Python: `sq.Step` and a user's Python step behind the C++ contract, the
`Learned` object, `learn`/`apply` on the session's connection, the output
kinds. Python files hold docstrings and groups only (`src/sqlearn/_steps.py`,
`src/sqlearn/out.py`).

**Tech Stack:** C++23 (ADR 0097), DuckDB 2.0's and duckdb-python's C++
(pinned submodules), nanobind, Catch2 and RapidCheck, pytest, Bazel under
`just`; scikit-learn in the validation runners only.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../specs/native-engine-g3-steps.md)

## The parts

- [x] **Part 1, the contract and a static step alone** (Tasks 1 to 8):
  [2026-12-17-native-engine-g3-part-1.md](2026-12-17-native-engine-g3-part-1.md):
  ADR 0102, the rules page and its check; the C++ contract; the compositor's
  trees for a chain of static steps, the standard deviation's two passes, the
  constants that read back; `sq.Step`, `.learned`, `learn` and `apply`, the
  guard; the output kinds and `sq.out`; `sq.scale.standard` and its validation.
- [ ] **Part 2, quantiles, modes and levels** (Tasks 1 to 7):
  [2026-12-17-native-engine-g3-part-2.md](2026-12-17-native-engine-g3-part-2.md):
  the one sort, the mode, nested aggregates in levels; the scaler's
  `center`, `spread` and `feature_range`; `sq.impute` without the indicator,
  and its validation.
- [ ] **Part 3, dynamic steps and the planner** (spec §6 item 3): inspection
  of undeclared steps, the column graph, runs and passes with their reasons,
  `keeps_inputs`, `copies_inputs`, `creates`; `sq.encode.onehot`, impute's
  indicator; the private chain runner; the whole chain's validation. Its plan
  is written when Part 2 is merged.
- [ ] **Part 4, the diagnosis and the close** (spec §6 item 4): the failing
  step located and reported, out-of-memory messages; ADR 0103, the glossary,
  the inventory, the old Python deleted, the spec archived. Its plan is written
  when Part 3 is merged.

Each part on its own branch from `main` (`g3-part-1` and so on), merged into
`main` when its tasks are done and reviewed, `main` green between parts
(spec §6). Each later part's plan is written when the part before it is
merged, so it starts from the code as built (the agent's call: Parts 2 to 4
depend on interfaces Part 1 may still change in review).

Calls of the plan's, against the spec's letter, for Tomas to overrule:

- **The input's key is not computed**: `learn` reads its input through G2's
  `read` with a new `keyed=False`, so no content hash is taken (spec §2: G3
  computes no data key). G5 reads with the key.
- **`sq.scale` is a group with `standard` alone in G3**: the general form
  `sq.scale(method=...)` and the other methods are G6's (spec §2). The
  public-API record gains group methods (`sqlearn.scale.standard(...)`),
  which it did not list before, so the rules' check sees them.
- **Windows runs the new libraries' code through the Python tests only**, as
  G1's `expr` and G2's `session`: no DuckDB-linked C++ test program is built on
  Windows.

## Carried to later parts (from Part 1's reviews)

- **Part 2:** the read-back type table widened to every type a mode can
  learn (TIMETZ, TIMESTAMP_S and _MS, TIME_NS, BIT, BIGNUM, UNION, deep
  nesting, its cost linear); the aggregate lookup catching only DuckDB's
  "not found", not every `duckdb::Exception`; a test of the target-statistics
  marker's refusal; an `after_learn` order test that can fail; a near-constant
  column for the scaler's rounding bound (with `center`, `spread`,
  `feature_range`); a test of the unkeyed read's warning for an edited
  database file's table; a test of the validation runner's rules.
- **Part 3:** one set of stages shared by `place` and `plan` (a step's
  `to_learn` and `to_apply` run twice per learn today); a lambda body's
  column references pointed at the stage (case); the learn stage's plain
  aggregates folded into the first pass (three reads today for a scaler);
  a file output binding its query once; the guard checking every class in
  the MRO, not `vars(cls)` alone.
- **Part 4:** `.learned` read before `learn` worded for `.learned`; the
  learned table padded by code points; a `COPY` failing at run time given
  its own `Fix:`; `default_name` not building a C++ step each call; the
  duplications (`value_slot`, `has_values`, "please report" three times);
  `keep` refused unless a bool; `default_name`'s surrogate branch tested;
  public signatures naming `sqlearn._steps` and `sqlearn._native`; the
  missing-column check against DuckDB's case rule; whether `infinite`
  belongs in `.learned` (Tomas's call); ADR 0103's departures: the old
  messages in the what/Why/Fix form (no rows, all missing, infinity),
  `suffix` without `keep` and an empty `suffix` refused, #119 until fixed,
  the scaler's bound overflowing near 1e200 as scikit-learn's does.

## Global Constraints

- C++23 (ADR 0097). Flags only in `engine/bazel/flags.bzl`.
- The safety rules (ADR 0065): RAII, no raw `new`/`delete`, warnings as
  errors, clang-tidy, sanitizers, no crash reaching the user; every binding
  body inside `sq::bindings::guarded` (`engine/src/bindings/guard.hpp`).
- **The names** (spec §4.1, §4.2): `learn`, `apply` are the actions on data;
  `learned` the values; `to_learn(self, x)` and `to_apply(self, x, learned)`
  inside a user's step; `after_learn(self, learned)` the hook; a subclass of
  `sq.Step` defining `learn` or `apply` refused when the class is made. No
  public name ends or starts with `_`.
- **No SQL text is joined or searched** (spec §3): expressions, stages and
  markers are DuckDB's trees, walked with an explicit stack (ADR 0098). The
  apply query is printed once, by DuckDB's own `ToString`, for duckdb-python's
  `sql`. A relation the user passes is read from its `sql_query()` text,
  parsed once by DuckDB's parser.
- **A run is one statement**; `apply` is lazy; no copy of the data between
  steps (ADR 0074).
- **A learned value is an expression inside `to_apply`**, a Python value
  outside; refusals of learned values happen at `learn` (spec §4.2).
- **A step that learns nothing applies without `learn`** (spec §4.1).
- A user's mistake raises `SqlearnError` through `sq::core::UserError`, a
  step's through `sq::core::StepError`; every message of the old Python keeps
  its text where the case still exists, with `Why:` and `Fix:`. Warnings
  through `sq::bindings::warn`.
- No Python-holding value dropped while holding a C++ lock a thread holding the
  GIL may wait for; the GIL released while DuckDB runs a query (spec §8).
- Behaviour inside the library tested in C++; behaviour seen through `sq.` in
  Python (ADR 0070); private seams (`sqlearn._native`) where no public call
  exists. Tests named in `GLOSSARY.md` terms.
- The old Python is read, never run or imported (ADR 0073); each old piece
  deleted in the task that replaces it.
- Public names recorded in `tests/public_api.txt` in the commit that adds them.
- A test a place skips joins `engine/bazel/skipped_on_windows.txt` (and
  Linux's list) in the same commit, every section that runs it. Tests sized
  from their slowest place, with room.
- No limit of sqlearn's own (ADR 0098); no benchmark without Tomas's go-ahead
  (ADR 0072). Never `--no-verify`, never `git stash`. Background work ends with
  its task (`docs/agents/background-work.md`, in every brief). British English
  in prose, American spelling in identifiers.
- At each commit: `just fmt local all`, the tests of what it touches
  (`just test local engine`, `just test local python`), every failure named.
  At the end of each part: `just check local all`, `just validate local
  preprocessing`, `just verify local`, `just loop`.

## Review Focus

- **A column name with a quote, a space, mixed case or a reserved word**
  (`a"b`, `my col`, `Age` beside `age`, `order`) through `learn` and `apply`:
  each reaches DuckDB unchanged and comes back under its own name. Owned by
  Part 1, Task 3.
- **Data to apply whose columns differ from the data learned**: extra columns
  pass through untouched in their order; columns in another order keep the
  input's order; a learned column missing is refused, naming it. Owned by
  Part 1, Task 5.
- **Learning from another step's `apply`** (`scaler.learn(imputer.apply(t))`):
  one query, no copy, and the same values as learning the same rows from a
  table. Owned by Part 1, Task 5 (with a step that learns nothing) and Part 2.
- **A float column with NaN, NULL and -0.0, and a column of only NULL**: NaN
  and NULL left out of learning, NULL kept as NULL by `apply`, the all-missing
  column refused at `learn`. Owned by Part 1, Task 7.
- **An empty input** (no rows): `learn` refused with the old "learned from no
  rows" message, not a NULL learned. Owned by Part 1, Task 3.
