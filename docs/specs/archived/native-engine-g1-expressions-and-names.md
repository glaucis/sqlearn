---
type: spec
tags: [native-engine, phase-4, g1, expressions, selectors, aggregates, errors, naming]
summary: "Phase 4's first group, G1: sqlearn's errors and warnings, expression helpers, the naming rule of created columns, the selectors (sq.cols), the group methods' column reading, sq.fn and sq.agg, rewritten in C++ on DuckDB's own expression trees (ParsedExpression), the public API kept as the old Python had it, the bridge to Python as SQL text through duckdb.SQLExpression."
related: [docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0097-cpp23-until-every-compiler-has-cpp26.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0003-scikit-learn-style-api.md, docs/adr/0098-no-limits-of-sqlearns-own-and-shallow-expressions.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md]
---
# Native engine, Phase 4, G1: expressions and names

Status: built (2026-12-14 to 2026-12-15, `e7bb7b1e..9d5193f1` on the branch
`g1-expressions`; its decisions in
[ADR 0099](../../adr/0099-g1-expressions-on-duckdbs-trees.md), its limits and
depth in
[ADR 0098](../../adr/0098-no-limits-of-sqlearns-own-and-shallow-expressions.md));
archived with this commit. Approved by Tomas (2026-12-14: "Yes I approve");
designed with him on 2026-12-14. Where the build departs from this text, §8 says
so. Issue [#82](https://github.com/glaucis/sqlearn/issues/82). The first group
of Phase 4 of the [native engine spec](../native-engine.md) (§4), as the
[inventory](../../architecture/engine-inventory.md) orders the groups.

## 1. Why

Phase 4 rewrites the library in C++, one group at a time, designed for C++ and
not translated (ADR 0070, 0073). G1 is the foundation every later group stands
on: the errors users catch, the expressions steps are built from, the rule that
names created columns, how columns are chosen, and the functions and aggregates
a step uses. Nothing in it runs a pipeline (that is G3's compositor), but every
step of G3 and G6 is written with it.

Tomas's words for it (2026-12-14): "Yes do phase 4"; the public API kept ("Keep
api. We can change it any time."); approach A chosen ("A then").

## 2. Goals, non-goals, anti-goals

**Goals**

- G1's nine old modules (`_errors.py`, `errors.py`, `_expr.py`, `_names.py`,
  `_selectors.py`, `_group.py`, `fn.py`, `agg/aggregates.py`,
  `agg/__init__.py`, about 1,900 lines) replaced by C++ with thin bindings,
  their logic in C++ alone (ADR 0070).
- **The public API as the old Python had it** (Tomas, 2026-12-14): `sq.errors`
  (its exceptions and warnings), `sq.cols` and the selectors' operators,
  `sq.fn`'s functions, `sq.agg`'s aggregates, with the same names, arguments,
  defaults, results, `repr`s, equality and docstrings; recorded in
  `tests/public_api.txt`.
- Users' own Python steps keep building their expressions with DuckDB's Python
  expressions (`duckdb.col`, `duckdb.FunctionExpression` and the rest), as ADR
  0075's contract says, and `sq.fn` and `sq.agg` hand them DuckDB Python
  expressions.

**Non-goals**

- No pipeline, compositor or planner (G3), no session or inputs (G2), no steps
  (G3 and G6): the markers G1 builds (the exact quantiles, the mode, the
  standard deviation and the variance) are computed by G3's compositor, as in
  the old Python.
- No API change (Tomas). A name or behaviour the C++ design would rather change
  is written down for him, not changed.
- No new function or aggregate.

**Anti-goals** (a failure even if it runs)

- A column name that breaks or changes a query: a quote, a space, a keyword, a
  dot or a case difference in a name must reach DuckDB as that name.
- A selector, function or aggregate whose answer differs from the old Python's
  on the same input, unless the old answer was a bug, which is then written
  down and ruled on.
- Logic left in Python: the bindings name, document and convert; they decide
  nothing.

## 3. Approaches

Three ways were weighed; Tomas chose A (2026-12-14: "A then").

| | What | Trade-off |
|---|---|---|
| **A. DuckDB's own expression trees** (chosen) | The C++ builds DuckDB's `ParsedExpression` trees (`ColumnRefExpression`, `FunctionExpression`, `ConstantExpression`, `CastExpression`, ...); they are printed to SQL only at the bridge to Python, and Python's expressions are parsed back into trees by DuckDB's parser | DuckDB's own printer and parser handle quoting, escaping and precedence; G3's compositor and planner get trees to inspect and rewrite; less code. Its cost: DuckDB's internal C++ API may change between releases; DuckDB is pinned and moved by hand (ADR 0086), so a change shows in that one commit, caught by the tests |
| B. SQL text of our own | A small expression type of sqlearn's that prints SQL | Independent of DuckDB's internals; but quoting, escaping and precedence are ours forever, and the compositor would have to parse our text back |
| C. C++ calling Python's `duckdb.Expression` | The C++ builds expressions through Python | The logic back in Python, against ADR 0070: ruled out |

## 4. Decisions

### 4.1 The bridge to Python: SQL text (a correction to the native engine spec)

The native engine spec (§3.1) and the inventory assumed expressions cross
between C++ and Python unchanged, as one object, because there is one DuckDB.
In the pinned DuckDB (2.0), `duckdb.Expression` is a pure Python object that
renders SQL (`engine/duckdb-python/duckdb/_expression.py`); it no longer wraps
DuckDB's C++ expression. So the bridge is SQL text:

- **C++ to Python: the tree, rebuilt node by node** (the agent's call, from the
  builder check): the binding walks the C++ tree and builds the same tree from
  DuckDB's Python constructors (`ColumnExpression`, `ConstantExpression`,
  `FunctionExpression`, `CaseExpression`, the operators), a conversion of one
  node kind to its constructor, deciding nothing. This keeps the old text to
  the letter: Python's renderer prints `ln("a")`, as the old docstrings
  promise, where DuckDB's C++ printer and `duckdb.SQLExpression(text)` would
  print `ln(a)` (checked on the pinned DuckDB, 2026-12-14), and the text also
  decides `get_name()`, the name of an output column without an alias. A node
  kind the binding has no constructor for is refused as an `InternalError`,
  never passed as text.
- **Python to C++**: a user's expression is rendered by Python to SQL, and the
  C++ parses it with DuckDB's parser (`Parser::ParseExpressionList`) into a
  tree.
- The text crosses once per expression built, never per row, so its cost is
  not measured against a computation.
- **The round trip is exact**: a C++ tree handed to Python, rendered and
  parsed back equals the first (`ParsedExpression::Equals`), and its Python
  text equals the old Python's for the same call, tested over every function,
  aggregate and marker G1 builds, and over hostile column names (§4.4). A tree
  that does not round-trip is a bug of G1's, not a loss allowed.
- **Python values to constants** (the agent's call): `sq.fn`'s and `const`'s
  plain Python values (None, bool, int, float, str, bytes, Decimal, dates and
  times, numpy scalars, lists) become constants through DuckDB's own
  `duckdb.ConstantExpression`, which the binding calls and hands over as a
  node; nanobind cannot reuse `_duckdb`'s pybind11 conversions, and a
  converter of sqlearn's own would be a second, divergent copy of DuckDB's.
- The spec's §3.1 and the inventory's G1 line are corrected in the commit that
  builds the bridge.
- **Amended 2026-12-14, after Part 1's final review:** "never passed as text"
  holds for the nodes sqlearn builds. A user's own node that no DuckDB Python
  builder can make crosses as `duckdb.SQLExpression` of its text, as the old
  `sq.fn` passed a user's expression through untouched (the controller's
  ruling, Tomas's to overrule); every node a builder exists for (`try_cast`,
  `isin`, `between`, `like`, `**`, and the rest) is rebuilt node by node.
  A parse failure of a user's expression, DuckDB's `max_expression_depth`
  the commonest, is a `SqlearnError`, not an `InternalError` (ADR 0098).
- **Amended 2026-12-14, Tomas's word:** the selectors have no size or depth
  limit; their walks use an explicit stack (ADR 0098). The expressions G1
  builds over many operands are balanced trees.

### 4.2 The C++ groups

The agent's call, within the rule that each group's C++ calls only what is
merged: the C++ lives under `engine/src/`, in groups as Phase 2 and 3 made
them, for example `expr` (the tree helpers, the markers, the bridge's parse and
print), `names` (the naming rule), `select` (selectors and schemas), and the
errors in `core`, beside today's `sq::core::Error`. The exact split is the
builder's (§6).

### 4.3 Each module

- **Errors and warnings** (`_errors.py`, `errors.py`): today's
  `sqlearn.errors` has `SqlearnError` and `InternalError`, and the C++
  `sq::core::Error` (what, why, fix) becomes `InternalError`. G1 adds the
  others the old Python had: `StepError` (with `step` and `position`), and the
  warnings `SqlearnWarning`, `DefaultsUsedWarning` and
  `UndefinedMetricWarning`, as C++ error and warning kinds the bindings map to
  those Python classes. **A user's mistake raises `SqlearnError`, as in the
  old Python** (a bad `q`, an unknown param, columns given twice, a setting
  given by position): a new C++ kind for a user's error, beside `Error` (kept
  for `InternalError`, a bug of sqlearn's), mapped to `SqlearnError`; its
  message is the old one-line text, `<what>. Why: <why>. Fix: <fix>.`, byte for
  byte, and the Python tests compare it so (the agent's call, from "keep
  api"). A warning is raised in Python at the first frame
  outside sqlearn's own files, as the old Python placed it
  (`skip_file_prefixes`). The Python classes stay Python classes (users
  subclass-check and catch them); their meaning and their messages come from
  the C++.
- **Expression helpers** (`_expr.py`): `const`, `is_missing`, `quote`,
  `target_stats` and the marker names (`__sqlearn_quantile`, the mode, the
  standard deviation, the variance) as C++ functions building trees; a marker
  is a `FunctionExpression` of that name, which DuckDB never runs, found by G3.
  `quote` is DuckDB's own identifier quoting (`KeywordHelper`).
- **The naming rule** (`_names.py`, ADR 0035): `name_columns(planned, taken)` in
  C++, the same rule to the letter: `<column>_<label>` (or `<column>` for the
  label `""`), names compared without case as DuckDB compares them, the first in
  sorted order of label keeps its name, the others numbered `_2`, `_3`, skipping
  numbers in use, names in `taken` never renamed. "Sorted order of label" is
  Python's order of strings (by code point), held by a test with non-ASCII
  labels. **"Without case" is the old Python's `str.lower()`**, Unicode
  lowercase, not DuckDB's ASCII-only comparison (the agent's call, from "keep
  api": the names are API); it numbers more than DuckDB needs (`Ö` beside `ö`),
  which is harmless, and never fewer. In C++ through utf8proc, which DuckDB
  bundles; where utf8proc's simple mapping and Python's full one differ (`İ`,
  whose lowercase is two code points), the test lists each case and the C++
  follows Python.
- **Selectors** (`_selectors.py`): `sq.cols` (by name), the kinds (numeric,
  text and the rest the old module had) and the combinations `|`, `&`, `-`,
  `~`, their `resolve(schema)` and `may_match(type)`, and their `repr`s, in
  C++ over DuckDB's `LogicalType`; "numeric" and "text" are the old
  definitions (every integer and float type and `DECIMAL(p, s)`; the old
  `is_text`). The Python `Selector` objects are C++ objects bound with their
  operators.
- **Group methods' column reading** (`_group.py`): `columns_arg`,
  `column_names`, `refuse_positionals`, `call_repr` and `Unset` in C++, the
  bindings handing over the call's arguments; `Unset`'s "the text itself, told
  apart by identity" stays a Python detail of the bindings, its rule (a
  setting given beside a per-column dict is refused) in C++.
- **`sq.fn`** (`fn.py`): `abs`, `coalesce`, `const`, `exp`, `greatest`,
  `is_missing`, `least`, `ln`, `log10`, `lower`, `sqrt`, `upper`, each a C++
  function building the same DuckDB function call as the old one, a plain
  Python value turned into a constant as before.
- **`sq.agg`** (`agg/aggregates.py`, `agg/__init__.py`): `Aggregate` (a value a
  step takes, and called on a column the expression it learns; called without
  one, a new aggregate with params merged in; equal and printed alike for the
  same name and params, so the learning store and a search can key on it) and
  the aggregates `approx_quantile`, `count`, `distinct`, `iqr`, `max`,
  `maxabs`, `mean`, `median`, `min`, `mode`, `present`, `quantile`, `range`,
  `std`, `var`, and `lookup`, with their params' checks (`q`, `method`,
  `approx`) and messages, in C++; missing values (NULL, and NaN in a float
  column) left out of every one, as before. The pickling hook (`_rebuild`)
  stays, its encoding being G11's to settle. **`Aggregate` stays a class users
  can build** (it is in the old API reference, `sqlearn.agg.Aggregate`): the
  built-in aggregates are C++; an aggregate a user builds with a Python
  `build` callable and `checks` is held by the binding, which calls it and
  parses the expression it returns, the same seam as a user's own step (ADR
  0075), so the constructor's signature is unchanged (the agent's call, from
  "keep api").

### 4.4 Tests and validation

- **C++ tests** (Catch2, RapidCheck) of the internals without Python: the
  trees each function and aggregate builds; the naming rule's cases and its
  properties (every output distinct without case, `taken` never renamed, the
  first in label order keeps its name); selectors' resolution and the
  combinations' laws; the bridge's round trip, as a property over random trees
  and over hostile names (quotes, spaces, keywords, dots, case, non-ASCII,
  empty labels); every refusal's what, why and fix.
- **Python tests through `sq.`** (behaviour seen through `sq.` is tested in
  Python, ADR 0070): the public names and signatures (`tests/public_api.txt`),
  each function's and aggregate's expression, their `repr`s and equality, the
  selectors on real relations, the errors' classes and the warnings' frames;
  the old Python's tests of these modules rewritten for the new seam, never
  run from `old_python/` (ADR 0073).
- **Fuzzing** (ADR 0065): the bridge's parser input and the naming rule over
  random names; no crash, only refusals.
- **Validation** (ADR 0016): the aggregates G1 computes without the compositor
  (`count`, `distinct`, `max`, `maxabs`, `mean`, `min`, `present`, `range`)
  run in DuckDB on generated data against exact references (integers and
  `Fraction`, numpy where it is the comparable library), with NULLs and NaNs,
  on the five places; the markers' values are G3's to validate.
- **Sanitizers and the hardened library**, as every group. Windows builds and
  runs G1's C++ and Python tests (no BLAS or LAPACK is involved), its skip list
  updated in the same commit as any test it skips.

## 5. What changes elsewhere

- `docs/specs/native-engine.md` §3.1 and `docs/architecture/engine-inventory.md`
  (the bridge is SQL text, §4.1; G1 built).
- An ADR for G1's decisions: approach A, the bridge, the C++ error and warning
  kinds and their mapping. Limits and depth have their own, ADR 0098, written
  during Part 1.
- `tests/public_api.txt`, the package's `__init__`, the API docs of `sq.errors`,
  `sq.cols`, `sq.fn` and `sq.agg` on the site.
- `old_python/`: G1's modules and their tests deleted when what replaces them
  lands (ADR 0073).
- `GLOSSARY.md` where the docs use new terms; #82 and `HANDOFF.md`.

## 6. Left to the builder

- The C++ groups, files and names, within §4.2.
- The tree helpers' shape, and how the bindings expose `Selector` and
  `Aggregate` objects (nanobind classes with their operators, `repr`, equality
  and hashing).
- The validation's datasets and bounds.
- The plan's order of tasks, written with superpowers:writing-plans.

## 7. Done when

- Every public name of §2 answers through `sq.` as the old Python did, from C++,
  recorded in `tests/public_api.txt`, the bindings holding no logic.
- The C++ tests, the Python tests, the fuzzing and the sanitizers pass; the
  validation runner passes on the five places.
- G1's old Python and its tests are deleted from `old_python/`; §5's documents
  updated; `just verify local` and `just loop` pass, and GitHub on the five
  places after the push, on Tomas's word.

## 8. As built

What the build found against this text, each recorded in ADR 0099:

- **The known differences from the old Python's text**, kept because DuckDB
  2.0's own Python printer writes them: `-K(5)` prints `-5`, so an output
  column without an alias is named so; `F("list_value", K(1))` prints `[1]`.
- **The naming rule's lowercase** (§4.3) is not utf8proc's: it is a table
  generated from Python 3.12's own `str.lower()`
  (`engine/src/names/make_lower_table.py`, run by hand, writing
  `lower_table.inc`), full mappings and the final sigma included, so the C++
  lowers exactly as the old Python did.
- **A user's node that no DuckDB Python builder makes** crosses as
  `duckdb.SQLExpression` of its text (§4.1's amendment); every node sqlearn
  builds is rebuilt node by node.
- **The departures from the old Python found while building**, Tomas's to
  overrule: listed in ADR 0099's consequences.
