---
type: adr
tags: [duckdb, expressions, cpp-engine, bindings, errors, naming, phase-4, python-bridge]
summary: "Accepts G1 of the native engine: sqlearn expressions are built as DuckDB's own parsed expression trees in C++, bridged to Python by rebuilding nodes and parsing SQL text, with C++ error kinds, a Python-compatible lowercasing rule, and a list of departures from the old Python."
related: [docs/specs/archived/native-engine-g1-expressions-and-names.md, docs/adr/0098-no-limits-of-sqlearns-own-and-shallow-expressions.md, engine/duckdb-python/duckdb/_expression.py, engine/src/bindings/expressions.cpp]
mdindex: [type=0fc814, tags=47e5c3, summary=06b7ad, related=546f06, qmd=b19dce]
qmd: {metadata: {type: adr, tags: [duckdb, expressions, cpp-engine, bindings, errors, naming, phase-4, python-bridge], archived: false}}
---
# 0099: G1, expressions on DuckDB's own trees

Status: accepted (2026-12-15). Tomas, 2026-12-14: "Yes do phase 4"; the public
API kept: "Keep api. We can change it any time."; approach A, DuckDB's own
expression trees: "A then"; the spec: "Yes I approve"; built subagent-driven:
"Subagent". The spec, built and archived:
[native-engine-g1-expressions-and-names.md](../specs/archived/native-engine-g1-expressions-and-names.md).
Limits and depth are
[ADR 0098](0098-no-limits-of-sqlearns-own-and-shallow-expressions.md)'s.
Amended 2026-12-21 by
[ADR 0103](0103-g3-steps-the-compositor-and-the-planner.md): what a name
written in a step's selector means, the last item of the consequences.

## Context

G1 (#82) is Phase 4's first group: sqlearn's errors and warnings, the
expression helpers, the naming rule of created columns, the selectors
(`sq.cols`), the group methods' column reading, `sq.fn` and `sq.agg`, nine
modules of the old Python rewritten in C++ (ADR 0070), the public API kept as
the old Python had it. Every later group builds its steps with it.

Designing it found that the native engine spec (§3.1) was wrong on one point:
it assumed expressions cross between C++ and Python unchanged, as one object,
because there is one DuckDB. In the pinned DuckDB 2.0, `duckdb.Expression` is
a pure Python object that renders SQL
(`engine/duckdb-python/duckdb/_expression.py`); it no longer wraps DuckDB's
C++ expression.

## Decision

- **Approach A: sqlearn's expressions are DuckDB's own parsed expression
  trees** (`ParsedExpression`: `ColumnRefExpression`, `FunctionExpression`,
  `ConstantExpression`, `CastExpression` and the rest), built in C++
  (`engine/src/expr`). DuckDB's printer and parser handle quoting, escaping
  and precedence, and G3's compositor gets trees to inspect and rewrite.
  Rejected: SQL text of sqlearn's own (quoting and precedence ours forever,
  the compositor parsing our text back) and C++ calling Python's expressions
  (the logic back in Python, against ADR 0070). The cost: DuckDB's internal
  C++ API may change between releases; DuckDB is pinned and moved by hand
  (ADR 0086), so a change shows in that commit, caught by the tests.
- **The bridge to Python** (`engine/src/bindings/expressions.cpp`):
  - C++ to Python, **the tree rebuilt node by node** from DuckDB's Python
    constructors (`ColumnExpression`, `ConstantExpression`,
    `FunctionExpression`, `CaseExpression`, the operators and methods), one
    node kind to one constructor, deciding nothing. The Python text is then
    the one DuckDB's Python printer writes, which keeps the old text to the
    letter (`ln("a")`, where DuckDB's C++ printer writes `ln(a)`) and so the
    name of an output column without an alias.
  - Python to C++, **the SQL text parsed**: a user's expression is rendered by
    Python and parsed by DuckDB's parser into a tree. The text crosses once
    per expression built, never per row.
  - A node sqlearn builds that no constructor makes is a bug, an
    `InternalError`. A user's own node that no DuckDB Python builder can make
    crosses as `duckdb.SQLExpression` of its text, as the old `sq.fn` passed a
    user's expression through untouched (the controller's ruling, his to
    overrule).
  - Plain Python values become constants through DuckDB's own
    `duckdb.ConstantExpression`, not a converter of sqlearn's own.
  - A user's text nested past DuckDB's `max_expression_depth`, or holding a
    lone surrogate, is the user's error; any other failure to parse text
    DuckDB's own printer wrote is a bug (ADR 0098).
- **Two C++ error kinds, a user's mistake and a bug** (`engine/src/core`):
  `sq::core::UserError` (what, why, fix) and its `StepError` (with the step
  and its position) are mapped by the bindings to `sqlearn.errors.SqlearnError`
  and `StepError`, their message the old one-line `<what> Why: <why> Fix:
  <fix>` byte for byte; `sq::core::Error` (and `PreconditionError`, a false
  `SQ_EXPECTS`) and any other C++ exception to `InternalError`. Python's and
  DuckDB's own exceptions pass as they are. Every binding body runs inside
  `guarded()`, so nothing crashes the interpreter (ADR 0065). The warnings
  are a C++ `WarningKind` (`DefaultsUsedWarning`, `UndefinedMetricWarning`),
  issued at the first Python frame outside sqlearn's files, as the old
  `skip_file_prefixes` placed them. The Python classes stay Python classes,
  so users subclass-check and catch them.
- **The naming rule lowercases as Python 3.12's `str.lower()`** (ADR 0035's
  rule, `engine/src/names`): Unicode lowercase with full mappings (`İ` to two
  code points) and the final sigma, from a table generated from Python
  itself (`make_lower_table.py`, run by hand, writing `lower_table.inc`),
  not utf8proc as the spec said: utf8proc's simple mapping differs from
  Python's, and the names are API. It numbers more than DuckDB's ASCII-only
  comparison needs (`Ö` beside `ö`), harmlessly, never fewer.
- **The expression library links DuckDB and has its own test program**:
  `//engine/src/expr` is compiled against DuckDB's headers, apart from
  DuckDB's libraries, as the extension is; it is no group, since a group
  knows no DuckDB. The bindings take it into the module, and
  `//engine/tests/expr:expr_test` links it with DuckDB (skipped where
  DuckDB's libraries are, under `--config=llvm` on macOS). The groups
  `names`, `select`, `group` and `agg` know no DuckDB and build on every
  place, Windows included.

## Consequences

- G1 is built (from `e7bb7b1e` to the close of `g1-expressions`): the spec's
  §3.1 of the native engine and the inventory are corrected, the G1 spec
  archived, G1's old Python and its old validation runner deleted from
  `old_python/`.
- **The known differences from the old Python's text**, DuckDB 2.0's Python
  printer's own: `-K(5)` prints `-5`, so an output column without an alias
  is named `-5`; `F("list_value", K(1))` prints `[1]`.
- **The departures from the old Python found while building, his to
  overrule:**
  - `sq.cols(1)`, a name that is not a str, raises `TypeError`.
  - Selectors do not pickle as before (the old ones were dataclasses); they
    still copy and deep-copy.
  - A user's aggregate pickles as before: unpickling or deep-copying it
    raises KeyError, and one named like a built-in comes back as the
    built-in (pinned by a test; G11).
  - `column_names` and the selectors refuse a lone surrogate in a name.
  - A user's `Aggregate` whose `build` returns no expression is refused.
  - `Aggregate`'s `numeric_only` must be a bool, strictly, and its `name` a
    str; an aggregate's attributes are read-only.
  - `_rebuild`, the pickling hook, runs the params' checks.
  - `sq.agg.mean` answers ±infinity, not NaN, when the sum overflows or the
    data holds infinities of one sign, and NaN when it holds both, as DuckDB
    2.0's `favg` does; its docstring says so and ADR 0078's line is
    corrected.
  - The bridge parses at DuckDB's default depth of 1000 until G2's session
    hands it the user's `max_expression_depth` (ADR 0098).
- Every later group builds DuckDB trees with `sq::expr`, reads a user's
  expression through the bridge, and raises `UserError` for a user's mistake
  and `Error` for its own.
- A DuckDB bump that changes the Python printer's text, the parser or the
  trees' classes shows in the bridge's round-trip tests, in that commit.
- **Amended 2026-12-21 (G3 Part 4, #82; ADR 0103): a written name must
  match.** In G1 a column name written in a selector that matched no column
  was dropped silently. In a step's `cols=` (a name, a list, or a name
  inside `|`, `&`, `-` and `~`) it must now match a column, exactly or by
  DuckDB's case-insensitive rule when exactly one column matches, or the
  step is refused with the missing-column message; a name matching two
  columns by case alone is refused as ambiguous, even when excluded. A name
  excluded (the right of `-`, under `~`; a double `~` writes it in again)
  may be absent. Only type selectors may match nothing. `sq.cols(...)`
  resolved on its own still matches silently.
