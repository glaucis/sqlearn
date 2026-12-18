---
type: task
tags: [native-engine, phase4, steps, diagnosis, errors, out-of-memory, adr, glossary, cpp, implementation-plan]
summary: "Part 4 implementation plan for native engine G3: the failing step located and reported, a built-in step's failure as an internal error, the out-of-memory messages, the refusals made consistent, the tests and small code Part 3's reviews left, ADR 0103 with the amended ADRs and the glossary, and G3's close."
related: [docs/plans/2026-12-17-native-engine-g3.md, docs/plans/2026-12-17-native-engine-g3-part-3.md, docs/specs/native-engine-g3-steps.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0078-how-aggregates-learn.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, diagnosis, errors, out-of-memory, adr, glossary, cpp, implementation-plan], archived: false}}
mdindex: [qmd=dc5d23]
---
# Native engine, G3, Part 4: the diagnosis and the close — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a run fails, the user is told which step failed, what, why
and how to fix it; a built-in step's failure is an `InternalError` with what
reproduces it; running out of memory while learning gives ADR 0078's
message. The refusals agree with one another, the tests and small code Part
3's reviews left are done, ADR 0103 records G3's decisions, and G3 closes:
its old Python deleted, its spec and plans archived.

**Architecture:** As Parts 1 to 3 built it ([index
plan](2026-12-17-native-engine-g3.md)). Part 3's Task 6 built the smallest
diagnosis its three messages needed (in `engine/src/bindings/steps.cpp`:
`applied_with`, `bind_every`, `refuse_declared_static`, the missing column
from DuckDB's error details). This part extends that diagnosis to every
failure spec §4.4.1 names, on the same path: the normal path does only what
it must; after a failure, the step is located from DuckDB's error and the
stage names, or from the step whose method raised while building. Port the
meaning of the old `_diagnose.py`, never its text searches.

**Tech Stack:** C++23, DuckDB 2.0's C++, nanobind, Catch2, RapidCheck,
pytest, Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../specs/native-engine-g3-steps.md)
(§4.4.1 the diagnosis, §5 records, §6 item 4); ADRs 0075 (the diagnosis of a
user's step), 0078 (out of memory), 0074, 0102.

**How it runs:** on a plain branch `g3-part-4` from `main` in the main
checkout, never a git worktree; one writing agent at a time, the tasks in
order; reviewers may overlap (`docs/agents/working-with-tomas.md`, "One
branch, one writer"). The merge and the push on Tomas's word.

## Global Constraints

The index plan's, all of them. Its "Carried to later parts", Part 4 (from
Parts 1 to 3), each owned by a task below.

## Review Focus

- **A user's step failing at every point a run reaches it** (`to_learn`
  raising, `to_apply` raising, `to_apply` returning SQL DuckDB refuses, its
  learn stage failing at run time, its apply failing at run time, a column
  missing): the message names the step, its position and the run, with
  `Why:` and `Fix:`; never DuckDB's bare error; never a `Fix:` that does not
  match the cause. Owned by Task 1.
- **A built-in step failing** (a forced internal fault): an `InternalError`
  with the version and what reproduces it, never a `StepError` blaming the
  user. Owned by Task 2.
- **Out of memory while learning a median, and while learning plain
  aggregates**: the median blamed and `approx=True` offered only in the
  first case. Owned by Task 3.
- **An interrupt during any diagnosis**: it reaches the user, the diagnosis
  abandoned. Owned by Tasks 1 to 3.

---

### Task 1: The failing user's step located and reported

**Files:**
- Modify: `engine/src/bindings/steps.cpp` (the diagnosis; a new
  `engine/src/bindings/diagnose.cpp` if it grows, so `steps.cpp` does not
  grow back past its Part 3 size), `engine/src/compose/plan.cpp`
  (`unless_refused`), `learn.cpp`, `apply.cpp`
- Modify: `tests/library/test_step.py`, `tests/library/test_chain.py`,
  `engine/tests/compose/test_runs.cpp`

From spec §4.4.1 and the index plan's carried list (Part 3: "The diagnosis
Part 3 began", "Errors and refusals").

- [ ] **Step 1: Write the failing tests**, one per failure point of the
  Review Focus, each asserting the exact message (what, `Why:`, `Fix:`), the
  step's name and position: `test_a_step_whose_to_learn_raises_is_named`,
  `test_a_step_whose_learn_fails_at_run_time_is_named`,
  `test_a_step_whose_apply_fails_at_run_time_is_named`,
  `test_a_declared_static_step_is_reinspected_to_name_the_value`; C++
  `"an undeclared step's own error is reported at the run it happens"` (no
  longer one run later); `"unless_refused lets an internal error through"`.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement**: the stage names map a DuckDB error back to its
  step and run; a step's own error raised where it happens, not swallowed by
  `unless_refused` (which keeps only the inspection's refusals); the old
  message's `to_apply()` with its parentheses; the "last name read" blame
  kept (the old Python's).
- [ ] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python` → PASS.
- [ ] **Step 5: Commit** `feat: the failing step named, with why and fix
  (#82)`.

### Task 2: A built-in step's failure

**Files:**
- Modify: the diagnosis (Task 1's), `engine/src/core` (`InternalError`'s
  reproduction), `engine/src/bindings` (the version read from the bindings)

- [ ] **Step 1: Write the failing tests**: a built-in step forced to fail
  (a test-only fault seam, or a C++ test step marked built-in) gives an
  `InternalError` naming the version, the step, and what reproduces it (its
  call and the input's schema, never the data); never a `StepError`.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `just test local engine`, `just test local python` →
  PASS.
- [ ] **Step 5: Commit** `feat: a built-in step's failure as an internal
  error (#82)`.

### Task 3: Out of memory while learning

**Files:**
- Modify: the diagnosis; `engine/src/compose/sort.cpp` (marks a sort
  learning in a query)
- Delete: `old_python/src/sqlearn/_diagnose.py` (ADR 0073)

- [ ] **Step 1: Write the failing tests**: under a small `memory_limit`
  (sized so it fails fast on GitHub's slowest runner and needs little
  memory), a median learning out of memory gives ADR 0078's message (the
  median blamed, `approx=True` offered, the memory and thread fixes, the
  Parquet row-group hint for a Parquet input); plain aggregates out of
  memory give the message without the median's lines.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement**, the old texts kept (the old `_diagnose.py`,
  read only, then deleted).
- [ ] **Step 4: Run** `just test local engine`, `just test local python` →
  PASS.
- [ ] **Step 5: Commit** `feat: out of memory while learning, explained
  (#82)`.

### Task 4: The refusals made consistent

From the index plan's carried list, Part 4 (Parts 1 to 3).

- [ ] **Step 1: Write the failing tests**: `apply_chain` refuses in
  `learn_chain`'s order (both kinds first); the imputer's `suffix` with
  `keep`, an indicator and no value a `StepError` with its position, as
  `refuse_suffix_without_keep`; `keep` refused unless a bool; `keep` and
  `indicator` accepting `numpy.bool_`; a `COPY` refused at bind with no
  step named given a `Fix:` that matches; a `COPY` failing at run time
  given its own `Fix:`; `.learned` read before `learn` worded for
  `.learned`; the missing-column check by DuckDB's case rule;
  `default_name`'s surrogate branch.
- [ ] **Step 2: Run** → fail where the code lacks it.
- [ ] **Step 3: Implement**; also: `default_name` and `call_of` not
  building a C++ step each call; the duplications (`value_slot`,
  `has_values`, "please report" three times, `created_type`'s article, the
  local `kind_of(given)` renamed); the learned table padded by code points;
  public signatures not naming `sqlearn._steps` or `sqlearn._native`.
- [ ] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python`, `just check local all` → PASS.
- [ ] **Step 5: Commit** `fix: the refusals agree with one another (#82)`.

### Task 5: The tests and small code Part 3 left

- [ ] **Step 1: Write the tests**: the planner property checking
  `depends_on` and generating `keep`, `keeps_inputs`, `copies_inputs` and
  static creators (its `feed_run == count - 1` tautology dropped); a cast
  static step then a static step naming the same column in the property;
  an instance attribute overriding a contrary class attribute; nested
  lambdas; TIMESTAMPTZ and BLOB category labels pinned. Each seen failing
  under a deliberate breakage.
- [ ] **Step 2: Implement** the small code: an inspection racing
  `_reset_session` never stores into the new session; the passes of
  learning discarded after a mismatch documented as reads that happened.
- [ ] **Step 3: Run** `just test local engine`, `just test local python` →
  PASS (the property sized for GitHub's slowest place).
- [ ] **Step 4: Commit** `test: the planner's property and Part 3's gaps
  (#82)`.

### Task 6: ADR 0103, the amended ADRs, the glossary

**Files:**
- Create: the ADR 0103 file; modify `docs/adr/index.md`, ADRs 0074, 0075,
  0078 (amended where they name the old mechanics; 0075's method names),
  `GLOSSARY.md` (**Step**, **Learned values**, **Stage**, **Compositor**,
  **Planner**, beside Part 3's terms)

- [ ] **Step 1:** ADR 0103 (spec §5): the compositor on DuckDB's trees,
  constants that read back, the planner's runs and passes, a step alone, the
  departures from the old Python, and every ruling of Parts 1 to 3 the index
  plan lists for it, each for Tomas to overrule, with its reason and cost.
- [ ] **Step 2:** `just check local links`, `just fmt local all`.
- [ ] **Step 3: Commit** `docs: ADR 0103, G3's decisions (#82)`.

### Task 7: G3's close

**Files:**
- Delete: `old_python/src/sqlearn/_step.py`, `_compose.py` (ADR 0073), and
  any G3 piece the inventory still lists
- Modify: `docs/architecture/engine-inventory.md` (G3's rows done),
  `tests/public_api.txt` checked against spec §5, `CLAUDE.md`, `HANDOFF.md`
- Move: the spec, the index plan and the four part plans to `archived/`
  (`git mv`), links fixed

- [ ] **Step 1: Run** `just check local all`, `just validate local
  preprocessing`, `just verify local`, then `just loop`; name every
  failure.
- [ ] **Step 2: Request** a whole-branch review
  (superpowers:requesting-code-review); fix what it finds, re-reviewed.
- [ ] **Step 3: Commit** `docs: G3 built (#82)`, and put the merge and the
  push to Tomas.
