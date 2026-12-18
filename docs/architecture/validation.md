---
type: architecture
tags: [validation, numerical-accuracy, ulp, runners, bazel, reference-libraries, distributions, linear-algebra]
summary: "Describes how sqlearn validates its numeric results against exact values and reference libraries: cases, result categories, datasets, the five runners, how to run them under just/Bazel, and when they rerun."
related: [docs/adr/0016-validation-method.md, docs/adr/0043-repeatable-within-rounding.md, docs/adr/0006-local-and-offline.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/specs/native-engine-phase-3b.md, docs/architecture/setup.md, docs/validation/index.md, validation/_cases.py, validation/__main__.py, validation/BUILD.bazel, just/validate.just, engine/bazel/validate.bzl]
mdindex: [type=4ca303, tags=e1497e, summary=f985c6, related=4cb80a, qmd=d401b5]
qmd: {metadata: {type: architecture, tags: [validation, numerical-accuracy, ulp, runners, bazel, reference-libraries, distributions, linear-algebra], archived: false}}
---
# Validation

The validation checks that every number sqlearn computes is right. It compares
each result with the exact mathematical answer and with the libraries that
compute the same thing, and it writes every measurement down. The method is
[ADR 0016](../adr/0016-validation-method.md); the bounds are
[ADR 0043](../adr/0043-repeatable-within-rounding.md). The tests check that
the code does what it says; the validation checks that its numbers are the
true ones.

## One case

A case is one formula, on one dataset, from one source. For example the mean
that `sq.scale.standard()` centres a column by, on the four-row `small`
dataset:

1. **The canonical value**: the exact answer, computed in Python with
   `Fraction` where the answer is rational and with `mpmath` at 50 digits
   otherwise (`DIGITS` in `validation/_cases.py`), never taken from another
   library. Here `1018.4737031349603`.
2. **sqlearn's value**: the step's SQL, run in sqlearn's DuckDB.
3. **The distance**, in ULPs (units in the last place), against a bound set
   from measurement; loosening a bound needs a written reason.
4. **The same for each reference** that computes it: scikit-learn, numpy,
   scipy, pandas.

To place a drift, a formula DuckDB computes is also measured with DuckDB's own
function alone (a DuckDB limitation then shows as DuckDB's) and on one thread
(drift from parallel summation then shows as such).

## The results

Every results file starts with what each result means (`RULES` in
`validation/_cases.py`):

| Result | Meaning |
|---|---|
| `pass` | sqlearn within its bound (0 mismatches for an encoder); a reference within `ANOMALY_FACTOR` (4) times sqlearn's bound, or refusing an input with no answer |
| `fail` | sqlearn only: outside its bound, or a mismatch with scikit-learn. The run fails and blocks the merge |
| `anomaly` | a reference more than 4 times sqlearn's bound from the canonical value: it misses what its own algorithm should reach. Reported upstream, never a reason to loosen a bound |
| `recorded` | a measurement with no bound to pass (`approx_quantile`, approximate by name): its error is kept as a known number |
| `skipped` | the reference cannot run on this input, or the input has no canonical value; the note says which. Kept so the table shows every combination |

A runner prints its counts, for example `validate_agg: {'anomaly': 4, 'pass':
157, 'skipped': 3}`: every sqlearn case passed, and four reference values
drifted.

## The data

Every dataset is generated from seed 0 (`SEED`), never downloaded
([ADR 0006](../adr/0006-local-and-offline.md)): `small` (4 rows), `medium`
(1,000), `large` (100,000), and the awkward ones, `null`, `nan`, `empty`,
`single` and `reserved` (column names that are SQL words). The numbers sit
around 1,000, far from zero, so a carelessly computed mean or variance shows.

## The runners

Five today. `validate_gram` (`validation/sqlearn/gram/`), claimed by the `gram`
group: `sqlearn_gram` and `sqlearn_gram_target` against exact values in
`Fraction`, with DuckDB's own `count`, `avg` and `covar_pop` × n beside them as
the plain-SQL reference, on DuckDB's default threads and on one. It makes its
own datasets from seed 0: the project's `small`, `medium` and `large` with three
columns and a target, `offset` (1,000,000 rows at 1e9, spread 1), `uncorrelated`
(1,000,000 rows, the off-diagonal entries near zero), `wide` (200 columns,
10,000 rows) and `correlated` (400,000 rows of 16 columns, each with a
duplicate, a mirror image and a twin at a correlation of 0.999). Each case is
the worst entry of one kind (the count, a mean, a diagonal or off-diagonal
entry, xty, yty) on one dataset; every entry is measured. An entry of XᵀX is
measured in ULPs of the plain scale sqrt(xtx_ii · xtx_jj), which since Task 8c
(each state's own shift) holds on every dataset, with the merged scale, the one
Chan's merge in doubles reaches, reported beside it for the references (DuckDB's
`covar_pop` keeps its means as doubles near the mean); the module's docstring
says why. Where the functions are not built (Windows, until its port
resumes, #89), sqlearn's cases are recorded as skipped. It runs in about 20
seconds here.

`validate_linalg` (`validation/sqlearn/linalg/`), claimed by the `linalg` group:
`sqlearn_eigh`, `sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` against
mpmath at 50 digits (`eigsy`, `cholesky`, `lu_solve`, `inverse`) on the same
doubles. Its matrices, made from seed 0: random symmetric positive definite ones
of orders 5, 20, 50 and 100, the Gram matrix of 8 generated columns and the same
with a column twice (rank-deficient), Hilbert matrices of orders 6 to 12,
clustered eigenvalues (four within 1 ± 1e-10), a fourfold eigenvalue, and an
order 20 scaled by 1e150 and by 1e-150, and a matrix of order 10 whose columns
run from 1 to 1e12 (solve and inv alone: what solve's equilibration is for).
Each is measured as LAPACK's error analysis bounds it, not entry by entry:
eigenvalues in units of ε · ‖A‖₂, the residual ‖A v − λ v‖ and the orthogonality
of the vectors, the vectors compared directly only where their eigenvalue's gap
is above 1e-6 · ‖A‖₂, the Cholesky factor's residual and forward error, solve's
and inv's forward errors in units of ε / rcond, the true rcond at 50 digits (for
solve, the matrix's as LAPACK equilibrates it), their residuals, and the rcond
each returns against the true one. On the rank-deficient matrix `solve` and
`inv` must refuse, or answer with an rcond at most ε; `cholesky`'s answer there
is recorded. A refusal of a matrix the reference answers is a failed case.
Orders 200 and 1,000, past mpmath's time, are measured by eigh's residual and
orthogonality alone. Every residual is computed with its entries correctly
rounded (two-products and `math.fsum`). A matrix whose triangles differ must be
refused by `eigh` and `cholesky`. Where LAPACK is not built (Windows,
until #89), its cases are skipped; it passes on macOS here and on Linux x64 and
arm64 on GitHub's runners (runs 47108396384 and 47108401572). Its cases take
about 27 seconds here; the module's docstring has every measure, bound and
trade-off.

`validate_dist` (`validation/sqlearn/dist/`), claimed by the `dist` group: the
32 distribution functions (`sqlearn_<d>_<k>`, the normal, t, chi² and F, each
`pdf`, `logpdf`, `cdf`, `logcdf`, `sf`, `logsf`, `ppf` and `isf`) held to
Tomas's bar: every answer within 4 ULPs of the exact value at exactly the input
given, in its own precision (for `ppf` and `isf`, in x), on every place (spec
§4.4 of `docs/specs/native-engine-phase-3b.md`). Its exact values are mpmath's,
computed once by `validation/sqlearn/dist/references.py` into the committed
`dist.references.json.gz`, each at enough bits that two precisions round it to
the same double and the same float; the writer's docstring has every expression.
The grid hits what dense sweeps miss: x from the support's edge through the bulk
into both tails, to probabilities of 1e-300 and their logs past that; degrees of
freedom from 1e-3 to 1e10, whole and not; Boost's switch points; the selectors'
F at (k − 1, n − k) with n up to 1e9; the points known past the bar; and float32
points of their own, run through the FLOAT overloads and measured in floats
(`FLOAT_GATED`). `references.py` also writes the float points as a C++ header,
`engine/tests/dist/dist_tests/f32_references.hpp`, the references of the float32
kernels' C++ test; `tests/engine/test_dist_references.py` checks it is the
file's.
The gate needs no mpmath: it checks the file's grid version and digests against
the writer's (its points, and a digest of the source that computes the values: a
point or an expression changed without the references fails, naming the digest),
runs each function's points through real SQL in one VALUES query, and fails on a
point past the bar or one the function refuses, unless it is listed: `RULED`
(the grid's points inside a corner Tomas has ruled on: none, since his two
ruled corners, ADR 0096, hold no point of this grid and are held by named points
in the C++ tests) or `OPEN`, the open list of points still past the bar while
part 2 of Phase 3b brought each family to it, empty since. The open list only
shrinks: a listed point within the bar fails until it is taken off, and one
measured past its listed ULPs fails. On failure the gate prints the misses in
the list's own form. `tests/validation/test_validate_dist.py` tests the gate's
rules without DuckDB, and pins the list's length (9,319 when it began, 0 now)
and each function's entries, refusals and summed ULPs: each number only moves
down.
`tests/engine/test_dist_references.py` runs the same points through sqlearn's
`duckdb` on every place, Windows included, where no runner runs.

`validate_agg` (`validation/sqlearn/agg/`), claimed by the `agg` group (G1,
#82): the aggregates of `sq.agg` with a closed form (`count`, `distinct`,
`max`, `maxabs`, `mean`, `min`, `range`; the markers' are G3's) as
`SELECT <expression> FROM t` in DuckDB over seventeen generated columns
(integers, normal values, NULLs, NaNs, values near 1e300, 1e-300 and the
subnormals, a cancelling column, one value, none, all missing) against Python
integers and `Fraction`, a NULL and a NaN left out. A column with nothing
present gives NULL (`count` 0, `distinct` `[]`). The bound is 0 ULPs for every
aggregate but `mean`, which is 2 (measured worst: 1); numpy's mean and
DuckDB's plain `avg` are measured beside it, the plain `avg` up to 119 ULPs
off on `large`. `tests/validation/test_validate_agg.py` tests its rules.

`validate_preprocessing` (`validation/sqlearn/preprocessing/`), the area of the
built-in steps (G3, #82), one runner gathering each step's cases from the module
beside it: so far `validate_scale`, `sq.scale.standard`'s centre and divisor
learned from the numeric datasets, against the exact mean (`Fraction`) and the
population standard deviation at 50 digits (mpmath), a spread of 0 counted as 1,
with scikit-learn's `StandardScaler` and numpy beside them. The bounds are the
old runner's: 1 ULP for the centre, 2 for the divisor (ADR 0078); the dataset
with no rows is refused. Its centre on the median and divisor the interquartile
range are held to exact `Fraction`s with scikit-learn's `RobustScaler` beside
them (bounds 1 and 32). `validate_impute` holds `sq.impute`'s median and mean
fill values to the exact median and mean (`Fraction`), 1 ULP each, with DuckDB
alone, numpy, scikit-learn's `SimpleImputer` and pandas beside them, and its
mode and constant value by value to `SimpleImputer`'s fills, its indicator alone
to `MissingIndicator`'s flags and the mode with its indicator to
`SimpleImputer(add_indicator=True)`'s columns, on numbers and text, a bound of
0; the median, the mean and the mode, with its indicator too, refuse no rows.
`validate_onehot` compares `sq.encode.onehot`'s categories and every 0/1 value
with scikit-learn's `OneHotEncoder(handle_unknown="ignore")` on the text
datasets, values unseen at learn among them, a bound of 0; no rows are refused.
`validate_chain` runs the three as one chain, `sq.impute.median()`,
`sq.scale.standard()` and `sq.encode.onehot()`, against scikit-learn's
`Pipeline` of `ColumnTransformer`s of `SimpleImputer(strategy="median")`,
`StandardScaler` and `OneHotEncoder(handle_unknown="ignore")`, learned on each
dataset and applied to it and to unseen data: the runs and passes the chain
reports, its scaler's centre and divisor after the fill at the scaler's bounds,
each 0/1 column value by value at a bound of 0, and the scaled column against
the exact answer, its worst absolute error in units of 2^-52 (the values have a
spread near 1 and lie within a few tens of spreads of their mean) within 16,
scikit-learn measured beside it; a scaled value's error
counted at the value says nothing of either library near the mean, so it is kept
only as a record. `tests/validation/test_validate_preprocessing.py` tests the
area's rules.

The old Python library's 21 runners are in `old_python/validation/`
([ADR 0073](../adr/0073-the-old-python-moves-to-old-python.md)), never run:
aggregates, preprocessing, metrics, feature selection, PCA, exploration, whole
pipelines and the development data. They stay as reference for what each group's
validation must check. A group's runners are written for its C++ when it is
rebuilt, each listed in `RUNNERS` (`validation/__main__.py`), given its test in
`validation/BUILD.bazel` and run as a type of `just validate local <area>`, its
area (`_validate-gram`, `_validate-linalg` and `_validate-dist` in
`just/validate.just`). Each
runner's `cases()` returns its cases, and its results go to the `*.results.json`
beside it, with the rules at the top. `environment.json` records what they were
measured with: the libraries, Python, the OS and its release, the machine and
numpy's BLAS.

## Running it

Each runner of `RUNNERS` is a Bazel test, `//validation:validate_<area>_test`
(`sq_validate_test`, `engine/bazel/validate.bzl`; a runner with no target fails
a case of `tests/validation/test___main__.py`). It runs
`python -m validation --out "$TEST_UNDECLARED_OUTPUTS_DIR" <runner>` from a copy
of `validation/`, prints the counts and fails on a failed case. It is tagged
`check`, `check_validate` and `validate`, in the by-change tier, so every commit
whose change it reads reruns it. A test never writes the tree.

- `just validate local gram linalg dist` (or `all`) is the gate: it runs the
  areas' tests in one Bazel run, each taken from Bazel's cache when nothing it
  reads changed (the module, `validation/`, the lock's packages), and fails on a
  failed case (ADR 0016). `deep` reruns them whatever the cache says.
- `just verify local` runs them with every other test of the by-change tier;
  `just verify local deep` runs them afresh, in the full tier's `dev` row.
- `just build local results`, by hand, writes the committed results: it builds
  the module into `.venv` (`just build local module`), then runs every runner
  there, `uv run --locked python -m validation --write`, which first has each
  writer of `WRITERS` rewrite its reference file when its grid changed (the
  distributions' mpmath references, minutes on all cores when it does), then
  writes each `*.results.json` and `environment.json` into the tree, on
  `.venv`'s Python and numpy (Accelerate's on macOS). It fails on a failed case,
  and writes the files all the same: commit them only when it passed. `verify`
  never runs it, since a proof changes no file of yours.

The gate and the writer are two runs of the same runners because Bazel's
environment differs from `.venv`'s (below): until Tomas rules on Bazel's numpy,
the committed files come from `.venv`, as they always have (ruling 10 of part
7a's plan).

The old runners' full
run took about 47 minutes: each case is computed several ways, the exact side in
Python's `Fraction` and `mpmath`, over every dataset. A rerun's numbers differ
from the last only in their last digits (DuckDB sums in thread-finish order, ADR
0043): discard those changes to the results files, and check that no `result`
moved between `pass` and `fail`.

## Under Bazel

`//validation:results` is for inspecting a Bazel run: its files are not
committed, since Bazel's run differs from `.venv`'s. To put a passed run's files
in the tree for a look:

```sh
tools/bin/bazel test //validation:validate_gram_test //validation:validate_linalg_test //validation:validate_dist_test //validation:validate_agg_test //validation:validate_preprocessing_test
tools/bin/bazel run //validation:results -- gram linalg dist agg preprocessing
```

`:results` copies each area's `<area>.results.json` and `environment.json`
from that test's last outputs (`bazel-testlogs`, which `bazel run` points at
the default `dev` configuration's, so run the tests with no `--config`),
refusing an area whose last run failed or is missing, with its `Fix:` line.
It copies the last run whatever changed since, and prints each area with that
run's time (its `test.xml`'s): run the two commands together, as above, so the
copy is of the tree in hand. A runner that gives no case fails its test, with
its `Fix:` line, and `--out` cannot be given with `--write`. Typed outside
`just`, `tools/bin/bazel` takes the Xcode `xcode-select` names, where `just`
hands it the proved one ([setup](setup.md)), so its cached results may not be
`just`'s.
Its files differ from `.venv`'s in what Bazel's environment differs
in: Python (rules_python's 3.12.16), sqlearn (`0`, the unstamped
`0+unknown`), and numpy's BLAS. Bazel's numpy is the `macosx_11_0_arm64`
wheel, on OpenBLAS, where `.venv` has `macosx_14_0_arm64`, on Accelerate:
rules_python 2.5.2 picks the lowest macOS version a wheel is built for, and
cannot exclude older ones. linalg's matrices come from numpy's QR, so its
inputs differ: `cholesky` on `gram-duplicate` is refused under Bazel's numpy
and answered (one `recorded` case and its residual) under `.venv`'s.

## When a runner reruns

Bazel's cache is the only record: a runner's test reruns when a file it
declares changes, and is answered from the cache otherwise. What it declares is
its copy of `validation/`, the module (`//engine/module:site`, built in
`release`) and the lock's packages it imports (mpmath, numpy, pandas,
scikit-learn).

| Change | Runners rerun |
|---|---|
| a docs page, a comment that leaves the module's bytes as they were, a C++ test or fuzz input | none |
| a change in the module's bytes: any group's C++ the module holds, DuckDB's pin | every runner: each imports the module |
| a file of `validation/`, a package of the lock a runner imports | every runner: each copies the whole folder |

A failing run is never cached as a pass, so it reruns every time.

## What stays Python, and what is planned

The validation is development tooling: it never ships. It stays in Python
where it calls a reference library (scikit-learn, numpy, scipy and pandas are
Python); the exact arithmetic, the runner code and the case generation may be
C++ (for example with Boost.Multiprecision) when the new runners are written.
ADR 0016's step pages, generated from the runs, are still to be built: the
published page [Validation](../validation/index.md) is a placeholder until
then.
