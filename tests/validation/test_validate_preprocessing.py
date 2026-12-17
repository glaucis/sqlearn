"""The preprocessing steps' validation runners' rules
(validation/sqlearn/preprocessing/).

Each runner writes a case for every formula on every dataset, none failing;
a dataset with no rows must be refused by a step that learns from it; the
rounded values (a mean, a median, a spread) have bounds of their own, and the
fills and the encoder compared value by value with scikit-learn a bound of 0;
and a wrong answer fails its own cases, and no other.
"""

import math
from collections.abc import Callable

import pandas as pd
import pytest

import sqlearn as sq
from validation import _cases
from validation.sqlearn.preprocessing import (
    _encoders,
    validate_impute,
    validate_onehot,
    validate_preprocessing,
    validate_scale,
)

NUMBERS = [d.name for d in _cases.numbers()]
LABELS = [d.name for d in _cases.labels()]

FORMULAS = {
    ("impute", "median", "DOUBLE"): NUMBERS,
    ("impute", "mean", "DOUBLE"): NUMBERS,
    ("impute", "mode", "DOUBLE"): NUMBERS,
    ("impute", "constant", "DOUBLE"): NUMBERS,
    ("impute", "mode", "VARCHAR"): LABELS,
    ("impute", "constant", "VARCHAR"): LABELS,
    ("impute", "indicator", "DOUBLE"): NUMBERS,
    ("impute", "indicator", "VARCHAR"): LABELS,
    ("impute", "mode, indicator", "DOUBLE"): NUMBERS,
    ("impute", "mode, indicator", "VARCHAR"): LABELS,
    ("onehot", "categories", "VARCHAR"): [*LABELS, "blank", "unseen"],
    ("onehot", "indicators", "VARCHAR"): [*LABELS, "blank", "unseen"],
    ("scale.standard", "standard center: mean", "DOUBLE"): NUMBERS,
    ("scale.standard", "standard scale: population standard deviation", "DOUBLE"): (
        NUMBERS
    ),
    ("scale.standard", "standard center=median: median", "DOUBLE"): NUMBERS,
    (
        "scale.standard",
        "standard spread=iqr: quantile(0.75) - quantile(0.25)",
        "DOUBLE",
    ): NUMBERS,
}
"""Each step's formula and column type, and the datasets it runs on."""


@pytest.fixture(scope="module")
def sqlearn_cases() -> list[dict[str, object]]:
    """Every preprocessing case of sqlearn's own, run once for the module."""
    return [c for c in validate_preprocessing.cases() if c["reference"] == "sqlearn"]


def test_every_formula_on_every_dataset_is_a_case_and_none_fails(sqlearn_cases):
    """The imputer's four fills and its indicator, alone and with the mode,
    the scaler's four values and the encoder's two, each on every dataset of
    its type, and no case failing.
    Break: the runner leaves out the mode on text: its cases are missing."""
    seen = {(c["step"], c["formula"], c["type"], c["dataset"]) for c in sqlearn_cases}
    for (step, formula, kind), datasets in FORMULAS.items():
        for dataset in datasets:
            assert (step, formula, kind, dataset) in seen, (
                step,
                formula,
                kind,
                dataset,
            )
    assert [c for c in sqlearn_cases if c["result"] == "fail"] == []


def test_a_dataset_with_no_rows_is_refused_by_every_fill_that_learns(sqlearn_cases):
    """The median, the mean and the mode, with its indicator too, have
    nothing to learn from no rows: sqlearn refuses, and the case passes for
    it.
    Break: the imputer learns NULL from no rows: those cases fail."""
    empty = {
        (c["formula"], c["type"]): c
        for c in sqlearn_cases
        if c["step"] == "impute" and c["dataset"] == "empty"
    }
    for key in (("median", "DOUBLE"), ("mean", "DOUBLE"), ("mode", "DOUBLE")):
        assert empty[key]["result"] == "pass", key
        assert empty[key]["note"].startswith("refused, as specified: StepError"), key
    assert empty["mode", "VARCHAR"]["result"] == "pass"
    for kind in ("DOUBLE", "VARCHAR"):
        case = empty["mode, indicator", kind]
        assert case["result"] == "pass", kind
        assert case["note"].startswith("refused, as specified: StepError"), kind
    for c in sqlearn_cases:
        if c["step"] == "onehot" and c["dataset"] == "empty":
            assert c["result"] == "pass", c
            assert c["note"].startswith("refused, as specified: StepError"), c


def test_the_rounded_fills_have_a_bound_of_one_and_the_compared_ones_zero(
    sqlearn_cases,
):
    """The median and the mean round, to 1 ULP at most (the old bounds); the
    mode, a constant and the indicator are compared value by value, a bound
    of 0."""
    assert validate_impute.BOUNDS == {"median": 1, "mean": 1}
    compared = ("mode", "constant", "indicator", "mode, indicator")
    for c in sqlearn_cases:
        if c["step"] == "impute" and c["formula"] in compared:
            assert c["bound_ulps"] == 0, c


def test_a_missing_value_matches_a_missing_one_and_nothing_else():
    """NULL and NaN are one missing value to the comparison; a missing value
    beside a present one, a different value, or a value too many, differ."""
    assert validate_impute.mismatches([None, 1.0, "a"], [math.nan, 1.0, "a"]) == 0
    assert validate_impute.mismatches([None, 1.0], [0.0, 2.0]) == 2
    assert validate_impute.mismatches([1.0], [1.0, math.nan]) == 1


def test_a_wrong_mean_fails_the_means_cases_and_no_other(monkeypatch):
    """A mean answered ten times too big fails the imputer's mean, and no
    other case."""
    real = validate_impute.sqlearn_answer

    def wrong(data: _cases.Dataset, value: str) -> float:
        """The real fill value, but a mean ten times too big."""
        got = real(data, value)
        return got * 10 if value == "mean" else got

    monkeypatch.setattr(validate_impute, "sqlearn_answer", wrong)
    failed = [c for c in validate_impute.cases() if c["result"] == "fail"]
    assert failed
    assert {(c["step"], c["formula"]) for c in failed} == {("impute", "mean")}


def test_a_fill_that_fills_nothing_fails_where_values_are_missing(monkeypatch):
    """Applied without filling, the mode and the constant fail on the datasets
    holding a missing value, and the mode on no rows, which it no longer
    refuses; nothing else fails."""

    def unfilled(step: object, data: _cases.Dataset, kind: str) -> list[object]:
        """The column as given, nothing filled."""
        return list(data.values)

    monkeypatch.setattr(validate_impute, "filled", unfilled)
    failed = {
        (c["formula"], c["type"], c["dataset"])
        for c in validate_impute.cases()
        if c["result"] == "fail"
    }
    assert failed == {
        (formula, kind, dataset)
        for formula in ("mode", "constant")
        for kind, dataset in (
            ("DOUBLE", "null"),
            ("DOUBLE", "nan"),
            ("VARCHAR", "null"),
        )
    } | {("mode", "DOUBLE", "empty"), ("mode", "VARCHAR", "empty")}


def test_a_flipped_flag_fails_the_indicators_cases_and_no_other(monkeypatch):
    """Every `missing` flag flipped fails the indicator, alone and with the
    mode, on the datasets holding a missing value (the others have no flag),
    and nothing else."""
    real = validate_impute.applied

    def flipped(step: sq.Step, data: _cases.Dataset, kind: str) -> pd.DataFrame:
        """The real output, each `_missing` column flipped."""
        frame = real(step, data, kind)
        for column in frame.columns:
            if str(column).endswith("_missing"):
                frame[column] = 1 - frame[column]
        return frame

    monkeypatch.setattr(validate_impute, "applied", flipped)
    failed = {
        (c["formula"], c["type"], c["dataset"])
        for c in validate_impute.cases()
        if c["result"] == "fail"
    }
    assert failed == {
        (formula, kind, dataset)
        for formula in ("indicator", "mode, indicator")
        for kind, dataset in (
            ("DOUBLE", "null"),
            ("DOUBLE", "nan"),
            ("VARCHAR", "null"),
        )
    }


def test_a_wrong_scale_fails_the_scalers_cases_and_no_other(monkeypatch):
    """A centre answered ten times too big fails the scaler's centres, and no
    other case."""
    real = validate_scale.sqlearn_answer

    def wrong(data: _cases.Dataset, kind: str, what: str) -> float:
        """The real value, but a centre ten times too big."""
        got = real(data, kind, what)
        return got * 10 if what == "center" else got

    monkeypatch.setattr(validate_scale, "sqlearn_answer", wrong)
    failed = [c for c in validate_scale.cases() if c["result"] == "fail"]
    assert failed
    assert {c["formula"] for c in failed} == {
        "standard center: mean",
        "standard center=median: median",
    }


def test_the_encoder_is_compared_value_by_value_with_a_bound_of_zero(sqlearn_cases):
    """The one-hot encoder's categories and indicators have no rounding: each
    case is compared with scikit-learn at a bound of 0, and none differs."""
    onehot = [c for c in sqlearn_cases if c["step"] == "onehot"]
    assert onehot
    for c in onehot:
        assert c["bound_ulps"] == 0, c
        assert c["ulps"] in (0, None), c


def test_a_wrong_indicator_fails_the_encoders_indicators_and_no_other(monkeypatch):
    """Every 0/1 value flipped fails the encoder's indicators on every dataset
    it compares, and nothing else."""
    real = _encoders.sqlearn_side

    def flipped(
        make: Callable[[str], sq.Step],
        data: _cases.Dataset,
        applied: tuple[object, ...],
    ) -> tuple[list[object], pd.DataFrame]:
        """The real categories, every indicator flipped."""
        categories, frame = real(make, data, applied)
        ours: list[object] = list(categories)
        return ours, 1 - frame

    monkeypatch.setattr(_encoders, "sqlearn_side", flipped)
    failed = {
        (c["formula"], c["dataset"])
        for c in validate_onehot.cases()
        if c["result"] == "fail"
    }
    compared = {d for d in LABELS if d not in ("nan", "empty")} | {"blank", "unseen"}
    assert failed == {("indicators", d) for d in compared}
