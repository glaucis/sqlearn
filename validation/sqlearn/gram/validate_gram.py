"""Validate sqlearn_gram and sqlearn_gram_target against exact values.

The canonical values (ADR 0016) are exact: every double is a rational
number, so the count, each mean and each entry of XᵀX of the centred
columns (``n``, ``mean``, ``xtx``, and with a target ``y_mean``, ``xty``,
``yty``) is a `Fraction`. They are computed in integers (``exact``): each
column's doubles scaled by one power of two into integers, then the sums
and the sums of products of those, which are exact, and the entry
``(n Σ uᵢuⱼ - Σ uᵢ Σ uⱼ) / (n 2^(eᵢ+eⱼ))``. The sums of products are taken
in limbs small enough that a product of doubles adds integers below 2⁵³
alone, so a matrix product does them exactly; each dataset's entry (0, 1)
and (0, 0) is checked against Python's own integers before it is used.

Each case is the worst entry of one kind (``n``, ``mean``, ``diagonal``,
``off-diagonal``, ``y_mean``, ``xty``, ``yty``) on one dataset, from one
reference, on DuckDB's default threads or on one (``threads``); ``entry``
names it, ``entries`` how many were measured. Every entry is measured, both
triangles of ``xtx``. The references: sqlearn's function, and DuckDB's own
SQL as the plain reference, ``count(*)``, ``avg`` and ``covar_pop`` times n (the
product one rounding more), ``covar_pop(y, y)`` for ``yty``. A reference
gives the same answers to both functions; it is measured under each.

The distances, in ULPs (the case's ``ulps``, what its bound is on):

- ``n``: exactly the count; ``mean`` and ``y_mean``: their own ULPs, from
  the double nearest the exact value.
- ``diagonal`` and ``yty``: ULPs of ``xtx_ii + 2 sqrt(n) |mean_i| sqrt(xtx_ii)``;
  ``off-diagonal`` and ``xty``: ULPs of
  ``sqrt(xtx_ii xtx_jj) + sqrt(n) (|mean_i| sqrt(xtx_jj) + |mean_j| sqrt(xtx_ii))``,
  with y as column j for ``xty`` (y's mean and yty in place of column j's).
  This is ``merged_scale`` in ``engine/tests/gram/test_moments.cpp``, ruled
  after Phase 2's Task 1: a merge by Chan's formula in doubles keeps each
  mean as one double, half an ULP off, and each merge's correction carries
  that error into the entry to first order, by up to ULPs of
  ``sqrt(n) |mean_j| sqrt(xtx_ii)``. Where the means are far from zero beside
  the spread (``offset``: 1e9 beside 1) that term is the larger one, and no
  merge in doubles does better, whatever its code. The plain scale,
  ``sqrt(xtx_ii xtx_jj)`` (xtx_ii itself on the diagonal), the bound
  standard error analysis gives a product of centred values, is reported
  beside it (``ulps_plain`` for the worst entry, ``worst_ulps_plain`` for the
  kind's worst): an off-diagonal entry near zero (two columns nearly
  uncorrelated) has no bound in its own ULPs, as cancellation leaves it any
  size. The diagonal's own ULPs are ``ulps_own``. Where the merged scale is
  too loose to see a regression (``offset``), the plain scale has a bound of
  its own too (``PLAIN_BOUNDS``, ``bound_ulps_plain``), on the kind's worst.

The datasets are made here from `_cases.SEED` (ADR 0053: sqlearn ships and
fetches none): ``small``, ``medium`` and ``large`` (the project's sizes, 4,
1,000 and 100,000 rows; three columns near 1,000, two of them correlated,
and a target made of them with noise), ``offset`` (1,000,000 rows at 1e9,
spread 1: the centring matters, and DuckDB splits the rows between its
threads, whose states are merged), ``uncorrelated`` (1,000,000 rows, two
independent columns and an independent target: the off-diagonal entries and
xty near zero beside their scale), ``wide`` (200 columns of 10,000 rows,
correlated through a shared factor) and ``correlated`` (400,000 rows of 16
columns: grid values and normal doubles, each with a duplicate, a mirror
image and a twin at a correlation of about 0.999).

``large`` and ``wide`` fit one of DuckDB's row groups (122,880 rows), so one
thread scans each whatever the setting; ``offset`` and ``uncorrelated`` span
nine, and ``correlated`` four, which the default threads share.

Where the functions are not built (Accelerate's alone until OpenBLAS
reaches Linux, Phase 2, Task 4), sqlearn's cases are recorded as skipped,
saying so, and DuckDB's are measured as everywhere.

Anomalies expected of DuckDB's SQL, by design rather than defect (DuckDB
2.0.1's source, ``core_functions/aggregate/algebraic``): ``avg`` of doubles
is a plain running sum (``NumericAverageOperation``; ``favg`` is the
compensated one), up to 383 of its own ULPs off (66 on wide's 10,000
rows), where sqlearn's means are within 5; ``covar_pop`` updates its
co-moment row by row (Welford's), and on the merged scale it is up to 18.8
off on the diagonal (correlated; 11.7 on uncorrelated), 33.6 off it
(correlated; 2.0 on large), 3.7 on xty and 6.3 on yty (correlated; 3.9 on
uncorrelated), past four times sqlearn's bounds of 2.5, 0.5, 0.6 and 0.4;
on ``offset``'s plain scale its diagonal, off-diagonal and xty entries are
1.0e8 to 6.4e8 ULPs off, beyond four times sqlearn's plain bounds of 1e7
(sqlearn's worst: 4.4e6).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

import duckdb
import numpy as np
import pandas as pd

from validation import _cases

GRAM = "sqlearn_gram"
TARGET = "sqlearn_gram_target"

# Set from the first measurement (ADR 0016), 2026-12-02, on this Mac
# (Accelerate), over every dataset, on DuckDB's default threads (8 here) and on
# one, the default threads run twelve times (their order of merging varies);
# each in the ULPs the module's docstring names, about one and a half to two
# times the most sqlearn measured (in brackets). One thread was the worst
# everywhere: a single state merges every chunk of 2,048 rows in turn (489 on
# 1,000,000 rows), where eight threads merge a share each and then their eight
# states. Loosening a bound needs a written reason here, never a quiet edit.
# Measured again after Phase 2's Task 8b, twelve runs: each block's
# cross-products are summed apart and added to the state once, and the
# ``correlated`` dataset joined. Before it, the same kernel summing every block
# straight into the state measured 221 on correlated's diagonal and 496 off it
# (883 and 1,985 of the plain scale), on one thread.
# - n [0]: a count, exact.
# - mean [5, uncorrelated's on one thread] and y_mean [3, the same]: a mean
#   merged chunk by chunk; the target's is the same code on one more column.
# - diagonal [1.17, correlated's xtx[7][7] on one thread; it was 2.31,
#   uncorrelated's, before Task 8b, 0.32 now]: tightened from 4 to 2.5.
# - off-diagonal [0.273, wide's xtx[112][156], the same on both thread
#   settings: 10,000 rows are one of DuckDB's row groups, so one thread scans
#   them; it was 1.17 before Task 8b]: tightened from 2 to 0.5.
# - xty [0.296, correlated's xty[3] on one thread]: loosened from 0.15 to 0.6.
#   The reason: the bound was set on data whose y is no more than loosely
#   correlated with its columns (large's 0.079); correlated's y follows two
#   columns, so each block's 2,048 products are same-signed and their sum
#   rounds as a diagonal's does. The kernel before Task 8b measured 0.209
#   there, and xty was already summed block by block then: dgemv with A
#   transposed forms each output as the block's own dot product and adds it
#   to the state once. Beta 1 → 0 moves only that last addition, now into a
#   vector of the block's own first, and Accelerate's path with it: 0.209 →
#   0.296 is that rounding, not a sum over the rows. The C++ test "a
#   mirror-image target over many blocks keeps its cross terms" fails if xty
#   is summed into the state row by row.
# - yty [0.206, medium's]: 0.4.
BOUNDS: dict[str, float] = {
    "n": 0,
    "mean": 8,
    "diagonal": 2.5,
    "off-diagonal": 0.5,
    "y_mean": 5,
    "xty": 0.6,
    "yty": 0.4,
}
"""Each kind's bound for sqlearn, in the ULPs the module's docstring names."""

# A second bound, on the plain scale (the kind's worst entry, any entry), where
# the merged scale alone is too loose to see a regression: on ``offset`` it is
# about 2 |mean| / spread, 2e9 times the plain scale, so a thousandfold
# regression (about 4e9 plain ULPs) is near 2 ULPs of it, under the bound of 4.
# Set from measurement, 2026-12-02, on this Mac: the worst of twelve runs on
# the default threads and on one thread (in brackets, default / one), about two
# times the worst. One thread was the worse but for xty.
# - diagonal [4.02e6 / 4.43e6]: 1e7.
# - off-diagonal [1.84e6 / 4.12e6]: 1e7.
# - xty [3.18e6 / 2.36e6]: 1e7, three times the worst, as the default threads'
#   value varies from run to run.
# - yty [2.12e6 / 8.18e6]: 2e7.
# DuckDB's covar_pop measures 1.0e8 to 6.4e8 there (yty 2.2e7): anomalies.
PLAIN_BOUNDS: dict[str, dict[str, float]] = {
    "offset": {"diagonal": 1e7, "off-diagonal": 1e7, "xty": 1e7, "yty": 2e7},
}
"""Per dataset, each kind's second bound for sqlearn, in ULPs of the plain
scale, beside `BOUNDS`; a case fails when either is exceeded."""

FORMULAS = {
    "n": "count of rows",
    "mean": "mean_i = Σ x_i / n",
    "diagonal": "xtx[i][i] = Σ (x_i - mean_i)²",
    "off-diagonal": "xtx[i][j] = Σ (x_i - mean_i)(x_j - mean_j), i ≠ j",
    "y_mean": "y_mean = Σ y / n",
    "xty": "xty[i] = Σ (x_i - mean_i)(y - y_mean)",
    "yty": "yty = Σ (y - y_mean)²",
}

KINDS = {
    GRAM: ("n", "mean", "diagonal", "off-diagonal"),
    TARGET: ("n", "mean", "diagonal", "off-diagonal", "y_mean", "xty", "yty"),
}

SCALE_OF = {
    "n": "exact",
    "mean": "own",
    "y_mean": "own",
    "diagonal": "merged scale",
    "off-diagonal": "merged scale",
    "xty": "merged scale",
    "yty": "merged scale",
}

THREADS = ("default", "1")
"""DuckDB's default threads (every core), then one: drift from merging the
threads' states then shows as such."""

CHUNK = 2_000
"""The most aggregates one DuckDB query of the reference holds."""

NOT_BUILT = (
    "sqlearn_gram is not built here: BLAS is Accelerate's alone until OpenBLAS "
    "reaches Linux (Phase 2, Task 4)"
)


@dataclass(frozen=True)
class Data:
    """A dataset: the columns x (rows by p) and the target y, every value finite."""

    name: str
    note: str
    x: np.ndarray
    y: np.ndarray

    @property
    def rows(self) -> int:
        """Return the number of rows."""
        return len(self.y)

    @property
    def width(self) -> int:
        """Return the number of columns of x."""
        return self.x.shape[1]


def datasets() -> list[Data]:
    """Return the datasets, made from `_cases.SEED`."""
    rng = np.random.default_rng(_cases.SEED)
    out = []
    for name, n in _cases.SIZES.items():
        a = rng.normal(1_000.0, 100.0, n)
        b = 0.6 * a + rng.normal(400.0, 80.0, n)
        c = rng.normal(1_000.0, 100.0, n)
        y = 0.5 * a - 0.3 * b + 0.2 * c + rng.normal(800.0, 50.0, n)
        out.append(
            Data(
                name,
                f"{n:,} rows, 3 columns near 1,000 (two correlated), y of them",
                np.column_stack([a, b, c]),
                y,
            )
        )
    n = 1_000_000
    a = rng.normal(0.0, 1.0, n)
    b = 0.6 * a + rng.normal(0.0, 0.8, n)
    c = rng.normal(0.0, 1.0, n)
    y = 0.5 * a + rng.normal(0.0, 0.5, n)
    out.append(
        Data(
            "offset",
            f"{n:,} rows, 3 columns at 1e9, spread 1 (two correlated), y of them",
            1e9 + np.column_stack([a, b, c]),
            1e9 + y,
        )
    )
    out.append(
        Data(
            "uncorrelated",
            f"{n:,} rows, 2 independent columns near 1,000, y independent",
            rng.normal(1_000.0, 100.0, (n, 2)),
            rng.normal(1_000.0, 100.0, n),
        )
    )
    n, p = 10_000, 200
    factor = rng.normal(0.0, 1.0, (n, 1))
    x = 1_000.0 + 100.0 * (0.5 * factor + 0.75**0.5 * rng.normal(0.0, 1.0, (n, p)))
    y = x[:, :10].mean(axis=1) + rng.normal(0.0, 20.0, n)
    out.append(
        Data(
            "wide",
            f"{n:,} rows, {p} columns near 1,000 sharing a factor, y of ten",
            x,
            y,
        )
    )
    out.append(correlated(rng))
    return out


CORRELATED_ROWS = 400_000
"""Four of DuckDB's row groups (122,880 rows), so the default threads share
them, and 195 blocks of 2,048 rows, past the 64 on which a state that summed
every block's products into itself was 1,776 ULPs off (Phase 2, Task 8)."""


def correlated(rng: np.random.Generator) -> Data:
    """Return 16 strongly correlated columns: sums of same-signed products,
    where rounding builds up.

    Grid values (integers / 16 in [0, 128)) and normal doubles near 1,000
    (spread 100: never near zero, where a value would span more bits than
    the exact sums' integers hold), each with a duplicate, a mirror image
    (its negative) and a twin at a correlation of about 0.999, the mirror
    far from its column (BLAS splits the matrix into panels from about 12
    columns); between them eight independent columns, half grid, half
    normal. y follows the two with noise, so xty is near its scale too.
    """
    n = CORRELATED_ROWS
    grid = rng.integers(0, 2_048, n) / 16.0
    normal = rng.normal(1_000.0, 100.0, n)
    grid_twin = grid + rng.integers(-46, 47, n) / 16.0
    normal_twin = normal + rng.normal(0.0, 4.47, n)
    fillers = [rng.integers(0, 2_048, n) / 16.0 for _ in range(4)] + [
        rng.normal(1_000.0, 100.0, n) for _ in range(4)
    ]
    x = np.column_stack(
        [grid, normal, grid_twin, normal_twin, *fillers, grid, normal, -grid, -normal]
    )
    y = 0.5 * grid + 0.5 * normal + rng.normal(0.0, 1.0, n)
    return Data(
        "correlated",
        f"{n:,} rows, 16 columns: grid and normal ones, each with a duplicate, "
        "a mirror and a twin at 0.999, y of them",
        x,
        y,
    )


# The exact values.


@dataclass(frozen=True)
class Exact:
    """The exact moments of q columns, each a numerator over a denominator.

    Entry (i, j) of XᵀX of the centred columns is ``xtx_num[i][j] /
    xtx_den[i][j]``, mean i is ``mean_num[i] / mean_den[i]``; the last
    column is y where the dataset's target was appended.
    """

    n: int
    mean_num: list[int]
    mean_den: list[int]
    xtx_num: list[list[int]]
    xtx_den: list[list[int]]

    def mean(self, i: int) -> Fraction:
        """Return mean i."""
        return Fraction(self.mean_num[i], self.mean_den[i])

    def xtx(self, i: int, j: int) -> Fraction:
        """Return entry (i, j)."""
        return Fraction(self.xtx_num[i][j], self.xtx_den[i][j])


def _scaled(column: np.ndarray) -> tuple[np.ndarray, int]:
    """Return integers u and e with u / 2^e exactly the column's doubles."""
    mantissa, exponent = np.frexp(column)
    whole = (mantissa * 2.0**53).astype(np.int64)  # exact: 53 bits
    shift = 53 - exponent.astype(np.int64)
    # Without their trailing zero bits, so values on a grid (integers / 16)
    # span the grid's bits, not 53 beside their range.
    present = whole != 0
    lowest = np.where(present, whole & -whole, 1)
    zeros = np.frexp(lowest.astype(float))[1].astype(np.int64) - 1
    whole >>= zeros
    shift -= zeros
    e = int(shift[present].max()) if present.any() else 0
    up = np.where(present, e - shift, 0)
    # each value's own bits: its integer's length, then the shift up
    length = np.frexp(np.abs(whole).astype(float))[1].astype(np.int64)
    bits = int((length + up).max())
    if bits > 62:
        msg = f"a column spans {bits} bits, more than an int64 holds"
        raise ValueError(msg)
    u = whole << up
    assert np.array_equal(np.ldexp(u.astype(float), -e), column)
    return u, e


def _limbs(u: np.ndarray, width: int, count: int) -> list[np.ndarray]:
    """Split integers into `count` limbs of `width` bits, the last signed."""
    out = []
    rest = u.copy()
    for _ in range(count - 1):
        out.append(rest & ((1 << width) - 1))
        rest >>= width
    out.append(rest)
    return out


def exact(columns: np.ndarray) -> Exact:
    """Return the exact moments of the columns (rows by q).

    The sums of products are matrix products of limbs: with limbs below
    2^w and n rows, every partial sum of a product of two is below n 4^w ≤
    2^52, so a product in doubles adds integers exactly, in any order.
    """
    n, q = columns.shape
    scaled = [_scaled(columns[:, k]) for k in range(q)]
    exps = [e for _, e in scaled]
    width = (52 - math.ceil(math.log2(n)) if n > 1 else 52) // 2
    bits = max(int(np.abs(u).max()).bit_length() for u, _ in scaled) + 1
    count = math.ceil(bits / width)
    limbs = [_limbs(u, width, count) for u, _ in scaled]
    # one column of the stack per (column, limb)
    stack = np.column_stack(
        [limbs[k][a].astype(float) for k in range(q) for a in range(count)]
    )
    products = (stack.T @ stack).astype(np.int64).tolist()
    sums_of_limbs = stack.sum(axis=0).astype(np.int64).tolist()
    sums = [
        sum(sums_of_limbs[k * count + a] << (width * a) for a in range(count))
        for k in range(q)
    ]
    cross = [
        [
            sum(
                products[i * count + a][j * count + b] << (width * (a + b))
                for a in range(count)
                for b in range(count)
            )
            for j in range(q)
        ]
        for i in range(q)
    ]
    # checked against Python's own integers before use
    first = [int(v) for v in scaled[0][0]]
    assert cross[0][0] == sum(v * v for v in first)
    assert sums[0] == sum(first)
    if q > 1:
        second = [int(v) for v in scaled[1][0]]
        assert cross[0][1] == sum(a * b for a, b in zip(first, second, strict=True))
    return Exact(
        n=n,
        mean_num=sums,
        mean_den=[n << e for e in exps],
        xtx_num=[
            [n * cross[i][j] - sums[i] * sums[j] for j in range(q)] for i in range(q)
        ],
        xtx_den=[[n << (exps[i] + exps[j]) for j in range(q)] for i in range(q)],
    )


# The answers.


@dataclass(frozen=True)
class Answer:
    """One reference's moments of x, and of y when the target is asked."""

    n: int
    mean: list[float]
    xtx: list[list[float]]
    y_mean: float | None = None
    xty: list[float] | None = None
    yty: float | None = None


def _names(width: int) -> list[str]:
    return [f"x{k}" for k in range(width)]


def _connection(data: Data, threads: str) -> duckdb.DuckDBPyConnection:
    """Return a connection holding the dataset as table ``t``."""
    con = duckdb.connect()
    if threads != "default":
        con.execute(f"SET threads = {threads}")
    frame = pd.DataFrame(dict(zip(_names(data.width), data.x.T, strict=True)))
    frame["y"] = data.y
    con.register("frame", frame)
    con.execute("CREATE TABLE t AS SELECT * FROM frame")
    con.unregister("frame")
    return con


def built() -> bool:
    """Tell whether this DuckDB has sqlearn_gram."""
    row = (
        duckdb.connect()
        .execute(
            "SELECT count(*) FROM duckdb_functions() WHERE function_name = ?", [GRAM]
        )
        .fetchone()
    )
    return bool(row and row[0])


def sqlearn_answer(con: duckdb.DuckDBPyConnection, width: int, step: str) -> Answer:
    """Return sqlearn's function's answer on table ``t``."""
    columns = ", ".join(_names(width))
    arguments = columns if step == GRAM else f"y, {columns}"
    row = con.execute(f"SELECT {step}({arguments}) FROM t").fetchone()
    assert row is not None
    got = row[0]
    return Answer(
        n=got["n"],
        mean=list(got["mean"]),
        xtx=[list(r) for r in got["xtx"]],
        y_mean=got.get("y_mean"),
        xty=None if got.get("xty") is None else list(got["xty"]),
        yty=got.get("yty"),
    )


def _aggregates(con: duckdb.DuckDBPyConnection, expressions: Sequence[str]) -> list:
    out: list = []
    for start in range(0, len(expressions), CHUNK):
        part = expressions[start : start + CHUNK]
        row = con.execute(f"SELECT {', '.join(part)} FROM t").fetchone()
        assert row is not None
        out += list(row)
    return out


def duckdb_answer(con: duckdb.DuckDBPyConnection, width: int) -> Answer:
    """Return DuckDB's own SQL's answer: count, avg and covar_pop times n."""
    names = [*_names(width), "y"]
    q = width + 1
    pairs = [(i, j) for i in range(q) for j in range(i, q)]
    expressions = [
        "count(*)",
        *(f"avg({c})" for c in names),
        *(f"covar_pop({names[i]}, {names[j]})" for i, j in pairs),
    ]
    found = _aggregates(con, expressions)
    n = int(found[0])
    means = [float(v) for v in found[1 : 1 + q]]
    full = [[0.0] * q for _ in range(q)]
    for (i, j), v in zip(pairs, found[1 + q :], strict=True):
        full[i][j] = full[j][i] = float(v) * n
    return Answer(
        n=n,
        mean=means[:width],
        xtx=[r[:width] for r in full[:width]],
        y_mean=means[width],
        xty=[full[i][width] for i in range(width)],
        yty=full[width][width],
    )


# The measures.


def _distance(value: float, num: int, den: int) -> float:
    """Return |value - num / den|, correctly rounded."""
    a, b = value.as_integer_ratio()
    return abs(a * den - num * b) / (b * den)


def _scales(ex: Exact) -> tuple[list[float], list[float]]:
    """Return each column's sqrt(xtx_ii) and sqrt(n) |mean_i|, as doubles."""
    roots = [math.sqrt(float(ex.xtx(i, i))) for i in range(len(ex.mean_num))]
    pulls = [math.sqrt(ex.n) * abs(float(ex.mean(i))) for i in range(len(roots))]
    return roots, pulls


@dataclass(frozen=True)
class Measured:
    """One entry's distance from its exact value, on each scale."""

    entry: str
    value: float
    exact: Fraction
    ulps: float
    ulps_plain: float | None = None
    ulps_own: int | None = None


def _ulps_of(distance: float, scale: float) -> float:
    if scale == 0:
        return 0.0 if distance == 0 else math.inf
    return distance / math.ulp(scale)


def _entry(
    ex: Exact, roots: list[float], pulls: list[float], i: int, j: int, value: float
) -> Measured:
    """Measure entry (i, j) of the exact moments against `value`."""
    d = _distance(value, ex.xtx_num[i][j], ex.xtx_den[i][j])
    plain = roots[i] * roots[j]
    merged = plain + pulls[i] * roots[j] + pulls[j] * roots[i]
    exact_value = ex.xtx(i, j)
    return Measured(
        entry="",
        value=value,
        exact=exact_value,
        ulps=_ulps_of(d, merged),
        ulps_plain=_ulps_of(d, plain),
        ulps_own=_cases.ulps(value, float(exact_value)) if i == j else None,
    )


def _mean(ex: Exact, i: int, value: float) -> Measured:
    exact_value = ex.mean(i)
    return Measured(
        entry="",
        value=value,
        exact=exact_value,
        ulps=_cases.ulps(value, float(exact_value)),
    )


def measures(kind: str, answer: Answer, ex: Exact, width: int) -> list[Measured]:
    """Return every entry of `kind` in `answer`, measured; y is column `width`."""
    roots, pulls = _scales(ex)

    def named(m: Measured, entry: str) -> Measured:
        return Measured(entry, m.value, m.exact, m.ulps, m.ulps_plain, m.ulps_own)

    if kind == "n":
        return [Measured("n", answer.n, Fraction(ex.n), abs(answer.n - ex.n))]
    if kind == "mean":
        return [named(_mean(ex, i, answer.mean[i]), f"mean[{i}]") for i in range(width)]
    if kind == "y_mean":
        assert answer.y_mean is not None
        return [named(_mean(ex, width, answer.y_mean), "y_mean")]
    if kind == "diagonal":
        return [
            named(_entry(ex, roots, pulls, i, i, answer.xtx[i][i]), f"xtx[{i}][{i}]")
            for i in range(width)
        ]
    if kind == "off-diagonal":
        return [
            named(_entry(ex, roots, pulls, i, j, answer.xtx[i][j]), f"xtx[{i}][{j}]")
            for i in range(width)
            for j in range(width)
            if i != j
        ]
    if kind == "xty":
        assert answer.xty is not None
        return [
            named(_entry(ex, roots, pulls, i, width, answer.xty[i]), f"xty[{i}]")
            for i in range(width)
        ]
    assert answer.yty is not None
    return [named(_entry(ex, roots, pulls, width, width, answer.yty), "yty")]


def _case(
    *,
    step: str,
    kind: str,
    data: Data,
    reference: str,
    threads: str,
    found: list[Measured],
    note: str = "",
) -> dict:
    """Return the case of the worst of `found`, judged on its bound, and on
    its dataset's plain bound where it has one (`PLAIN_BOUNDS`): either
    exceeded fails it."""
    worst = max(found, key=lambda m: m.ulps)
    out = _cases.case(
        step=step,
        formula=FORMULAS[kind],
        dataset=data.name,
        rows=data.rows,
        type="BIGINT" if kind == "n" else "DOUBLE",
        reference=reference,
        value=float(worst.value),
        exact=worst.exact,
        bound=BOUNDS[kind],
        note=note,
    )
    plains = [m.ulps_plain for m in found if m.ulps_plain is not None]
    worst_plain = max(plains) if plains else None
    plain_bound = PLAIN_BOUNDS.get(data.name, {}).get(kind)
    results = [_cases.judge(reference, worst.ulps, BOUNDS[kind])]
    if plain_bound is not None and worst_plain is not None:
        results.append(_cases.judge(reference, worst_plain, plain_bound))
    out |= {
        "kind": kind,
        "threads": threads,
        "entry": worst.entry,
        "entries": len(found),
        "ulps": worst.ulps,
        "ulps_of": SCALE_OF[kind],
        "ulps_plain": worst.ulps_plain,
        "ulps_own": worst.ulps_own,
        "worst_ulps_plain": worst_plain,
        "bound_ulps_plain": plain_bound,
        "result": next((r for r in ("fail", "anomaly") if r in results), "pass"),
    }
    return out


def _skipped(*, step: str, kind: str, data: Data, threads: str, note: str) -> dict:
    out = _cases.skipped(
        step=step,
        formula=FORMULAS[kind],
        dataset=data.name,
        rows=data.rows,
        type="BIGINT" if kind == "n" else "DOUBLE",
        reference="sqlearn",
        note=note,
        bound=BOUNDS[kind],
    )
    out |= {"kind": kind, "threads": threads, "ulps_of": SCALE_OF[kind]}
    return out


def dataset_cases(data: Data, have: bool) -> list[dict]:
    """Return every case of one dataset: each step, kind, reference and threads."""
    ex = exact(np.column_stack([data.x, data.y]))
    out = []
    for threads in THREADS:
        con = _connection(data, threads)
        reference = duckdb_answer(con, data.width)
        for step, kinds in KINDS.items():
            mine = sqlearn_answer(con, data.width, step) if have else None
            for kind in kinds:
                if mine is None:
                    out.append(
                        _skipped(
                            step=step,
                            kind=kind,
                            data=data,
                            threads=threads,
                            note=NOT_BUILT,
                        )
                    )
                else:
                    out.append(
                        _case(
                            step=step,
                            kind=kind,
                            data=data,
                            reference="sqlearn",
                            threads=threads,
                            found=measures(kind, mine, ex, data.width),
                            note=data.note,
                        )
                    )
                out.append(
                    _case(
                        step=step,
                        kind=kind,
                        data=data,
                        reference="duckdb",
                        threads=threads,
                        found=measures(kind, reference, ex, data.width),
                        note=f"{data.note}; DuckDB's count, avg and covar_pop times n",
                    )
                )
        con.close()
    return out


def cases() -> list[dict]:
    """Return the cases of sqlearn_gram and sqlearn_gram_target."""
    have = built()
    out = []
    for data in datasets():
        out += dataset_cases(data, have)
    return out
