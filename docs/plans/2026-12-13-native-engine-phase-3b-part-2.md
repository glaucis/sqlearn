---
type: task
tags: [distributions, native-engine, duckdb, float32, accuracy, nan-handling, mpmath, testing]
summary: "Implementation plan for Phase 3b part 2: take the native engine's distribution functions to 64 (eight kinds, two precisions) with NaN refusal via sqlearn_nan, and every answer within 4 ULPs of mpmath references on five platforms."
related: [docs/specs/native-engine-phase-3b.md, docs/plans/2026-12-13-native-engine-phase-3b.md, docs/architecture/validation.md, docs/adr/0096-the-distribution-functions.md, docs/adr/index.md, docs/specs/native-engine.md, docs/architecture/engine-inventory.md, GLOSSARY.md, HANDOFF.md, CLAUDE.md, engine/src/dist/dist.hpp, engine/extension/src/dist_functions.cpp]
mdindex: [type=0ebb42, tags=bd73e7, summary=921525, related=189d12, qmd=916cf9]
qmd: {metadata: {type: task, tags: [distributions, native-engine, duckdb, float32, accuracy, nan-handling, mpmath, testing], archived: false}}
---
# Native engine Phase 3b, part 2: the amendments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [x]`) syntax for tracking.

**Goal:** Take part 1's 28 float64 functions to the amended spec: 64 functions
(eight kinds, two precisions), a NaN refused unless `sqlearn_nan =
'propagate'`, and every answer within 4 ULPs of mpmath's exact value on the
five places.

**Architecture:** Part 1's `dist` group and extension stay. A committed file
of mpmath references, written once by `just build local results`, drives a
gate through real SQL (`validate_dist` on macOS and Linux, a Python test on
every place, Windows included); the accuracy tasks then replace Boost
wherever the gate shows a miss: arguments formed in double-double, quantiles
refined against `cdf`/`sf`, tail and large-df expansions of our own. float32
overloads bind by the value argument; their kernels are written and
validated, and the float64 answer rounded to float serves them until the
benchmark.

**Tech Stack:** as part 1 (C++23, Bazel under `just`, DuckDB 2.0.1, Boost.Math
1.93.0 standalone, Catch2, RapidCheck, libFuzzer, sqllogictest), plus mpmath
for the reference file and scipy for the benchmark.

**Spec:** `docs/specs/native-engine-phase-3b.md` (approved 2026-12-13,
amended the same day, §8).

## Global Constraints

Part 1's (`docs/plans/2026-12-13-native-engine-phase-3b.md`) hold, except
where these replace them:

- 32 names `sqlearn_<d>_<k>`, k in `pdf`, `logpdf`, `cdf`, `logcdf`, `sf`,
  `logsf`, `ppf`, `isf`; each with a DOUBLE and a FLOAT overload chosen by the
  value argument (x, or p); parameters DOUBLE in both; integers and DECIMAL
  bind to DOUBLE (§4.1).
- A NaN in any argument is refused with `Why:` and `Fix:` (the `Fix:` names
  `WHERE NOT isnan(...)` and `SET sqlearn_nan = 'propagate'`) unless the
  setting `sqlearn_nan` is `'propagate'`, which gives NaN; `'refuse'` is the
  default; read once per query; one rule for every argument (§4.2).
- Every answer within 4 ULPs of the exact value at the input given, in its own
  precision, on macOS arm64, Linux arm64 and x64, Windows arm64 and x64; for
  `ppf` and `isf` in x; log tails finite wherever the true value is a finite
  double (§2, §4.2). A point past the bar is a failure unless listed by name
  as a corner Tomas ruled on.
- While part 2 runs, the gate may carry an **open list** of named points
  still past the bar; every task that touches a family empties that family's
  entries; Task 12 requires the open list empty (each remaining point moved
  to Tomas's ruled corners only on his word).
- float32 kernels written and validated now; the float64 answer rounded to
  float serves the FLOAT overload until the benchmark (ADR 0087).
- Boost only with `promote_double<false>`; our own code where it misses;
  never `long double`, never `-ffast-math`, FMA only by `std::fma`
  (ADR 0063, 0071).
- Linux x64 and Windows x64 are proven on GitHub: a push only on Tomas's
  word, asked once with what it starts (Task 12).
- On branch `phase-3b-dist`; `just loop` passes on the tip before any push.

## Review Focus

- **A double-double argument that silently falls back to plain double at the
  edges** (x − mean overflowing, df + x² overflowing): the answer still
  within the bar or an honest edge, never NaN. Tests in Tasks 5 to 8.
- **A quantile refinement that does not converge** (flat `cdf`, p at 1e-300,
  df at 1e-3 or 1e10): bounded iterations, the best iterate, within the bar
  or on the open list by name, never a hang. Tests in Tasks 5 to 8 and
  fuzzing (Task 10).
- **`sqlearn_nan` set mid-session and reset**: the next query reads it; two
  connections each read their own. Test in Task 2.
- **A FLOAT column through a view or a cast** (`x::FLOAT`, a FLOAT parquet
  column): binds the FLOAT overload, answers FLOAT; a `REAL` literal
  likewise. Test in Task 9.
- **The reference file and the code drifting**: a grid point added to the
  writer but not regenerated, or a stale file; the gate checks the file's
  own digest and grid version. Test in Task 3.

---

### Task 1: `logcdf`, the eighth kind

**Files:**
- Modify: `engine/src/dist/dist.hpp` (`Kind::logcdf` after `cdf`),
  `dist.cpp`, `norm.cpp`, `t.cpp`, `chi2.cpp`, `f.cpp`, `edges.cpp`
- Modify: `engine/extension/src/dist_functions.cpp` (the table: 32 names)
- Test: `engine/tests/dist/test_norm.cpp`, `test_t.cpp`, `test_chi2.cpp`,
  `test_f.cpp`, `test_reference.cpp`;
  `engine/extension/test/sql/sqlearn_*.test`; `tests/engine/test_dist.py`

**Interfaces:**
- Produces: `sq::dist::Kind::logcdf`; `sql_name(f, Kind::logcdf)` is
  `sqlearn_<d>_logcdf`; the four family functions answer it.

- [x] **Step 1: Write the failing tests**: per family, `logcdf` at known
  points against mpmath at 50 digits (pasted with the expression), within 4
  ULPs: the bulk, and a far lower tail where `cdf` underflows (the normal at
  x = −40: equal to `logsf` at +40, −804.6084420137538; t, chi² near 0 with a
  small df, F likewise), finite; `logcdf = log(cdf)` within 2ε where `cdf` is
  a normal double; the edges (`logcdf(−∞)` = −∞, `logcdf(+∞)` = 0, below the
  support −∞); the SQL tests' new names and the Python test's 32.
- [x] **Step 2: Run them and see each fail.** Run: `just test local engine
  sql python`. Expected: FAIL, `Kind::logcdf` undeclared.
- [x] **Step 3: Implement**: `logcdf` mirrors `logsf` in each family
  (symmetry for the normal and t; for chi² and F the lower tail's own log
  computed directly where `cdf` underflows: the leading term of the lower
  incomplete gamma or beta in logs); the reference test gains the kind.
- [x] **Step 4: Run** `just test local engine sql python` and `just test
  windows-vm python engine`. Expected: PASS.
- [x] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: logcdf, the eighth kind (#81)`.

### Task 2: NaN refused, and the `sqlearn_nan` setting

**Files:**
- Modify: `engine/extension/src/dist_functions.cpp`,
  `engine/extension/src/sqlearn_extension.cpp` (the option's registration)
- Test: the four SQL files, `tests/engine/test_dist.py`

**Interfaces:**
- Consumes: the core's NaN in, NaN out, kept as the primitive (the core is
  unchanged; the extension decides).
- Produces: the DuckDB option `sqlearn_nan`, VARCHAR, `'refuse'` (default) or
  `'propagate'`, any other value refused at `SET` with a message in sqlearn's
  form.

- [x] **Step 1: Write the failing tests**: in each SQL file, a NaN in each
  argument position of a few functions is refused, the full text:
  `sqlearn_<d>_<k>: <arg> is NaN` then `Why:` (a NaN has no probability; it
  usually means a constant column or a bug upstream) and `Fix:` (filter it
  with `WHERE NOT isnan(<arg>)`, or `SET sqlearn_nan = 'propagate'` to get
  NaN back); after `SET sqlearn_nan = 'propagate'` the same calls give NaN;
  `RESET sqlearn_nan` refuses again; `SET sqlearn_nan = 'maybe'` is refused;
  a 1,000-row column with one NaN row: refused by default, answered row by
  row with NaN under propagate. In the Python test: two connections, one set
  to propagate and one not, each answering by its own setting.
- [x] **Step 2: Run them and see each fail.** Run: `just test local sql
  python`. Expected: FAIL (NaN returned; option unknown).
- [x] **Step 3: Implement**: register the option with
  `config.AddExtensionOption` and a validator; read it once per query (bind
  data or the client context's current setting) and check every argument for
  NaN before calling the core, refusing through `refusing` in `guard.hpp`.
- [x] **Step 4: Run** `just test local sql python` and `just test windows-vm
  python`. Expected: PASS.
- [x] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: NaN refused unless sqlearn_nan is 'propagate' (#81)`.

### Task 3: The mpmath references and the 4-ULP gate

**Files:**
- Create: `validation/sqlearn/dist/__init__.py`,
  `validation/sqlearn/dist/references.py` (the writer),
  `validation/sqlearn/dist/validate_dist.py` (the gate),
  `validation/sqlearn/dist/dist.references.<ext>` (the committed file; format
  the builder's, at most 10 MB, with its grid version and digest inside)
- Create: `tests/engine/test_dist_references.py` (the same points through
  sqlearn's `duckdb` module, every place, Windows included)
- Modify: `validation/BUILD.bazel` (`sq_validate_test` for `validate_dist`),
  `just/validate.just` (`dist`), `validation/_loop.py` (`dist` in the Linux
  validate stage, with its test), the `just build local results` writer list,
  `docs/architecture/validation.md`

**Interfaces:**
- Produces: `just validate local dist`; the open list (named points past the
  bar, one entry each: function, arguments, measured ULPs) in
  `validate_dist.py`, shared with the Python test; the ruled-corners list,
  empty.

- [x] **Step 1: Write the writer**: every grid of spec §4.4 for the 32 kinds
  in float64, and float32 points of their own; each value by mpmath at enough
  digits that its rounding to double and to float is certain (raise the
  digits until two precisions agree on the rounded value; for the inverses
  `mp.findroot` from the double's answer); the expressions in the docstring,
  as `validate_linalg.py` documents its measures.
- [x] **Step 2: Write the gate and its Python twin**: every point through SQL
  in batches (a VALUES table joined to the 32 functions), each answer's error
  in ULPs of its precision (in x for `ppf`/`isf`); a point past 4 ULPs fails
  unless it is on the open list or the ruled-corners list; a listed point now
  within the bar also fails ("remove it from the open list"), so the list
  only shrinks; the file's digest and grid version checked against the
  writer's.
- [x] **Step 3: See it fail**: with an empty open list, run `just validate
  local dist`. Expected: FAIL, the misses Task 3 of part 1 measured among
  them. Then fill the open list from the run (the gate prints it in the
  list's own form) and run again. Expected: PASS. Run the Python twin on the
  Windows VM: `just test windows-vm python`. Expected: PASS with the same
  open list (or a Windows-only entry named as such).
- [x] **Step 4: Prove the drift check**: change one grid point in the writer
  without regenerating; the gate fails naming the digest; revert.
- [x] **Step 5: Write the results and commit**: `just build local results`;
  `just fmt local all`, `just check local all`, `just validate local dist`;
  `test: mpmath references and a 4-ULP gate for the distributions (#81)`.

### Task 4: The C++ references at the bar

**Files:**
- Modify: `engine/tests/dist/test_reference.cpp` (and its BUILD file)

**Interfaces:**
- Consumes: Task 3's open list (the same points, read from a C++-side copy
  generated from it or kept in step by a test).

- [x] **Step 1**: Every bound becomes 4 ULPs (in x for the inverses); a point
  past it fails unless on the open list; the df-1e9 column is held to the
  same bar.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/dist:reference_test`
  and `just test windows-vm engine`. Expected: PASS with the open list;
  FAIL with it emptied.
- [x] **Step 3: Check and commit**: `just fmt local all`, `just check local
  all`; `test: the C++ references held to 4 ULPs (#81)`.

### Tasks 5 to 8: Each distribution to the bar

One task per family, in this order: **5 the normal**, **6 t**, **7 chi²**,
**8 F**. Each has the same shape.

**Files:**
- Modify: `engine/src/dist/<family>.cpp`; create helpers where shared (for
  example `engine/src/dist/double_double.hpp` in Task 5, error-free sums and
  products; `engine/src/dist/refine.hpp` in Task 5 or 6, a bounded
  Newton/Halley refinement of a quantile against `cdf`/`sf`)
- Test: `engine/tests/dist/test_<family>.cpp`, Task 3's open list,
  `test_reference.cpp`'s copy

**Interfaces:**
- Produces (Task 5): `double_double.hpp` (`struct DoubleDouble { double hi,
  lo; }`; `two_sum`, `two_prod` by `std::fma`, division and square root to
  double-double); `refine.hpp` (`double refine_quantile(auto cdf_or_sf,
  double p, double x0, int max_steps)`, returning the best iterate). Later
  tasks reuse them.

- [x] **Step 1: Write the failing tests**: the family's open-list points
  (from Task 3) as known values in its own test file, within 4 ULPs; for the
  normal: (x − mean)/sd and −z/√2 formed in double-double (norm `pdf` 893 ULPs
  at (−367.97, 2.5, 10), `cdf`/`sf` 755 at ±37.05, `sf(10)` 47); for t:
  x²/(df + x²) in double-double, `ppf` at (1e-300, 10) (53696 ULPs); for chi²:
  the large-df losses (`pdf`, `cdf`, `sf` at df = 1e9: up to 2.9e8 ULPs) and
  the inverse at small inputs; for F: dfn·x/(dfn·x + dfd) in double-double,
  the large-df losses (`sf` 7e6 ULPs at (142.78; 10, 1e9)), the moderate-df
  bounds of part 1 (up to 1018 ULPs). Each point within 4 ULPs, and the log
  kinds in the deep tails finite and within 4 ULPs.
- [x] **Step 2: Run them and see each fail.** Run: `tools/bin/bazel test
  //engine/src/dist:dist_test`. Expected: FAIL at the listed points.
- [x] **Step 3: Implement** by measurement, cheapest first: the argument in
  double-double; then the quantile refined; then, where Boost's special
  function itself misses (large df), our own form of it (an asymptotic
  expansion with its validity range, or the incomplete gamma/beta in a form
  that keeps the digits), each with a comment naming its range and the
  measured error. A point that cannot reach the bar at a sane cost: stop for
  the controller with its numbers (spec §2: Tomas rules on the corner).
- [x] **Step 4: Empty the family's open-list entries** in Task 3's list and
  the C++ copy; run `just validate local dist`, `tools/bin/bazel test
  //engine/tests/dist:reference_test`, `just test local engine sql python`,
  `just test windows-vm python engine`. Expected: PASS, the family's entries
  gone.
- [x] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`; `fix: <family> within 4 ULPs (#81)`.

### Task 9: float32, the overloads and the kernels

**Files:**
- Create: `engine/src/dist/f32/` (the four families' float32 kernels: `float
  norm(Kind, float, double, double)`, `float t(Kind, float, double)`, `float
  chi2(Kind, float, double)`, `float f(Kind, float, double, double)`, declared
  in `dist.hpp` as overloads)
- Modify: `engine/extension/src/dist_functions.cpp` (each name gains its FLOAT
  overload, served by the float64 function rounded to float; the kernels
  reachable from tests and the benchmark, not the SQL path), Task 3's writer
  and gate (float32 points)
- Test: `engine/tests/dist/test_f32.cpp`, the SQL files, `test_dist.py`,
  `test_dist_references.py`

**Interfaces:**
- Produces: the float32 kernels (overloads of the four family functions on
  `float`); the FLOAT overload of every name.

- [x] **Step 1: Write the failing tests**: in SQL,
      `typeof(sqlearn_norm_cdf(1::FLOAT, 0, 1))` is `FLOAT`, of `(1, 0, 1)`
      `DOUBLE`, of `(1::INTEGER, 0, 1)` and `(1::DECIMAL(4,1), 0, 1)` `DOUBLE`,
      of a FLOAT column through a view `FLOAT`; the FLOAT answers within 4 float
      ULPs of Task 3's float32 references (the gate); in C++, each kernel within
      4 float ULPs of the same references, every kind, both tails, and equal to
      the float64 answer rounded within 1 float ULP.
- [x] **Step 2: Run them and see each fail.** Run: `just test local engine sql
  python`, `just validate local dist`. Expected: FAIL (no FLOAT overload; no
  kernel).
- [x] **Step 3: Implement** each kernel doing only the work a float answer
  needs (shorter series and fewer refinement steps, computed in double where
  that is the cheaper way to 4 float ULPs), each with its measured error in a
  comment; the overloads from the one table.
- [x] **Step 4: Run** the tests, the gate, `just test windows-vm python
  engine`. Expected: PASS.
- [x] **Step 5: Check and commit**: `just fmt local all`, `just check local
  all`; `feat: float32 overloads and kernels for the distributions (#81)`.

### Task 10: Fuzzing

Part 1's Task 5, for the 64 functions: `engine/fuzz/fuzz_dist.cpp`,
`replay_dist.cpp`, `dist_property.hpp`, a corpus in `engine/fuzz/corpus/dist/`,
a `dist` target in `engine/fuzz/BUILD.bazel`. The property: from the bytes a
family, a kind, a precision and arguments (NaN, ±inf, subnormals, ±1e±300, 0,
negatives favoured); the call returns or throws `core::Error` exactly when
§4.2 says (NaN refused: the property calls the extension's NaN check or the
core with the refusal rule written from the Global Constraints); `cdf`, `sf`
within [0, 1]; log kinds ≤ 0 where they are logs of probabilities; a
`PreconditionError` is a failure. Run `just test local fuzz`; any failing
input becomes a test in its family's file and joins the corpus. Commit `test:
fuzz the distribution functions (#81)`.

### Task 11: The benchmark (written, not run)

Part 1's Task 7, for the 64 functions: `validation/benchmarks/distributions.py`,
`docs/benchmarks/distributions.md` ("not yet run"), `just/bench.just`
(`distributions`), `docs/benchmarks/index.md`. Each of the 64 over 10,000,000
values against scipy's (float32 against scipy on float32 input), scipy and
sqlearn on one thread, then sqlearn on every thread; and each float32 kernel
against the float64 function rounded, the comparison that decides the
kernel's fate (spec §4.1). Answers checked against each other within the bar
before timing. Proven on 1,000 values by its test in `tests/validation/`;
the run's time and load estimated from it and written on the page for Tomas.
Commit `test: the distributions' benchmark, not yet run (#81)`.

### Task 12: The five places, the ADR, the documents and the close

**Files:**
- Create: `docs/adr/0096-the-distribution-functions.md` (one name per
  function, scipy's names, eight kinds, two precisions and their binding;
  NaN refused with `sqlearn_nan`; the 4-ULP bar on five places and its open
  and ruled lists; never 1 − cdf; Boost standalone with `promote_double<false>`
  and our own code where it misses; the first functions on Windows), its line
  in `docs/adr/index.md`
- Modify: `docs/specs/native-engine.md` §4,
  `docs/architecture/engine-inventory.md`, `GLOSSARY.md` (survival function,
  ULP, if used), `HANDOFF.md`, `CLAUDE.md`'s state paragraph; #81 and #102

- [x] **Step 1: The open list empty**: every remaining point either fixed or,
  on Tomas's word only, moved to the ruled-corners list with his ruling.
- [x] **Step 2: The end-of-work checks**: `just check local all`, `just test
  local engine sql python`, `just validate local dist`, `just verify local`,
  `just loop`. Expected: each PASS, each named.
- [ ] **Step 3: The five places**: ask Tomas once for the push of `main` (Phase
      3b merged at `2bbc762`, 2026-12-14; the branch `phase-3b-dist` is deleted)
      (what it starts: `push.yml` on the five places, about 7 to 22 minutes
      each, free runners); on his word, push and read every place's log; Linux
      x64 and Windows x64 must pass the gate and the Python twin.
- [x] **Step 4: The whole-branch review** (superpowers:requesting-code-review
  on the most capable model), its fixes, the re-review.
- [x] **Step 5: Write the ADR and the documents**; `just check local links`;
  commit `docs: Phase 3b built, the distribution functions (#81)`. The spec
  and both plans stay unarchived until the benchmark runs on Tomas's go-ahead;
  merge on his word.
