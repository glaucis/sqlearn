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
    validate_chain,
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


def test_the_chain_is_a_case_on_every_dataset_and_none_fails(sqlearn_cases):
    """The chain impute, scale, one-hot reports its two runs and five
    passes, keeps its scaler's values at the scaler's bounds, and matches
    the exact scaled values and scikit-learn's 0/1 columns on every dataset,
    learned data and unseen alike; no rows is refused.
    Break: the chain's runner leaves out unseen data: those cases go."""
    chain = [c for c in sqlearn_cases if c["step"] == "chain"]
    datasets = {d for d in NUMBERS if d != "empty"}
    seen = {(c["dataset"], c["formula"]) for c in chain}
    for dataset in datasets:
        number = "select" if dataset == "reserved" else "x"
        for formula in (
            "runs and passes",
            "center after the fill",
            "scale after the fill",
            f"{number} scaled",
            f"{number} scaled, unseen",
        ):
            assert (dataset, formula) in seen, (dataset, formula)
        indicators = [
            c for c in chain if c["dataset"] == dataset and c["type"] == "INTEGER"
        ]
        assert any(c["formula"].endswith(", unseen") for c in indicators), dataset
        assert all(c["bound_ulps"] == 0 for c in indicators), dataset
    empty = [c for c in chain if c["dataset"] == "empty"]
    assert [c["result"] for c in empty] == ["pass"]
    assert empty[0]["note"].startswith("refused, as specified: StepError")
    bounds = {c["formula"]: c["bound_ulps"] for c in chain if c["dataset"] == "small"}
    assert bounds["center after the fill"] == 1
    assert bounds["scale after the fill"] == 2
    assert bounds["x scaled"] == validate_chain.BOUND
    assert [c for c in chain if c["result"] == "fail"] == []


def test_a_wrong_scaled_value_fails_the_chains_scaled_cases_and_no_other(
    monkeypatch,
):
    """Each scaled value nudged by 1e-12 fails the chain's scaled cases on
    every dataset with rows, and nothing else.
    Break: the scaled case compares sqlearn with itself: nothing fails."""
    real = validate_chain.sqlearn_side

    def nudged(
        columns: dict[str, tuple[object, ...]],
        kinds: dict[str, str],
        applied: list[dict[str, tuple[object, ...]]],
    ) -> tuple[list[sq.Step], dict[str, object], list[pd.DataFrame]]:
        """The real chain, its scaled column moved by 1e-12."""
        steps, report, outs = real(columns, kinds, applied)
        for frame in outs:
            number = next(k for k, v in kinds.items() if v == "DOUBLE")
            frame[number] = frame[number] + 1e-12
        return steps, report, outs

    monkeypatch.setattr(validate_chain, "sqlearn_side", nudged)
    failed = {
        (c["dataset"], c["formula"])
        for c in validate_chain.cases()
        if c["result"] == "fail"
    }
    expected = set()
    for dataset in NUMBERS:
        if dataset == "empty":
            continue
        number = "select" if dataset == "reserved" else "x"
        expected |= {
            (dataset, f"{number} scaled"),
            (dataset, f"{number} scaled, unseen"),
        }
    assert failed == expected
