"""The naming rule of created columns (ADR 0035), through the engine's private hooks."""

import _duckdb

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


def test_the_naming_rule_numbers_clashes_in_sorted_order():
    """The old docstring's cases: clashes numbered, an input column kept."""
    planned = [("city", "oslo"), ("city", "Oslo"), ("city", "NULL")]
    assert engine._name_columns(planned, []) == [
        "city_oslo_2",
        "city_Oslo",
        "city_NULL",
    ]
    assert engine._name_columns([("city", "Oslo")], ["city_oslo"]) == ["city_Oslo_2"]


def test_names_fold_unicode_case():
    """`Ö` beside `ö` clash as Python's `str.lower()` folds them: numbered."""
    assert engine._name_columns([("c", "ö"), ("c", "Ö")], []) == ["c_ö_2", "c_Ö"]
    assert engine._name_columns([("c", "Ö")], ["C_ö"]) == ["c_Ö_2"]
