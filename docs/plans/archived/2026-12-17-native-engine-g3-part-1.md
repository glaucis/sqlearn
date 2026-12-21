---
type: task
tags: [native-engine, phase4, steps, compositor, api, cpp, implementation-plan]
summary: "Part 1 implementation plan for native engine G3: ADR 0102 and the API's rules with their check, the C++ step contract, the compositor's learn and apply trees for static steps, sq.Step with learn, apply and .learned, the output kinds, and sq.scale.standard validated."
related: [docs/plans/archived/2026-12-17-native-engine-g3.md, docs/specs/archived/native-engine-g3-steps.md, docs/adr/0003-scikit-learn-style-api.md, docs/adr/0013-learn-apply-train-predict.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0078-how-aggregates-learn.md, engine/src/expr/tree.hpp, engine/src/expr/aggregates.hpp, engine/src/bindings/inputs.hpp, engine/src/core/error.hpp, tests/public_api.py, tests/engine/test_package.py]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, compositor, api, cpp, implementation-plan], archived: false}}
mdindex: [qmd=27943f]
---
# Native engine, G3, Part 1: the contract and a step alone — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A step works alone: `sq.scale.standard(["age"]).learn(t).apply(t)`,
`.learned`, a user's `sq.Step` with `to_learn` and `to_apply`, the output
kinds; the API's names recorded in ADR 0102, written on a rules page and
enforced by a check.

**Architecture:** See the index plan
([2026-12-17-native-engine-g3.md](2026-12-17-native-engine-g3.md)): the
contract in `engine/src/step`, the compositor in `engine/src/compose`, the
scaler in `engine/src/steps`, Python's side in `engine/src/bindings`.

**Tech Stack:** C++23, DuckDB 2.0's and duckdb-python's C++, nanobind,
Catch2, RapidCheck, pytest, scikit-learn (validation only), Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../../specs/archived/native-engine-g3-steps.md)

## Global Constraints

The index plan's, all of them.

## Review Focus

The index plan's lines owned by Part 1 (Tasks 3, 5, 7), and Part 1's own: a
`to_learn` returning something not a mapping, or a value that is not a
`duckdb.Expression`, is a `StepError` naming the step and the method, not a
`TypeError` from deep inside (Task 5); two threads each learning their own
step at once both finish with their own values (Task 5).

---

### Task 1: ADR 0102, the rules page and its check

**Files:**
- Create: `docs/adr/0102-the-apis-names.md`; modify `docs/adr/index.md`, the
  status lines of `docs/adr/0003-scikit-learn-style-api.md`,
  `docs/adr/0013-learn-apply-train-predict.md` and
  `docs/adr/0075-the-contract-of-a-users-own-step.md` ("amended by ADR 0102",
  the part named)
- Create: `docs/architecture/api.md`; modify `docs/architecture/index.md`
- Modify: `tests/public_api.py` (groups' methods recorded),
  `tests/public_api.txt`
- Create: `tests/engine/test_api_rules.py`; modify `tests/engine/BUILD.bazel`

**Interfaces:**
- Produces, in `tests/public_api.py`:
  - `def names() -> list[tuple[str, object]]` — every public name and its
    object: `sq.__all__`, each submodule's `__all__`, and each public method
    of an object that is an instance of `sqlearn._group.Group`
    (`sqlearn.scale.standard`). `render()` is built on it.
  - `def broken(named: list[tuple[str, object]]) -> list[str]` — one line a
    rule broken, `"<name>: <rule>"`; empty when all hold.

- [x] **Step 1: Write ADR 0102** from the spec's §4.1, §4.2 and §4.7: the two
  kinds of user; `learn`, `apply`, `learned`; `.learned` in place of the
  trailing underscore, and why (a setting and a learned value share names:
  the scaler's `center`, the imputer's `value`); `to_learn`, `to_apply`,
  `after_learn`; the guard; no `center_` aliases; no `learn_apply`; a step
  that learns nothing applies without `learn`. Tomas's words as the spec
  quotes them. Amends ADR 0003 and ADR 0013 (learned state) and ADR 0075 (the
  method names). Commit `docs: ADR 0102, the API's names (#82)`.
- [x] **Step 2: Write `docs/architecture/api.md`**, the checklist of spec
  §4.7, each rule linked to its ADR, each marked "checked" or "for the
  reviewer" as the check below decides it.
- [x] **Step 3: Write the failing tests** in `test_api_rules.py`, each building
      a fake list of names:
      `test_a_public_name_ending_in_an_underscore_breaks_a_rule`
      (`("sqlearn.scale.center_", 1.0)` → one line naming it);
      `test_a_step_method_named_as_a_verb_outside_the_four_breaks_a_rule` (a
      `sq.Step` subclass with a public `fit` → one line);
      `test_a_step_without_learned_breaks_a_rule`;
      `test_the_public_api_keeps_the_rules` (`broken(names()) == []` on the real
      package).
- [x] **Step 4: Run** `tools/bin/bazel test //tests/engine:test_api_rules` →
  fails (no `names`, no `broken`).
- [x] **Step 5: Implement** `names()` and `broken()`; regenerate the record
  (`just build local api`).
- [x] **Step 6: Run** `just test local python` → PASS.
- [x] **Step 7: Commit** `test: the API's rules, checked (#82)`.

### Task 2: The C++ step contract

**Files:**
- Create: `engine/src/step/BUILD.bazel` (a `cc_library` as
  `engine/src/expr/BUILD.bazel`), `engine/src/step/step.hpp`,
  `engine/src/step/step.cpp`, `engine/src/step/learned.cpp`
- Create: `engine/tests/step/BUILD.bazel` (a program and its sanitized twin as
  `engine/tests/expr/BUILD.bazel`), `engine/tests/step/test_step.cpp`
- Modify: `engine/bazel/skipped_on_windows.txt` (both programs, every section
  that lists `expr_test`, its reason); `docs/architecture/layout.md`

**Interfaces:**
- Consumes: `sq::expr::Tree`, `expr::column`, `expr::constant`
  (`engine/src/expr/tree.hpp`); `sq::core::StepError`
  (`engine/src/core/error.hpp`).
- Produces, in `namespace sq::step` (`step/step.hpp`):
  - `struct Field { std::string name; duckdb::LogicalType type; };`,
    `using Schema = std::vector<Field>;`
  - `struct Learn { std::string name; expr::Tree aggregate; };`,
    `using Learns = std::vector<Learn>;` — one column's learned values, in
    the order `to_learn` gave them.
  - `struct Output { std::string label; expr::Tree expression; };` and
    `using Applied = std::variant<expr::Tree, std::vector<Output>>;` — one
    expression replaces the column; outputs (a mapping's items in order, or
    pairs) make `<column>_<label>`, `""` the column itself.
  - `struct ColumnValues { std::string column;
    std::vector<std::pair<std::string, duckdb::Value>> values; };`,
    `using Values = std::vector<ColumnValues>;` — what a step learned, by column
    in its input order.
  - `class Learned` — a column's learned values as `to_apply` sees them:
    `static Learned references(std::string_view stage,
    std::span<const std::pair<std::string, std::string>> slots);`
    (name → `"<stage>"."<slot>"`),
    `static Learned constants(const ColumnValues &values);` (each scalar a
    constant with its exact type, a LIST value kept as a `duckdb::Value` for the
    bindings to give as a list);
    `const duckdb::ParsedExpression &operator[](std::string_view name) const;`
    (throws `core::StepError` "nothing named '<name>' was learned", the old
    text), `const duckdb::Value *value(std::string_view name) const;` (null for
    a reference), `std::vector<std::string> names() const;`.
  - `class Step` — the contract a C++ or Python step implements:
    `virtual std::string name() const = 0;` (its default name),
    `virtual std::vector<std::string> inputs(const Schema &schema) const = 0;`,
    `virtual Learns to_learn(const Field &x) const = 0;` (empty: learns
    nothing),
    `virtual Applied to_apply(const Field &x, const Learned &learned)
    const = 0;`,
    `virtual void after_learn(const Values &values) const {}`,
    `virtual bool learns() const = 0;` (false for a step with no `to_learn`),
    `virtual ~Step() = default;`.
  - `void refuse_reserved(std::string_view class_name,
    std::span<const std::string> defined);`
    — throws `core::StepError` with the guard's message (spec §4.2), for the
    first of `learn`, `apply` the class defines.

- [x] **Step 1: Write the failing tests** in `test_step.cpp`:
  `"a learned value is a reference to its slot while a chain learns"`
  (`Learned::references("l01_scale", {{"center", "v0"}})["center"]` prints
  `l01_scale.v0`); `"a learned value is a constant once known"` (a DOUBLE
  41.2 prints as DuckDB reads it back, a DECIMAL(5,2) keeps its type);
  `"a name nothing learned is refused"` (the old message);
  `"a step defining learn is refused when its class is made"` (the message of
  spec §4.2, byte for byte, `Fix: rename learn to to_learn.`);
  `"a step defining apply is refused too"`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/step:all` → fails to
  build.
- [x] **Step 3: Implement** the library and the tests' BUILD, `sq_checks()`.
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit** `feat: the step contract in C++ (#82)`.

### Task 3: The compositor's learn query

**Files:**
- Create: `engine/src/compose/BUILD.bazel`, `engine/src/compose/compose.hpp`,
  `engine/src/compose/input.cpp`, `engine/src/compose/learn.cpp`
- Create: `engine/tests/compose/BUILD.bazel`,
  `engine/tests/compose/test_learn.cpp`
- Modify: `engine/bazel/skipped_on_windows.txt`, `docs/architecture/layout.md`

**Interfaces:**
- Consumes: Task 2's `sq::step`.
- Produces, in `namespace sq::compose` (`compose/compose.hpp`):
  - `struct Input { duckdb::unique_ptr<duckdb::QueryNode> query;
    step::Schema schema; };`
  - `Input input(duckdb::Connection &con, std::string_view sql);` — the
    input's SQL (a relation's `sql_query()`) parsed once by DuckDB's parser
    with the connection's options, bound once (`Connection::Prepare`) for its
    schema.
  - `struct Placed { const step::Step *step; int position; std::string name;
    std::vector<std::string> columns; };`
    — a step in a chain, its chosen columns.
  - `std::vector<Placed> place(std::span<const step::Step *const> steps,
    const step::Schema &schema);`
    — positions from 1; the schema a later step sees is the earlier steps'
    output; Part 1 binds each data stage once to learn it (chains in Part 1 are
    short; Part 3's column graph replaces it).
  - `duckdb::unique_ptr<duckdb::SelectStatement> learn_statement(
    const Input &input, std::span<const Placed> chain);`
    — the CTE map of spec §4.3: `source`, a data stage `sNN_<name>` and a
    `MATERIALIZED` learn stage `lNN_<name>` (slots `v0`, `v1`, …, and `n`, the
    rows) per step that learns; one row back.
  - `std::vector<step::Values> learn(duckdb::Connection &con,
    const Input &input, std::span<const Placed> chain);`
    — runs the statement as a tree
    (`Connection::Query(unique_ptr<SQLStatement>)`), refuses a step whose `n` is
    0 with the old message
    (`"<step> (step <n>) learned from no rows: the data reaching it is
    empty, so there is nothing to learn. Fix: pass data with at least one
    row."`,
    as a `StepError`), and unpacks one `Values` per step, in chain order (an
    empty `Values` for a step that learns nothing), each step's `after_learn`
    called.
  - The one place an aggregate is rendered (#99's seam):
    `expr::Tree render(const duckdb::ParsedExpression &aggregate);` in
    `compose.hpp`, identity in Part 1 but for the markers of Task 4.

- [x] **Step 1: Write the failing tests** in `test_learn.cpp`, each with a
  stub `step::Step` learning `favg(present(x))` over chosen columns:
  `"a step alone learns in one statement"` (one row, the mean of `(1), (2),
  (3)` is 2.0); `"two steps learn in one statement, the second from the
  first's output"` (a stub that adds 1 applied before the mean: 3.0);
  `"a column named with a quote, a space or a reserved word is learned under
  its own name"` (`a"b`, `my col`, `order`); `"Age and age are two columns"`;
  `"a step learning from no rows is refused"` (the old message);
  `"a step that learns nothing has no learn stage"` (the statement's CTE map
  holds no `l01_`); `"the learn statement is a tree, not text"` (a spy: no
  call of DuckDB's parser while `learn` runs, with `ClientContext`'s query
  logging or the parser counted).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` → fails
  to build.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit**
      `feat: the compositor learns a chain in one statement (#82)`.

### Task 4: Two passes, and the apply query that reads back

**Files:**
- Create: `engine/src/compose/passes.cpp`, `engine/src/compose/apply.cpp`
- Create: `engine/tests/compose/test_passes.cpp`,
  `engine/tests/compose/test_apply.cpp`

**Interfaces:**
- Consumes: Task 3's; G1's markers `expr::std_marker`, `expr::var_marker`
  (`engine/src/expr/helpers.hpp`).
- Produces, in `sq::compose`:
  - `learn_statement` and `render` extended: a learned value holding
    `__sqlearn_std(x)` or `__sqlearn_var(x)` anywhere is found by walking its
    tree with an explicit stack and learned in two stages beside its learn
    stage, as ADR 0078 states (the compensated mean, then
    `favg((x - mean) ^ 2)`, exactly 0 when `min = max` and finite; the square
    root for `std`); a marker found in a value that is not a learned value's
    tree is a `core::Error` (a bug). Any other marker (`__sqlearn_quantile`,
    `__sqlearn_mode`) is refused as a `core::UserError` naming it, until Part 2.
  - `duckdb::unique_ptr<duckdb::SelectStatement> apply_statement(
    const Input &input, std::span<const Placed> chain,
    std::span<const step::Values> values);`
    — each step's `to_apply` with `Learned::constants`, its outputs named
    `<column>_<label>` (ADR 0035), untouched columns passed through in their
    order, no learn stage.
  - `std::string apply_sql(const duckdb::SelectStatement &statement,
    duckdb::Connection &con);`
    — DuckDB's `ToString`, then checked: the text bound on `con` gives the same
    names and types as the tree; a difference is a `core::Error` naming the
    column and both types.

- [x] **Step 1: Write the failing tests**: in `test_passes.cpp`,
  `"the standard deviation is two compensated passes"` (of `[1, 2, 3, 4]`
  is `sqrt(1.25)` exactly; of 100,000 copies of `1/3` is exactly 0);
  `"a variance and a standard deviation of one column share their passes"`;
  `"a quantile marker is refused until Part 2"`. In `test_apply.cpp`,
  `"a learned value written into the apply query reads back as the same
  type"`, a table over every type a step may learn: BOOLEAN, the signed and
  unsigned integers from TINYINT to HUGEINT, FLOAT and DOUBLE (with NaN,
  -0.0, the smallest subnormal), DECIMAL(18,3) and DECIMAL(38,10), VARCHAR
  (a quote, a backslash, non-ASCII), BLOB, DATE, TIME, TIMESTAMP,
  TIMESTAMP_NS, TIMESTAMPTZ, INTERVAL, UUID, an ENUM, a LIST of TINYINT, a
  STRUCT and a MAP of TINYINT (G2's case), an ARRAY; for each, `apply_sql`'s
  text bound gives the tree's type and the same value. A type that cannot
  read back: passed as a prepared parameter or refused with a `Fix:`, the
  test deciding, recorded in the commit message. `"untouched columns pass
  through in their order"`; `"apply has no learn stage"`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` → fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit** `feat: the two passes and the apply query (#82)`.

### Task 5: `sq.Step`, `.learned`, `learn` and `apply`

**Files:**
- Create: `engine/src/bindings/steps.cpp`, `engine/src/bindings/steps.hpp`
- Modify: `engine/src/bindings/module.cpp` (add the steps),
  `engine/src/bindings/inputs.cpp` and `.hpp` (`read(data, *, learning,
  keyed)`), `engine/src/bindings/BUILD.bazel`, `src/sqlearn/_native.pyi`
- Create: `src/sqlearn/_steps.py` (the docstrings of `Step`, `Learned`);
  modify `src/sqlearn/__init__.py` (`Step`)
- Create: `tests/library/test_step.py`; modify `tests/library/BUILD.bazel`,
  `tests/public_api.txt`

**Interfaces:**
- Consumes: Tasks 2 to 4; `bindings::read` (`inputs.hpp`), `session()`,
  `to_python`, `from_python` (`expressions.hpp`), `guarded`.
- Produces, in Python:
  - `sqlearn.Step(cols=None, *, to_learn=None, to_apply=None, keep=False,
    suffix=None)`,
    subclassable; a subclass's `to_learn(self, x)` and
    `to_apply(self, x, learned)` (one argument: `learned` ignored, the old
    callable form) are called by the bindings through a `step::Step` that wraps
    the Python object; `x` is a `duckdb.ColumnExpression`; returns converted by
    `from_python`. Defining `learn` or `apply` is refused in `__init_subclass__`
    by `step::refuse_reserved`.
  - `Step.learn(data) -> Step` (self); `Step.apply(data, out=None)`;
    `Step.learned` (a `Learned`); `Step.after_learn(learned)` (a no-op);
    `repr()` as spec §4.1 (settings; and the table once learned).
  - `sqlearn._native.Learned`: `learned.<name>` gives a dict keyed by column;
    `learned["<column>"]` gives that column's values, whose `.<name>` is a
    Python value (Python's value of the `duckdb.Value`: float, int, str,
    list, a zoned timestamp in UTC); inside `to_apply` the same names give
    `duckdb.Expression` (a list stays a list); no public method; `repr()` a
    table, one row a column. Empty, not refused, on a step that learns
    nothing.
  - `read(data, *, learning=False, keyed=True)`: `keyed=False` skips the
    content key and the stable key (both `None`), for `learn` and `apply`.
- `learn` runs on the session's connection, under its lock, with the GIL
  released while DuckDB runs; `apply` before `learn` on a step that learns is
  refused (`"<name> has not learned yet. Why: apply writes in the values
  learn computes. Fix: <name>.learn(data) first."`); a learned column missing
  from the data to apply is refused, naming it.

- [x] **Step 1: Write the failing tests** in `test_step.py`:
  `test_a_user_step_learns_and_applies` (a `Clip` as spec §4.2 on
  `(1), (50), (100)` clips to its 1% and 99% quantiles — use `sq.agg.min`
  and `sq.agg.max` in Part 1, quantiles arrive in Part 2);
  `test_learn_returns_the_step`; `test_learned_by_name_gives_every_column`
  and `test_learned_by_column_gives_python_values`;
  `test_a_step_defining_learn_is_refused_when_its_class_is_made` (the exact
  message); `test_apply_before_learn_is_refused` (the message);
  `test_a_step_that_learns_nothing_applies_without_learn`
  (`sq.Step(to_apply=lambda x: sq.fn.upper(x))`), and its `learned` is empty;
  `test_learning_from_another_steps_apply_is_one_query` (the
  upper-casing step's `apply` passed to a step learning `sq.agg.max`: the
  value of the upper-cased rows, and `con.sql`'s query log shows one query
  for the learn); `test_extra_and_reordered_columns_pass_through`;
  `test_a_learned_column_missing_from_the_data_is_refused`;
  `test_to_learn_returning_no_mapping_is_a_step_error` (step and method
  named); `test_two_threads_learn_their_own_steps`;
  `test_learn_takes_no_content_key` (a spy on G2's hash counter: no full read
  for the key).
- [x] **Step 2: Run** `just test local python` → fails (no `sqlearn.Step`).
- [x] **Step 3: Implement**; add `sqlearn.Step` to `tests/public_api.txt`.
- [x] **Step 4: Run** `just test local python` and `just test local engine` →
  PASS.
- [x] **Step 5: Commit** `feat: sq.Step, learned values, learn and apply (#82)`.

### Task 6: The output kinds and `sq.out`

**Files:**
- Create: `src/sqlearn/out.py` (`parquet`, `csv`, `json`, their docstrings
  from `old_python/src/sqlearn/_output.py`)
- Modify: `engine/src/bindings/steps.cpp` (the `out=` conversion),
  `src/sqlearn/__init__.py` (`out`), `tests/public_api.txt`
- Create: `tests/library/test_out.py`
- Delete: `old_python/src/sqlearn/_output.py`, `old_python/src/sqlearn/out.py`
  and their old tests

**Interfaces:**
- Produces: `apply(data, out=None)` hands back, for `out` (or the session's
  default, `get_config().out`): `None` the lazy `duckdb.DuckDBPyRelation`;
  `"pandas"`, `"polars"`, `"arrow"` DuckDB's own conversions; `"numpy"` a
  dict of arrays; `sqlearn.out.parquet(path)`, `.csv(path)` (a header),
  `.json(path)` (one object a line) an `_native.Output` that DuckDB writes by
  `COPY ... TO`, returning the path. A missing library or an unknown `out` is
  refused with the old message. The C++ builds the `COPY` as a tree
  (`duckdb::CopyStatement`), never text.

- [x] **Step 1: Write the failing tests** in `test_out.py`: one per kind;
  `test_a_file_is_written_by_duckdb_and_its_path_returned` (Parquet, CSV,
  JSON, each read back equal); `test_the_sessions_default_out_is_used`;
  `test_an_unknown_out_is_refused`; `test_a_path_with_a_quote_and_a_space`.
- [x] **Step 2: Run** `just test local python` → fails.
- [x] **Step 3: Implement**; record `sqlearn.out` and its names.
- [x] **Step 4: Run** `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: the output kinds and sq.out (#82)`.

### Task 7: `sq.scale.standard`, validated

**Files:**
- Create: `engine/src/steps/BUILD.bazel`, `engine/src/steps/scale.hpp`,
  `engine/src/steps/scale.cpp`, `engine/tests/steps/BUILD.bazel`,
  `engine/tests/steps/test_scale.cpp`
- Modify: `engine/src/bindings/steps.cpp` (`_native.scale_standard`),
  `src/sqlearn/_steps.py` (the group `scale`, the docstring of `standard`
  from `old_python/src/sqlearn/preprocessing/scale.py`),
  `src/sqlearn/__init__.py` (`scale`), `tests/public_api.txt`
- Create: `tests/library/test_scale.py`,
  `validation/sqlearn/preprocessing/validate_scale.py` (its standard cases
  ported from `old_python/validation/sqlearn/preprocessing/validate_scale.py`),
  its results file, its registration as `agg`'s
- Modify: `docs/architecture/engine-inventory.md` (the steps' rows begun)

**Interfaces:**
- Consumes: Tasks 2 to 6; G1's `expr::build` (`favg`, the std marker) and
  `sqlearn._group.Group`.
- Produces: `sqlearn.scale.standard(*names, cols=None, keep=False, suffix=None)`
  — a `steps::Scale` (static, `name()` `"standard"`): numeric columns by
  default, a non-numeric one chosen refused with the old `_numeric_inputs`
  message; learns `center` (`favg(present(x))::DOUBLE`), `scale` (the
  standard deviation, 1.0 where scikit-learn's `_is_constant_feature` test
  holds, the old `_constant`), `infinite`; `after_learn` refuses an
  all-missing column and infinity with the old messages
  (`old_python/src/sqlearn/preprocessing/_missing.py`); applies
  `(x::DOUBLE - center) / scale`. `center`, `spread` and `feature_range` join
  in Part 2, with the sort their other values need.

- [x] **Step 1: Write the failing tests**: in `test_scale.cpp`, `"a constant
  column is divided by one"`, `"the scale is the population standard
  deviation"`; in `test_scale.py`, `test_scaling_matches_the_learned_values`,
  `test_nan_and_null_are_left_out_and_null_stays_null` (a float column with
  NaN, NULL and -0.0), `test_an_all_missing_column_is_refused_at_learn`,
  `test_infinity_is_refused_at_learn`, `test_a_text_column_chosen_is_refused`,
  `test_learned_is_a_table_of_center_and_scale`.
- [x] **Step 2: Run** `just test local engine` and `just test local python` →
  fail.
- [x] **Step 3: Implement**, then port the validation: scikit-learn's
  `StandardScaler` on the old datasets' cases, the old bounds (2 ULPs for the
  divisor, ADR 0078), `just build local results` for its results file.
- [x] **Step 4: Run** `just test local engine`, `just test local python`,
  `just validate local preprocessing` → PASS.
- [x] **Step 5: Commit** `feat: sq.scale.standard, validated (#82)`.

### Task 8: Part 1's close

**Files:**
- Modify: `docs/plans/2026-12-17-native-engine-g3.md` (Part 1 ticked),
  `HANDOFF.md`, `docs/architecture/engine-inventory.md`

- [x] **Step 1: Run** `just check local all`, `just validate local
  preprocessing`, `just verify local`, then `just loop`; name every failure.
- [x] **Step 2: Request** a whole-branch review
      (superpowers:requesting-code-review); fix what it finds, re-reviewed.
- [x] **Step 3: Commit** `docs: G3 Part 1 built (#82)`, and put the merge to
  Tomas.
