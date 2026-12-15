"""The aggregates' validation runner's rules (validation/sqlearn/agg/).

Its references leave a missing value (NULL, and NaN in a float column) out, as
every aggregate does, and give NULL for a column with nothing left; the cases
it writes cover every aggregate on every dataset and fail on a wrong answer.
"""

import math
from fractions import Fraction

from validation.sqlearn.agg import validate_agg

NAMES = ("count", "distinct", "max", "maxabs", "mean", "min", "range")


def test_a_nan_is_left_out_of_the_mean():
    """NaN and NULL are not values: the mean is of the other two."""
    assert validate_agg.reference("mean", (1.0, math.nan, None, 2.0)) == Fraction(3, 2)


def test_a_column_with_nothing_present_gives_null_but_a_count_of_zero():
    """All missing: NULL for each aggregate of numbers, 0 and [] for the two
    that count and list."""
    values = (math.nan, None, math.nan)
    assert validate_agg.reference("count", values) == 0
    assert validate_agg.reference("distinct", values) == []
    for name in ("max", "maxabs", "mean", "min", "range"):
        assert validate_agg.reference(name, values) is None, name


def test_an_empty_column_gives_the_same_as_an_all_missing_one():
    """No rows and nothing present are the same column to an aggregate."""
    for name in NAMES:
        assert validate_agg.reference(name, ()) == validate_agg.reference(
            name, (None, math.nan)
        )


def test_the_exact_aggregates_have_a_bound_of_zero_and_the_mean_one_of_its_own():
    """Only the mean may round."""
    for name in ("count", "distinct", "max", "maxabs", "min", "range"):
        assert validate_agg.BOUNDS[name] == 0, name
    assert validate_agg.BOUNDS["mean"] > 0


def test_every_aggregate_on_every_dataset_is_a_case_and_all_pass():
    """Seven aggregates on every dataset, none failing."""
    cases = validate_agg.cases()
    sqlearn = [c for c in cases if c["reference"] == "sqlearn"]
    seen = {(c["step"], c["dataset"]) for c in sqlearn}
    for dataset in validate_agg.dataset_names():
        for name in NAMES:
            assert (f"agg.{name}", dataset) in seen, (name, dataset)
    assert [c for c in sqlearn if c["result"] == "fail"] == []


def test_a_wrong_answer_fails_its_case(monkeypatch):
    """A mean answered wrongly fails the mean's cases, and no other."""
    real = validate_agg.answer

    def wrong(name: str, loaded: validate_agg.Loaded) -> object:
        """The real answer, but a mean ten times too big."""
        got = real(name, loaded)
        return got * 10 if name == "mean" and isinstance(got, float) else got

    monkeypatch.setattr(validate_agg, "answer", wrong)
    failed = [c for c in validate_agg.cases() if c["result"] == "fail"]
    assert failed
    assert {c["step"] for c in failed} == {"agg.mean"}


def test_the_dataset_names_are_unique():
    """A dataset's name names one column, and the awkward ones are there."""
    names = validate_agg.dataset_names()
    assert len(names) == len(set(names))
    assert {"empty", "single", "nan", "null", "all_missing"} <= set(names)


def test_the_mean_of_infinities_and_of_an_overflowing_sum_is_pinned():
    """DuckDB 2.0's favg, pinned: +inf when the sum overflows up, -inf when it
    overflows down, NaN when the data holds infinities of both signs."""
    cases = validate_agg.cases()
    means = {
        c["dataset"]: c
        for c in cases
        if c["reference"] == "sqlearn" and c["step"] == "agg.mean"
    }
    expected = {
        "extreme": "inf",
        "negative_overflow": "-inf",
        "both_infinities": "nan",
    }
    for dataset, answered in expected.items():
        assert means[dataset]["result"] == "pass", dataset
        assert means[dataset]["note"] == f"answered {answered}", dataset
