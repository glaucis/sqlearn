---
type: adr
tags: [distributions, p-values, boost-math, duckdb, scalar-functions, validation, architecture-decision]
summary: "The normal, t, chi² and F distributions are 64 DuckDB scalar functions, sqlearn_<d>_<kind> with scipy's names, eight kinds, DOUBLE and FLOAT overloads; NaN refused unless sqlearn_nan = 'propagate'; every answer within 4 ULPs of mpmath's on five places, two corners ruled by Tomas; the upper tail never 1 − cdf; sqlearn's own code, with Boost.Math standalone for starting guesses and the float32 kernels; the first sqlearn_* functions on Windows."
related: [docs/specs/native-engine-phase-3b.md, docs/adr/0089-the-linear-algebra-functions.md, docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md, docs/adr/0063-the-engines-compute-libraries.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/adr/0071-fused-multiply-add-only-on-purpose.md, docs/adr/0016-validation-method.md]
---
# 0096: The distribution functions

Status: accepted (2026-12-14). The spec,
[Phase 3b](../specs/native-engine-phase-3b.md), was approved by Tomas on
2026-12-13 ("Approve, write plan") and amended the same day by his rulings (its
§8); the two corners below are his rulings of 2026-12-13 and 2026-12-14. The
calls marked "the agent's" were made while it was built, for his review. Issue
[#81](https://github.com/glaucis/sqlearn/issues/81), with the first layer of
[#102](https://github.com/glaucis/sqlearn/issues/102). Built on the branch
`phase-3b-dist`, merged into `main` at `2bbc762` (2026-12-14); its benchmark
waits for his go-ahead (ADR 0072).

## Context

The p-value feature selectors (`SelectFpr`, `SelectFdr`, `SelectFwe`) need
each score's p-value: one tail of F or chi² (spec §1). DuckDB has no
distribution functions, and the old Python had no p-values. With them in the
engine, a selector's p-values are one more column of the scores' query:

```sql
SELECT name, sqlearn_f_sf(f, k - 1, n - k) AS p FROM scores;
```

Tomas chose the whole family (the normal and t serve later work), every kind,
and a strict bar: every answer within 4 ULPs of the exact one.

## Decision

- **One name per function, scipy's names** (Tomas: "1: one name each"; the
  names the agent's call): `sqlearn_<d>_<kind>` for the distributions `norm`
  (`mean`, `sd`), `t` (`df`), `chi2` (`df`) and `f` (`dfn`, `dfd`) and the
  eight kinds `pdf`, `logpdf`, `cdf`, `logcdf`, `sf`, `logsf`, `ppf` and
  `isf`: 32 names, each with a fixed list of arguments, so DuckDB refuses a
  wrong count or type at bind. `sf` is the survival function, P(X > x); `isf`
  its inverse. Degrees of freedom are any positive finite number. The
  arguments may be named (`df := 3`), as DuckDB allows (the agent's call,
  scipy-like).
- **Two precisions, one name** (Tomas: "yes"): each name has a DOUBLE and a
  FLOAT overload, chosen by the value argument (x, or p for `ppf` and `isf`);
  the parameters stay DOUBLE in both. Integers and DECIMAL bind to DOUBLE
  (DuckDB's implicit cast costs 104 against 110 to FLOAT, held by SQL tests),
  bare literals too: `sqlearn_norm_cdf(1, 0, 1)` and
  `sqlearn_norm_cdf(1.5, 0, 1)` answer in DOUBLE. A string literal as the value
  argument is refused at bind as ambiguous between the two overloads ("add
  explicit type casts"), where one overload would have cast it. 64 functions.
- **float32 kernels of sqlearn's own** (Tomas: "yes"), one per family. What is
  tested: each within 4 float ULPs of mpmath's on the gate's float points (the
  bar), and within 1 float ULP of the float64 function's answer rounded to float
  on and off the grid (`test_f32.cpp`); what was measured beyond that, while
  they were built, was within 1 float ULP of mpmath's. Until the benchmark shows
  a kernel faster, the float64 function rounded to float serves the FLOAT
  overload (ADR 0087: the same answer within the bounds); after it, a kernel
  measured slower is removed. The kernels for t, chi² and F use Boost.Math in
  double at 36 bits of precision, with sqlearn's own log tails and log
  densities, and hand the hard regions to the float64 function (the agent's
  call: "only the work a float32 answer needs").
- **NULL in any argument gives NULL. NaN is refused by default**, with `Why:`
  and `Fix:`, stopping the query (Tomas, reversing "NaN in, NaN out").
  `SET sqlearn_nan = 'propagate'` opts in to NaN in, NaN out for all 64 (Tomas:
  "Yes, setting"; ADR 0046); `'refuse'` is the default, and any other value is
  refused at SET.
- **Impossible parameters are refused** with `Why:` and `Fix:`: degrees of
  freedom not above 0 or infinite (`t`'s `Fix:` names `sqlearn_norm_*`, its
  limit), a standard deviation not above 0 or infinite, an infinite mean, and
  a probability outside [0, 1] for `ppf` and `isf`. **Values outside the
  support, or infinite, are answered** as the mathematics and scipy answer
  them (`sqlearn_chi2_cdf(-1, 3)` is 0; a density with a pole at 0 is +∞).
- **The upper tail is never 1 − `cdf`**: `sf`, `logsf` and `isf` compute the
  upper tail itself, so a p-value of 1e-300 is a number, not 0, and a log
  tail past the smallest double is finite, never −∞.
- **The bar: every answer within 4 ULPs of the exact value at exactly the
  input given**, in its own precision (4 double ULPs, or 4 float ULPs for
  FLOAT), for `ppf` and `isf` in x, on all five places (macOS arm64, Linux
  arm64 and x64, Windows arm64 and x64), against mpmath (Tomas: "yes", then
  "strict"). Identical bits across the places are not promised; each is
  within the bar on its own. A point past it fails the gate unless it is
  listed: the open list, which only shrank and is **empty**, and the ruled
  corners, **two**, each held by named points in the C++ tests:
  1. **The normal's `ppf` and `isf` where the mean cancels sd · q**: the
     answer is formed in double-double, within 10.3 · 2^-106 of sd · q, the
     floor of the arithmetic; where the remainder is far below an ULP of sd
     · q, its ULPs are many (10 named points in `test_norm.cpp`, up to 47
     ULPs; 634 of 4,000 forced points past 4, worst 3,571). Past it only
     triple-double would go. Tomas, 2026-12-13: "Accept the corner".
  2. **`logpdf` right at its zeros**, F's tangent double zeros included:
     where the log density crosses 0, its value is below its terms'
     double-double rounding, so the doubles nearest each zero miss 4 ULPs
     (ordinary zeros up to 237 doubles, ±118 ULPs wide; at a tangent double
     zero of F, where its peak density is exactly 1, a band without bound).
     Each is held to 2e-30 absolute, named in `test_f.cpp` and
     `test_chi2.cpp`. Tomas, 2026-12-14: "Accept both corners".

  **The normal's `logpdf` meets the bar at its zeros** (Tomas, 2026-12-14,
  of adding it to the second corner: "No, fix it"). Where the double-double
  sum of −z²/2, log √(2π) and log sd falls below 2^-40 of its terms, the log
  density is formed again in triple-double, −(d² + sd² log(2π sd²)) / (2
  sd²) with d = x − mean exact (`engine/src/dist/triple_double.hpp`): within
  0.5 ULP of mpmath's on 10,241 points, ±16 and ±8 doubles around 182
  zeros, sd from 5e-324 to 1/√(2π), results to 3.6e-31 (it was 145 ULPs off
  at `sqlearn_norm_logpdf(0.22650865061146647, 0, 0.3)`); 64 of them named
  in `test_norm.cpp`, held to 4 ULPs. The path costs a few hundred
  operations, on those rows alone.
- **The witnesses**: mpmath's exact values, computed once into the committed
  `validation/sqlearn/dist/dist.references.json.gz` (76,228 values: double
  and float points of all 32 names), held by `validate_dist` through real SQL
  on macOS and Linux and by `tests/engine/test_dist_references.py` through
  sqlearn's `duckdb` on every place, Windows included; and Boost.Math at 50
  digits (`cpp_bin_float_50`) on a grid of its own in
  `engine/tests/dist/test_reference.cpp`, the C++ references of #102's first
  layer, its own open list empty too.
- **sqlearn's own code where Boost misses the bar** (Tomas: "a"). Measured,
  Boost missed nearly everywhere (up to 2.9e8 ULPs for chi²'s density at
  df = 1e9, 1e10 ULPs for t's subnormal tails, NaN for F at a degrees of
  freedom of 1e300), so the four families are sqlearn's own, in double-double
  where the digits need it: arguments formed by error-free transformations,
  the incomplete gamma and beta by series, continued fractions and Temme's
  uniform expansion, log Γ to 1e-30, the quantiles refined by Newton's
  method against the tails. **What remains of Boost**: the normal's `erfc`
  at a double (corrected by sqlearn's double-double term) and `erf_inv` and
  `erfc_inv` as its quantile's start; t's quantile as its inverses' start;
  chi²'s `find_inverse_gamma`, Didonato and Morris's first approximation, as
  its inverses' start; none in F; and the float32 kernels above.
- **Boost.Math standalone** (`BOOST_MATH_STANDALONE`, boost-1.93.0, BSL-1.0,
  a submodule moved by hand), through one policy of ours
  (`engine/src/dist/policy.hpp`): double in double (`promote_double<false>`),
  so every platform runs the same algorithm; overflow and underflow ignored,
  as honest answers; a domain, pole, evaluation or rounding error Boost still
  reports becomes sqlearn's own error through the extension's guard, never
  an exception or a crash (ADR 0065), and the fuzzer counts it a failure.
  No `long double`, FMA only by `std::fma` (ADR 0071), never `-ffast-math`.
  **Boost.Multiprecision and Boost.Config** (which Multiprecision needs
  standalone; Tomas: "Add Boost.Config") are test-only submodules of the
  same release, seen by `//engine/tests/dist` alone; the module's map test
  holds that the module has none of them.
- **The first `sqlearn_*` functions on Windows** (Tomas: "Include
  Windows"): the dist group and its SQL functions compile under MSVC and are
  in the module on every place. Windows is proven by the C++ tests, the
  exact references included, and by Python tests through the real SQL path
  (`test_dist.py`, `test_dist_references.py`), not by the SQL test files or
  `validate_dist`, which Windows does not run until #89 (Tomas: "C++ and
  Python only").
- **TypeSanitizer leaves the dist group** (the agent's call): TySan reports
  a valid read of a global `constexpr std::array` element as an aliasing
  violation (reproduced in a standalone program; the same read of a plain
  array is not reported), and its runtime crashes in Boost.Multiprecision's
  static initialisation. The dist group, `replay_dist` and `reference_test`
  are out of the `tysan` flavour, as `crash/` is, with the reason in their
  BUILD files; every other sanitizer, fuzzing and the hardened library cover
  them.

## Consequences

- F's and chi²'s upper tails give the p-value selectors their p-values, with
  the small ones intact for FDR's ranking; the selectors themselves are a
  3.3 area of their own after the port, with no `sq.` API now.
- **The cost of the bar**: sqlearn's code is slower than Boost's at small
  and moderate degrees of freedom, measured on one Apple core under load,
  never by the benchmark: the normal's `cdf` and `sf` about 3× (about 50 ns
  against 16), t 4 to 5× forward and 8× inverse, chi² 5 to 50× forward and
  10 to 15× inverse, F 8 to 30× forward and 12 to 37× inverse; at large
  degrees of freedom near the mean, F and chi² are faster than Boost, which
  was also wrong there. The benchmark's trial put sqlearn on one thread
  about 10 times slower than scipy per value. Cheap wins (constants cached
  per DuckDB vector, closer starts for the inverses) are listed in the
  reports and wait for the benchmark.
- **The benchmark** (`docs/benchmarks/distributions.md`, spec §4.5) is
  written, not run: up to about 10 to 11 hours at 10 million rows under
  load, a tenth at 1 million. It decides each float32 kernel's fate and
  shows any shortfall against scipy's single-threaded speed, for Tomas to
  rule on.
- Linux x64 and Windows x64 are proven on GitHub, by `push.yml` on a push on
  Tomas's word.
- Open for Tomas: the agent's calls above (named arguments, string literals
  refused, Boost at 36 bits in the float32 kernels, the TySan exemption).
