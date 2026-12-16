---
type: task
tags: [native-engine, cpp, duckdb, expressions, selectors, naming, implementation-plan]
summary: "Implementation plan for Part 1 of the native engine G1 covering the DuckDB-linked expression library, errors/warnings, the C++/Python expression bridge, helpers and markers, the column naming rule, and selectors."
related: [docs/plans/archived/2026-12-14-native-engine-g1.md, docs/specs/archived/native-engine-g1-expressions-and-names.md, engine/src/expr/tree.hpp, engine/src/expr/BUILD.bazel, engine/extension/BUILD.bazel, engine/sqllogic/BUILD.bazel, engine/src/bindings/module.cpp, engine/src/core/error.hpp, src/sqlearn/errors.py, tests/public_api.txt]
mdindex: [type=0ebb42, tags=e1e396, qmd=607504, summary=de9bc6, related=efc3d3]
qmd: {metadata: {type: task, tags: [native-engine, cpp, duckdb, expressions, selectors, naming, implementation-plan], archived: true}}
---
# Native engine, G1, Part 1: the foundations — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** The DuckDB-linked expression library with its C++ test program, the
errors and warnings, the bridge between C++ trees and DuckDB's Python
expressions, the expression helpers and markers, the naming rule and the
selectors.

**Architecture:** See the index plan
([2026-12-14-native-engine-g1.md](2026-12-14-native-engine-g1.md)): rules in
DuckDB-free `sq_group`s, trees in `engine/src/expr` (DuckDB-linked, release and
macOS's sanitized twin), Python trees rebuilt node by node in the bindings.

**Tech Stack:** C++23, DuckDB 2.0's C++ API, nanobind, Catch2, RapidCheck,
pytest, Bazel under `just`.

**Spec:**
[docs/specs/archived/native-engine-g1-expressions-and-names.md](../../specs/archived/native-engine-g1-expressions-and-names.md)

## Global Constraints

The index plan's, all of them.

## Review Focus

The index plan's; Tasks 3, 5 and 6 own its first three lines.

---

### Task 1: The DuckDB-linked expression library and its C++ test program

**Files:**
- Create: `engine/src/expr/BUILD.bazel`, `engine/src/expr/tree.hpp`,
  `engine/src/expr/tree.cpp`
- Create: `engine/tests/expr/BUILD.bazel`, `engine/tests/expr/test_tree.cpp`
- Modify: `engine/src/bindings/BUILD.bazel` (deps: `//engine/src/expr`)
- Modify: `engine/bazel/skipped_on_windows.txt`,
  `engine/bazel/skipped_on_linux.txt` if a place skips the new tests;
  `docs/architecture/layout.md` (the new folders)

**Interfaces:**
- Produces, in `namespace sq::expr` (`expr/tree.hpp`):
  `using Tree = duckdb::unique_ptr<duckdb::ParsedExpression>;`
  `Tree column(std::string_view name);`
  `Tree constant(duckdb::Value value);`
  `Tree call(std::string_view function, std::vector<Tree> args);`
  `Tree parse(std::string_view sql);` (exactly one expression, else
  `sq::core::Error`)
  `std::string to_sql(const duckdb::ParsedExpression &tree);`
  (`ParsedExpression::ToString()`)
- Produces the Bazel targets `//engine/src/expr` (a `cc_library`, tags `manual`,
  `@duckdb_python//:duckdb_headers` and `//engine/src/core:core_module`, built
  in release as `//engine/extension:sqlearn_extension` is) and
  `//engine/tests/expr:expr_test` (a Catch2 program linking
  `//engine/bazel/duckdb`, in release through the transition
  `engine/sqllogic/BUILD.bazel` uses), with a sanitized twin
  `//engine/tests/expr:expr_test_sanitized` (macOS, tag `full`), as
  `:unittest_sanitized` is.

- [x] **Step 1: Write the failing test** in `engine/tests/expr/test_tree.cpp`:
  `TEST_CASE("a column's tree prints its name")` asserting
  `to_sql(*column("a")) == "a"` and
  `to_sql(*call("ln", vec(column("my col")))) == R"(ln("my col"))"`, and
  `TEST_CASE("parse refuses two expressions")` asserting
  `parse("a, b")` throws `sq::core::Error`.
- [x] **Step 2: Run it and see it fail** to build:
  `tools/bin/bazel test //engine/tests/expr:expr_test` → no target / missing
  `expr/tree.hpp`.
- [x] **Step 3: Write the library and the two BUILD files**, modelled on
  `engine/extension/BUILD.bazel` (the library) and
  `engine/sqllogic/BUILD.bazel` (the program and its sanitized twin); add
  `sq_checks()`, `sq_tidy_tests` over `tree.cpp`, and the args test as the
  extension's. Windows builds no DuckDB-linked program (part 5 of the build
  loop, decision 1): list both tests in `skipped_on_windows.txt`'s sections
  with that reason.
- [x] **Step 4: Run** `tools/bin/bazel test //engine/tests/expr:expr_test` →
  PASS; `just build local module` → the module links with `expr`.
- [x] **Step 5: Commit** `feat: the expression library on DuckDB's trees, its
  C++ test program (#82)`.

### Task 2: The errors and warnings

**Files:**
- Modify: `engine/src/core/error.hpp`, `engine/src/core/error.cpp`
- Modify: `engine/src/bindings/guard.hpp`, `engine/src/bindings/module.cpp`
- Create: `engine/src/bindings/warn.hpp`, `engine/src/bindings/warn.cpp`
- Modify: `src/sqlearn/errors.py`, `tests/public_api.txt`
- Create: `tests/library/BUILD.bazel` (`sq_pytest_files`, as
  `tests/engine/BUILD.bazel`), `tests/library/test_errors.py`
- Test: `engine/tests/core/` (the existing core tests' file for errors)
- Delete: `old_python/src/sqlearn/_errors.py`,
  `old_python/src/sqlearn/errors.py` and the old tests that test only them

**Interfaces:**
- Produces, in `namespace sq::core`:
  `class UserError : public std::runtime_error` with
  `UserError(std::string what, std::string why, std::string fix)`, `why()`,
  `fix()`, and `[[nodiscard]] std::string message() const` returning
  `what + " Why: " + why + " Fix: " + fix` (each part carries its own full stop,
  as the old messages do); `class StepError : public UserError` with `step()`
  and `position()` (from 1). `Error` stays the bug kind.
- Produces `enum class WarningKind { defaults_used, undefined_metric }` and, in
  `namespace sq::bindings`,
  `void warn(core::WarningKind kind, const std::string &message);` calling
  Python's
  `warnings.warn(message, <class>, skip_file_prefixes=sqlearn.errors.PACKAGE_FILES)`.
- `guarded` maps `UserError` to `SqlearnError(message())`, `StepError` to
  `StepError(message(), step=, position=)`, `Error` to `InternalError` as
  today.
- `sqlearn.errors` exports `SqlearnError`, `StepError`, `InternalError`,
  `SqlearnWarning`, `DefaultsUsedWarning`, `UndefinedMetricWarning` and
  `PACKAGE_FILES`, the old classes' docstrings and doctests.

- [x] **Step 1: Write the failing tests**: in C++,
  `TEST_CASE("a user's error reads as one line")` asserting
  `UserError("q is 2.", "q is a share.", "Give q in 0 to 1.").message() ==
  "q is 2. Why: q is a share. Fix: Give q in 0 to 1."`; in
  `tests/library/test_errors.py`, `test_step_error_carries_its_step` (the old
  doctest's `('scale', 3)`), `test_the_warnings_derive_from_user_warning`, and
  `test_a_user_error_from_the_engine_is_a_sqlearn_error` through a private
  `_native._raise_user_error_for_test(what, why, fix)`.
- [x] **Step 2: Run** `just test local engine` and `just test local python` →
  the new tests fail (no `UserError`, no `StepError`).
- [x] **Step 3: Implement** the kinds, `guarded`'s two new branches before
  `core::Error`'s, `warn`, the Python classes, and the test hook (a private
  name, not in `public_api.txt`); add the public names to `public_api.txt`.
- [x] **Step 4: Run** both suites → PASS; `just test local python` runs the
  doctests of `errors.py`.
- [x] **Step 5: Commit** `feat: sqlearn's user errors and warnings from the
  engine (#82)`.

### Task 3: The bridge between C++ trees and Python's expressions

**Files:**
- Create: `engine/src/bindings/expressions.hpp`,
  `engine/src/bindings/expressions.cpp`
- Modify: `engine/src/bindings/BUILD.bazel`, `engine/src/bindings/module.cpp`,
  `src/sqlearn/_native.pyi`
- Test: `engine/tests/expr/test_round_trip.cpp`, `tests/library/test_bridge.py`

**Interfaces:**
- Consumes: Task 1's `Tree`, `parse`, `to_sql`.
- Produces, in `namespace sq::bindings`:
  `nanobind::object to_python(const duckdb::ParsedExpression &tree);` — the
  node kinds G1 builds, each by DuckDB's Python constructor:
  `COLUMN_REF` → `duckdb.ColumnExpression(*names)`, `CONSTANT` →
  `duckdb.ConstantExpression(<python value>)`, `FUNCTION` →
  `duckdb.FunctionExpression(name, *args)`, `CAST` → `<arg>.cast(<type>)`,
  `CASE` → `duckdb.CaseExpression(...)` and `.when`/`.otherwise`, the
  comparison, conjunction and arithmetic operators → Python's operators on
  the children; any other kind → `core::Error` ("a node kind the bridge does
  not carry"), never text.
  `expr::Tree from_python(nanobind::handle expression);` — `str(expression)`
  parsed by `expr::parse`.
  `expr::Tree constant_from_python(nanobind::handle value);` —
  `duckdb.ConstantExpression(value)` then `from_python`.
- Produces private hooks for tests: `_native._round_trip(expression)` returning
  `to_python(*from_python(expression))`.

- [x] **Step 1: Write the failing tests**: in C++, a RapidCheck property
      `"a tree parsed from its own SQL equals it"` over random trees of columns
      (names from a generator that includes `""`-free strings with `"`, spaces,
      dots, `select`, non-ASCII, case variants), constants, the functions of
      `sq.fn` and the markers, asserting `parse(to_sql(*t))->Equals(*t)`; in
      Python, `test_round_trip_keeps_the_old_text` asserting
      `str(_round_trip(F("ln", C("a")))) == 'ln("a")'` (`F` and `C` being
      `duckdb.FunctionExpression` and `duckdb.ColumnExpression`), and
      `test_constants_keep_their_text` parametrised over None, True, 2**70, 0.9,
      `float("nan")`, `float("inf")`, `"it's"`, `b"\x00"`, `Decimal("1.50")`,
      `datetime.date(2026, 12, 14)`, `numpy.float32(0.5)`, `[]` and
      `[[1, 2], [3]]`, asserting
      `str(_round_trip(duckdb.ConstantExpression(v))) == str(duckdb.ConstantExpression(v))`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/expr:expr_test` and
  `just test local python` → fail (no `_round_trip`; a node kind refused).
- [x] **Step 3: Implement** the three functions and the hook; a value of a
  `CONSTANT` node goes to Python through DuckDB's own value-to-Python
  conversion where the module exposes one, else by printing it and
  `duckdb.SQLExpression` of that literal alone.
- [x] **Step 4: Run** both → PASS; a constant or name that loses its text is a
  failure to fix, not to list.
- [x] **Step 5: Commit** `feat: the bridge between the engine's trees and
  DuckDB's Python expressions (#82)`.

### Task 4: The expression helpers and the markers

**Files:**
- Create: `engine/src/expr/helpers.hpp`, `engine/src/expr/helpers.cpp`
- Modify: `engine/src/expr/BUILD.bazel`, `engine/src/bindings/expressions.cpp`
- Test: `engine/tests/expr/test_helpers.cpp`, `tests/library/test_helpers.py`
- Delete: `old_python/src/sqlearn/_expr.py` and its old tests

**Interfaces:**
- Produces, in `namespace sq::expr`:
  `inline constexpr std::string_view quantile_marker = "__sqlearn_quantile";`
  and the mode's, the standard deviation's and the variance's names as
  `old_python/src/sqlearn/_expr.py` spells them (`MODE`, `STD`, `VAR`,
  `TARGET_STATS`);
  `Tree is_missing(Tree x);` `Tree target_stats(Tree x, Tree y, Tree fold);`
  `std::string quote(std::string_view name);` — always double-quoted, inner
  `"` doubled, as the old `quote("a") == '"a"'`.
- Each builds the same expression as the old function: the test compares the
  Python text with the old docstrings' examples.

- [x] **Step 1: Write the failing tests**: one C++ case a helper (its tree's
  SQL), and in Python one test a helper asserting the old docstring's text,
  plus `test_quote_doubles_inner_quotes` (`quote('a"b') == '"a""b"'`).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement** them from the old bodies' meaning, as trees; the
  markers are `FunctionExpression`s of those names, never run by DuckDB.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: the expression helpers and markers in C++
  (#82)`.

### Task 5: The naming rule

**Files:**
- Create: `engine/src/names/BUILD.bazel` (`sq_group(name = "names", ...)`, no
  DuckDB), `engine/src/names/names.hpp`, `engine/src/names/names.cpp`,
  `engine/src/names/lower_table.inc` (generated, committed),
  `engine/src/names/make_lower_table.py` (its generator, run by hand)
- Test: `engine/tests/names/test_names.cpp`, `tests/library/test_names.py`
- Delete: `old_python/src/sqlearn/_names.py` and its old unit tests

**Interfaces:**
- Produces, in `namespace sq::names`:
  `struct Planned { std::string column; std::string label; };`
  `std::vector<std::string> name_columns(std::span<const Planned> planned,
  std::span<const std::string> taken);` — ADR 0035 to the letter (the spec,
  §4.3);
  `std::string lower(std::string_view utf8);` — Python 3.12's `str.lower()`
  (Unicode 15.0), full mappings included (`İ` → `i̇`, two code points), from
  `lower_table.inc`.
- "Sorted order of label" is `std::string`'s order on UTF-8 bytes, which is
  code-point order, as Python's.
- Bound privately as `_native._name_columns(planned, taken)` and
  `_native._lower(text)` for the Python tests; later groups call the C++.

- [x] **Step 1: Write the failing tests**: in C++, the old docstring's two
  cases (`[("city","oslo"),("city","Oslo"),("city","NULL")]` →
  `{"city_oslo_2","city_Oslo","city_NULL"}`; `[("city","Oslo")]` with taken
  `{"city_oslo"}` → `{"city_Oslo_2"}`), `"a number in use is skipped"`, and
  RapidCheck properties: outputs pairwise distinct under `lower`, no name in
  `taken` returned, each output starts with its `<column>_<label>`; in Python,
  `test_lower_is_python_lower` over every code point but the surrogates,
  asserting `_lower(chr(c)) == chr(c).lower()`, run where
  `unicodedata.unidata_version == "15.0.0"` and skipped with that reason on
  3.13 and 3.14, and `test_names_fold_unicode_case` (`Ö` beside `ö` numbered).
- [x] **Step 2: Run** `just test local engine` and `just test local python` →
  fail.
- [x] **Step 3: Write** `make_lower_table.py` (from `unicodedata` under Python
  3.12, every code point whose `lower()` differs), generate and commit the
  table with its Unicode version in a comment, then the rule.
- [x] **Step 4: Run** → PASS, Windows included (a pure group).
- [x] **Step 5: Commit** `feat: the naming rule of created columns in C++
  (#82)`.

### Task 6: The selectors

**Files:**
- Create: `engine/src/select/BUILD.bazel` (`sq_group`, no DuckDB),
  `engine/src/select/select.hpp`, `engine/src/select/select.cpp`
- Create: `engine/src/bindings/selectors.cpp`; modify `module.cpp`,
  `_native.pyi`, `src/sqlearn/__init__.py` (`cols`), `tests/public_api.txt`
- Test: `engine/tests/select/test_select.cpp`, `tests/library/test_selectors.py`
- Delete: `old_python/src/sqlearn/_selectors.py` and its old unit tests

**Interfaces:**
- Produces, in `namespace sq::select`:
  `using Schema = std::vector<std::pair<std::string, std::string>>;` (name,
  DuckDB type as `str(type)` prints it);
  `bool is_numeric(std::string_view type);` (every integer and float type of
  the old `_NUMERIC` and `DECIMAL(p, s)`), `bool is_text(std::string_view
  type);` and the old module's other kinds;
  `class Selector` (a value type over a variant of `Cols`, `Kind`, `Or`, `And`,
  `Sub`, `Not`) with `std::vector<std::string> resolve(const Schema &) const`,
  `bool may_match(std::string_view type) const`, `std::string repr() const`,
  and `operator|`, `operator&`, `operator-`, `operator~`.
- A name `resolve` cannot find raises `core::UserError` with the old message.
- Bound as the Python `Selector` (`sqlearn._selectors.Selector`'s behaviour:
  `|`, `&`, `-`, `~`, `repr`, `resolve(schema)` taking a relation's
  `(name, DuckDBPyType)` pairs, the binding converting each type by `str`),
  `sq.cols(...)` and `to_selector(...)`.

- [x] **Step 1: Write the failing tests**: in C++, the combinations' laws as
  RapidCheck properties over random schemas (`~~s == s` resolved, De Morgan,
  `a - b == a & ~b`), the old module's `repr`s, and `resolve`'s order (the
  schema's); in Python, the old tests of `sq.cols` rewritten against real
  `duckdb` relations, including columns named `select`, `"q"`, `a.b`, `Ö`.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement** the group, the binding and `sq.cols`; record the
  public names.
- [x] **Step 4: Run** `just test local engine` and `just test local python` →
  PASS; at the part's end `just check local all`, `just verify local`,
  `just loop`, every failure named.
- [x] **Step 5: Commit** `feat: sq.cols and the selectors in C++ (#82)`, and
  tick Part 1 in the index plan.
