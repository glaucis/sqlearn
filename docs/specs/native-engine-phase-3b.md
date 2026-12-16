---
type: spec
tags: [distributions, boost-math, duckdb, numerical-accuracy, ulp, float32, feature-selection, validation]
summary: "Spec for Phase 3b of the native engine: 64 SQL distribution functions (normal, t, chi2, F; pdf/logpdf/cdf/logcdf/sf/logsf/ppf/isf in float64 and float32) within 4 ULPs of exact values on five platforms, built on Boost.Math plus custom code."
related: [docs/specs/native-engine.md, docs/specs/native-engine-phase-3a.md, docs/plans/2026-12-13-native-engine-phase-3b.md, docs/plans/2026-12-13-native-engine-phase-3b-part-2.md, docs/adr/0096-the-distribution-functions.md, docs/benchmarks/distributions.md, docs/architecture/libraries.md, docs/architecture/validation.md, docs/architecture/stores.md, docs/architecture/engine-inventory.md, old_python/src/sqlearn/feature_selection/_scores.py, engine/extension/BUILD.bazel]
mdindex: [type=d4f02e, tags=95a428, summary=6b37e1, related=d92942, qmd=f257c3]
qmd: {metadata: {type: spec, tags: [distributions, boost-math, duckdb, numerical-accuracy, ulp, float32, feature-selection, validation], archived: false}}
---
# Native engine, Phase 3b: the distribution functions

Status: approved by Tomas (2026-12-13: "Approve, write plan"), then amended the
same day by his rulings in the parent session (relayed 2026-12-13, §8): the
eighth kind `logcdf`, a strict bar of 4 ULPs on five places, float32 answers
from kernels of our own, everything done now, and a NaN refused by default
(reversing "NaN in, NaN out"; confirmed here: "Yes, setting"). **Built**
on the branch `phase-3b-dist` (2026-12-13 to 2026-12-14), all but the
benchmark's run (§4.5), which waits for his go-ahead; merged into `main` at
`2bbc762` (2026-12-14), not yet pushed. Two
corners ruled by him (§2, §8). Plans: part 1, the index,
[2026-12-13-native-engine-phase-3b.md](../plans/2026-12-13-native-engine-phase-3b.md),
and part 2,
[2026-12-13-native-engine-phase-3b-part-2.md](../plans/2026-12-13-native-engine-phase-3b-part-2.md).
Decision: [ADR 0096](../adr/0096-the-distribution-functions.md).
Issue [#81](https://github.com/glaucis/sqlearn/issues/81), with the first layer
of [#102](https://github.com/glaucis/sqlearn/issues/102). It is the second half
of Phase 3 of the [native engine spec](native-engine.md) (§4); the first half,
the linear algebra, is [Phase 3a](native-engine-phase-3a.md) (ADR 0089).

## 1. Why

The p-value feature selectors (`SelectFpr`, `SelectFdr`, `SelectFwe`, a 3.3
area of their own after the port) need each score's p-value, and the old
scores (`old_python/src/sqlearn/feature_selection/_scores.py`) give three
statistics whose p-values are one tail of one distribution:

| Score | Statistic | Its p-value |
|---|---|---|
| `f_classif` | ANOVA F over k classes, n rows | F's upper tail at (k − 1, n − k) |
| `f_regression` | F of the correlation | F's upper tail at (1, n − 2) |
| `chi2` | chi² of the sums per class | chi²'s upper tail at k − 1 |

DuckDB has no distribution functions, and the old Python had no p-values at
all. Phase 3b puts the distributions in the engine as functions DuckDB runs,
so a selector's p-values are one more column of the scores' query:

```sql
SELECT name, sqlearn_f_sf(f, k - 1, n - k) AS p FROM scores;
```

Tomas chose the whole family, not only the selectors' tails (2026-12-13,
"c"): the normal and t serve later work (correlation p-values in
`sq.explore`, confidence intervals), and every function is reachable from SQL
by users as it is.

## 2. Goals, non-goals, anti-goals

**Goals**

- 64 SQL functions in sqlearn's DuckDB: for each of the normal, t, chi² and F
  distributions, `pdf`, `logpdf`, `cdf`, `logcdf`, `sf`, `logsf`, `ppf` and
  `isf` (Tomas: "full set", "i want all"), each in float64 and float32 (§4.1).
- On macOS, Linux and Windows (Tomas, 2026-12-13: "Include Windows"): the
  first `sqlearn_*` functions on Windows.
- **Every answer within 4 ULPs of the exact value at exactly the input
  given**, in its own precision (4 double ULPs for float64, 4 float ULPs for
  float32), on all five places (macOS arm64, Linux arm64 and x64, Windows
  arm64 and x64), shown against mpmath (Tomas: "yes", then "strict"): not 4
  ULPs plus the function's sensitivity to half an ULP of rounding in x, so an
  argument formed first is formed in extra precision where the tails need it
  (§4.3). The tails included: a p-value of 1e-300 is a number, not 0, and a
  log tail past the smallest double is a finite number, not −∞. Identical
  bits on the five places are not asked: each place within the bar is (the
  parent session's call; platform libm differs in the last bit). A corner
  that cannot meet the bar at a sane cost does not block the phase: its
  numbers go to Tomas to rule on, as a benchmark shortfall does. **Two
  corners are ruled** (§8, ADR 0096), each held by named points in the C++
  tests: the normal's `ppf` and `isf` where the mean cancels sd · q, at the
  double-double floor (worst 10.3 · 2^-106 of sd · q; Tomas, 2026-12-13:
  "Accept the corner"); and `logpdf` right at its zeros, F's tangent double
  zeros included, held to 2e-30 absolute (Tomas, 2026-12-14: "Accept both
  corners").
- Everything now, nothing left to later work (Tomas: "why we have to write
  anything later when we can do now and here?").
- The first exact references in C++ (#102's layer 1).

**Non-goals**

- No `sq.` API: the selectors that use the functions are their own area,
  after the port (spec §4); `tests/public_api.txt` does not change.
- No other distributions (binomial, gamma, beta, the non-central ones), and
  no random draws: nothing in the inventory needs them yet.
- No float16 (DuckDB has none) and no GPU (Metal has no float64; ADR 0063,
  0064).
- No change to the rest of Windows (#89 stays paused): only the extension's
  sources on Windows grow.

**Anti-goals** (a failure even if it runs)

- An upper tail computed as 1 − `cdf`: at a p-value under about 1e-16 it
  rounds to 0, and FDR's ranking needs the small p-values intact.
- An impossible parameter answered quietly (degrees of freedom of 0, a
  standard deviation below 0, a probability of 1.5).
- Answers that differ by platform beyond the validation's bounds: Boost's
  default computes a double in `long double`, which is double on macOS and
  Windows, 80 bits on Linux x64 and slow software 128 bits on Linux arm64.
- An exception from Boost reaching DuckDB as anything but sqlearn's own
  refusal, or a crash (ADR 0065).

## 3. Approaches

| | What | Trade-off |
|---|---|---|
| **A. Boost.Math** (chosen, Tomas 2026-12-13: "A: Boost.Math") | Boost's distributions behind the 28 functions, used standalone as a submodule (`boostorg/math`, BSL-1.0) | Widely used, its accuracy documented function by function, all 28 there in one set of conventions; its inverses are its weakest part, often a few to tens of ULPs in hard corners |
| B. scipy's xsf (`scipy/xsf`, BSD-3, header-only, v0.2.2) | The C++ scipy's `stats` runs under these four | Near bit for bit scipy's answers, but young (0.2), its interface moving, and not all 28 in one form |
| C. Our own code | Incomplete beta and gamma functions written here | Years of numerical work redone; only if A and B both fail somewhere |

Amended (Tomas, 2026-12-13: "a"): Boost.Math for float64 with
`promote_double<false>`, and **sqlearn's own code wherever the validation
shows Boost missing 4 ULPs** (Boost's own tables name the inverse incomplete
gamma at small inputs, up to 441 ε, and the inverse incomplete beta without
80-bit `long double`, up to 408 ε; the reference test measured more, §4.3):
for example Newton or Halley refinement of the quantiles against `cdf` and
`sf`, arguments formed in double-double, asymptotic expansions in the far
tails and at large degrees of freedom. float32 has kernels of sqlearn's own
(§4.1). No library is swapped silently; xsf stays a reference to compare
with, not a dependency.

## 4. Decisions

### 4.1 The functions

Each is a DuckDB scalar function evaluated row by row. One
name per function (Tomas, 2026-12-13: "1: one name each"), with scipy's names
for the distributions and the kinds (the agent's call: everyone coming from
scikit-learn knows them):

| Distribution | Its arguments after `x` (or `q`, `p`) | Support of x |
|---|---|---|
| `norm` | `mean`, `sd` | (−∞, ∞) |
| `t` | `df` | (−∞, ∞) |
| `chi2` | `df` | [0, ∞) |
| `f` | `dfn`, `dfd` | [0, ∞) |

| Kind | Call | Gives |
|---|---|---|
| `pdf` | `sqlearn_<d>_pdf(x, ...)` | the density at x |
| `logpdf` | `sqlearn_<d>_logpdf(x, ...)` | its natural log, finite where the density underflows |
| `cdf` | `sqlearn_<d>_cdf(x, ...)` | P(X ≤ x) |
| `logcdf` | `sqlearn_<d>_logcdf(x, ...)` | its natural log, finite where the lower tail underflows |
| `sf` | `sqlearn_<d>_sf(x, ...)` | P(X > x), computed as the upper tail itself |
| `logsf` | `sqlearn_<d>_logsf(x, ...)` | its natural log, finite where the upper tail underflows |
| `ppf` | `sqlearn_<d>_ppf(p, ...)` | the x with P(X ≤ x) = p |
| `isf` | `sqlearn_<d>_isf(p, ...)` | the x with P(X > x) = p |

So `sqlearn_f_sf(4.2, 2, 97)`, `sqlearn_norm_ppf(0.975, 0, 1)`,
`sqlearn_chi2_isf(0.05, 3)`: 32 names, each with a fixed list of arguments,
so DuckDB itself refuses a wrong count or type at bind.

**Two precisions, one name** (Tomas, 2026-12-13: "yes"): each name has two
overloads. The precision follows the value argument (x, or p for `ppf` and
`isf`): a DOUBLE gives a DOUBLE answer, a FLOAT gives a FLOAT answer; the
parameters (`df`, `dfn`, `dfd`, `mean`, `sd`) stay DOUBLE in both. Integers
and DECIMAL bind to the DOUBLE overload: in the pinned DuckDB the implicit
cast to DOUBLE costs 104 against 110 to FLOAT (`src/function/cast_rules.cpp`),
held by a SQL test. So 64 functions. The float32 answers come from sqlearn's
own float32 kernels, written to do only the work a float32 answer needs, each
within 4 float32 ULPs; all are written and validated in this phase. Until the
benchmark (§4.5) shows a kernel faster than the float64 function rounded to
float, that rounding serves the float32 function (ADR 0087: same answer
within the bounds, sqlearn chooses the way); after it, a kernel measured
slower is removed, its numbers recorded.

The degrees of freedom are any positive finite number, not only whole ones,
as in scipy and Boost (the agent's call). The normal takes its mean and
standard deviation, scipy's `loc` and `scale` (the agent's call).

### 4.2 What each function does with each input

Tomas's rules (2026-12-13), with the agent's calls marked:

- **NULL** in any argument gives NULL, as every DuckDB scalar does.
- **NaN** in any argument is **refused by default**, with `Why:` and `Fix:`,
  stopping the query, as Phase 3a refuses it (Tomas, 2026-12-13, reversing
  his earlier "NaN in, NaN out"). `Fix:` names filtering it
  (`WHERE NOT isnan(...)`) and the setting below. **The setting
  `sqlearn_nan`**, `'refuse'` by default or `'propagate'`, read once per
  query, opts in to NaN in, NaN out for all 64 functions (Tomas: "Yes,
  setting"; ADR 0046: the user opts in): a constant column's `f_classif`
  score is NaN and so is its p-value, as in scikit-learn. One rule for every
  argument, parameters included.
- **Impossible parameters** are refused with `Why:` and `Fix:` lines,
  stopping the query, as Phase 3a's functions refuse (ADR 0046, 0089):
  - degrees of freedom not above 0, or infinite (`Fix:` for `t` names
    `sqlearn_norm_*`, its limit; the agent's call, since scipy's answers for
    an infinite df differ by distribution);
  - a standard deviation not above 0, or infinite; a mean that is infinite;
  - for `ppf` and `isf`, a probability outside [0, 1].
- **Values outside the support, or infinite, are answered**, as maths and
  scipy answer them: `sqlearn_chi2_cdf(-1, 3)` is 0, its `sf` 1, its `pdf` 0
  and its `logpdf` −∞; `cdf(+∞)` is 1; `ppf(0)` is the support's lower end
  (−∞ or 0) and `ppf(1)` +∞; a density with a pole at 0 (chi² with df < 2, F
  with dfn < 2) is +∞ there, and its value at 0 for df = 2 (dfn = 2) is the
  limit.
- **No 1 − x**: `sf` and `isf` call the upper tail directly
  (`cdf(complement(...))`, `quantile(complement(...))`), never 1 − `cdf`.
- **`logpdf`, `logcdf` and `logsf` in the far tails** (amended: everything
  now): each is finite wherever its true value is a finite double, for all
  four distributions, computed directly in logs (asymptotic expansions of the
  tail, or the log of a scaled value), never as the log of a value that has
  already underflowed (the parent session's call, matching the 4-ULP bar).

### 4.3 Boost.Math, and how it is used

- **The library**: `boostorg/math` at its latest release when built
  (boost-1.93.0 of 2026-12-12 at the time of writing), a submodule under
  `engine/third_party/`, header-only, used in standalone mode
  (`BOOST_MATH_STANDALONE`), so no other Boost library is needed. BSL-1.0 is
  on ADR 0066's list; it joins `THIRD_PARTY.md`, `NOTICE` and
  `docs/architecture/libraries.md`. It moves by hand like every submodule
  (ADR 0086).
- **One policy for every call**, set in one header of ours: double computed
  in double (`promote_double<false>`; float is not used), so every platform
  runs the same algorithm; Boost's errors do not throw. Every edge of §4.2
  (NaN, the support's ends, infinities, p of 0 or 1) is answered by sqlearn
  before Boost is called, so Boost sees only finite values inside the
  support and probabilities strictly inside (0, 1) (the agent's call, after
  the builder check). Boost's overflow and underflow are then honest
  answers, not errors: an upper tail below the smallest double is 0 (its
  log computed directly, §4.2), an inverse past the largest double
  ±∞; they are ignored (`ignore_error`). A domain, pole or evaluation error
  Boost still reports is sqlearn's bug: the error policy records it, and the
  extension turns it into DuckDB's error through its guard, never a crash
  (ADR 0065); the fuzz test's oracle counts it as a failure.
- **One thin layer**: Boost is called from one group, `engine/src/dist/`
  (the name the builder's), which knows no DuckDB; the extension's function
  file only reads DuckDB's vectors and calls it.
- **Same answer on every platform, within the bar**: no `long double`, FMA
  contraction off (ADR 0071), `-ffast-math` never (ADR 0063); what still
  differs is the platform's `exp`, `log` and `pow`, by about one ULP; each
  place must be within 4 ULPs on its own. Bit for bit agreement across
  platforms is not promised.
- **Meeting 4 ULPs** (amended): where an argument is formed before the
  special function (the normal's (x − mean)/sd and −z/√2; t's x²/(df + x²);
  F's dfn·x/(dfn·x + dfd)), it is formed in extra precision (double-double,
  error-free transformations) wherever the tails need it; the quantiles are
  refined against `cdf`/`sf` (Newton or Halley) where Boost's inverse misses;
  the losses Boost shows at large degrees of freedom (about df × ε: the
  reference test measured chi²'s `pdf` 2.9e8 ULPs off at df = 1e9, F's `sf`
  7e6) get code of sqlearn's own (asymptotic expansions, or the incomplete
  gamma and beta in a form that keeps the digits). Which function needs what
  is decided by measurement against the references, function by function.
- **Speed**: the builder may set Boost's tuning macros and build a
  distribution once per DuckDB vector when its parameters are constant
  there, by measurement and within the bounds (ADR 0087).

### 4.4 Tests and validation

- **C++ tests** (Catch2, RapidCheck) of the group without DuckDB, the
  properties that hold for any input: `cdf + sf = 1` where neither is tiny;
  `cdf` and `sf` monotone, within [0, 1]; `ppf(cdf(x)) ≈ x` and
  `isf(sf(x)) ≈ x` where the slope allows; `logpdf = log(pdf)` and `logsf =
  log(sf)` where neither underflows; the symmetries (`norm` and `t`
  about their centre; F(dfn, dfd) at x against F(dfd, dfn) at 1/x); t with
  df = 1 against Cauchy's closed form; chi² with df = 2 against e^(−x/2); F's
  relation to t² at dfn = 1; every rule of §4.2.
- **Exact references in C++** (#102's layer 1): the same Boost functions at 50
  digits (Boost.Multiprecision's `cpp_bin_float_50`, test-only, also BSL-1.0 and
  standalone: a second submodule, `boostorg/multiprecision`, at the same Boost
  release, with Boost.Config, which it needs standalone (Tomas, 2026-12-13), a
  third submodule, `boostorg/config`; linked by the tests alone, never the
  module; a check that the module holds none of it) on a fixed grid, the double
  results measured in ULPs. They catch rounding errors of the double path, not
  mistakes of Boost's method, which both share (Tomas on #102); mpmath stays the
  independent witness. If Boost.Multiprecision standalone does not build under
  the project's flags, the builder brings that to Tomas, and layer 1 is the
  properties alone.
- **SQL tests** (sqllogictest), one file per distribution: every name and
  its argument count, both overloads, and the binding of integers and DECIMAL
to DOUBLE; NULL in, NULL out; NaN refused, and NaN out under
`sqlearn_nan = 'propagate'`; every refusal's
  text; the support's edges and infinities of §4.2; a column of values in one
  query; a `GROUP BY`.
- **Fuzzing** (libFuzzer, ADR 0065): every function over random doubles
  (NaN, ±inf, subnormals, ±1e±300, zero and negative parameters): no crash,
  only §4.2's refusals, and every answer of `cdf`, `sf` within [0, 1].
- **Sanitizers and the hardened library**, as every group; clang-tidy over
  our files, not Boost's. Built: TypeSanitizer is the exception (the agent's
  call, ADR 0096): it reports a valid read of a global `constexpr std::array`
  element as aliasing, and its runtime crashes in Boost.Multiprecision's
  static initialisation, so the dist group, `replay_dist` and
  `reference_test` are out of the `tysan` flavour, as `crash/` is.
- **Windows** (Tomas, 2026-12-13: "C++ and Python only"): the group and the
  extension compile under MSVC; the C++ tests, their exact references
  included, run there, and a Python test calls all 28 through sqlearn's own
  `duckdb` module (the real SQL path), in `just loop`'s Windows arm64 stage
  and on GitHub's Windows x64. The SQL test files and `validate_dist` stay
  on macOS and Linux: Windows runs no SQL test runner and no validation
  today (part 8a's rulings 9 and 10), and bringing them is #89's work.
  Windows' numbers are checked against Boost at 50 digits and, since the
  amendments, against mpmath's committed references through a Python test
  (below). Fuzzing and the sanitizers stay where they run
  today (not on Windows).
- **The mpmath references and their gate** (amended, the parent session's call):
  mpmath's exact values (`erfc` for the normal; for t and F the regularised
  incomplete beta by Lentz's continued fraction, and for chi² below its mean
  `hyp1f1`, above it `mp.gammainc`, all in mpmath's arithmetic, as `mp.betainc`
  times out at 1e10 degrees of freedom and `mp.gammainc` finds no convergence
  near a large shape's median; the inverses by `mp.findroot`; each at enough
  digits that its rounding to double and to float is certain) are computed once
  by `just build local results` into a committed file under
  `validation/sqlearn/dist/`, on grids of every kind: x from the support's edge
  through the bulk into both tails down to probabilities of 1e-300 and log tails
  past them; degrees of freedom from 1e-3 to 1e10, whole and not; the selectors'
  own cases (F at (k − 1, n − k) with n up to 1e9); float32 points of their own.
  The gate, `validate_dist`, runs every point through real SQL in sqlearn's
  DuckDB and holds each answer within 4 ULPs of the exact value in its precision
  (for `ppf` and `isf`, in x). A point past the bar is a failure unless Tomas
  has ruled on its corner, listed by name in the runner (built: no grid point
  falls in the two ruled corners, which the C++ tests hold). Because the
  references are a file, the gate needs no mpmath at run time: a Python test
  runs the same points through sqlearn's `duckdb` module on Windows arm64 and
  x64, where no validation runner runs (part 8a's rulings), so all five places
  are held to the bar against mpmath. Linux x64 and Windows x64 are proven on
  GitHub, on a push on Tomas's word.
- **The exact references in C++** above stay, their bounds tightened to the
  4-ULP bar: Boost at 50 digits is an exact value (checked against mpmath at
  the worst points), so it is a second, independent-of-SQL witness on every
  place.

### 4.5 The benchmark

A page, `docs/benchmarks/distributions.md`, and its script under
`validation/benchmarks/`, run only on Tomas's go-ahead (ADR 0072, 0081): each
of the 64 over a column of 10 million values against scipy's same function on
the same values (float32 against scipy on float32 input), scipy single-threaded
and sqlearn on one thread (the like-for-like bar), then sqlearn on every thread
for what a user sees; and each float32 kernel against the float64 function
rounded to float, which decides the kernel's fate (§4.1). The bar: at least
scipy's speed on one thread. A shortfall is shown and ruled on by Tomas. Asked
once, when the code is ready.

## 5. What changes elsewhere

- An ADR for the functions' form and Boost: one name per function with
  scipy's names, two precisions; NULL, NaN refused with `sqlearn_nan`, the
  refusals and the support as §4.2; the 4-ULP bar; the upper tail
  never 1 − `cdf`; Boost standalone with double in double and no exceptions;
  the first functions on Windows.
- `docs/specs/native-engine.md` §4 and `docs/architecture/engine-inventory.md`
  (`feature_selection/_scores.py`'s row): 3b built.
- `THIRD_PARTY.md`, `NOTICE`, `docs/architecture/libraries.md` (Boost.Math;
  Boost.Multiprecision as test-only, with Boost.Config, which it needs
  standalone (Tomas, 2026-12-13)); `docs/architecture/validation.md`
  (`validate_dist`); `docs/architecture/stores.md` only if the build adds a
  folder.
- `engine/extension/BUILD.bazel`: the distribution sources on every place,
  Windows included, beside the BLAS ones that stay off Windows.
- `GLOSSARY.md`: survival function, if the docs use it.
- #81 (3b's summary), #102 (layer 1 started), `HANDOFF.md`.

## 6. Left to the builder

- The C++ files, groups and names, within §4.3; how the 28 are generated
  from one table.
- How the error policy records a domain, pole or evaluation error (§4.3),
  and Boost's tuning macros, by measurement.
- The validation's grids and bounds, by measurement.
- The order of tasks, in the plan (superpowers:writing-plans).

## 7. Done when

- The 64 functions answer as §4 says in sqlearn's DuckDB on the five places.
- Every answer on every grid point within 4 ULPs of mpmath's on all five
  places, or its corner ruled on by Tomas; the C++ tests with their exact
  references pass on the five; the SQL tests, fuzzing and the sanitizers pass
  where they run.
- The benchmark page is published from a run on Tomas's go-ahead, at least
  scipy's single-threaded speed, or the shortfall shown and ruled on.
- §5's documents updated; `just verify local` and `just loop` pass; #81
  updated with 3b's summary.

## 8. The amendments of 2026-12-13

The parent session redesigned 3b with Tomas the same morning, unaware of this
spec, and relayed his rulings as amendments, with his "Yes, send them":

1. The full set, eight kinds: `logcdf` added ("full set. as either way we will
   have all of it fully implemented", "i want all").
2. Everything now, nothing split into later work.
3. Within 4 ULPs of the exact answer at the input given, on five places,
   against mpmath ("yes", then "strict"); a corner that cannot meet it at a
   sane cost goes to him with its numbers.
4. float32 values get float32 answers from kernels of sqlearn's own ("yes").
5. Boost.Math for float64 with `promote_double<false>`, sqlearn's own code where
   it misses ("a").
6. NaN refused, confirmed here with an opt-in ("Yes, setting"), replacing "NaN
   in, NaN out".

The earlier decisions they replace are rewritten above; the rest of this spec
stands as approved.

The corners ruled while it was built, on the agent's measured numbers (the
3rd amendment's rule):

7. The normal's `ppf` and `isf` where the mean cancels sd · q: within 10.3 ·
   2^-106 of sd · q, the double-double floor; past 4 ULPs where the remainder
   is far below an ULP of sd · q (10 named points up to 47 ULPs; 634 of 4,000
   forced points, worst 3,571). Tomas, 2026-12-13: "Accept the corner".
8. `logpdf` right at its zeros (chi² and F; ordinary zeros up to 237 doubles
   past 4 ULPs, ±118 ULPs wide; F's tangent double zeros, where its peak
   density is 1, a band without bound), held to 2e-30 absolute by named
   points. Tomas, 2026-12-14: "Accept both corners". The normal's zeros are not
   in it: they meet the bar, in triple-double (Tomas, 2026-12-14: "No, fix
   it"; ADR 0096).
