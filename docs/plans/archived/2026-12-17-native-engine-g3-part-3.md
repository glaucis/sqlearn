---
type: task
tags: [native-engine, phase4, steps, compositor, planner, dynamic-steps, onehot, impute, cpp, implementation-plan]
summary: "Part 3 implementation plan for native engine G3: step declarations and the inspection of undeclared steps, the planner's runs and passes on a column graph, learning a chain in runs, sq.encode.onehot, the imputer's indicator, the private chain runner, and the whole chain validated against scikit-learn."
related: [docs/plans/archived/2026-12-17-native-engine-g3.md, docs/plans/archived/2026-12-17-native-engine-g3-part-2.md, docs/specs/archived/native-engine-g3-steps.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0035-names-of-generated-columns.md, docs/adr/0078-how-aggregates-learn.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, compositor, planner, dynamic-steps, onehot, impute, cpp, implementation-plan], archived: false}}
mdindex: [qmd=88156f]
---
# Native engine, G3, Part 3: dynamic steps and the planner — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chain of steps learns in as few runs as ADR 0074 allows and
reports its runs and passes with their reasons; users' steps are declared or
inspected; `sq.encode.onehot` and the imputer's `indicator` work as dynamic
steps; a private chain runner learns and applies a list of steps; the chain
impute (median), scale, one-hot matches scikit-learn's pipeline.

**Architecture:** As Parts 1 and 2 built it ([index
plan](2026-12-17-native-engine-g3.md)). Today every chain is one run:
`compose::place` binds each step's output by preparing the stages so far
(the old quadratic `_bind`), and `compose::learn` runs one statement. Part 3
adds the declarations to `step::Step`, an inspection of undeclared steps
(`to_apply` called with `step::Learned::references`), a planner on a graph of
columns (`engine/src/compose/plan.*`, ported in meaning from the old
`_plan.py`, not translated), and learning in runs: run *r* learns the steps
whose learn run is *r*, over the data the earlier runs' steps produce with
their real values written in. A dynamic step's `to_apply` is called only with
real values. The private chain runner is a binding over the same code;
`step_learn` and `step_apply` become a chain of one.

**Tech Stack:** C++23, DuckDB 2.0's C++, nanobind, Catch2, RapidCheck,
pytest, scikit-learn and numpy (validation only), Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../../specs/archived/native-engine-g3-steps.md)
(§4.2 static or dynamic, §4.4 the planner, §4.6 the three steps, §4.8);
ADRs 0074 (runs), 0075 (declarations, inspection), 0035 (names), 0078
(passes).

**How it runs** (Tomas, 2026-12-17): on a plain branch `g3-part-3` from
`main` in the main checkout, never a git worktree; one writing agent at a
time, the tasks in order; reviewers may overlap
(`docs/agents/working-with-tomas.md`, "One branch, one writer"). No push
until all of G3 is done.

## Global Constraints

The index plan's, all of them. Its "Carried to later parts", Part 3, each
owned by a task below (Task 7 and Task 8 hold most).

## Review Focus

- **A step with no `cols` after a dynamic step** (`[onehot("city"),
  scale.standard()]`): it reads every column reaching it, the created ones
  included, so it learns in run 1: two runs, and the scaler scales the 0/1
  columns. Owned by Task 2 (the plan) and Task 6 (the values).
- **Two independent dynamic steps and a step reading both outputs**
  (`[onehot("a"), onehot("b"), scale.standard(cols=sq.cols.integer())]`):
  the encoders share run 0, the scaler learns in run 1: two runs, not three.
  Owned by Task 2.
- **Data applied that holds a category unseen at learn, or NULL never seen
  at learn**: zeros in every created column, and no `<column>_NULL` column
  made at apply. Owned by Task 4.
- **Category names that clash** (`Oslo` beside `oslo`; the text `'NULL'`
  beside a real NULL; a number column `1`, `1.0`): numbered by ADR 0035 in
  sorted label order, nothing refused, an input column never renamed. Owned
  by Task 4.
- **An undeclared user's step whose `to_apply` needs the real value**
  (`if learned.std == 0: ...`): inspection catches the error, the step is
  dynamic and learns right; inspected once per class and settings in a
  session, not once per learn. Owned by Task 1 and Task 6.

---

### Task 1: The declarations and the inspection

**Files:**
- Modify: `engine/src/step/step.hpp`, `step.cpp` (the declarations);
  `engine/src/steps/scale.*`, `impute.*` (declared static)
- Create: `engine/src/compose/inspect.cpp`; modify `compose.hpp`,
  `BUILD.bazel`
- Modify: `engine/src/bindings/steps.cpp` (`PyStep` reads the
  declarations), `src/sqlearn/_steps.py` (`Step`'s docstring),
  `engine/src/session/*` (the inspections' memory, emptied by
  `_reset_session`)
- Create: `engine/tests/compose/test_inspect.cpp`; modify
  `engine/tests/step/test_step.cpp`, `tests/library/test_step.py`

**Interfaces:**
- Produces, in `sq::step`:
  `enum class Kind { stable, dynamic };` (`static` is a keyword: the C++
  name is `stable`, the Python attribute `static`);
  on `Step`, defaulted virtuals `std::optional<Kind> declared() const`
  (nullopt: undeclared), `std::optional<duckdb::LogicalType> creates()
  const`, `bool keeps_inputs() const` (false), `bool copies_inputs() const`
  (false), and `std::optional<std::string> identity() const` (the key of
  the inspections' memory: class and settings; nullopt: never remembered).
  Both kinds declared is refused when the step is placed, with the old text
  (`old_python/src/sqlearn/_plan.py`, "contradict").
- Produces, in `sq::compose`: `step::Kind kind_of(const step::Step&, const
  step::Schema& reaching, Inspections&)`: the declaration when there is
  one; else the remembered answer for `identity()`; else the inspection:
  `to_learn` on the first column the step reads (a column named `x` when it
  reads none), then `to_apply` with `step::Learned::references("learn",
  slots v0…)`: one `expr::Tree` back is stable; a `std::vector<step::Output>`
  or anything thrown (caught, never shown) is dynamic (ADR 0075, ADR 0028).
  `class Inspections` holds the answers, one per identity, for the session.
- Python: `sq.Step` and its subclasses read the attributes `static`,
  `dynamic`, `creates` (a DuckDB type or its name, parsed by DuckDB),
  `keeps_inputs`, `copies_inputs` from the instance (a setting may decide
  them), the class's when the instance has none; no new public name.
  `PyStep::identity()` is the class's qualified name and the repr of its
  settings. Built-in steps declare: scaler stable; imputer stable (Task 5
  makes it dynamic with the indicator).

- [x] **Step 1: Write the failing tests.** C++ (`test_inspect.cpp`):
  `"a declared step is trusted, not inspected"` (a step whose `to_apply`
  would throw, declared stable: `kind_of` is stable and `to_apply` never
  called); `"one expression back is a static step"`; `"a mapping or pairs
  back is a dynamic step, even with fixed names"`; `"a to_apply that throws
  on a placeholder is a dynamic step"`; `"an inspection is remembered by
  identity"` (a counter of `to_apply` calls: 1 after three `kind_of`
  calls); `"a step with no identity is inspected each time"`; `"declaring
  both kinds is refused"` (exact message). Python (`test_step.py`):
  `test_a_step_declares_static_as_an_attribute`,
  `test_a_setting_may_decide_the_declaration` (instance attribute),
  `test_creates_takes_a_type_name`,
  `test_an_undeclared_step_is_inspected_once_a_session` (a counter in the
  step's `to_apply`; after `_reset_session` inspected again).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all
  //engine/tests/step:all` → fail (`kind_of` undefined).
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: a step's declarations and the inspection of
  undeclared steps (#82)`.

### Task 2: The planner's runs on a graph of columns

**Files:**
- Create: `engine/src/compose/plan.hpp`, `plan.cpp`; modify
  `BUILD.bazel`
- Create: `engine/tests/compose/test_plan.cpp` (and in both `srcs` lists of
  `engine/tests/compose/BUILD.bazel`; its include-what-you-use rows in
  `engine/bazel/skipped_on_linux.txt` as its siblings', and the count in
  `tests/engine/test__bazel_runs.py`)

**Interfaces:**
- Consumes: Task 1's `kind_of`, `Inspections`, the declarations;
  `detail::output_names` and `step::labelled` (the one naming, ADR 0035).
- Produces, in `sq::compose`:
  `struct StepRuns { int learn_run; int apply_run; std::vector<int>
  depends_on; step::Kind kind; };`
  `struct Runs { std::vector<StepRuns> steps; int feed_run; int count; };`
  `Runs plan_runs(const step::Schema& input, std::span<const step::Step*
  const> chain, Inspections&)`.
  The rule (ADR 0074, the old `_plan.py`'s meaning): each step in the
  earliest run its inputs allow; a column is ready in run 0 when it is the
  input's, in the step's learn run when a static step writes it, in the run
  after when a dynamic step writes it; a dynamic step's created columns are
  one group of unknown names typed by `creates`; a step with no `cols` reads
  every column reaching it, the unknown groups included, and depends on
  every step before it; a selector reads an unknown group only when it may
  match its type (a name list when a name it asks is not known; a type
  selector when it may match `creates`); `keeps_inputs` writes each input
  back under its own name (ready the run after), `copies_inputs` with
  `keep` adds an unknown copy typed as the input; `count` is `feed_run + 1`
  (the output needs every column). A static step's created columns are
  named by the one naming, from `to_apply` with references, called once.
  The schema reaching each step is computed here, never by preparing SQL.

- [x] **Step 1: Write the failing tests**, each asserting `learn_run`,
  `apply_run` and `count` for ADR 0074's combinations, with C++ test steps
  (declared, so no DuckDB but the schema): `"a chain of static steps is one
  run"`; `"a dynamic step alone is one run"`; `"a static step after a
  dynamic step on another column shares its run"`; `"a step with no cols
  after a dynamic step waits one run"`; `"independent dynamic steps share a
  run"` (two encoders and a scaler of integer columns: 2 runs); `"a chain of
  dependent dynamic steps takes a run each"`; `"a selector that cannot match
  the created type does not wait"` (`sq.cols.text()` after an encoder
  creating INTEGER: run 0); `"keeps_inputs makes a later reader of the input
  wait"`; `"copies_inputs with keep adds a copy of the input's type"`; `"an
  undeclared user's step is planned by its inspection"`. A RapidCheck
  property, `"the runs are the longest chain of dependent dynamic steps"`:
  generated chains of up to 8 steps (stable or dynamic, `cols` a name, none,
  or a type selector, over 4 input columns), the oracle the rule written
  once in the test (spec §4.8).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` →
  fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine` → PASS (the property sized
  for GitHub's slowest place).
- [x] **Step 5: Commit** `feat: the planner's runs on a graph of columns
  (#82)`.

### Task 3: Learning a chain in runs, and its passes reported

**Files:**
- Modify: `engine/src/compose/compose.hpp`, `learn.cpp`, `apply.cpp`,
  `stages.hpp`, `levels.cpp`, `passes.cpp`, `sort.cpp`, `mode.cpp` (each
  stage that reads the data records its pass)
- Modify: `engine/src/bindings/steps.cpp` (`step_learn`, `step_apply` a chain
  of one; the private chain runner), `src/sqlearn/_native.pyi`
- Create: `engine/tests/compose/test_runs.cpp`, `tests/library/test_chain.py`
  (its `options` entry in `tests/library/BUILD.bazel`; its `_py313` and
  `_py314` twins in `engine/bazel/skipped_on_windows.txt`, `[dev]` and
  `[release]`, beside `test_step`'s)

**Interfaces:**
- Consumes: Task 2's `plan_runs`, `Runs`.
- Produces, in `sq::compose`:
  `struct Pass { int run; int position; std::string step; std::string
  stage; std::string reason; };` with the reasons, word for word:
  `"the learn stage"`, `"level <k> of nested aggregates"`, `"the standard
  deviation's second pass"`, `"the exact quantiles' sort"`, `"the mode's
  counts"`;
  `struct Learning { Runs runs; std::vector<Pass> passes;
  std::vector<step::Values> values; };`
  `Learning learn_chain(duckdb::Connection&, const Input&, std::span<const
  step::Step* const>, Inspections&)`: one statement a run; run *r*'s input
  is the input with the steps of earlier runs applied with their real
  values (dynamic steps' `to_apply` called with constants alone); the
  schema bound once a run; `after_learn` last step first, after the last
  run, as today; `to_learn` and `to_apply` called once a step a run (the
  carried "one set of stages shared by `place` and `plan`": `place`'s
  per-step `Prepare` removed).
  `std::unique_ptr<duckdb::SelectStatement> apply_chain(const Input&,
  std::span<const step::Step* const>, std::span<const step::Values>)`: one
  statement, every step's values written in.
- Produces, private bindings (stubs in `_native.pyi`):
  `chain_learn(steps: list, data) -> dict` (`{"runs": int, "passes":
  [(run, position, step, stage, reason), ...]}`, each step's `.learned` set
  as `step_learn` sets it) and `chain_apply(steps: list, data, out=None) ->
  object` (as `step_apply`).

- [x] **Step 1: Write the failing tests.** C++ (`test_runs.cpp`):
      `"a chain of static steps learns in one statement"` (one query logged);
      `"a step after a dynamic step learns from its applied output"` (a C++
      dynamic test step creating a column per value, then a mean of the created
      columns: values against numpy written in the test);
      `"a dynamic step's to_apply is called only with real values"`;
      `"the passes name their reasons"` (a scaler: the learn stage and the
      standard deviation's second pass; a median: the sort;
      `mean(x - median(x))`: level 2);
      `"every learned value of a chain reads back as learned alone"`. Python
      (`test_chain.py`):
      `test_a_chain_learns_and_applies_as_its_steps_one_by_one` (impute median,
      then scale: the same values as learning each step on the previous one's
      applied output written to a table);
      `test_the_chain_reports_its_runs_and_passes`;
      `test_learning_a_step_alone_still_runs_one_query` (Part 1's and Part 2's
      one-query tests pass unchanged).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` →
  fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: a chain learned in runs, its passes reported
  (#82)`.

### Task 4: `sq.encode.onehot`

**Files:**
- Create: `engine/src/steps/onehot.hpp`, `onehot.cpp`; modify
  `engine/src/steps/BUILD.bazel`
- Modify: `engine/src/bindings/steps.cpp` (`native_step` builds
  `encode.onehot`; its settings classified, decided in C++),
  `src/sqlearn/_steps.py` (`OneHot`, `EncodeGroup`, `encode`),
  `src/sqlearn/__init__.py`, `tests/public_api.txt`
- Create: `engine/tests/steps/test_onehot.cpp` (both `srcs` lists),
  `tests/library/test_encode.py` (options entry, Windows twins),
  `validation/sqlearn/preprocessing/validate_onehot.py` and
  `_encoders.py` (ported from `old_python/validation/sqlearn/preprocessing/`),
  their cases joined to `validate_preprocessing.py`, the results
- Delete: `old_python/src/sqlearn/preprocessing/onehot.py`,
  `old_python/validation/sqlearn/preprocessing/validate_onehot.py` (ADR 0073)

**Interfaces:**
- Produces: `sqlearn.encode.onehot(*names, cols=None, keep=False)` and
  `sqlearn.encode` (a group with `onehot` alone in G3), as the old
  `OneHot` (`old_python/src/sqlearn/preprocessing/onehot.py`): text columns
  by default; declared dynamic, `creates` INTEGER, no `suffix` (ADR 0035
  rule 4); learns `categories` (`coalesce(list_sort(map_keys(histogram(x))),
  [])`: sorted, NULL apart, NaN a category) and `has_null`
  (`bool_or(x IS NULL)`); applies pairs `(str(value), CASE WHEN x = value
  THEN 1 ELSE 0 END::INTEGER)` per category, then `("NULL", x IS NULL …)`
  when `has_null`; `.learned.categories["city"]` the list; the old
  docstring and messages, ADR 0102's names.

- [x] **Step 1: Write the failing tests**: C++
      `"the categories are sorted, NULL apart"`, `"NaN is a category"`,
      `"one 0/1 column per category, in sorted label order"`; Python
      `test_onehot_makes_one_column_per_category`,
      `test_unseen_values_give_zeros`,
      `test_null_gets_its_own_column_only_when_seen_at_learn`,
      `test_names_that_clash_are_numbered` (`Oslo`/`oslo`, `'NULL'` beside NULL:
      `city_NULL`, `city_NULL_2`), `test_a_number_column_is_named_by_its_text`,
      `test_text_columns_by_default`, `test_keep_keeps_the_column`,
      `test_suffix_is_refused`, `test_onehot_prints_as_its_call`,
      `test_learned_categories_by_column`.
- [x] **Step 2: Run** `just test local engine`, `just test local python` →
  fail.
- [x] **Step 3: Implement**; port the validation (scikit-learn's
  `OneHotEncoder(handle_unknown="ignore", sparse_output=False)`, the old
  cases and bound 0, the empty data refused); write the preprocessing
  results with the preprocessing runner alone (Part 2's way, so
  `gram.results.json` stays out).
- [x] **Step 4: Run** `just test local engine`, `just test local python`,
  `just validate local preprocessing` → PASS.
- [x] **Step 5: Commit** `feat: sq.encode.onehot (#82)`.

### Task 5: The imputer's indicator

**Files:**
- Modify: `engine/src/steps/impute.*`, `engine/src/bindings/steps.cpp`,
  `src/sqlearn/_steps.py` (`indicator=`, `ImputeGroup.indicator`),
  `tests/public_api.txt`
- Modify: `engine/tests/steps/test_impute.cpp`, `tests/library/test_impute.py`,
  `validation/sqlearn/preprocessing/validate_impute.py` (the indicator's
  cases from the old runner), the results
- Delete: `old_python/src/sqlearn/preprocessing/impute.py` and its old
  runner, the last of them (ADR 0073); the inventory's row

**Interfaces:**
- Produces: `sqlearn.impute(*names, value='median', indicator=False,
  cols=None, keep=False, suffix=None)` and `sqlearn.impute.indicator(*names,
  cols=None, keep=False)` (= `value=None, indicator=True`), as the old
  (`old_python/src/sqlearn/preprocessing/impute.py`): with `indicator`
  declared dynamic, `keeps_inputs`, `creates` INTEGER, `copies_inputs`
  when `keep` and a value; learns `missing` (`bool_or` of the missing
  test) beside `value` (and the hidden `infinite`); applies pairs: the
  filled column (`""`) unless `keep` without a value, then `("missing", …
  ::INTEGER)` only for a column that had a missing value at learn; the
  name `"indicator"` for the shortcut; a dict value with `indicator=True`
  refused with the old message, decided in C++.

- [x] **Step 1: Write the failing tests**: C++
      `"the indicator is learned beside the value"`,
      `"a dict with the indicator is refused"`; Python
      `test_indicator_adds_a_missing_column_where_values_were_missing`,
      `test_no_missing_column_for_a_column_complete_at_learn`,
      `test_indicator_alone_keeps_the_column`,
      `test_indicator_with_keep_copies_the_input`,
      `test_the_indicator_shortcut_prints_as_its_call`,
      `test_a_scaler_after_the_indicator_waits_one_run` (through the chain
      runner: 2 runs, the scaler reading the filled column).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement**; the validation's indicator cases against
  `SimpleImputer(add_indicator=True)`, bound 0; results as Task 4.
- [x] **Step 4: Run** `just test local engine`, `just test local python`,
  `just validate local preprocessing` → PASS.
- [x] **Step 5: Commit** `feat: the imputer's indicator (#82)`.

### Task 6: The whole chain validated, and broken users' steps

**Files:**
- Create: `validation/sqlearn/preprocessing/validate_chain.py`, joined to
  `validate_preprocessing.py`; the results; update
  `validation/BUILD.bazel`'s comment
- Modify: `tests/library/test_chain.py`, `tests/library/test_step.py`
- Delete: `old_python/src/sqlearn/_plan.py` (ADR 0073)

**Interfaces:**
- Consumes: the chain runner (Task 3), the three steps.

- [x] **Step 1: Write the failing tests**: the runner's cases: impute
  (median) → scale → one-hot against scikit-learn's `Pipeline` of
  `ColumnTransformer`s of `SimpleImputer(strategy="median")`,
  `StandardScaler` and `OneHotEncoder(handle_unknown="ignore")`, each
  output column a case, bound 1 ULP for the scaled numbers (the scaler's),
  0 for the 0/1 columns, on the old `_cases` numbers and labels, applied to
  learned data and to unseen data; the runs (2) and the passes asserted.
  `test_chain.py`: `test_a_scaler_with_no_cols_after_onehot_scales_its_columns`;
  `test_an_undeclared_step_needing_real_values_learns_right` (`if
  learned.std == 0` in `to_apply`, values against numpy). `test_step.py`,
  ADR 0075's broken steps with their exact messages: a step declared static
  whose `to_apply` returns pairs; `to_apply` returning SQL DuckDB refuses;
  a step reading a missing column; `learn` defined (the guard).
- [x] **Step 2: Run** → fail where the code lacks it (name each in the
  report).
- [x] **Step 3: Implement** what fails; the results by the preprocessing
  runner alone.
- [x] **Step 4: Run** `just validate local preprocessing`, `just test local
  python` → PASS.
- [x] **Step 5: Commit** `test: the chain of the three steps validated
  (#82)`.

### Task 7: The compositor's carried items

**Files:**
- Modify: `engine/src/compose/stages.hpp` (`point`), `learn.cpp`,
  `levels.cpp`, `sort.cpp`
- Modify: `engine/tests/compose/test_learn.cpp`, `test_levels.cpp`,
  `test_sort.cpp`, `test_passes.cpp`

From the index plan's "Carried to later parts", Part 3:

- [x] **Step 1: Write the failing tests**: `"a lambda's column references
  point at the stage"` (a `list_transform(x, v -> v + "Age")` on a column
  `Age` beside `age`); `"a scaler's plain aggregates read the data once with
  its first pass"` (the passes report of Task 3: one fewer pass); `"no join
  reads the quantiles' tally"`; the untested refusal shapes, one test each
  (a quantile with DISTINCT, with FILTER; a mode with ORDER BY, with two
  arguments; a marker inside a mode; the unknown method's own message);
  `"a missing inner value reaches a refusing step's message"`; `"the
  approximate median is DuckDB's approx_quantile"` (the stored aggregate).
- [x] **Step 2: Run** → fail where the code lacks it.
- [x] **Step 3: Implement**: point a lambda body's column references at the
  stage, keeping its own parameters; fold the plain aggregates of level 1
  into the first pass's stage; a comment on `ClearInterrupt` clearing this
  connection's flag; `drop_hidden`'s bound check.
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit** `fix: the compositor's carried items (#82)`.

### Task 8: The bindings' carried items

**Files:**
- Create: `engine/src/bindings/settings.cpp` (the steps' settings readers,
  moved from `steps.cpp`), `engine/src/bindings/names.hpp` (`names_given`
  out of `guard.hpp`); modify `steps.cpp`, `guard.hpp`, `BUILD.bazel`
- Modify: `engine/tests/steps/test_impute.cpp`, `tests/library/test_step.py`,
  `tests/library/test_out.py`

- [x] **Step 1: Write the failing tests**:
      `test_a_guard_checks_every_class_of_the_mro` (a mixin defining `learn`
      refused); `test_a_file_output_binds_its_query_once` (the logged queries);
      C++ `"the imputer's settings refused when made"` (`check_made`).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement**: the guard walks `__mro__`; a file output binds
  once; `call_of` builds the C++ step only when a setting differs from its
  default; the moves above, no behaviour changed by them.
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python`, `just check local all` → PASS.
- [x] **Step 5: Commit** `refactor: the bindings' carried items (#82)`.

### Task 9: Part 3's close

**Files:**
- Modify: `docs/plans/2026-12-17-native-engine-g3.md` (Part 3 ticked, its
  carried items done or moved to Part 4), `HANDOFF.md`,
  `docs/architecture/engine-inventory.md`, the old Python's rows

- [x] **Step 1: Run** `just check local all`, `just validate local
  preprocessing`, `just verify local`, then `just loop`; name every failure.
- [x] **Step 2: Request** a whole-branch review
  (superpowers:requesting-code-review); fix what it finds, re-reviewed.
- [x] **Step 3: Commit** `docs: G3 Part 3 built (#82)`, write Part 4's plan,
  and put the merge to Tomas (no push: after all of G3).
