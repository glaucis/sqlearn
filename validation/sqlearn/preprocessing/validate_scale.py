"""Validate ``sq.scale.standard``'s learned values: its centre and divisor.

The scaler learns, as a step alone, from the numeric datasets, and its centre
and divisor are compared with the canonical value (ADR 0016): the mean exact
as a `Fraction`, the standard deviation the square root of the exact
variance at 50 digits with mpmath. Ported from the old runner's standard
cases (``old_python/validation/sqlearn/preprocessing/validate_scale.py``); the
other methods are G6's. The old runner has no case of ``standard`` with
``center=`` or ``spread=``, so its robust cases stand for them here: the
scaler centred on the median and divided by the interquartile range
(``center=sq.agg.median, spread=sq.agg.iqr``), exact as `Fraction`s (a
quantile's ranks found as numpy finds them, in doubles, its value
interpolated exactly), beside scikit-learn's ``RobustScaler`` and numpy.

The divisor counts a spread at the level of rounding as 1, as sqlearn and
scikit-learn do (no dataset here has one but the single value, whose spread
is 0); the exact answer and numpy's count a spread of 0 as 1, so the
comparison stays like for like. The near-constant rule itself is tested in
the step's tests. Beside sqlearn: scikit-learn's ``StandardScaler`` and
numpy. A dataset with no rows has no answer: sqlearn must refuse it.
"""

import math
from collections.abc import Callable
from fractions import Fraction

import numpy as np
from sklearn.preprocessing import RobustScaler, StandardScaler

import sqlearn as sq
from validation import _cases

# Set from the first measurement (ADR 0016): the smallest power of two at or
# above the worst ULP error sqlearn showed, at least 1. Loosening a bound
# needs a written reason here, never a quiet edit. The mean: 119 ULPs with
# DuckDB's plain `avg`; tightened to 1 when the mean moved to the compensated
# `favg` (ADR 0033), worst then 1 ULP (medium set). The standard deviation: 12
# ULPs on the large set (`stddev_pop` alone shows the same); tightened to 2
# when it moved to two compensated passes (issue #28, ADR 0078), worst then 1
# ULP (small and large sets), with 1 ULP more for the order DuckDB's threads
# finish in (ADR 0043: the large set gave 0 in 2 of 30 runs). Both held in
# the C++ rewrite (G3's task 7), measured again in the results file.
# The median and the interquartile range (the old runner's robust cases):
# the median 0 ULPs, the IQR 32 on the small set, as `sq.agg.iqr`'s own (each
# quartile is rounded at values near 1,000, and their difference keeps those
# errors at its own finer ULPs; numpy and scikit-learn show the same).
BOUNDS = {
    ("mean", "center"): 1,
    ("mean", "scale"): 2,
    ("median", "center"): 1,
    ("median", "scale"): 32,
}

FORMULAS = {
    ("mean", "center"): "standard center: mean",
    ("mean", "scale"): "standard scale: population standard deviation",
    ("median", "center"): "standard center=median: median",
    ("median", "scale"): "standard spread=iqr: quantile(0.75) - quantile(0.25)",
}
DIVISOR_NOTE = "a spread of 0 counted as 1, as for sqlearn"

SETTINGS = {
    "mean": {},
    "median": {"center": sq.agg.median, "spread": sq.agg.iqr},
}
"""Each kind's settings of the scaler: its own, then the median and IQR."""


def _divisor(spread: float) -> float:
    return 1.0 if spread == 0 else spread


def _exact_quantile(values: list[float], q: float) -> Fraction:
    """Return numpy's linear quantile: its ranks in doubles, its value exact."""
    ordered = sorted(Fraction(v) for v in values)
    index = (len(ordered) - 1) * q
    low = math.floor(index)
    high = min(low + 1, len(ordered) - 1)
    weight = Fraction(index - low)
    return ordered[low] + weight * (ordered[high] - ordered[low])


def _exact(kind: str, what: str, values: list[float]) -> object:
    if not values:
        return None
    if what == "center":
        return (_cases.exact_mean if kind == "mean" else _cases.exact_median)(values)
    if kind == "mean":
        spread = _cases.exact_stddev_pop(values)
    else:
        spread = _exact_quantile(values, 0.75) - _exact_quantile(values, 0.25)
    return spread if spread != 0 else 1


def _numpy(kind: str, what: str, v: np.ndarray) -> float:
    if what == "center":
        return float(np.mean(v) if kind == "mean" else np.median(v))
    if kind == "mean":
        return _divisor(float(np.std(v)))
    return _divisor(float(np.quantile(v, 0.75) - np.quantile(v, 0.25)))


def sqlearn_answer(data: _cases.Dataset, kind: str, what: str) -> float:
    """Return the centre or the divisor sqlearn learns for the column."""
    rel = _cases.sqlearn_table({data.column: data.values}, "DOUBLE")
    step = sq.scale.standard(data.column, **SETTINGS[kind])
    learned = step.learn(rel).learned[data.column]
    return learned.center if what == "center" else learned.scale


def _sklearn(data: _cases.Dataset, kind: str, what: str) -> float:
    column = _cases.as_nan(data.values)[:, None]
    if kind == "mean":
        fitted = StandardScaler().fit(column)
        return (fitted.mean_ if what == "center" else fitted.scale_)[0]
    robust = RobustScaler().fit(column)
    return (robust.center_ if what == "center" else robust.scale_)[0]


def _answers(
    data: _cases.Dataset, kind: str, what: str
) -> dict[str, Callable[[], float]]:
    present = np.array(_cases.present(data.values), dtype=float)
    return {
        "sqlearn": lambda: sqlearn_answer(data, kind, what),
        "scikit-learn": lambda: _sklearn(data, kind, what),
        "numpy": lambda: _numpy(kind, what, present),
    }


def cases() -> list[dict]:
    """Return sq.scale.standard's cases: its centre and divisor, per dataset."""
    out = []
    for data in _cases.numbers():
        values = _cases.present(data.values)
        for (kind, what), bound in BOUNDS.items():
            out += _cases.measure_all(
                step="scale.standard",
                formula=FORMULAS[kind, what],
                data=data,
                type="DOUBLE",
                exact=_exact(kind, what, values),  # type: ignore[arg-type]
                bound=bound,
                answers=_answers(data, kind, what),
                notes={"numpy": DIVISOR_NOTE} if what == "scale" else {},
            )
    return out
