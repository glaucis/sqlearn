---
type: task
tags: [native-engine, phase4, steps, compositor, quantiles, impute, cpp, implementation-plan]
summary: "Part 2 implementation plan for native engine G3: the exact quantiles' one sort, the mode, nested aggregates in levels, the scaler's center, spread and feature_range, and sq.impute without its indicator, each validated against scikit-learn."
related: [docs/plans/archived/2026-12-17-native-engine-g3.md, docs/plans/archived/2026-12-17-native-engine-g3-part-1.md, docs/specs/archived/native-engine-g3-steps.md, docs/adr/0078-how-aggregates-learn.md, docs/adr/0102-the-apis-names.md, engine/src/compose/compose.hpp, engine/src/compose/stages.hpp, engine/src/compose/passes.cpp, engine/src/steps/scale.hpp, engine/src/bindings/steps.cpp, src/sqlearn/_steps.py]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, compositor, quantiles, impute, cpp, implementation-plan], archived: false}}
mdindex: [qmd=1cff7c]
---
# Native engine, G3, Part 2: quantiles, modes and levels — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every aggregate `sq.agg` builds learns: exact quantiles by one
sort a learn stage, the mode, aggregates nested at any depth in levels; the
scaler takes `center`, `spread` and `feature_range`; `sq.impute` and its
shortcuts (`mean`, `median`, `mode`, `constant`) work alone, validated
against scikit-learn. The indicator is Part 3's.

**Architecture:** As Part 1 built it
([index plan](2026-12-17-native-engine-g3.md)). The compositor
(`engine/src/compose`) learns a step's values in one statement; Part 1's
`detail::Passes` (`passes.cpp`, `stages.hpp`) finds the standard deviation's
and variance's markers by walking trees and adds their stages. Part 2 adds
the quantile, mode and level stages beside it, in the same shape: markers
found by walking with an explicit stack, aggregates known by DuckDB's
catalogue, each staged value read per row inside an aggregate and once
(`any_value`) outside one. The imputer is a C++ step in `engine/src/steps`,
built from Python as the scaler is (`_sqlearn_native`, `native_step` in
`engine/src/bindings/steps.cpp`).

**Tech Stack:** C++23, DuckDB 2.0's C++, nanobind, Catch2, RapidCheck,
pytest, scikit-learn and numpy (validation only), Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../../specs/archived/native-engine-g3-steps.md)
(§4.3 the compositor, §4.6 the three steps, §4.8 tests); ADR 0078 states how
every aggregate learns.

## Global Constraints

The index plan's, all of them, and its "Carried to later parts" items for
Part 2, each owned by a task below.

## Review Focus

The index plan's lines, and Part 2's own:

- **An even count, a single value, and only missing values** for a median:
  the two middle values averaged; the one value; the all-missing refusal at
  `learn`, not a NULL. Owned by Task 1.
- **Many columns' medians in one step** (200 columns): one sort, one window,
  one stage, not one sort a column (ADR 0078: two sorts in one statement hold
  memory together). Owned by Task 1.
- **A mode tie** (two values equally often): the smallest wins, as
  scikit-learn's `most_frequent`; a text column's mode stays text, an
  integer's stays its integer type. Owned by Task 2.
- **A nested aggregate whose inner value is missing** (`mean(x - median(x))`
  on an all-NULL column): NULL fed to the outer aggregate as ADR 0078 says,
  then the step's own refusal. Owned by Task 3.
- **Imputing a text column with a number, an ENUM column with a text not
  among its values, a column with no missing value**: the old refusals and
  the old no-op, byte for byte where the case exists. Owned by Task 5.

---

### Task 1: The exact quantiles' one sort

**Files:**
- Create: `engine/src/compose/sort.cpp`; modify `engine/src/compose/stages.hpp`,
  `engine/src/compose/learn.cpp`, `engine/src/compose/passes.cpp` (the
  quantile marker no longer refused), `engine/src/compose/BUILD.bazel`
- Create: `engine/tests/compose/test_sort.cpp`; modify
  `engine/tests/compose/BUILD.bazel`

**Interfaces:**
- Consumes: G1's `expr::quantile_marker` (`__sqlearn_quantile(present(x), q,
  method)`, `engine/src/expr/helpers.hpp`), Part 1's `detail::Frame`,
  `detail::Passes` and the learn statement's shape.
- Produces: every quantile marker of a learn stage learned by one sort, in a
  stage `lNN_<name>_quantile` (the name Part 4's out-of-memory message looks
  for), as the old `_quantile_ctes` and ADR 0078 state it: one `UNION ALL`
  of tagged branches (each sorted expression cast to DOUBLE, NULL and NaN
  left out), per-tag counts and ranks (numpy's `linear` and
  `averaged_inverted_cdf`, the old `_ranks`), one `row_number() OVER
  (ORDER BY t, x)` with no partition, the needed ranks kept and gathered into
  a list indexed by quantile; the marker becomes a read of that list.
  `approx=True` stays DuckDB's `approx_quantile` (G1 builds it), learned as a
  plain aggregate.

- [x] **Step 1: Write the failing tests** in `test_sort.cpp`, each against
  numpy's values written in the test: `"the median of an even count averages
  the two middle values"` (`[1, 2, 3, 4]` → 2.5); `"the median of one value
  is that value"`; `"NULL and NaN are left out of a quantile"`; `"the linear
  and averaged_inverted_cdf methods match numpy"` (q = 0.1, 0.25, 0.9 on
  `[1, 2, 3, 4, 5, 6, 7]`); `"every quantile of a learn stage shares one
  sort"` (200 columns' medians: the statement holds one `WINDOW`, asserted
  on DuckDB's plan, and the values are right); `"a quantile of a column with
  only missing values is NULL"` (the step then refuses it); `"iqr learns as
  two quantiles of one sort"`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` →
  fail (the marker refused).
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit**
      `feat: exact quantiles by one sort a learn stage (#82)`.

### Task 2: The mode, and every type a mode learns read back

**Files:**
- Create: `engine/src/compose/mode.cpp`; modify `stages.hpp`, `learn.cpp`,
  `passes.cpp`, `BUILD.bazel`
- Create: `engine/tests/compose/test_mode.cpp`; modify
  `engine/tests/compose/test_apply.cpp`

**Interfaces:**
- Consumes: G1's `expr::mode_marker` (`__sqlearn_mode(present_value(x))`).
- Produces: each mode marker learned in a stage `lNN_<name>_mode`, as the
  old `_mode_ctes`: `GROUP BY` the value, then `min_by(x, row(-count, x))`,
  so the smallest value wins a tie; the value keeps its column's type.

- [x] **Step 1: Write the failing tests**: in `test_mode.cpp`, `"the mode is
  the most frequent value"`, `"a tie goes to the smallest value"` (text and
  numbers), `"the mode keeps its column's type"` (TINYINT, DATE, VARCHAR, an
  ENUM), `"NULL is no mode"`, `"several columns' modes in one step"`. In
  `test_apply.cpp`, the read-back type table widened to every type a mode
  can learn (the index plan's carried item): TIMETZ, TIMESTAMP_S,
  TIMESTAMP_MS, TIME_NS, BIT, BIGNUM, UNION, and a constant nested 250
  levels deep, its time asserted linear (the depth doubled takes less than
  four times as long), the spec's §8 note.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` → fail.
- [x] **Step 3: Implement.** A type that cannot be written so it reads back:
  as Part 1's Task 4 ruled, a prepared parameter or a refusal with a `Fix:`,
  the test deciding, stated in the commit message.
- [x] **Step 4: Run** `just test local engine` → PASS.
- [x] **Step 5: Commit** `feat: the mode, every type it learns read back (#82)`.

### Task 3: Aggregates nested in levels

**Files:**
- Create: `engine/src/compose/levels.cpp`; modify `stages.hpp`, `learn.cpp`,
  `passes.cpp`, `sort.cpp`, `mode.cpp`
- Create: `engine/tests/compose/test_levels.cpp`

**Interfaces:**
- Produces: ADR 0078's levels. An aggregate's level is 1 when its argument
  holds none, else one more than the highest inside it; every aggregate of a
  level, over all the step's columns, shares that level's passes (a plain
  stage, a sort, a mode stage, the two passes); an inner value is complete
  before the outer argument is computed on any row; a missing inner value is
  fed as NULL; a user's own DuckDB aggregate is learned as written. The
  standard deviation and variance now take any argument (Part 1's refusal of
  an aggregate inside them lifted). Still refused: an aggregate inside the
  target-statistics marker (ADR 0051), and the marker itself until a step
  that learns from the target (G6). The aggregate lookup in `Passes`
  catches DuckDB's "not found" alone, not every `duckdb::Exception` (carried
  item).

- [x] **Step 1: Write the failing tests**, each value against numpy in the
  test: `"mean(abs(x - median(x))) learns in two levels"`; `"iqr(x) /
  median(x) shares one sort"`; `"std(x - mean(x)) is learned as written"`
  (no algebra, ADR 0078); `"a standard deviation inside a standard
  deviation"`; `"a quantile of an expression holding a standard
  deviation"`; `"a missing inner value is NULL to the outer aggregate"`;
  `"an aggregate inside the target-statistics marker is refused"` and
  `"the target-statistics marker is refused until a step learns from the
  target"` (carried); `"an interrupt during the aggregate lookup is not read
  as 'not an aggregate'"`; `"a later step's refusal leaves no earlier step
  told"` (carried: a chain whose second step refuses in `after_learn`, the
  first's `after_learn` never called, failing under Part 1's first order).
  A RapidCheck property, `"any nesting sq.agg builds learns the value DuckDB's
  own aggregates give"`: generated nestings up to depth 4 of `mean`, `median`,
  `std`, `var`, `min`, `max`, `quantile` over small columns, compared with the
  same nesting written in DuckDB's own functions over a materialised table
  (no DuckDB-linked fuzz target exists, G1's and G2's call; the property is
  the spec §4.8's fuzzing for the tree walk).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/compose:all` → fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine` → PASS (the sanitized program
  sized from its slowest place).
- [x] **Step 5: Commit** `feat: aggregates nested in levels (#82)`.

### Task 4: The scaler's `center`, `spread` and `feature_range`

**Files:**
- Modify: `engine/src/steps/scale.hpp`, `scale.cpp`,
  `engine/src/bindings/steps.cpp` (`native_step` reads the settings),
  `src/sqlearn/_steps.py` (`Scale`, `ScaleGroup.standard`),
  `tests/public_api.txt`
- Modify: `engine/tests/steps/test_scale.cpp`, `tests/library/test_scale.py`,
  `validation/sqlearn/preprocessing/validate_scale.py` and its results

**Interfaces:**
- Produces: `sqlearn.scale.standard(*names, cols=None, center=DEFAULT,
  spread=DEFAULT, feature_range=DEFAULT, keep=False, suffix=None)` as the
  old `Scale` with `method="standard"` took them
  (`old_python/src/sqlearn/preprocessing/scale.py`): `center` and `spread` an
  aggregate (`sq.agg.median`), its name, or None (0, and 1); `feature_range`
  `(a, b)` or None; a value equal to the method's own stored as `"default"`;
  the old messages for a value that is not one; `.learned.center` and
  `.learned.scale` only where a centre and a spread exist. The constant rule:
  the standard deviation by its variance's rounding bound, any other spread
  below ten machine epsilons (the old `_constant`). The aggregates go through
  the C++ catalogue of G1 (`agg::lookup`, `expr::build`), never Python.

- [x] **Step 1: Write the failing tests**: `test_center_median_and_spread_iqr`
      (against numpy), `test_center_none_divides_only`,
      `test_feature_range_stretches_onto_a_b`,
      `test_a_value_equal_to_the_default_is_stored_as_default`,
      `test_a_setting_that_is_no_aggregate_is_refused` (the old message); in
      C++, `"a near-constant column counts as constant"`
      (`(1.0), (1.0000000000000002)`: its variance non-zero, under the bound;
      carried item) and
      `"any spread but the standard deviation counts as constant below ten epsilons"`.
- [x] **Step 2: Run** `just test local engine`, `just test local python` →
  fail.
- [x] **Step 3: Implement**; extend the validation with the old runner's cases
  for these settings (if the old runner has none for `standard` with them,
  the median-centred, iqr-spread case against scikit-learn's `RobustScaler`
  with `with_centering` as numpy computes it); `just build local results`.
- [x] **Step 4: Run** `just test local engine`, `just test local python`,
  `just validate local preprocessing` → PASS.
- [x] **Step 5: Commit**
      `feat: the scaler's center, spread and feature_range (#82)`.

### Task 5: `sq.impute` without the indicator

**Files:**
- Create: `engine/src/steps/impute.hpp`, `impute.cpp`; modify
  `engine/src/steps/BUILD.bazel`
- Modify: `engine/src/bindings/steps.cpp` (`native_step` builds
  `impute`), `src/sqlearn/_steps.py` (`Impute`, `ImputeGroup`, `impute`),
  `src/sqlearn/__init__.py`, `tests/public_api.txt`
- Create: `engine/tests/steps/test_impute.cpp`, `tests/library/test_impute.py`;
  the new Python test's 3.13 and 3.14 twins in
  `engine/bazel/skipped_on_windows.txt` beside `test_step`'s, every section

**Interfaces:**
- Produces: `sqlearn.impute(*names, value=<median>, cols=None, keep=False,
  suffix=None)` and `sqlearn.impute.mean(...)`, `.median(*names,
  approx=False, ...)`, `.mode(...)`, `.constant(v, *names, ...)`, as the old
  `ImputeGroup` (`old_python/src/sqlearn/preprocessing/impute.py`), the
  `indicator` setting and shortcut left for Part 3; a static C++ step
  `steps::Impute`. `value`: an aggregate, its name, a constant,
  `sq.fn.const(...)`, or a dict per column; `cols` by default the columns
  the value suits (the old `_suits`), a chosen column it does not suit
  refused (`_check_suits`), an ENUM column given a text not among its values
  refused (`_check_declared`). Learns `value` and, for a numeric aggregate,
  `infinite`; refuses an all-missing column and infinity at `learn` (the
  old messages in the what/Why/Fix form, as Part 1 ruled). Applies the old
  `_fill`: a numeric aggregate or number as `CASE WHEN is_missing(x) THEN v
  ELSE x::DOUBLE END`; a text constant replacing only NULL, cast back to the
  ENUM where needed; `mode`, `min` and `max` keeping the column's type; NaN
  missing only in FLOAT and DOUBLE columns.

- [x] **Step 1: Write the failing tests** in `test_impute.py`: one per value
      kind (median, mean, mode, a number, a text, `sq.fn.const`, a dict);
      `test_the_median_is_exact_unless_approx`;
      `test_nan_is_missing_only_in_floating_columns`;
      `test_a_text_column_given_a_number_is_refused` (old message);
      `test_an_enum_column_given_a_text_not_among_its_values_is_refused`;
      `test_mode_keeps_the_column_type`;
      `test_a_column_with_nothing_missing_is_unchanged`;
      `test_an_all_missing_column_is_refused_at_learn`;
      `test_infinity_is_refused_at_learn`; `test_learned_value_by_column`;
      `test_imputing_then_scaling_by_hand_is_one_query`
      (`sq.scale.standard().learn(sq.impute.median().apply(t))`: the same centre
      as scaling the imputed rows written to a table, and one learn query); in
      C++, `"the fill of each value kind"`,
      `"the columns the value suits by default"`.
- [x] **Step 2: Run** `just test local engine`, `just test local python` →
  fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine`, `just test local python` →
  PASS.
- [x] **Step 5: Commit** `feat: sq.impute, its values and shortcuts (#82)`.

### Task 6: The imputer validated, and the carried tests

**Files:**
- Create: `validation/sqlearn/preprocessing/validate_impute.py` (ported from
  `old_python/validation/sqlearn/preprocessing/validate_impute.py`, its
  median, mean, mode and constant cases; the indicator's for Part 3), its
  results; `tests/validation/test_validate_preprocessing.py` (the runner's
  rules, as `agg`'s, carried item)
- Modify: `tests/library/test_step.py` (carried: a learning read of a database
  file's table edited in place warns on the unkeyed path)

- [x] **Step 1: Write the failing tests**: the runner-rules test; the
  unkeyed-warning test.
- [x] **Step 2: Run** → fail where the code lacks it, pass where it only
  lacked a test (say which in the report).
- [x] **Step 3: Port the validation**: scikit-learn's `SimpleImputer` for each
  strategy, the exact median and mean as the old runner computed them
  (`Fraction`, `_cases.exact_median`), the old bounds; `just build local
  results`.
- [x] **Step 4: Run** `just validate local preprocessing`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `test: sq.impute validated against scikit-learn (#82)`.

### Task 7: Part 2's close

**Files:**
- Modify: `docs/plans/2026-12-17-native-engine-g3.md` (Part 2 ticked, its
  carried items done or moved), `HANDOFF.md`,
  `docs/architecture/engine-inventory.md`

- [x] **Step 1: Run** `just check local all`, `just validate local
  preprocessing`, `just verify local`, then `just loop`; name every failure.
- [x] **Step 2: Request** a whole-branch review
  (superpowers:requesting-code-review); fix what it finds, re-reviewed.
- [x] **Step 3: Commit** `docs: G3 Part 2 built (#82)`, write Part 3's plan,
  and put the merge to Tomas.
