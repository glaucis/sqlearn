"""Validate the aggregates of ``sq.agg`` against exact values.

The canonical values (ADR 0016) are exact: Python integers and `Fraction`
(every double is a rational number), over the values that are neither NULL
nor NaN, as every aggregate leaves a missing value out. Each case runs the
aggregate's expression in DuckDB, ``SELECT <expression> FROM t``, over one
generated column, and measures the answer's distance from the exact value, in
ULPs of the double nearest it. The aggregates held here are the ones with a
closed form: ``count``, ``distinct``, ``max``, ``maxabs``, ``mean``, ``min``
and ``range``; the markers' aggregates (the exact quantiles, the mode, the
standard deviation, the variance) are computed in stages of their own and are
G3's.

A column with nothing present (empty, all NULL, all NaN) gives NULL for each
aggregate of numbers, ``0`` for ``count`` and ``[]`` for ``distinct``.

Bounds (`BOUNDS`, in ULPs; ADR 0016 asks each be set from measurement, with
its reason; loosening one needs a written reason here, never a quiet edit):

- ``count``, ``distinct``, ``max``, ``min``: 0. They pick or count values;
  nothing rounds. ``distinct`` is the sorted list of the values, compared
  value by value; ``count`` and ``distinct`` keep the column's type (an
  integer column's ``max`` is an integer, kept past 2⁵³).
- ``maxabs`` and ``range``: 0. ``maxabs`` is the greatest ``|x|`` of the
  column cast to DOUBLE, a cast and an absolute value that round nothing a
  double holds; ``range`` is ``max - min`` of the doubles, one subtraction,
  which IEEE 754 rounds correctly: the double nearest the exact difference.
  Where the input is an integer column past 2⁵³ the cast rounds the inputs
  first, so ``maxabs``, ``range`` and ``mean`` of ``big_ints`` are skipped,
  saying so.
- ``mean``: `MEAN_BOUND`, measured on every dataset below, and why it is not
  0: ``favg`` sums with compensation (Kahan's), so its sum is correct to far
  better than one rounding, but the sum is then divided by n, a second
  rounding, and the compensation's own error term is rounded; the answer
  lands on the double nearest the exact mean or beside it. The worst measured
  is in `MEAN_BOUND`'s comment. The plain ``avg`` is measured beside it as a
  reference (it is a running sum, ``NumericAverageOperation``), and so is
  numpy's mean (pairwise summation).

Where the exact mean is finite but the sum of the column is not (``extreme``
and ``negative_overflow``, values at the largest double), ``favg`` answers
infinity of the sum's sign (DuckDB 2.0.1; ADR 0033's NaN was written against an
older DuckDB) and ``range`` answers infinity, its subtraction's; where the
column holds infinities of both signs (``both_infinities``), ``favg`` answers
NaN. Each is pinned in `PINNED`, so a change breaks the gate.

The datasets are made here from `_cases.SEED` (ADR 0053: sqlearn ships and
fetches none): the project's ``small``, ``medium`` and ``large`` (4, 1,000 and
100,000 values, normal(1000, 100)), ``null``, ``nan``, ``empty``, ``single``
and ``reserved``, and ``ints``, ``big_ints``, ``offset`` (100,000 values at
1e9, spread 1), ``huge`` (near 1e300), ``tiny`` (near 1e-300, and the
subnormals), ``cancel`` (1e16, 1, -1e16, 1: a plain sum loses the ones),
``extreme``, ``negative_overflow``, ``both_infinities``, ``all_missing`` and
``all_null``.
"""

import math
from dataclasses import dataclass
from fractions import Fraction

import duckdb
import numpy as np
from duckdb import ColumnExpression

import sqlearn as sq
from validation import _cases
from validation._cases import Dataset

NAMES: tuple[str, ...] = (
    "count",
    "distinct",
    "max",
    "maxabs",
    "mean",
    "min",
    "range",
)
"""The aggregates held here, by their names in ``sq.agg``."""

MEAN_BOUND = 2
"""``mean``'s bound in ULPs. Measured 2026-12-15 on this Mac over every
dataset below (DuckDB's default threads): the worst is recorded in the
results file's ``mean`` cases (``ulps``), 1 on ``medium`` and 0 elsewhere;
the bound is that doubled, the room a different order of merging between
threads or a place's arithmetic may use, as Phase 2's bounds were set."""

BOUNDS: dict[str, float] = {
    "count": 0,
    "distinct": 0,
    "max": 0,
    "maxabs": 0,
    "mean": MEAN_BOUND,
    "min": 0,
    "range": 0,
}
"""Each aggregate's bound, in ULPs; the reasons are in the module's docstring."""

_FORMULA = {
    "count": "the number of values present",
    "distinct": "the sorted values present, each once",
    "max": "the greatest value present",
    "maxabs": "the greatest |x| present, as DOUBLE",
    "mean": "sum(x) / n over the values present",
    "min": "the least value present",
    "range": "max(x) - min(x) over the values present",
}

BIG = 2**62

PINNED: dict[tuple[str, str], tuple[float, str]] = {
    ("extreme", "mean"): (math.inf, "infinity, the sum being past a double"),
    ("extreme", "range"): (math.inf, "infinity, the difference being past a double"),
    ("negative_overflow", "mean"): (
        -math.inf,
        "minus infinity, the sum being past a double",
    ),
    ("both_infinities", "mean"): (math.nan, "NaN, the sum of +inf and -inf"),
    ("both_infinities", "range"): (math.inf, "infinity, +inf minus -inf"),
    ("both_infinities", "maxabs"): (math.inf, "infinity, |-inf| and |+inf|"),
}
"""The answers no exact value gives, by (dataset, aggregate), each with what it
is: DuckDB 2.0's ``favg`` and a double subtraction, pinned, so a change in
DuckDB's answer breaks the gate."""


def _datasets() -> list[tuple[Dataset, str]]:
    """Return every dataset with its DuckDB type, made from seed 0."""
    rng = np.random.default_rng(_cases.SEED + 1)
    out: list[tuple[Dataset, str]] = [(d, "DOUBLE") for d in _cases.numbers()]
    ints = [int(v) for v in rng.integers(-1_000_000, 1_000_000, 1_000)]
    ints = [None if i % 10 == 0 else v for i, v in enumerate(ints)]
    big = [int(v) for v in rng.integers(-BIG, BIG, 1_000, endpoint=True)]
    spread = [float(v) for v in rng.normal(0.0, 1.0, 100_000)]
    unit = [float(v) for v in rng.normal(0.0, 1.0, 1_000)]
    most = 1.7976931348623157e308
    out += [
        (Dataset("ints", "x", tuple(ints), "1,000 integers, a tenth NULL"), "BIGINT"),
        (Dataset("big_ints", "x", tuple(big), "1,000 integers near ±2^62"), "BIGINT"),
        (
            Dataset(
                "offset",
                "x",
                tuple(1e9 + v for v in spread),
                "100,000 at 1e9, spread 1",
            ),
            "DOUBLE",
        ),
        (
            Dataset("huge", "x", tuple(1e300 * v for v in unit), "near 1e300, signed"),
            "DOUBLE",
        ),
        (
            Dataset(
                "tiny",
                "x",
                (*(1e-300 * v for v in unit), 5e-324, -5e-324, 1e-323),
                "near 1e-300 and the subnormals",
            ),
            "DOUBLE",
        ),
        (
            Dataset("cancel", "x", (1e16, 1.0, -1e16, 1.0) * 250, "1e16, 1, -1e16, 1"),
            "DOUBLE",
        ),
        (
            Dataset("extreme", "x", (most, most, -most), "the largest double, signed"),
            "DOUBLE",
        ),
        (
            Dataset(
                "negative_overflow", "x", (-most, -most), "the largest double, negated"
            ),
            "DOUBLE",
        ),
        (
            Dataset(
                "both_infinities", "x", (math.inf, -math.inf), "infinity of each sign"
            ),
            "DOUBLE",
        ),
        (
            Dataset(
                "all_missing", "x", (math.nan, None, math.nan), "NaN and NULL only"
            ),
            "DOUBLE",
        ),
        (Dataset("all_null", "x", (None, None, None), "NULL only"), "DOUBLE"),
    ]
    return out


def dataset_names() -> list[str]:
    """Return the names of the datasets, in order."""
    return [d.name for d, _ in _datasets()]


def reference(name: str, values: tuple) -> object:
    """Return the exact value of aggregate `name` over `values`.

    A `Fraction` for ``mean`` and ``range``, a Python number for the others,
    ``[]`` or 0 where ``distinct`` and ``count`` have nothing, None where an
    aggregate of numbers has nothing. A NULL and a NaN are left out first.
    """
    pres = _cases.present(values)
    if name == "count":
        return len(pres)
    if name == "distinct":
        return sorted(set(pres))
    if not pres:
        return None
    if name == "max":
        return max(pres)
    if name == "min":
        return min(pres)
    if name == "maxabs":
        return max(abs(v) for v in pres)
    if name == "range":
        return Fraction(max(pres)) - Fraction(min(pres))
    if name == "mean":
        return sum((Fraction(v) for v in pres), Fraction(0)) / len(pres)
    raise ValueError(name)


@dataclass(frozen=True)
class Loaded:
    """A dataset loaded into its own connection, as the table ``t``."""

    data: Dataset
    kind: str
    con: duckdb.DuckDBPyConnection


def load(data: Dataset, kind: str) -> Loaded:
    """Load `data` as a table ``t`` of a new connection."""
    con = duckdb.connect()
    _cases.table(con, "t", {data.column: data.values}, kind)
    return Loaded(data, kind, con)


def answer(name: str, loaded: Loaded, *_: object) -> object:
    """Run sqlearn's aggregate `name` on the dataset, ``SELECT <expression> FROM t``."""
    expression = getattr(sq.agg, name)(ColumnExpression(loaded.data.column))
    return loaded.con.execute(f"SELECT {expression} FROM t").fetchall()[0][0]


def _equal(got: object, want: object) -> bool:
    """Tell whether an answer is the exact value, value by value."""
    if isinstance(want, list):
        return (
            isinstance(got, list)
            and len(got) == len(want)
            and all(a == b for a, b in zip(got, want, strict=True))
        )
    return got == want


def _row(name: str, loaded: Loaded) -> dict:
    return {
        "step": f"agg.{name}",
        "formula": _FORMULA[name],
        "dataset": loaded.data.name,
        "rows": len(loaded.data.values),
        "type": loaded.kind,
    }


def _case(name: str, loaded: Loaded) -> list[dict]:
    """Return the cases of aggregate `name` on one dataset."""
    row = _row(name, loaded)
    values = loaded.data.values
    bound = BOUNDS[name]
    got = answer(name, loaded)
    if loaded.data.name == "big_ints" and name in ("maxabs", "mean", "range"):
        return [
            _cases.skipped(
                reference="sqlearn",
                note="the column is cast to DOUBLE first, which rounds integers "
                "past 2^53: the exact value is of the integers, not of what "
                "the aggregate takes",
                bound=bound,
                **row,
            )
        ]
    if (loaded.data.name, name) in PINNED:
        # No exact value: a sum or difference past a double, or infinities
        # in the data (ADR 0033's NaN was written against an older DuckDB).
        pinned, what = PINNED[loaded.data.name, name]
        ok = isinstance(got, float) and (
            math.isnan(got) if math.isnan(pinned) else got == pinned
        )
        return [
            _cases.exact_case(
                mismatches=0 if ok else 1,
                cells=1,
                compared_with=what,
                note=f"answered {got!r}",
                **{k: row[k] for k in ("step", "formula", "dataset", "rows", "type")},
            )
        ]
    want = reference(name, values)
    if name in ("count", "distinct", "max", "min") or want is None:
        return [
            _cases.exact_case(
                mismatches=0 if _equal(got, want) else 1,
                cells=1,
                compared_with="Python's integers and doubles",
                note=f"answered {got!r}" if not _equal(got, want) else "",
                **{k: row[k] for k in ("step", "formula", "dataset", "rows", "type")},
            )
        ]
    if got is None or not isinstance(got, float):
        return [
            _cases.exact_case(
                mismatches=1,
                cells=1,
                compared_with="a number",
                note=f"answered {got!r}",
                **{k: row[k] for k in ("step", "formula", "dataset", "rows", "type")},
            )
        ]
    out = [
        _cases.case(
            reference="sqlearn",
            value=got,
            exact=want,
            bound=bound,
            **row,  # type: ignore[arg-type]
        )
    ]
    if loaded.kind == "DOUBLE":
        out += _references(name, loaded, want, bound, row)  # type: ignore[arg-type]
    return out


def _references(
    name: str, loaded: Loaded, want: Fraction | float, bound: float, row: dict
) -> list[dict]:
    """Return numpy's and DuckDB's plain answers beside sqlearn's, where they exist."""
    column = _cases.as_nan(loaded.data.values)
    kept = column[~np.isnan(column)]
    numpy_of = {
        "maxabs": lambda: np.max(np.abs(kept)),
        "mean": lambda: np.mean(kept),
        "range": lambda: np.max(kept) - np.min(kept),
    }
    out = []
    with np.errstate(all="ignore"):
        out.append(
            _cases.case(
                reference="numpy",
                value=float(numpy_of[name]()),
                exact=want,
                bound=bound,
                **row,
            )
        )
    if name == "mean":
        quoted = '"' + loaded.data.column.replace('"', '""') + '"'
        plain = loaded.con.execute(
            f"SELECT avg({quoted}) FROM t WHERE NOT isnan({quoted})"
        ).fetchall()[0][0]
        out.append(
            _cases.case(
                reference="duckdb avg",
                value=float(plain),
                exact=want,
                bound=bound,
                note="the plain running sum",
                **row,
            )
        )
    return out


def cases() -> list[dict]:
    """Return every case: each aggregate on each dataset, with the references."""
    out = []
    for data, kind in _datasets():
        loaded = load(data, kind)
        for name in NAMES:
            out += _case(name, loaded)
    return out
