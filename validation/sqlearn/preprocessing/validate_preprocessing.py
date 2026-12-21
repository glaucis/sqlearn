"""Validate the preprocessing steps (``just validate local preprocessing``).

One runner for the area, its cases gathered from each step's module beside
it: ``validate_scale`` (``sq.scale.standard``), ``validate_impute``
(``sq.impute``), ``validate_onehot`` (``sq.encode.onehot``) and
``validate_chain`` (the three as one chain, against scikit-learn's pipeline;
spec §4.6 of docs/specs/archived/native-engine-g3-steps.md).
"""

from validation.sqlearn.preprocessing import (
    validate_chain,
    validate_impute,
    validate_onehot,
    validate_scale,
)


def cases() -> list[dict]:
    """Return every preprocessing step's cases, step by step, then the
    chain's."""
    return (
        validate_scale.cases()
        + validate_impute.cases()
        + validate_onehot.cases()
        + validate_chain.cases()
    )
