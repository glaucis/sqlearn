"""Validate ``sq.scale.standard``'s learned values: its centre and divisor.

The scaler learns, as a step alone, from the numeric datasets, and its centre
and divisor are compared with the canonical value (ADR 0016): the mean exact
as a `Fraction`, the standard deviation the square root of the exact
variance at 50 digits with mpmath. Ported from the old runner's standard
cases (``old_python/validation/sqlearn/preprocessing/validate_scale.py``); the
other methods are G6's.

The divisor counts a spread at the level of rounding as 1, as sqlearn and
scikit-learn do (no dataset here has one but the single value, whose spread
is 0); the exact answer and numpy's count a spread of 0 as 1, so the
comparison stays like for like. The near-constant rule itself is tested in
the step's tests. Beside sqlearn: scikit-learn's ``StandardScaler`` and
numpy. A dataset with no rows has no answer: sqlearn must refuse it.
"""

from collections.abc import Callable

import numpy as np
from sklearn.preprocessing import StandardScaler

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
BOUNDS = {"center": 1, "scale": 2}

FORMULAS = {
    "center": "standard center: mean",
    "scale": "standard scale: population standard deviation",
}
DIVISOR_NOTE = "a spread of 0 counted as 1, as for sqlearn"


def _divisor(spread: float) -> float:
    return 1.0 if spread == 0 else spread


def _exact(what: str, values: list[float]) -> object:
    if not values:
        return None
    if what == "center":
        return _cases.exact_mean(values)
    spread = _cases.exact_stddev_pop(values)
    return spread if spread != 0 else 1


def _numpy(what: str, v: np.ndarray) -> float:
    if what == "center":
        return float(np.mean(v))
    return _divisor(float(np.std(v)))


def _sqlearn(data: _cases.Dataset, what: str) -> float:
    rel = _cases.sqlearn_table({data.column: data.values}, "DOUBLE")
    learned = sq.scale.standard(data.column).learn(rel).learned[data.column]
    return learned.center if what == "center" else learned.scale


def _sklearn(data: _cases.Dataset, what: str) -> float:
    fitted = StandardScaler().fit(_cases.as_nan(data.values)[:, None])
    return (fitted.mean_ if what == "center" else fitted.scale_)[0]


def _answers(data: _cases.Dataset, what: str) -> dict[str, Callable[[], float]]:
    present = np.array(_cases.present(data.values), dtype=float)
    return {
        "sqlearn": lambda: _sqlearn(data, what),
        "scikit-learn": lambda: _sklearn(data, what),
        "numpy": lambda: _numpy(what, present),
    }


def cases() -> list[dict]:
    """Return sq.scale.standard's cases: its centre and divisor, per dataset."""
    out = []
    for data in _cases.numbers():
        values = _cases.present(data.values)
        for what, bound in BOUNDS.items():
            out += _cases.measure_all(
                step="scale.standard",
                formula=FORMULAS[what],
                data=data,
                type="DOUBLE",
                exact=_exact(what, values),  # type: ignore[arg-type]
                bound=bound,
                answers=_answers(data, what),
                notes={"numpy": DIVISOR_NOTE} if what == "scale" else {},
            )
    return out
