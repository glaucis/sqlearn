---
type: task
tags: [distributions, boost-math, duckdb, scalar-functions, cpp, validation, windows, fuzzing]
summary: "Implementation plan for Phase 3b of the native engine: 28 DuckDB scalar functions for normal, t, chi-squared and F distributions on Boost.Math in a C++ dist group, with references, validation, benchmark and ADR tasks."
related: [docs/specs/native-engine-phase-3b.md, docs/plans/2026-12-13-native-engine-phase-3b-part-2.md, docs/architecture/stores.md, docs/architecture/libraries.md, docs/architecture/validation.md, docs/architecture/engine-inventory.md, docs/specs/native-engine.md, docs/adr/0096-the-distribution-functions.md, docs/adr/index.md, engine/cmake/pins.cmake, engine/src/dist/policy.hpp, engine/src/dist/dist.hpp]
mdindex: [type=0ebb42, tags=c94a92, summary=491ee8, related=99f48e, qmd=e916d9]
qmd: {metadata: {type: task, tags: [distributions, boost-math, duckdb, scalar-functions, cpp, validation, windows, fuzzing], archived: false}}
---
# Native engine Phase 3b: the distribution functions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the normal, t, chi² and F distributions as 28 DuckDB scalar
functions (`pdf`, `logpdf`, `cdf`, `sf`, `logsf`, `ppf`, `isf` each) in C++ on
Boost.Math, on macOS, Linux and Windows, validated against mpmath.

**Architecture:** A pure C++ group, `dist` (`engine/src/dist/`), checks the
arguments, answers every edge itself and calls Boost.Math (standalone,
header-only, one policy header) only for finite values inside the support; it
knows nothing of DuckDB. The extension (`engine/extension/src/dist_functions.*`)
registers the 28 names from one table and runs the core over DuckDB's
vectors, on every place, Windows included. Exact references at 50 digits
(Boost.Multiprecision, test-only) check the double path in C++; mpmath checks
it independently in `validate_dist`.

**Tech Stack:** C++23 under Bazel and `just`, DuckDB 2.0.1's scalar function
API, Boost.Math and Boost.Multiprecision (boost-1.93.0, standalone,
BSL-1.0), Catch2, RapidCheck, libFuzzer, sqllogictest, Python 3.12 (uv) with
mpmath for the runner and scipy for the benchmark.

**Spec:** `docs/specs/native-engine-phase-3b.md` (approved 2026-12-13).

**Parts.** This file is part 1 and the index. Part 1 is Tasks 1 to 4 below,
built on `phase-3b-dist` before Tomas's amendments of 2026-12-13 (spec §8);
its Tasks 5 to 8 are superseded by
[part 2](2026-12-13-native-engine-phase-3b-part-2.md), the amendments:
`logcdf`, NaN refused with `sqlearn_nan`, the mpmath references and the 4-ULP
gate on five places, the accuracy work, float32, fuzzing, the benchmark and
the close.

## Global Constraints

- 28 names, `sqlearn_<d>_<k>`, d in `norm`, `t`, `chi2`, `f`; k in `pdf`,
  `logpdf`, `cdf`, `sf`, `logsf`, `ppf`, `isf` (§4.1).
- Arguments after x (or p): `norm` (`mean`, `sd`), `t` (`df`), `chi2` (`df`),
  `f` (`dfn`, `dfd`); every argument DOUBLE (any numeric cast), result DOUBLE
  (§4.1).
- NULL in any argument → NULL. NaN in any argument → NaN (§4.2).
- Refused with `Why:` and `Fix:`, stopping the query: a df not above 0 or
  infinite (`t`'s `Fix:` names `sqlearn_norm_*`); `sd` not above 0 or
  infinite; `mean` infinite; for `ppf` and `isf` a p outside [0, 1] (§4.2).
- Answered, never refused: x outside the support or infinite (`cdf` 0 or 1,
  `sf` 1 or 0, `pdf` 0, `logpdf` −∞); `ppf(0)` the support's lower end,
  `ppf(1)` +∞ (`isf` mirrored); the density's pole at 0 (chi² df < 2, F
  dfn < 2) +∞, its value at 0 for df = 2 (dfn = 2) the limit (§4.2).
- `sf` and `isf` call Boost's complement, never 1 − x (§4.2).
- `logsf` is log(`sf`), −∞ past `sf`'s underflow, except the normal's far
  tail by an asymptotic series of ours; `logpdf` uses Boost's `logpdf`
  (§4.2).
- Boost is called only with finite x inside the support and p strictly in
  (0, 1); one policy: `promote_double<false>`, overflow and underflow
  `ignore_error`; domain, pole and evaluation errors go to our own handlers,
  which throw `core::PreconditionError`, turned into DuckDB's error by the
  extension's guard: never Boost's own exceptions, never a crash (§4.3).
- `BOOST_MATH_STANDALONE`; no `long double`; `-ffp-contract=off`; never
  `-ffast-math` (ADR 0063, 0071).
- Windows: the group, its C++ tests with the exact references, the
  extension and a Python test of the 28 run there; the SQL test files,
  `validate_dist`, fuzzing and the sanitizers do not (§4.4).
- Boost.Multiprecision is test-only: never linked into the module (§4.4).
- No check runs a benchmark; the benchmark runs on Tomas's go-ahead (ADR
  0072, 0081). No push or GitHub run without his word.
- Every submodule is pinned in `engine/cmake/pins.cmake` and moved by hand
  (ADR 0086); every runtime library joins `THIRD_PARTY.md` and `NOTICE` (ADR
  0066); every build folder joins `docs/architecture/stores.md` (ADR 0082).
- British English in prose, American spelling in identifiers (ADR 0010).
- The work is on a branch `phase-3b-dist` of this checkout, merged into
  `main` on Tomas's word; `just loop` passes on the tip before any push.

## Review Focus

- **A whole column with a NaN or NULL in it, in one query**: each row is
  answered on its own; one NaN does not refuse the query, one NULL does not
  null the rest. Test in Task 4 (SQL) and Task 4's Python test.
- **The selectors' real shape: F with dfd near 1e9** (n − k for a billion
  rows) and a statistic of 0 or of 1e6: `sf` is 1, or a tiny positive
  number, never NaN or 0 when the true value is above the smallest double.
  Test in Task 2 and in `validate_dist`'s grid (Task 6).
- **Integer columns as arguments** (`df` from `count(*) - 2`, a BIGINT): cast
  and answered, not refused at bind. Test in Task 4.
- **p exactly 0 or 1 to `ppf`/`isf`, and x exactly at the support's end (0
  for chi² and F)**: answered by §4.2's rules, never reaching Boost (which
  would report overflow or a pole). Test in Task 1 (norm) and Task 2.
- **A refusal on row one million**: the error names the function and the
  bad value, and the query stops cleanly, no crash, under the sanitizers.
  Test in Task 4 (SQL) and Task 5 (fuzzing).

---

### Task 1: Boost.Math, the policy, and the normal in a `dist` group

**Files:**
- Create: `engine/third_party/boost_math` (submodule `boostorg/math`, tag
  `boost-1.93.0`); `engine/bazel/third_party/boost_math.BUILD` (its
  `include/` as a system include, header-only, `BOOST_MATH_STANDALONE`
  defined for its dependants; `exports_files(["LICENSE"])` or its licence
  file's name)
- Modify: `.gitmodules`, `MODULE.bazel` (`new_local_repository`
  `boost_math`, beside `catch2`), `engine/cmake/pins.cmake`
  (`SQ_BOOST_MATH_COMMIT` and its row in the submodule list)
- Create: `engine/src/dist/BUILD.bazel` (`sq_group(name = "dist", ...)` as
  `linalg`'s, without `windows_skipped`, deps `//engine/src/core`,
  `@boost_math`), `engine/src/dist/policy.hpp`, `engine/src/dist/dist.hpp`,
  `engine/src/dist/dist.cpp`, `engine/src/dist/norm.cpp`
- Test: `engine/tests/dist/BUILD.bazel`, `engine/tests/dist/test_norm.cpp`
- Modify: `THIRD_PARTY.md`, `NOTICE`, `docs/architecture/libraries.md`
  (Boost.Math: kept, why, its licence)

**Interfaces:**
- Produces, in `sq::dist` (`dist/dist.hpp`):

```cpp
namespace sq::dist {
enum class Kind { pdf, logpdf, cdf, sf, logsf, ppf, isf };
enum class Family { norm, t, chi2, f };
// "sqlearn_f_sf": the SQL name a message starts with.
std::string sql_name(Family family, Kind kind);
// The kind's first argument's SQL name: "x", or "p" for ppf and isf.
// Each throws core::Error (what names sql_name and the bad argument by
// name and value; Why:; Fix:) for §4.2's refusals, returns NaN for any NaN
// argument, and answers every edge before calling Boost.
double norm(Kind kind, double x, double mean, double sd);
double t(Kind kind, double x, double df);           // Task 2
double chi2(Kind kind, double x, double df);        // Task 2
double f(Kind kind, double x, double dfn, double dfd);  // Task 2
}
```

- Produces, in `dist/policy.hpp`:
  `using Policy = boost::math::policies::policy<...>` with
  `promote_double<false>`, `promote_float<false>`, overflow and underflow
  `ignore_error`, domain, pole and evaluation errors `user_error`; the user
  handlers (`boost::math::policies::user_domain_error` and the others, defined
  in `dist.cpp`) throw `core::PreconditionError`, which the extension's guard
  already turns into DuckDB's error (ADR 0065). The header is the only one that
  includes Boost's policy headers; every distribution `.cpp` includes it before
  any Boost distribution header.

- [x] **Step 1: Add the submodule and its Bazel repository.** `git submodule
  add --depth 1 https://github.com/boostorg/math engine/third_party/boost_math`
  at `boost-1.93.0`, `shallow = true` in `.gitmodules`; the pin and the
  `BUILD` file as above. Run: `tools/bin/bazel test
  //engine/bazel/tests:pins_test`. Expected: PASS.
- [x] **Step 2: Write the failing tests** in `test_norm.cpp`:
  - `TEST_CASE("the normal's known values")`: `norm(cdf, 0, 0, 1) == 0.5`;
    `norm(pdf, 0, 0, 1)` within 1 ULP of 1/√(2π); `norm(ppf, 0.975, 0, 1)`
    within 4 ULPs of 1.959963984540054; `norm(sf, 38, 0, 1)` a subnormal,
    within 1e-320 absolutely of 2.8854283600687843e-316 (mpmath, 50 digits);
    `norm(sf, 10, 0, 1)` within 4 ULPs of 7.619853024160526e-24 (the
    anti-goal: not 0); mean and sd
    shift and scale: `norm(cdf, 7, 5, 2) == norm(cdf, 1, 0, 1)`.
  - `TEST_CASE("the normal answers its edges")`: `cdf(−∞)` 0, `cdf(+∞)` 1,
    `sf(+∞)` 0, `pdf(±∞)` 0, `logpdf(±∞)` −∞, `ppf(0)` −∞, `ppf(1)` +∞,
    `isf(0)` +∞, `isf(1)` −∞.
  - `TEST_CASE("NaN in, NaN out")`: a NaN in each argument position of each
    kind gives NaN, refusing nothing (a NaN `sd` included).
  - `TEST_CASE("the normal's refusals")`: `sd` 0, −1, +∞; `mean` ±∞; p
    −0.1 and 1.1 to `ppf` and `isf`: each throws `core::Error` whose
    `what()` starts with `sqlearn_norm_<kind>` and names the argument and
    its value, with non-empty `why()` and `fix()`.
  - `TEST_CASE("the normal's far-tail logsf stays finite")`:
    `norm(logsf, 40, 0, 1)` within 4 ULPs of −804.6084420137538
    (`mp.log(mp.ncdf(-40))` at 50 digits); `norm(logsf, 1e10, 0, 1)` within
    4 ULPs of −5.0000000000000000024e19 (`mp.log(mp.ncdf(-1e10))`).
  - `rc::prop("cdf + sf = 1 and ppf inverts cdf")` over x in ±30, mean in
    ±1e3, sd in [1e-3, 1e3]: |cdf + sf − 1| ≤ 4ε; for cdf in [1e-300,
    1 − 1e-12], |ppf(cdf(x)) − x| ≤ 64ε · max(1, |x|) · sd.
- [x] **Step 3: Run them and see each fail.** Run: `just test local engine`.
  Expected: FAIL, `dist/dist.hpp` not found.
- [x] **Step 4: Implement** `policy.hpp`, `dist.hpp`, `dist.cpp` (the
  argument checks shared by the four families, `sql_name`, the user error
  handlers) and `norm.cpp` (`boost::math::normal_distribution<double,
  Policy>`; `sf` and `isf` through `complement`; `logpdf` through Boost's
  `logpdf`; `logsf` as `log(sf)` while `sf` ≥ 1e-300, past it the
  asymptotic series of log Φ(−z) = −z²/2 − log(z√(2π)) + log(1 − 1/z² +
  3/z⁴ − 15/z⁶ + …), summed until a term is below ε of the sum).
- [x] **Step 5: Run** `just test local engine` and `tools/bin/bazel test
  --config=llvm //engine/tests/dist/...`. Expected: PASS.
- [x] **Step 6: Run the Windows stage**: `just test windows-vm engine`.
  Expected: PASS, `//engine/tests/dist` among the tests run (MSVC compiles
  Boost; a warning of Boost's own is silenced in the BUILD file's system
  include, never with a flag on our sources).
- [x] **Step 7: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: the normal distribution on Boost.Math, in a dist group
  (#81)`.

### Task 2: t, chi² and F in the core

**Files:**
- Create: `engine/src/dist/t.cpp`, `engine/src/dist/chi2.cpp`,
  `engine/src/dist/f.cpp`
- Test: `engine/tests/dist/test_t.cpp`, `test_chi2.cpp`, `test_f.cpp`
- Modify: `engine/src/dist/BUILD.bazel`, `engine/tests/dist/BUILD.bazel`

**Interfaces:**
- Consumes: Task 1's `Kind`, `Family`, `sql_name`, `Policy`.
- Produces: `t`, `chi2`, `f` as declared in Task 1.

- [x] **Step 1: Write the failing tests**, for each family:
  - known values, each within 8 ULPs (16 for `ppf`/`isf`) of a value
    computed with mpmath at 50 digits and pasted into the test with the
    expression that made it as a comment: t(df = 1) `cdf` against
    1/2 + atan(x)/π at x = 3; chi²(df = 2) `sf` against e^(−x/2) at x = 10
    and x = 1400 (≈ 1e-304, the far tail); F's `sf` at (4.2; 2, 97), at
    (0; 1, 1e9) = 1, at (1e6; 3, 1e9) tiny and positive; F(1, d) at x
    against t(d)'s two tails at √x; `chi2(isf, 0.05, 3)` and
    `f(isf, 0.05, 2, 97)`, the textbook critical values.
  - the edges: x < 0 for chi² and F (`cdf` 0, `sf` 1, `pdf` 0, `logpdf`
    −∞); x = 0: chi² `pdf` with df 1 is +∞, with df 2 is 0.5, with df 3 is
    0; F `pdf` with dfn 1 +∞, dfn 2 1, dfn 3 0; `ppf(0)` 0 for chi² and F,
    −∞ for t; `ppf(1)` +∞.
  - NaN in, NaN out in each argument; the refusals: df 0, −1, +∞ for each
    (t's `fix()` contains `sqlearn_norm_`), p outside [0, 1].
  - non-integer df answered: `chi2(cdf, 1.5, 0.5)`, `t(cdf, 1, 2.5)`.
  - `rc::prop`: `cdf + sf = 1` within 4ε where both ≥ 1e-3; `cdf` monotone
    in x; `logsf = log(sf)` within 2ε relative where `sf` ≥ 1e-300;
    `isf(sf(x)) ≈ x` within 1e-10 relative where `sf` in [1e-300, 0.999].
- [x] **Step 2: Run them and see each fail.** Run: `just test local
  engine`. Expected: FAIL, undefined `sq::dist::t` (and the others).
- [x] **Step 3: Implement** each on `boost::math::students_t_distribution`,
  `chi_squared_distribution`, `fisher_f_distribution` with `Policy`, the
  edges answered before Boost, `sf`/`isf` by `complement`.
- [x] **Step 4: Run** `just test local engine`, the llvm config as Task 1,
  and `just test windows-vm engine`. Expected: PASS.
- [x] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: the t, chi² and F distributions in the core (#81)`.

### Task 3: The exact references in C++ (#102's layer 1)

**Files:**
- Create: `engine/third_party/boost_multiprecision` (submodule
  `boostorg/multiprecision`, the same tag), its `BUILD` file in
  `engine/bazel/third_party/` (visible to `//engine/tests/dist` alone)
- Modify: `.gitmodules`, `MODULE.bazel`, `engine/cmake/pins.cmake`
- Test: `engine/tests/dist/test_reference.cpp`
- Modify: `docs/architecture/libraries.md` (Boost.Multiprecision, test-only,
  never linked into the module)

**Interfaces:**
- Consumes: the four families of Tasks 1 and 2.
- Produces: `test_reference.cpp`, and in it the measured bounds the
  validation runner (Task 6) starts from.

- [x] **Step 1: Add the submodule** and pin as Task 1, Step 1. Run the pins
  test. Expected: PASS.
- [x] **Step 2: Write the test**: for each of the 28, on a fixed grid (x at
  the support's edge, the bulk and both tails to 1e-300; df in {0.5, 1, 2.5,
  10, 1e3, 1e9}; p in {1e-300, 1e-10, 0.05, 0.5, 0.95, 1 − 1e-10}), the same
  Boost distribution on `cpp_bin_float_50` with `Policy`'s error handling
  at 50 digits, the double result's relative error in ULPs (for `ppf`/`isf`
  in x) recorded, `REQUIRE` it within the bound: 16 ULPs for `pdf`, `cdf`,
  `sf`, `logpdf`, `logsf`; 64 for `ppf`, `isf`. A bound that a function
  misses is not loosened in this task: the case is printed with its
  measured error and the task stops for the controller, who brings it to
  Tomas (spec §3: xsf's numbers beside it).
- [x] **Step 3: Run it and see it fail first with the bound set to 0**
  (proves it measures), then at the bounds. Run: `tools/bin/bazel test
  //engine/tests/dist:test_reference`. Expected: FAIL at 0, PASS at the
  bounds.
- [x] **Step 4: Prove the module holds none of it**: a line in the module's
  forbidden-symbols or linked-libraries check (`//engine/module`'s
  `module_imports_test.py` or the wheel's `installed_checks.py`, whichever
  lists what the module may not hold) naming `boost::multiprecision`.
  Run: `tools/bin/bazel test --test_tag_filters=-full //engine/module/...`.
  Expected: PASS; with a deliberate `#include` of multiprecision in
  `dist.cpp`, FAIL; the deliberate include removed.
- [x] **Step 5: Run on Windows**: `just test windows-vm engine`. Expected:
  PASS. If multiprecision standalone fails to build under MSVC or our
  flags, stop for the controller (spec §4.4: Tomas decides).
- [x] **Step 6: Check and commit**: `just fmt local all`, `just check local
  all`; `test: exact references at 50 digits for the distributions (#81,
  #102)`.

### Task 4: The 28 SQL functions, on every place

**Files:**
- Create: `engine/extension/src/dist_functions.hpp`,
  `engine/extension/src/dist_functions.cpp`
- Modify: `engine/extension/src/sqlearn_extension.cpp` (call
  `register_dist(loader)` on every place, no `#ifdef`),
  `engine/extension/BUILD.bazel` (the two sources and
  `//engine/src/dist:dist_module` on every place, Windows included, beside the
  BLAS lists that stay off Windows), `engine/sqllogic/BUILD.bazel` (`dist` in
  `_GROUPS`)
- Test: `engine/extension/test/sql/sqlearn_norm.test`, `sqlearn_t.test`,
  `sqlearn_chi2.test`, `sqlearn_f.test`; `tests/engine/test_dist.py`

**Interfaces:**
- Consumes: `sq::dist` (Tasks 1, 2).
- Produces: `void register_dist(duckdb::ExtensionLoader &loader);` in
  `sq::extension`; the 28 SQL names of the Global Constraints.

- [x] **Step 1: Write the failing SQL tests**, one file per family: each of
  its seven names with its argument count (a wrong count fails at bind,
  DuckDB's own message); `SELECT sqlearn_f_sf(4.2, 2, 97)` to 12 places;
  NULL in each position → NULL; `'NaN'::DOUBLE` in each position → NaN;
  each refusal's full text (`statement error` with the `Why:` and `Fix:`
  lines); the support's edges and `'inf'::DOUBLE`; a table of 1,000 rows
  with one NaN and one NULL row, answered row by row; df from `count(*) -
  2` (BIGINT); a `GROUP BY` of three groups; a refusal on the last row of
  10,000 stops the query with the error.
- [x] **Step 2: Write the failing Python test** `tests/engine/test_dist.py`:
  for each of the 28, `duckdb.connect().execute("SELECT sqlearn_<d>_<k>(...)")`
  through sqlearn's own `duckdb` module answers one known value within
  1e-12 relative (the values of Tasks 1 and 2); one refusal raises
  `duckdb.InvalidInputException` whose text has `Why:` and `Fix:`; runs on
  all three platforms (no skip on Windows).
- [x] **Step 3: Run them and see each fail.** Run: `just test local sql
  python`. Expected: FAIL, `sqlearn_norm_cdf` does not exist.
- [x] **Step 4: Implement** `dist_functions.*`: one table of the 28 (family,
  kind, argument names) from which each `duckdb::ScalarFunction` is built,
  every argument `LogicalType::DOUBLE` (DuckDB casts the numeric types);
  the body a `TernaryExecutor`/`GenericExecutor` over the vectors that
  handles NULL by DuckDB's validity, calls `sq::dist`, and turns a
  `core::Error` into `duckdb::InvalidInputException` with the message in
  sqlearn's form, inside the existing guard (`messages.hpp`). Constant
  parameters across a vector may build the Boost distribution once (spec
  §4.3, by measurement; not required).
- [x] **Step 5: Run** `just test local sql python engine`, then `just test
  windows-vm python engine`. Expected: PASS; on Windows `test_dist.py` ran
  (not skipped).
- [x] **Step 6: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: the 28 distribution functions in SQL, Windows included
  (#81)`.

### Task 5: Fuzzing (superseded by part 2)

**Files:**
- Create: `engine/fuzz/fuzz_dist.cpp`, `engine/fuzz/replay_dist.cpp`,
  `engine/fuzz/dist_property.hpp`, a seed corpus in
  `engine/fuzz/corpus/dist/`
- Modify: `engine/fuzz/BUILD.bazel` (a `dist` target as `linalg`'s)

**Interfaces:**
- Consumes: `sq::dist`.

- [ ] **Step 1: Write the property** (`dist_property.hpp`): from the fuzz
  bytes, a family, a kind and doubles (NaN, ±inf, subnormals, ±1e±300, 0,
  negatives favoured); the call either returns or throws `core::Error`
  whose `what()` starts with the SQL name, and the throw happens exactly
  when §4.2 says (a precondition function in the property, written from the
  Global Constraints, not from `dist.cpp`); a returned `cdf`/`sf` is NaN or
  in [0, 1]; a `PreconditionError` (Boost's recorded domain, pole or
  evaluation error) is a failure.
- [ ] **Step 2: Run it**: `just test local fuzz` (each target for its
  usual time, `fuzz_dist_test` among them).
  Expected: no crash, no failure; any input that fails is fixed with a test
  in Task 1's or 2's file and its input kept in the corpus.
- [ ] **Step 3: Check and commit**: `just fmt local all`, `just check local
  all`; `test: fuzz the distribution functions (#81)`.

### Task 6: The validation runner (superseded by part 2)

**Files:**
- Create: `validation/sqlearn/dist/__init__.py`,
  `validation/sqlearn/dist/validate_dist.py`,
  `validation/sqlearn/dist/dist.results.json` (written by `just build local
  results`)
- Modify: `validation/BUILD.bazel` (`sq_validate_test(name =
  "validate_dist_test", runner = "validation.sqlearn.dist.validate_dist")`),
  `just/validate.just` (the `dist` area, its comment line),
  `docs/architecture/validation.md` (the runner)

**Interfaces:**
- Consumes: the 28 SQL functions through sqlearn's `duckdb` module.
- Produces: `just validate local dist`.

- [ ] **Step 1: Write the runner** as `validate_linalg.py` is written (its
  `_cases` helpers, `DIGITS` = 50), its docstring listing each measure: the
  references `mp.ncdf`, `mp.erfc`, `mp.betainc(..., regularized=True)`,
  `mp.gammainc(..., regularized=True)`, the densities in closed form, the
  inverses by `mp.findroot` started at the double's answer; the grids of
  spec §4.4 (x to tails of 1e-300; df from 1e-3 to 1e10, whole and not; F
  at (k − 1, n − k) for k in {2, 3, 10} and n up to 1e9); each case the
  worst relative error in ULPs of one function on one grid, for
  `ppf`/`isf` in x, and where the inverse is ill conditioned (|d cdf/dx| ·
  |x| < 1e-8), the residual in p instead; the bounds from Task 3's
  measurements, written with a reason each.
- [ ] **Step 2: Run it and see it fail** with every bound at 0. Run: `just
  validate local dist`. Expected: FAIL, every case.
- [ ] **Step 3: Set the bounds** from the measurement on macOS, then run
      `just validate linux-vm dist` (Linux arm64), and add `dist` beside `gram`
      and `linalg` in the loop's Linux validate stage (`validation/_loop.py`,
      its `_types("validate", ...)`, with its test). Expected: PASS on both with
      the same bounds; a bound that differs needs a written reason in the
      runner.
- [ ] **Step 4: Write the results**: `just build local results`; commit
  `dist.results.json`.
- [ ] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`, `just validate local dist`; `test: validate the distributions
  against mpmath (#81)`.

### Task 7: The benchmark (written, not run) (superseded by part 2)

**Files:**
- Create: `validation/benchmarks/distributions.py`,
  `docs/benchmarks/distributions.md` ("not yet run")
- Modify: `just/bench.just` (`distributions`, its comment line),
  `docs/benchmarks/index.md`

- [ ] **Step 1: Write the script** as `validation/benchmarks/linalg.py`: each
  of the 28 over a column of 10,000,000 values against scipy's
  (`scipy.stats.<d>.<k>`), scipy single-threaded and sqlearn with `SET
  threads = 1`, then sqlearn at its default threads; the answers checked
  against each other within Task 6's bounds before timing.
- [ ] **Step 2: Prove it runs** on 1,000 values only, through its test in
  `tests/validation/` (as `test_gram_benchmark.py`). Run: `just test local
  python`. Expected: PASS. The real run waits for Tomas (ADR 0072): about
  the time and load are measured from the 1,000-value run and written on
  the page for him.
- [ ] **Step 3: Check and commit**: `just fmt local all`, `just check local
  all`; `test: the distributions' benchmark, not yet run (#81)`.

### Task 8: The ADR, the documents and the close (superseded by part 2)

**Files:**
- Create: `docs/adr/0096-the-distribution-functions.md` (the form: one name
  per function with scipy's names; NULL, NaN, refusals and the support as
  §4.2; never 1 − cdf; Boost standalone, double in double, no exceptions;
  the first functions on Windows, proven by C++ and Python), its line in
  `docs/adr/index.md`
- Modify: `docs/specs/native-engine.md` §4 (3b built),
  `docs/architecture/engine-inventory.md` (`feature_selection/_scores.py`'s
  row), `GLOSSARY.md` (survival function, if the docs use it),
  `HANDOFF.md`, `CLAUDE.md`'s state paragraph; #81 (3b's summary), #102
  (layer 1 started)

- [ ] **Step 1: Write the ADR and the documents.** Run: `just check local
  links`. Expected: PASS.
- [ ] **Step 2: Run the end-of-work checks**: `just check local all`, `just
  test local engine sql python`, `just validate local dist`, `just verify
  local`, `just loop`. Expected: each PASS, each named in the summary.
- [ ] **Step 3: Request the whole-branch review**
  (superpowers:requesting-code-review), fix what it finds, re-review.
- [ ] **Step 4: Commit** `docs: Phase 3b built, the distribution functions
  (#81)`; the spec and this plan stay unarchived until the benchmark runs
  on Tomas's go-ahead (as Phase 3a's); merge and push on his word.
