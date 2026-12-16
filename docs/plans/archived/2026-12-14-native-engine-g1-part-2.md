---
type: task
tags: [native-engine, g1, implementation-plan, sq-fn, sq-agg, fuzzing, validation, bazel]
summary: "Implementation plan for Part 2 of the native engine G1 milestone: group method column reading, sq.fn, sq.agg built-ins and user-built Aggregate, the validation runner, fuzzing, and the close with docs, ADR and deleting old Python."
related: [docs/plans/archived/2026-12-14-native-engine-g1.md, docs/specs/archived/native-engine-g1-expressions-and-names.md, docs/plans/archived/2026-12-14-native-engine-g1-part-1.md, engine/src/bindings/expressions.cpp, src/sqlearn/_group.py, engine/src/group/group.cpp, src/sqlearn/fn.py, src/sqlearn/agg/aggregates.py, engine/src/agg/agg.cpp, validation/sqlearn/agg/validate_agg.py, engine/fuzz/BUILD.bazel]
mdindex: [type=0ebb42, tags=866a06, summary=75a57d, qmd=ae9722, related=7fd447]
qmd: {metadata: {type: task, tags: [native-engine, g1, implementation-plan, sq-fn, sq-agg, fuzzing, validation, bazel], archived: true}}
---
# Native engine, G1, Part 2: the user-facing names and the close

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** The group methods' column reading, `sq.fn`, `sq.agg`'s built-ins and
the user-built `Aggregate`, the aggregates' validation runner, the fuzzing,
and the close: docs, the ADR, the specs corrected, the old Python deleted.

**Architecture:** As the index plan
([2026-12-14-native-engine-g1.md](2026-12-14-native-engine-g1.md)); this part
builds on Part 1's `sq::expr`, `sq::bindings::to_python`/`from_python`,
`sq::core::UserError`, `sq::names` and `sq::select`.

**Tech Stack:** C++23, DuckDB 2.0's C++ API, nanobind, Catch2, RapidCheck,
pytest, mpmath-free exact references (integers, `Fraction`), Bazel under
`just`.

**Spec:**
[docs/specs/archived/native-engine-g1-expressions-and-names.md](../../specs/archived/native-engine-g1-expressions-and-names.md)

## Global Constraints

The index plan's, all of them.

## Review Focus

The index plan's; Tasks 9 and 11 own its last two lines.

## Carried from Part 1

Part 1 is built and reviewed (archived plan
[2026-12-14-native-engine-g1-part-1.md](2026-12-14-native-engine-g1-part-1.md),
commits `9f1c5676` to `042ccecd`, `just loop` passed on all three). What it
leaves for this part:

- **Task 7 starts with one fix** (the fix wave's re-review, the controller's
  ruling): in `engine/src/bindings/expressions.cpp`'s `from_python`, only a
  parse failure from DuckDB's depth limit becomes a `core::UserError`; any
  other parse failure of text DuckDB's own Python printer wrote stays a
  `core::Error` (an `InternalError` with its report line). The message says
  the limit is DuckDB's default of 1000 and asks for a flatter expression,
  without DuckDB's `SET max_expression_depth` sentence, which would not reach
  sqlearn's parse until G2 (ADR 0098, amended).
- **Callers check users' values first** (the final review): the bridge's
  `from_python` refuses anything but a `duckdb.Expression` as a bug, so
  `sq.fn`, `sq.agg` and a user-built `Aggregate` turn a user's str into a
  column, and refuse any other wrong value as a `TypeError` or `SqlearnError`
  themselves.
- **Deferred minors, for this part's tasks or G1's final review**: `lower`
  reserves 16 bytes per input byte (bound it before Task 12 fuzzes it); the
  sigma's runs tables only spot-checked (an exhaustive three-context test);
  aliases inside a subtree that crosses as SQL text are dropped
  (`BaseExpression::Equals` ignores them); no hostile-name case test through
  that fallback; the bridge's last refusal unreachable from Python, so
  untested; `_name_columns` accepts a 2-character str as a pair; the
  `test_bound_types` pattern needs each `nb::class_` on one line; the warn's
  frame walk does not skip importlib's frames; `import_` per node in
  `to_python`; `quote`'s comment; no Python test of a `" "` column name.
- **Task 13 names** among the known differences: `-K(5)` prints `-5` and an
  output column without an alias is named so; `F("list_value", K(1))` prints
  `[1]`; the spec's "through utf8proc" (§4.3) is a generated table instead.

---

### Task 7: The group methods' column reading

**Files:**
- Create: `engine/src/group/BUILD.bazel` (`sq_group`, no DuckDB),
  `engine/src/group/group.hpp`, `engine/src/group/group.cpp`
- Create: `engine/src/bindings/group.cpp`; modify `module.cpp`, `_native.pyi`
- Create: `src/sqlearn/_group.py` (the bindings' Python face: `Unset`, and the
  calls handing their arguments to C++, no rule of its own)
- Test: `engine/tests/group/test_group.cpp`, `tests/library/test_group.py`
- Delete: `old_python/src/sqlearn/_group.py` and its old unit tests

**Interfaces:**
- Produces, in `namespace sq::group`, the old `_group.py`'s rules as C++ over
  plain values: `columns_arg` (names or `cols=`, a dict only where
  `allow_dict`), `column_names`, `refuse_positionals`, `call_repr` (the
  arguments' Python `repr`s handed in as strings by the binding), each refusal
  a `core::UserError` with the old text.
- `Unset` stays a Python `str` subclass in `src/sqlearn/_group.py` (identity
  is a Python property); the rule "a setting given beside a per-column dict is
  refused" is C++, the binding passing whether each setting `is` its `Unset`.

- [x] **Step 1: Write the failing tests**: in C++, one case a refusal of the
  old module with its exact message, and `call_repr`'s old output for a mixed
  call; in Python, the old `_group` tests that reach behaviour, rewritten
  through `sqlearn._group`.
- [x] **Step 2: Run** `just test local engine` and `just test local python` →
  fail.
- [x] **Step 3: Implement** the group, the binding and `_group.py`.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: the group methods' column reading in C++
  (#82)`.

### Task 8: `sq.fn`

**Files:**
- Create: `engine/src/expr/functions.hpp`, `engine/src/expr/functions.cpp`
- Create: `engine/src/bindings/fn.cpp`; create `src/sqlearn/fn.py` (names and
  docstrings, each calling `_native`); modify `src/sqlearn/__init__.py`,
  `tests/public_api.txt`
- Test: `engine/tests/expr/test_functions.cpp`, `tests/library/test_fn.py`
- Delete: `old_python/src/sqlearn/fn.py` and its old tests

**Interfaces:**
- Consumes: Task 3's `from_python` and `constant_from_python`, Task 4's
  `is_missing`.
- Produces, in `namespace sq::expr`: `abs`, `coalesce`, `exp`, `greatest`,
  `least`, `ln`, `log10`, `lower`, `sqrt`, `upper`, each `Tree f(Tree x)` (or
  `std::vector<Tree>` for the variadic three), the same DuckDB function call as
  the old one; `sq.fn.const` and `sq.fn.is_missing` re-export Task 4's.
- A plain Python argument becomes a constant through `constant_from_python`,
  as the old `_expr(value)` did.

- [x] **Step 1: Write the failing tests**: in Python, one test a function
  asserting the old docstring's text (`str(sq.fn.ln(duckdb.col("a"))) ==
  'ln("a")'`), a test that a plain value is accepted (`sq.fn.greatest("a",
  0)`), and the public names' record; in C++, each function's tree.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement** the functions, the binding and `fn.py` (the old
  docstrings, their doctests run).
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: sq.fn from the engine (#82)`.

### Task 9: `sq.agg`'s built-in aggregates

**Files:**
- Create: `engine/src/agg/BUILD.bazel` (`sq_group`, no DuckDB: the catalogue,
  params, checks, equality, `repr`), `engine/src/agg/agg.hpp`,
  `engine/src/agg/agg.cpp`
- Create: `engine/src/expr/aggregates.hpp`, `engine/src/expr/aggregates.cpp`
  (each aggregate's tree, with Task 4's markers)
- Create: `engine/src/bindings/agg.cpp`; create `src/sqlearn/agg/__init__.py`
  and `src/sqlearn/agg/aggregates.py` (names and docstrings); modify
  `src/sqlearn/__init__.py`, `tests/public_api.txt`
- Test: `engine/tests/agg/test_agg.cpp`,
  `engine/tests/expr/test_aggregates.cpp`, `tests/library/test_agg.py`
- Delete: `old_python/src/sqlearn/agg/` and its old tests

**Interfaces:**
- Produces, in `namespace sq::agg`: `struct Param { std::string name;
  std::variant<double, std::string, bool, std::monostate /* required */>
  value; }`, `class Aggregate` with `name()`, `params()` (defaults left out),
  `numeric_only()`, `with(std::span<const Param>) const` (params merged,
  checked by the old `_check_q`, `_check_method`, `_check_pair`,
  `_check_approx` with their messages), `repr()` (`sq.agg.quantile(q=0.9)`),
  `operator==` and `hash()` over name and params; `const Aggregate
  *lookup(std::string_view name)`; the catalogue of `approx_quantile`,
  `count`, `distinct`, `iqr`, `max`, `maxabs`, `mean`, `median`, `min`, `mode`,
  `present`, `quantile`, `range`, `std`, `var` with the old defaults and
  `METHODS = ("linear", "averaged_inverted_cdf")`.
- Produces, in `namespace sq::expr`: `Tree build(const agg::Aggregate &a,
  Tree column);` — the old expression of each (missing values, NULL and NaN,
  left out; the exact quantiles, mode, std and var as markers).
- The Python `Aggregate` objects: called with a column, its expression;
  without one, a new aggregate with params merged; equal and hashing alike for
  equal name and params; pickled through the old `_rebuild(name, params)`.

- [x] **Step 1: Write the failing tests**: in Python, the old docstring's
  `sq.agg.quantile(q=0.9) == sq.agg.quantile(q=0.9, method="linear")` and its
  `repr`, `hash` equal for those two, `str(sq.agg.mean(duckdb.col("a")))`
  starting `favg(`, each check's refusal message byte for byte (`q=2`,
  `method="nearest"`, an unknown param), `pickle` round trip; in C++, each
  aggregate's tree, and a property that `with` in any order gives equal
  aggregates.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement** the group, the trees, the binding and the Python
  modules.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: sq.agg's aggregates from the engine (#82)`.

### Task 10: The user-built `Aggregate`

**Files:**
- Modify: `engine/src/bindings/agg.cpp`, `src/sqlearn/agg/aggregates.py`
- Test: `tests/library/test_agg_user.py`

**Interfaces:**
- Consumes: Task 9's Python `Aggregate`, Task 3's `from_python`.
- `sq.agg.Aggregate(name, build, defaults=None, numeric_only=True,
  params=None, checks=None, doc=None)`, the old signature: the binding holds
  `build` and `checks` (Python callables), runs each check on its param, calls
  `build(column, **params)` and parses its result with `from_python`, as a
  user's own step's expressions cross (ADR 0075); equality, `repr` and
  `hash` as the built-ins'.

- [x] **Step 1: Write the failing test**
      `test_a_user_aggregate_builds_its_expression`: an
      `Aggregate("double_mean", build=lambda x: 2 * F("avg", x))` (`F` being
      `duckdb.FunctionExpression`)
      called on `duckdb.col("a")` gives `'(2 * avg("a"))'`, its check refusing a
      bad param with the user's message, and two equal user aggregates equal.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement** it.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: sq.agg.Aggregate built by users (#82)`.

### Task 11: The aggregates' validation runner

**Files:**
- Create: `validation/sqlearn/agg/__init__.py`,
  `validation/sqlearn/agg/validate_agg.py`, its committed results
  `validation/sqlearn/agg/agg.results.json`
- Modify: `validation/BUILD.bazel` (`sq_validate_test(name =
  "validate_agg_test", ...)`, as `validate_dist_test`), `validation/__main__.py`
  or the runner list it reads, `just/` where `just validate local <area>` lists
  areas
- Test: `tests/validation/test_validate_agg.py` (the runner's rules)

**Interfaces:**
- Consumes: Task 9's `sq.agg`.
- `just validate local agg`: `count`, `distinct`, `max`, `maxabs`, `mean`,
  `min`, `present`, `range` run in DuckDB (`SELECT <expr> FROM t`) on generated
  columns (integers, floats, NULLs, NaNs, ±large and tiny values, one value,
  none) against exact references (Python integers and `Fraction`, numpy where
  it is the comparable library), the bound per aggregate set from measurement
  with its reason; the markers' aggregates are G3's.

- [x] **Step 1: Write the failing test** of the runner's rules (a NaN is left
  out of `mean`; an all-missing column gives NULL), then the runner.
- [x] **Step 2: Run** `just validate local agg` → fails until the runner
  exists, then passes; `just build local results` writes the results file.
- [x] **Step 3: Commit** `feat: the aggregates' validation runner (#82)`.

### Task 12: The fuzzing

**Files:**
- Modify: `engine/fuzz/BUILD.bazel`; create `engine/fuzz/fuzz_names.cpp`,
  `engine/fuzz/fuzz_select.cpp`, and their corpus folders
- Modify: `engine/bazel/skipped_on_windows.txt` and Linux's, every section
  (the fuzz runs are macOS's full tier, as `fuzz_dist_test`)

**Interfaces:**
- `fuzz_names`: random UTF-8 (valid and not) into `names::lower` and
  `name_columns`; `fuzz_select`: random type names and selectors into
  `resolve`; no crash, only `core::UserError` or `core::Error`. The bridge's
  parser input is DuckDB's parser, fuzzed upstream; its round trip is Task 3's
  property.

- [x] **Step 1: Write the two fuzzers** and their replay tests, as
  `engine/fuzz/BUILD.bazel` does for `dist`.
- [x] **Step 2: Run** `just test local fuzz` (on Tomas's word for the full
  tier's length, else the replay tests by change) → PASS.
- [x] **Step 3: Commit** `test: fuzzing of the naming rule and the selectors
  (#82)`.

### Task 13: The close

**Files:**
- Create: `docs/adr/0098-g1-expressions-on-duckdbs-trees.md` (approach A, the
  bridge rebuilt node by node, the user and bug error kinds and their mapping,
  the Unicode lowercase of the naming rule, the DuckDB-linked library and its
  test program); modify `docs/adr/index.md`
- Modify: `docs/specs/native-engine.md` §3.1 (the bridge is SQL text and node
  rebuilding, not one object), `docs/architecture/engine-inventory.md` (G1
  built), `docs/specs/native-engine-g1-expressions-and-names.md` (status),
  the site's API pages for `sq.errors`, `sq.cols`, `sq.fn`, `sq.agg`,
  `GLOSSARY.md`, `HANDOFF.md`, `CLAUDE.md`'s state paragraph
- Delete: whatever of G1's old Python and tests remains in `old_python/`

- [x] **Step 1: Write the ADR and the docs**; `just check local links` and
  `just build local docs` → PASS.
- [x] **Step 2: Run** `just check local all`, `just verify local`, `just loop`
  → PASS, every failure named.
- [x] **Step 3: Commit** `docs: G1 built, its ADR and the docs (#82)`; tick
  Part 2 in the index plan; comment on #82 with the summary; the push on
  Tomas's word.
