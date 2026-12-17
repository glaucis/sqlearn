"""Validate the preprocessing steps (``just validate local preprocessing``).

One runner for the area, its cases gathered from each step's module beside
it: ``validate_scale`` (``sq.scale.standard``) and ``validate_impute``
(``sq.impute``) so far; the one-hot encoder and the chain of the three join
it (spec §4.6 of docs/specs/native-engine-g3-steps.md).
"""

from validation.sqlearn.preprocessing import validate_impute, validate_scale


def cases() -> list[dict]:
    """Return every preprocessing step's cases, step by step."""
    return validate_scale.cases() + validate_impute.cases()
