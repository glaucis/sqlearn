"""Validate the preprocessing steps (``just validate local preprocessing``).

One runner for the area, its cases gathered from each step's module beside
it: ``validate_scale`` (``sq.scale.standard``), ``validate_impute``
(``sq.impute``) and ``validate_onehot`` (``sq.encode.onehot``) so far; the
chain of the three joins it (spec §4.6 of
docs/specs/native-engine-g3-steps.md).
"""

from validation.sqlearn.preprocessing import (
    validate_impute,
    validate_onehot,
    validate_scale,
)


def cases() -> list[dict]:
    """Return every preprocessing step's cases, step by step."""
    return validate_scale.cases() + validate_impute.cases() + validate_onehot.cases()
