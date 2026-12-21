---
type: task
tags: [native-engine, phase4, steps, contract, inspection, fuzzing, property-based-testing, implementation-plan]
summary: "Part 4's second plan for native engine G3: the step contract tested under every input, however senseless (#126): the seven gaps found by reading the code fixed test-first, the catalogue's groups A to H as example tests, a grammar fuzzer of users' steps and five metamorphic properties."
related: [docs/plans/archived/2026-12-18-native-engine-g3-part-4.md, docs/plans/archived/2026-12-17-native-engine-g3.md, docs/specs/archived/native-engine-g3-steps.md, docs/adr/0075-the-contract-of-a-users-own-step.md]
---
# Native engine, G3, Part 4: the step contract under every input — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tomas, 2026-12-18: "we will need to test all this static and
dynamic processing and especially detecting users steps in most extreme and
edge cases, even such ones that makes no sense... but users are users and we
have to eliminate any gaps." The catalogue is issue #126 (read it whole:
`gh issue view 126 --repo glaucis/sqlearn`). This plan builds it, after Part
4's Task 5 and before its Task 6, so ADR 0103 records what it found.

**Architecture:** As Parts 1 to 3 built it, with Part 4's Tasks 1 to 5 (the
diagnosis: `engine/src/compose/diagnose.*`, `step::Raised`, the built-in
step's report, out of memory). The inspection is `compose::kind_of`
(`engine/src/compose/inspect.cpp`), remembered in the bindings' session per
class and settings (`keyed_by_repr`); the planner is
`engine/src/compose/plan.*`; the chain runner `learn_chain`/`apply_chain`.

**Tech Stack:** C++23, DuckDB 2.0's C++, nanobind, Catch2, RapidCheck,
pytest, Hypothesis (already a dev dependency), Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../../specs/archived/native-engine-g3-steps.md)
(§4.2 the contract, §4.4 the planner, §4.4.1 the diagnosis); ADR 0075. Index
plan: [2026-12-17-native-engine-g3.md](2026-12-17-native-engine-g3.md); Part 4's
plan:
[2026-12-18-native-engine-g3-part-4.md](2026-12-18-native-engine-g3-part-4.md).

**How it runs:** on the branch `g3-part-4`, after Part 4's Task 5; one
writing agent at a time. The merge into `main` by the controller when Part 4
is done and its checks pass (Tomas, 2026-12-18: "No. You merge"); no push.

## Global Constraints

Part 4's and the index plan's, all of them. Plus:

- **The rule every case is held to** (#126): each case ends in exactly one
  of (1) the step-by-step answer: the same learned values and output as
  learning each step alone on the previous step's output written to a table,
  within the validation's bounds; (2) a refusal: a `SqlearnError` or
  `StepError` naming the step and its position, in the what/Why/Fix form;
  (3) the user's own interrupt, raised as they raised it. Never a crash, an
  `InternalError` for a user's mistake, a hang (every test has a timeout), a
  silent difference, a sanitizer report.
- Where the contract is silent, the test carries an `ASSUMPTION:` comment and
  the choice is a ledger ruling for ADR 0103, Tomas's to overrule. The gaps'
  proposals (G1 to G7) are such rulings.
- Every test proven able to fail: seen red, or a named deliberate break in
  the report.
- Every subagent writing tests uses the `testing` skill, and the
  `property-based-testing` skill for generated tests.
- Generated tests sized for GitHub's slowest runner: few examples by change,
  many in the full tier (tagged as the existing full-tier tests, e.g.
  `test_change_sequences_slow`); every example under a timeout; replayable
  seeds.
- Mull over `engine/src/compose` and the bindings' step code: Tomas's
  go-ahead of 2026-12-18 ("if you need to run mutations... do so"), once
  #126's tests are in (Task 10), its cost (time, load) recorded.
- Each bug a test finds is fixed in its own task's commit (test first).

---

### Task 1: The same step twice, and the inspection's identity (G1, G2)

**Files:** `engine/src/bindings/steps.cpp` (`learn_steps`, `keyed_by_repr`),
`engine/src/compose/*` as needed; `tests/library/test_chain.py`,
`tests/library/test_step.py`; C++ tests where the behaviour is inside the
library.

- [x] **Step 1: Write the failing tests.**
      `test_the_same_step_object_twice_in_a_chain_is_refused`
      (`[s, sq.scale.standard(), s]`: a `SqlearnError` naming positions 1 and 3,
      `Fix:` use two objects, `copy.copy(s)`);
      `test_a_setting_printing_a_constant_gives_no_shared_inspection` (two steps
      whose one setting's class has a constant `__repr__` and that differ in
      kind: each inspected on its own); `test_plain_settings_are_remembered`
      (None, bool, int, float, str, bytes, Decimal, dates and times, and tuples,
      lists, dicts and frozensets of them: one inspection a class and settings).
- [x] **Step 2: Run** → fail for the right reason.
- [x] **Step 3: Implement.** G1: refused before learning, naming both
  positions. G2: an identity only from plain values (the list above, walked
  with an explicit stack); anything else, no identity (inspected each time).
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python`, `just check local all` → PASS.
- [x] **Step 5: Commit** `fix: one step object once a chain, and the
  inspection keyed by plain settings (#126)`.

### Task 2: Declarations checked against what a step makes (G3, G4)

**Files:** `engine/src/compose/plan.*`, `learn.cpp`; tests in
`engine/tests/compose/`, `tests/library/test_chain.py`.

- [x] **Step 1: Write the failing tests.** A dynamic step declaring
  `creates` INTEGER and making VARCHAR, followed by `sq.cols.text()` learning:
  refused naming the step and the column (G3); a step declaring
  `keeps_inputs = False` that writes an input back under its own name, with a
  later reader of that input: refused (G4); `copies_inputs` lying: refused.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement.** When a dynamic step's outputs become known, their
  types are checked against `creates`, what it wrote against `keeps_inputs`
  and `copies_inputs`; a lie refused, naming the step and the column, in the
  what/Why/Fix form.
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `fix: a dynamic step's declarations checked against
  its columns (#126)`.

### Task 3: Static means the same output under two sets of stand-ins (G5, G7)

From Part 4's Task 5 (moved here, Tomas's item of 2026-12-18) and #126's G5
and G7.

**Files:** `engine/src/compose/inspect.cpp` (`kind_of`), `compose.hpp`,
`engine/src/bindings/steps.cpp`; tests in `engine/tests/compose/`,
`tests/library/test_step.py`, `tests/library/test_chain.py`.

**The rule:** an undeclared step is static only when its output is the same
under two sets of stand-ins. `to_apply` is called twice: once with stand-in
references (set A), once with typed constants of the types `to_learn`'s
aggregates bind to (set B, G7). A's references are replaced by B's constants
in the first answer's trees, which are then compared with the second answer:
the same output names, the same count, the same trees (DuckDB's trees,
walked with an explicit stack, never their text, spec §3, ADR 0098).
Identical: static; otherwise dynamic. A raise is still dynamic; interrupts
pass through. The answer is remembered per class and settings as now (one
more `to_apply` call per class per session). A user's declared static step
(`static = True`) is checked the same way once per class and settings
(built-in steps excepted); a lie gets the declared-static refusal (G5).

- [x] **Step 1: Write the failing tests.**
      `test_a_step_comparing_to_the_text_of_a_learned_value_is_dynamic`
      (`return x == sq.fn.const(str(learned.top))`: planned dynamic, learns and
      applies right, the expected 0/1);
      `test_a_step_naming_a_column_from_a_learned_value_is_dynamic` (a name from
      `str(learned.x)`); `test_a_true_static_step_stays_static`
      (`(x - learned.mean) / learned.std`);
      `test_a_step_branching_on_reference_or_constant_is_dynamic` (G7);
      `test_the_inspection_is_remembered_once_per_class_and_settings` (a call
      counter: 2 calls the first time, 0 after);
      `test_a_declared_static_step_that_lies_is_refused` (G5, `static = True`
      with the first case).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement.** If the learn-time safety net (the trial on real
  columns for an inspected-static step) becomes redundant, say so in the
  report; do not remove it.
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `fix: a step is static only when two sets of
  stand-ins give one output (#126)`.

### Task 4: Levelled detection, with a level for doubt

Tomas's item of 2026-12-18 ("send it all to that session").

**Files:** `engine/src/compose/inspect.cpp`, `compose.hpp`, `learn.cpp`,
`apply.cpp`, `engine/src/bindings/steps.cpp`; tests in
`engine/tests/compose/`, `tests/library/test_step.py`.

**The levels, cheapest first:** declared (a user's `static = True` checked by
Task 3's test); remembered per class and settings; the two-stand-in test
(Task 3); on doubt, the stronger test; then the check on the real columns
while learning; then the check at `apply`. **Doubt** means the step raised,
read learned values in Python (sqlearn already records the names read), or
gave different shapes. **The stronger test:** the same stand-ins twice (a
different answer means the code is not deterministic: refused, naming the
step); then extreme typed constants (NULL, NaN, 0, ±inf, a huge value, the
empty text), to expose a branch such as `if learned.std == 0`: a different
shape or tree means dynamic. Undeclared or declared, a user's step is never
trusted on a claim that can be checked cheaply.

- [x] **Step 1: Write the failing tests**: one step built to need each
  level, each reached and decided as it should
  (`test_a_step_branching_on_a_zero_spread_is_found_dynamic`,
  `test_a_step_answering_differently_to_the_same_stand_ins_is_refused`, and
  one a level); the cost pinned (the calls a class and settings make in a
  session, by a counter, for each level).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `feat: a user's step detected in levels, with a
  stronger test on doubt (#126)`.

### Task 5: Freeze at learn

Tomas's item of 2026-12-18.

**Files:** `engine/src/bindings/steps.cpp` (`PyStep`, the learned state),
`engine/src/compose/apply.cpp`, `learn.cpp`, `engine/src/step/*` as needed;
tests in `tests/library/test_step.py`, `test_chain.py`, C++ where inside the
library.

**The rule:** a user's Python step's `to_apply` is called once during
`learn`, with the real values, and the expressions it returned are kept in
the learned state. `apply` uses the kept trees and never runs user code. A
retyped or missing column at `apply` is refused by the binding, with the step
named (Part 4's Tasks 1 and 2); a stored tree is never re-decided. Built-in
steps may keep calling their C++ `to_apply` if that is simpler (the report
says which, and why). A ruling for ADR 0103, with its cost: a step's output
is fixed at learn time.

- [x] **Step 1: Write the failing tests**:
  `test_a_step_changing_after_learn_applies_what_it_learned` (a counter, the
  clock, a global: each applies exactly what was learned);
  `test_apply_calls_no_user_code` (a counter: 0 calls in `apply`);
  `test_a_learned_step_applied_to_a_retyped_column_is_refused_naming_it`;
  `test_a_mixed_chain_gives_the_step_by_step_answer` (user and built-in
  steps).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement.** If Part 3's learn-time trial or the recorded
  kind become redundant, simplify only where a test proves the behaviour
  unchanged, and say so.
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `feat: a user's step frozen at learn (#126)`.

### Task 6: A step's method running sqlearn (G6)

**Files:** `engine/src/bindings/steps.cpp`, `session.*` (the run lock);
`tests/library/test_step.py`.

- [x] **Step 1: Write the failing tests** (each under a timeout): a
  `to_learn` that learns another step; a `to_apply` that applies one; a
  `to_learn` running `sq.read(...)` or a query on sqlearn's connection; an
  `after_learn` doing the same: each a `SqlearnError` "a step's method may
  not run sqlearn, or a query on its connection, while sqlearn runs it.",
  with Why and Fix, never a hang.
- [x] **Step 2: Run** → fail (or hang under the timeout).
- [x] **Step 3: Implement.** After Task 5 `apply` runs no user code, so the
  nested entries left are at learn (`to_learn`, the inspection, `to_apply`
  once, `after_learn`). The run knows it is running; a nested entry on
  the same thread is refused before it touches the connection; another
  thread waits as today.
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `fix: a step's method may not run sqlearn while it
  runs (#126)`.

### Task 7: The catalogue's groups A to D as example tests

**Files:** create `tests/library/test_contract_declarations.py` (A),
`test_contract_to_learn.py` (B), `test_contract_to_apply.py` (C),
`test_contract_columns.py` (D) (their `BUILD.bazel` entries and skip-list
rows as `test_chain`'s); C++ tests where the behaviour is inside the library.

- [x] **Step 1: Write the tests**, every case #126's groups A to D list,
  parametrised where the cases share a shape, each held to the rule above;
  `ASSUMPTION:` where the contract is silent (a ledger ruling each).
- [x] **Step 2: Run**; every failure is a bug: fixed test-first in this
  task, each fix its own commit `fix: … (#126)`, or, if the fix is large, a
  ruling recorded and the test marked strict `xfail` with the issue it waits
  on (a new issue filed).
- [x] **Step 3: Run** the checks as Task 1 → PASS.
- [x] **Step 4: Commit** `test: the step contract's declarations, to_learn,
  to_apply and columns under every input (#126)`.

### Task 8: The catalogue's groups E to H as example tests

**Files:** create `tests/library/test_contract_chains.py` (E),
`test_contract_identity.py` (F), `test_contract_interrupts.py` (G),
`test_contract_lies.py` (H); as Task 5.

- [x] **Steps as Task 7**, for groups E to H. Commit `test: the step
  contract's chains, identity, interrupts and lies (#126)`.

### Task 9: The grammar fuzzer and the metamorphic properties

**Files:** create `tests/library/_contract_strategies.py` (the grammar),
`tests/library/test_contract_fuzz.py` (by change) and its full-tier twin,
`tests/library/test_contract_metamorphic.py`; the step-by-step oracle in a
helper both use.

- [x] **Step 1: Write the grammar fuzzer** (Hypothesis): step classes drawn
      from #126's knobs (declared, undeclared or lying; each `to_learn` and
      `to_apply` shape; value-dependent names and constants; raising on some
      columns), mixed with the built-in steps in chains of 1 to 8, over data
      with group D's edge values, and steps that are not deterministic, that
      change after learn, and that lie; each example held to the rule; a timeout
      an example; shrinking to the smallest failing chain; replayable seeds; few
      examples by change, many in the full tier.
- [x] **Step 2: Write the five metamorphic properties**: declaring a step's
  true kind changes no answer; splitting a chain anywhere and writing the
  middle to a table changes no learned value; renaming the columns
  consistently renames the answer and changes nothing else; inserting a step
  that returns its column unchanged changes no value; swapping two
  independent steps changes no value.
- [x] **Step 3: Run** by change and the full tier's twin once locally (its
  time named); every failure fixed test-first (its own commit), or a ruling
  and a strict `xfail` with a filed issue.
- [x] **Step 4: Run** the checks as Task 1 → PASS.
- [x] **Step 5: Commit** `test: a grammar fuzzer of users' steps and the
  contract's metamorphic properties (#126)`.

### Task 10: Mutation testing (Mull)

Tomas's go-ahead, 2026-12-18.

**Files:** tests as the survivors need; this plan (the run's cost).

- [x] **Step 1: Run Mull** over `engine/src/compose` (the inspection, the
  planner, learning) and `engine/src/bindings/steps.cpp`'s step code, as the
  project runs it (`just`'s mutation task or `mull.yml`'s), the load and the
  time recorded.
- [x] **Step 2:** each survivor gets a test, a sharpened test, or a written
  reason (in the report and this plan).
- [x] **Step 3: Run** the checks as Task 1 → PASS.
- [x] **Step 4: Commit** `test: Mull's survivors over the compositor and the
  steps (#126)`.

### Tasks 11 to 14: Mull's survivors in the rest of the compositor

Added 2026-12-19 (the controller's parent session, for Tomas: the inspection is
the detection of users' steps, "we have to eliminate any gaps"). Task 10's whole
run left 424 survivors in `engine/src/compose`: inspect 141, learn 226, plan 26,
levels 17, sort 7, mode 5, input 2. Each is killed by a new or sharper test, or
kept in `engine/mull.yml` with a written reason (equivalent, unreachable, or a
cost no test should pay); survivors grouped by their real cause, not one test a
mutant; a real bug fixed test-first in its own commit. Mull run scoped to the
file in hand (`validation/_mutate.py --scope`), each run's time and load
recorded. Each task its own implementer, reviewer and Windows run.

- [x] **Task 11: `compose/inspect.cpp`** (141). Commit `test: Mull's survivors
  in the inspection (#126)`.
- [x] **Task 12: `compose/plan.cpp`** (26). Commit `test: Mull's survivors in
  the planner (#126)`.
- [x] **Task 13: `compose/learn.cpp`** (226). Commit `test: Mull's survivors in
  learning (#126)`.
- [x] **Task 14: `levels`, `sort`, `mode`, `input`** (31), then the whole
  compositor's scope run once to confirm no unlisted survivor (its numbers in
  this plan). Commit `test: Mull's last survivors in the compositor (#126)`.

The whole scope's run (Task 14, 2026-12-20, at `273be0ce`): Mull over
`src/compose` (every file), `src/select`, `src/step` and `src/steps`, the
target `//engine:mutate_steps_test` as written. 2,046 mutants, 1,873 killed,
173 kept with their reasons, none unlisted, none stale. Wall time 8 h 34 min:
the target ran from 14:52 to 22:53 and was ended by its 8-hour timeout inside
its last pass (the compositor's `[slow]` tests on the 165 mutants its other
tests left alive; the pass before it took 7 h 30 min alone), and that pass was
then run by hand on the same programs with the run's own kept cache of results
(1,616 reused), 32 min 50 s. Load (1-minute average) 11.0 before; about 15 to
32 during, the Mac shared; 6.9 after. The documented timeout is now 12 hours.
After the review of `273be0ce`, one kept entry (`levels.cpp:163:27`) was
killed by a test instead (a reference to a level's stage not built stays
DuckDB's binder error), shown by a run scoped to `levels.cpp`, so 172 are kept.
