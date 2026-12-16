---
type: task
tags: [native-engine, cpp, bindings, duckdb, expressions, naming-rule, selectors, migration]
summary: "Index plan for Phase 4 G1 rebuilding the old Python expressions and names modules in C++ with nanobind bindings, split into two parts, with global constraints and review focus areas."
related: [docs/plans/archived/2026-12-14-native-engine-g1-part-1.md, docs/plans/archived/2026-12-14-native-engine-g1-part-2.md, docs/specs/archived/native-engine-g1-expressions-and-names.md, engine/bazel/flags.bzl, engine/src/bindings/guard.hpp, tests/public_api.txt, docs/architecture/stores.md, engine/bazel/skipped_on_windows.txt, GLOSSARY.md]
mdindex: [type=0ebb42, tags=743286, qmd=4dcddc, summary=f6807e, related=548403]
qmd: {metadata: {type: task, tags: [native-engine, cpp, bindings, duckdb, expressions, naming-rule, selectors, migration], archived: true}}
---
# Native engine, Phase 4, G1: expressions and names — index plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** G1's nine old Python modules (errors, expression helpers, the naming
rule, selectors, group-method column reading, `sq.fn`, `sq.agg`) rebuilt in
C++ with thin nanobind bindings, the public API exactly as the old Python had
it.

**Architecture:** Two kinds of C++. DuckDB-free groups (`sq_group`, every
flavour, every place, Windows included) hold the rules: the naming rule, the
selectors' algebra over type names, the aggregates' catalogue and checks, the
group methods' argument rules, the error kinds. One DuckDB-linked library,
`engine/src/expr`, builds DuckDB's `ParsedExpression` trees (approach A); it is
compiled in release (and in the sanitized DuckDB's configuration on macOS, the
full tier), as `engine/extension` and `engine/sqllogic` are, and is linked into
the module through the bindings. Python sees the trees rebuilt node by node
with DuckDB's Python constructors, so the old text (`ln("a")`) holds.

**Tech Stack:** C++23 (ADR 0097), DuckDB 2.0's C++ API (pinned submodule),
nanobind, Catch2 and RapidCheck, pytest, Bazel under `just`.

**Spec:**
[docs/specs/archived/native-engine-g1-expressions-and-names.md](../../specs/archived/native-engine-g1-expressions-and-names.md)

## The parts

- [x] **Part 1, the foundations** (Tasks 1 to 6):
  [2026-12-14-native-engine-g1-part-1.md](2026-12-14-native-engine-g1-part-1.md):
  the DuckDB-linked library and its C++ test program, the errors and warnings,
  the bridge, the expression helpers and markers, the naming rule, the
  selectors.
- [x] **Part 2, the user-facing names and the close** (Tasks 7 to 13):
  [2026-12-14-native-engine-g1-part-2.md](2026-12-14-native-engine-g1-part-2.md):
  the group methods' column reading, `sq.fn`, `sq.agg`'s built-ins, the
  user-built `Aggregate`, the validation runner, the fuzzing, the docs and the
  old Python's deletion.

Part 2 starts when Part 1's six tasks are merged into the branch; each part's
tasks run in order.

Two calls of the plan's, against the spec's letter, for Tomas to overrule:

- **Windows runs G1's DuckDB-free C++ tests and every Python test, but not
  `engine/src/expr`'s C++ tests** (spec §4.4 says G1's C++ tests run there):
  no DuckDB-linked test program is built on Windows (part 5 of the build loop,
  decision 1, as the SQL runner). The trees are still exercised on Windows
  through the Python tests, which run the module.
- **The bridge's parse is not fuzzed by sqlearn** (spec §4.4): its input goes
  to DuckDB's own parser, fuzzed upstream, and a DuckDB-linked fuzz target
  does not exist; Task 3's round-trip property over hostile names covers the
  bridge, and Task 12 fuzzes the naming rule and the selectors.

## Global Constraints

- C++23, `-std=c++23` / `-std:c++23`; `std::mdspan` and `std::flat_map`
  allowed (ADR 0097). Flags only in `engine/bazel/flags.bzl`.
- The safety rules (ADR 0065): RAII, no raw `new`/`delete`, warnings as
  errors, clang-tidy, sanitizers, fuzzing, no crash reaching the user; every
  binding body inside `sq::bindings::guarded` (`engine/src/bindings/guard.hpp`).
- The bindings decide nothing: they name, document and convert (ADR 0070).
- The public API unchanged (Tomas, 2026-12-14: "Keep api."): every name,
  argument, default, result, `repr`, equality, message and docstring of
  `sqlearn.errors`, `sq.cols`, `sq.fn`, `sq.agg` as in
  `old_python/src/sqlearn/`; each public name recorded in
  `tests/public_api.txt` in the commit that adds it.
- A user's mistake raises `sqlearn.errors.SqlearnError` whose message is the
  old one-line `<what>. Why: <why>. Fix: <fix>.`, byte for byte; a bug of
  sqlearn's raises `InternalError` as today.
- Behaviour inside the library tested in C++; behaviour seen through `sq.`
  tested in Python (ADR 0070). Name tests in `GLOSSARY.md` terms.
- The old Python is read, never run or imported (ADR 0073); each module is
  deleted, with its old tests, in the task that replaces it.
- Every new cache or build folder on `docs/architecture/stores.md` (ADR 0082);
  a test Windows skips joins `engine/bazel/skipped_on_windows.txt` (and Linux's
  list) in the same commit, every section that runs it.
- No limit of sqlearn's own on what a user builds: trees are walked with an
  explicit stack, never by recursion (ADR 0098, Tomas, 2026-12-14). The
  expressions sqlearn builds over many operands are balanced trees, never
  chains, to stay inside DuckDB's `max_expression_depth`; a user's own
  expression past that limit is a `SqlearnError` naming the setting (ADR
  0098).
- A user's expression node that no DuckDB Python builder can make crosses to
  Python as `duckdb.SQLExpression` of its text, as the old `sq.fn` passed it
  through (the controller's ruling of 2026-12-14, his to overrule); nodes
  sqlearn builds always cross node by node.
- No benchmark without Tomas's go-ahead (ADR 0072). Never `--no-verify`, never
  `git stash`. British English in prose, American spelling in identifiers.
- At each commit: `just fmt local all`, the tests of what it touches
  (`just test local engine`, `just test local python`, `just test local sql`),
  every failure named. At the end of each part: `just check local all`,
  `just verify local`, `just loop`.

## Review Focus

- **Hostile column names** (a quote, a space, a keyword such as `select`, a
  dot, `"`, an empty-looking name, non-ASCII, two names equal without case):
  every function, aggregate and selector must reach DuckDB with that exact
  name. Owned by Task 3 (the bridge's property test) and Task 6 (selectors).
- **Python values of every constant type** (None, bool, int beyond 2⁶³,
  float NaN and ±inf, str with quotes, bytes, `Decimal`, `datetime`, numpy
  scalars, empty and nested lists): `sq.fn.const(v)` and the aggregates'
  defaults give the old text. Owned by Task 3.
- **Unicode case in the naming rule** (`Ö`/`ö`, `İ`, `ß`, Greek final sigma):
  the old Python's `str.lower()` to the letter. Owned by Task 5.
- **A float column's NaN beside NULL** in every aggregate: left out, as the old
  Python did. Owned by Task 9 and Task 11.
- **An `Aggregate` used as a key**: equal params in any order or with defaults
  spelled out hash and compare equal (`sq.agg.quantile(q=0.9) ==
  sq.agg.quantile(q=0.9, method="linear")`). Owned by Task 9.
