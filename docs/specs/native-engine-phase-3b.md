---
type: spec
tags: [native-engine, duckdb, distributions, boost-math, p-values, validation]
summary: "Phase 3b spec: the normal, t, chi² and F distributions as 28 sqlearn_* DuckDB scalar functions on Boost.Math (pdf, logpdf, cdf, sf, logsf, ppf, isf each), on macOS, Linux and Windows, validated against mpmath, with the first exact references in C++."
related: [docs/specs/native-engine.md, docs/specs/native-engine-phase-3a.md, docs/adr/0089-the-linear-algebra-functions.md, docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0063-the-engines-compute-libraries.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/architecture/libraries.md]
---
# Native engine, Phase 3b: the distribution functions

Status: approved by Tomas (2026-12-13: "Approve, write plan"); not built. Plan:
[2026-12-13-native-engine-phase-3b.md](../plans/2026-12-13-native-engine-phase-3b.md).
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

- 28 SQL functions in sqlearn's DuckDB: for each of the normal, t, chi² and F
  distributions, `pdf`, `logpdf`, `cdf`, `sf`, `logsf`, `ppf` and `isf`.
- On macOS, Linux and Windows (Tomas, 2026-12-13: "Include Windows"): the
  first `sqlearn_*` functions on Windows.
- Their answers as accurate as Boost.Math gives in double, shown against
  mpmath at 50 digits, the tails included: a p-value of 1e-300 is a number,
  not 0.
- The first exact references in C++ (#102's layer 1).

**Non-goals**

- No `sq.` API: the selectors that use the functions are their own area,
  after the port (spec §4); `tests/public_api.txt` does not change.
- No other distributions (binomial, gamma, beta, the non-central ones), and
  no random draws: nothing in the inventory needs them yet.
- No vectorised kernels of our own and no GPU: double, row by row, inside
  DuckDB's threads (ADR 0063).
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

Where Boost misses a bound against mpmath on some function, the builder brings
that function to Tomas with xsf's numbers beside it; no library is swapped
silently.

## 4. Decisions

### 4.1 The functions

Each is a DuckDB scalar function evaluated row by row; every argument is
DOUBLE (any numeric type is accepted and cast), and the result is DOUBLE. One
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
| `sf` | `sqlearn_<d>_sf(x, ...)` | P(X > x), computed as the upper tail itself |
| `logsf` | `sqlearn_<d>_logsf(x, ...)` | its natural log |
| `ppf` | `sqlearn_<d>_ppf(p, ...)` | the x with P(X ≤ x) = p |
| `isf` | `sqlearn_<d>_isf(p, ...)` | the x with P(X > x) = p |

So `sqlearn_f_sf(4.2, 2, 97)`, `sqlearn_norm_ppf(0.975, 0, 1)`,
`sqlearn_chi2_isf(0.05, 3)`: 28 names, each with a fixed list of arguments,
so DuckDB itself refuses a wrong count or type at bind.

The degrees of freedom are any positive finite number, not only whole ones,
as in scipy and Boost (the agent's call). The normal takes its mean and
standard deviation, scipy's `loc` and `scale` (the agent's call).

### 4.2 What each function does with each input

Tomas's rules (2026-12-13), with the agent's calls marked:

- **NULL** in any argument gives NULL, as every DuckDB scalar does.
- **NaN** in any argument gives NaN ("NaN in, NaN out"): a constant column's
  `f_classif` score is NaN, and so is its p-value, as in scikit-learn; the
  selector decides and warns. A NaN parameter gives NaN too (the agent's
  call: one rule for every argument).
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
- **`logpdf` and `logsf` in the far tails** (the agent's call, confirmed
  by the builder check): `logpdf` uses Boost's own `logpdf` where it has
  one, finite where the density underflows. Boost has no `logsf`: it is the
  log of `sf`, finite until `sf` underflows below the smallest double, then
  −∞, as scipy's generic `logsf` gives for t, chi² and F, and the docs say
  so. The normal alone stays finite there, by a short asymptotic series of
  our own for its far tail, as scipy's `log_ndtr` does. A finite `logsf` past
  the underflow for t, chi² and F would be numerical code of our own
  (approach C); nothing needs it now (the selectors rank p-values, not their
  logs), and it is not built.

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
  answers, not errors: an upper tail below the smallest double is 0, its
  log −∞ (or the normal's series, §4.2), an inverse past the largest double
  ±∞; they are ignored (`ignore_error`). A domain, pole or evaluation error
  Boost still reports is sqlearn's bug: the error policy records it, and the
  extension turns it into DuckDB's error through its guard, never a crash
  (ADR 0065); the fuzz test's oracle counts it as a failure.
- **One thin layer**: Boost is called from one group, `engine/src/dist/`
  (the name the builder's), which knows no DuckDB; the extension's function
  file only reads DuckDB's vectors and calls it.
- **Same answer on every platform, within bounds**: no `long double`, FMA
  contraction off (ADR 0071), `-ffast-math` never (ADR 0063); what still
  differs is the platform's `exp`, `log` and `pow`, by about one ULP, which
  the validation's bounds cover. Bit for bit agreement across platforms is
  not promised.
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
  its argument count; NULL in, NULL out; NaN in, NaN out; every refusal's
  text; the support's edges and infinities of §4.2; a column of values in one
  query; a `GROUP BY`.
- **Fuzzing** (libFuzzer, ADR 0065): every function over random doubles
  (NaN, ±inf, subnormals, ±1e±300, zero and negative parameters): no crash,
  only §4.2's refusals, and every answer of `cdf`, `sf` within [0, 1].
- **Sanitizers and the hardened library**, as every group; clang-tidy over
  our files, not Boost's.
- **Windows** (Tomas, 2026-12-13: "C++ and Python only"): the group and the
  extension compile under MSVC; the C++ tests, their exact references
  included, run there, and a Python test calls all 28 through sqlearn's own
  `duckdb` module (the real SQL path), in `just loop`'s Windows arm64 stage
  and on GitHub's Windows x64. The SQL test files and `validate_dist` stay
  on macOS and Linux: Windows runs no SQL test runner and no validation
  today (part 8a's rulings 9 and 10), and bringing them is #89's work.
  Windows' numbers are therefore checked against Boost at 50 digits, not
  against mpmath directly. Fuzzing and the sanitizers stay where they run
  today (not on Windows).
- **Validation runner** (`validate_dist`, beside `validate_linalg`): each of
  the 28 against mpmath at 50 digits on the same doubles (`mp.ncdf` and
  `erfc` for the normal; `mp.betainc` regularised for t and F; `mp.gammainc`
  regularised for chi²; the inverses by `mp.findroot` at 50 digits from the
  double's answer). On grids the runner makes: x from the support's edge
  through the bulk into both tails down to probabilities of 1e-300;
  degrees of freedom from 1e-3 to 1e10, whole and not; the selectors' own
  cases (F at (k − 1, n − k) with n up to 1e9). Measured as relative error in
  ULPs of the answer; for `ppf` and `isf`, relative error in x, and where
  the inverse is ill conditioned (a flat `cdf`), the residual in p. The
  bounds are set from measurement, the same on macOS and Linux where
  possible; loosening one needs a written reason. Run on macOS here and on
  Linux (GitHub's runners and the loop's arm64 machine), not on Windows
  (above).

### 4.5 The benchmark

A page, `docs/benchmarks/distributions.md`, and its script under
`validation/benchmarks/`, run only on Tomas's go-ahead (ADR 0072, 0081): each
of the 28 over a column of 10 million values against scipy's same function on
the same values, scipy single-threaded and sqlearn on one thread (the
like-for-like bar), then sqlearn on every thread for what a user sees. The
bar: at least scipy's speed on one thread. A shortfall is shown and ruled on
by Tomas.

## 5. What changes elsewhere

- An ADR for the functions' form and Boost: one name per function with
  scipy's names; NULL, NaN, refusals and the support as §4.2; the upper tail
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

- The 28 functions answer as §4 says in sqlearn's DuckDB on macOS, Linux and
  Windows.
- The C++ tests with their exact references pass on macOS, Linux and
  Windows, and the Python test of the 28 on all three; the SQL tests,
  fuzzing and the sanitizers pass where they run; `validate_dist` passes on
  macOS and Linux.
- The benchmark page is published from a run on Tomas's go-ahead, at least
  scipy's single-threaded speed, or the shortfall shown and ruled on.
- §5's documents updated; `just verify local` and `just loop` pass; #81
  updated with 3b's summary.
