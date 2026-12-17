"""Validate ``sq.impute``: its median and mean, its mode and constant, and
its indicator.

The median and the mean are rounded, so each dataset's fill value is compared
with the canonical value (ADR 0016): the exact median or mean as a
`Fraction`. Beside sqlearn: DuckDB's ``median`` and ``favg`` alone and at one
thread, numpy's ``nanmedian`` and ``nanmean``, scikit-learn's
``SimpleImputer`` and pandas.

The mode, a constant and the indicator have no rounding: each is compared
value by value with scikit-learn (``SimpleImputer(strategy="most_frequent")``,
``SimpleImputer(strategy="constant")``, ``MissingIndicator()`` for the
indicator alone, and ``SimpleImputer(strategy="most_frequent",
add_indicator=True)`` for the mode with its indicator, every output column),
on numbers and on text. The bound is 0; ``ulps`` holds the count of values
that differ, a column one side creates and the other does not counting each
of its rows. Ported from the old runner, now deleted (ADR 0073).
"""

from collections.abc import Callable

import numpy as np
import pandas as pd
from sklearn.impute import MissingIndicator, SimpleImputer

import sqlearn as sq
from validation import _cases

# Set from the first measurement (ADR 0016): the smallest power of two at or
# above the worst ULP error sqlearn showed, at least 1. Loosening a bound
# needs a written reason here, never a quiet edit. First measured: median 0
# ULPs everywhere; mean 119 ULPs on the large set with DuckDB's plain `avg`,
# tightened to 1 when the mean moved to the compensated `favg` (ADR 0033),
# worst then 1 ULP (medium set). Both held in the C++ rewrite (G3 Part 2),
# measured again in the results file.
BOUNDS = {"median": 1, "mean": 1}

DUCKDB = {"median": "median", "mean": "favg"}
NUMPY = {"median": np.nanmedian, "mean": np.nanmean}
EXACT = {"median": _cases.exact_median, "mean": _cases.exact_mean}

FILL = {"DOUBLE": 0.0, "VARCHAR": "unknown"}
"""The constant each kind of column is filled with."""


def sqlearn_answer(data: _cases.Dataset, value: str) -> float:
    """Return the fill value sqlearn learns for the column."""
    rel = _cases.sqlearn_table({data.column: data.values}, "DOUBLE")
    step = sq.impute(data.column, value=value)
    return step.learn(rel).learned[data.column].value


def _sklearn(data: _cases.Dataset, value: str) -> float:
    imputer = SimpleImputer(strategy=value).fit(_cases.as_nan(data.values)[:, None])
    return imputer.statistics_[0]


def _pandas(data: _cases.Dataset, value: str) -> float:
    series = pd.Series(_cases.as_nan(data.values))
    return series.median() if value == "median" else series.mean()


def _answers(data: _cases.Dataset, value: str) -> dict[str, Callable[[], float]]:
    values = _cases.present(data.values)
    return {
        "sqlearn": lambda: sqlearn_answer(data, value),
        "duckdb": lambda: _cases.duckdb_alone(DUCKDB[value], values, threads=None),
        "duckdb, 1 thread": lambda: _cases.duckdb_alone(
            DUCKDB[value], values, threads=1
        ),
        "numpy": lambda: NUMPY[value](_cases.as_nan(data.values)),
        "scikit-learn": lambda: _sklearn(data, value),
        "pandas": lambda: _pandas(data, value),
    }


def _rounded() -> list[dict]:
    """Return the median and mean cases: each dataset and reference."""
    out = []
    for data in _cases.numbers():
        values = _cases.present(data.values)
        for value in ("median", "mean"):
            out += _cases.measure_all(
                step="impute",
                formula=value,
                data=data,
                type="DOUBLE",
                exact=EXACT[value](values) if values else None,
                bound=BOUNDS[value],
                answers=_answers(data, value),
            )
    return out


def _same(a: object, b: object) -> bool:
    """Say whether two values agree, a missing value matching a missing one."""
    missing = [_cases.is_missing(v) for v in (a, b)]
    return all(missing) or (not any(missing) and a == b)


def mismatches(ours: list, theirs: list) -> int:
    """Count the positions at which two columns of values differ, a value one
    column has and the other lacks among them."""
    differ = sum(not _same(a, b) for a, b in zip(ours, theirs, strict=False))
    return differ + abs(len(ours) - len(theirs))


def _to_sklearn(data: _cases.Dataset, kind: str) -> np.ndarray:
    """Return the column as scikit-learn takes it, missing values as NaN."""
    if kind == "DOUBLE":
        return _cases.as_nan(data.values)[:, None]
    return np.array([[np.nan if v is None else v] for v in data.values], dtype=object)


def filled(step: sq.Step, data: _cases.Dataset, kind: str) -> list:
    """Learn the step on the column and apply it: the column's values after."""
    rel = _cases.sqlearn_table({data.column: data.values}, kind)
    return step.learn(rel).apply(rel, out="pandas")[data.column].tolist()


def _fill_mismatches(
    step: sq.Step, imputer: SimpleImputer, data: _cases.Dataset, kind: str
) -> int:
    """Count the filled values that differ from scikit-learn's."""
    theirs = imputer.fit_transform(_to_sklearn(data, kind))[:, 0].tolist()
    return mismatches(filled(step, data, kind), theirs)


def applied(step: sq.Step, data: _cases.Dataset, kind: str) -> pd.DataFrame:
    """Learn the step on the column and apply it: every column after."""
    rel = _cases.sqlearn_table({data.column: data.values}, kind)
    return step.learn(rel).apply(rel, out="pandas")


def frame_mismatches(frame: pd.DataFrame, theirs: np.ndarray) -> int:
    """Count the values of sqlearn's output that differ from scikit-learn's,
    column by column in order; a column only one side has counts each of
    its rows."""
    misses = len(frame) * abs(frame.shape[1] - theirs.shape[1])
    for at in range(min(frame.shape[1], theirs.shape[1])):
        misses += mismatches(frame.iloc[:, at].tolist(), theirs[:, at].tolist())
    return misses


def _indicator_mismatches(data: _cases.Dataset, kind: str) -> int:
    """Count the indicator's values that differ from ``MissingIndicator``'s:
    its created column, the column itself left aside, unfilled."""
    frame = applied(sq.impute.indicator(data.column), data, kind)
    created = frame.drop(columns=[data.column])
    theirs = MissingIndicator().fit_transform(_to_sklearn(data, kind)).astype(int)
    return frame_mismatches(created, theirs)


def _mode_and_indicator_mismatches(data: _cases.Dataset, kind: str) -> int:
    """Count the values of the mode with its indicator, the filled column
    and its flag, that differ from ``SimpleImputer``'s with
    ``add_indicator=True``."""
    frame = applied(sq.impute.mode(data.column, indicator=True), data, kind)
    imputer = SimpleImputer(strategy="most_frequent", add_indicator=True)
    return frame_mismatches(frame, imputer.fit_transform(_to_sklearn(data, kind)))


EXACT_FORMULAS: dict[str, tuple[str, Callable[[_cases.Dataset, str], int]]] = {
    "mode": (
        'scikit-learn SimpleImputer(strategy="most_frequent")',
        lambda d, k: _fill_mismatches(
            sq.impute.mode(d.column), SimpleImputer(strategy="most_frequent"), d, k
        ),
    ),
    "constant": (
        'scikit-learn SimpleImputer(strategy="constant")',
        lambda d, k: _fill_mismatches(
            sq.impute.constant(FILL[k], d.column),
            SimpleImputer(strategy="constant", fill_value=FILL[k]),
            d,
            k,
        ),
    ),
    "indicator": ("scikit-learn MissingIndicator()", _indicator_mismatches),
    "mode, indicator": (
        'scikit-learn SimpleImputer(strategy="most_frequent", add_indicator=True)',
        _mode_and_indicator_mismatches,
    ),
}


REFUSED_ON_NO_ROWS: dict[str, Callable[[_cases.Dataset, str], object]] = {
    "mode": lambda d, k: filled(sq.impute.mode(d.column), d, k),
    "mode, indicator": lambda d, k: applied(
        sq.impute.mode(d.column, indicator=True), d, k
    ),
}
"""The exact formulas that learn a value, so must refuse a dataset of no
rows, and how each is run."""


def _exact() -> list[dict]:
    """Return the mode, constant and indicator cases: each kind and dataset."""
    out: list[dict] = []
    datasets = [(d, "DOUBLE") for d in _cases.numbers()]
    datasets += [(d, "VARCHAR") for d in _cases.labels()]
    for data, kind in datasets:
        for formula, (compared_with, count) in EXACT_FORMULAS.items():
            head = {
                "step": "impute",
                "formula": formula,
                "dataset": data.name,
                "rows": len(data.values),
                "type": kind,
            }
            if not data.values:
                out.append(_no_rows(data, kind, formula, head))
                continue
            out.append(
                _cases.exact_case(
                    mismatches=count(data, kind),
                    cells=len(data.values),
                    compared_with=compared_with,
                    note=f"{data.note}; every value of the output column",
                    **head,
                )
            )
    return out


def _no_rows(data: _cases.Dataset, kind: str, formula: str, head: dict) -> dict:
    """Record a dataset without rows: scikit-learn refuses it, and sqlearn
    must refuse the mode, which has nothing to learn, with its indicator
    too."""
    note = "no rows; scikit-learn refuses no rows (ValueError)"
    if data.name == "nan" and kind == "VARCHAR":
        note = "text holds no NaN; NaN is a DOUBLE value"
    result = "skipped"
    if formula in REFUSED_ON_NO_ROWS and data.name == "empty":
        try:
            REFUSED_ON_NO_ROWS[formula](data, kind)
        except sq.errors.SqlearnError as exc:
            result = "pass"
            note = f"refused, as specified: {_cases.first_line(exc)}; {note}"
        else:
            result = "fail"
            note = f"no value to learn the mode from, yet sqlearn learned; {note}"
    return _cases.skipped(
        reference="sqlearn", note=note, bound=0, result=result, **head
    )


def cases() -> list[dict]:
    """Return sq.impute's cases: rounded fill values, then exact comparisons."""
    return _rounded() + _exact()
