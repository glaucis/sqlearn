"""Validate the chain impute (median), scale, one-hot whole, against
scikit-learn's pipeline of the same three (spec §4.6 of
docs/specs/archived/native-engine-g3-steps.md; ADR 0016: whole pipelines are
validated, not only single steps).

sqlearn: ``sq.impute.median() → sq.scale.standard() → sq.encode.onehot()``,
each with its default columns (the number, then the number, then the text),
learned by the private chain runner in two runs: the imputer, the scaler and
the encoder learn in run 0, and the encoder's columns are read in run 1.
scikit-learn: a ``Pipeline`` of three ``ColumnTransformer``s,
``SimpleImputer(strategy="median")`` and ``StandardScaler()`` on the number,
``OneHotEncoder(handle_unknown="ignore")`` on the text, the rest passed
through. Each dataset pairs a number dataset of the old ``_cases`` with the
text dataset of its name ("nan" with the text's "null", since text holds no
NaN; "reserved" with its text column named ``order``), learned on it and
applied to it, then to unseen data: 1,000 new rows, numbers with NULL and NaN,
text with NULL and a word never learned.

Each output column is a case:

- **The scaled number**, against the exact answer (ADR 0016): the column
  filled with the double nearest the exact median (a DOUBLE column holds no
  other), less its exact mean, over its exact population standard deviation
  at 50 digits (1 for a spread of 0). Its value at a row near the mean is the
  difference of two near numbers, so its error counted in ULPs at the value
  says nothing of sqlearn (scikit-learn's reaches thousands too): ``ulps`` is
  the worst absolute error in units of 2^-52, the spacing of doubles at 1.0
  (the old slice runner's measure), and ``ulps_at_value`` keeps the count at
  the value. The scaled values of the learned data have a spread of 1; the
  unseen data's are drawn from the same distribution, so theirs is near 1
  too. The measure assumes the values and their mean lie within a few tens
  of spreads of each other, as on every dataset here: far out, a scaled
  value's own spacing outgrows 2^-52 and the measure would blame rounding
  no library avoids. scikit-learn is measured the same way beside it.
- **The scaler's centre and divisor** as the chain learns them, after the
  fill, against the exact mean and standard deviation of the filled column,
  in ULPs at the bounds of the scaler alone (``validate_scale.BOUNDS``).
- **Each 0/1 column**, value by value against scikit-learn's: bound 0,
  ``ulps`` the count of values that differ (a column one side has and the
  other has not counts each of its rows); scikit-learn's ``<text>_nan`` is
  sqlearn's ``<text>_NULL``.
- **The runs and passes** the chain reports: two runs and the six passes,
  each named with its reason, or it fails.

A dataset of no rows is refused by the imputer, as scikit-learn refuses it.
"""

import math
from fractions import Fraction

import _duckdb
import mpmath
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

import sqlearn as sq
from sqlearn import _native
from validation import _cases
from validation.sqlearn.preprocessing import _encoders, validate_scale

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

# ADR 0016's rule: the smallest power of two at or above the first
# measurement, at least 1. Loosening it needs a written reason here, never a
# quiet edit. The unit is 2^-52 of absolute error on values of a spread near
# 1, the values and their mean within a few tens of spreads (the module's
# docstring). First measured: 16 units of 2^-52
# on the small set applied to unseen data, its centre 0 and its divisor 1 ULP
# from the exact ones, scikit-learn's own 16 too; 7 on the medium set, where
# the centre is 1 ULP off. A bound of 1 at each value, the scaler's own, cannot
# hold: a learned value 1 ULP off moves a scaled value near the mean by
# thousands of ULPs at that value, for scikit-learn too.
BOUND = 16

COMPARED_WITH = (
    'scikit-learn Pipeline(ColumnTransformer(SimpleImputer(strategy="median")), '
    "ColumnTransformer(StandardScaler()), "
    'ColumnTransformer(OneHotEncoder(handle_unknown="ignore")))'
)
SCALED_NOTE = (
    "ulps is the worst absolute difference from the exact value in units of "
    "2^-52 (the values have a spread near 1), ulps_at_value the worst ULP count "
    "at a value"
)

RUNS = 2
PASSES = [
    (0, 1, "median", "l01_median", "the learn stage"),
    (0, 1, "median", "l01_median_quantile_tally", "the exact quantiles' counts"),
    (0, 1, "median", "l01_median_quantile", "the exact quantiles' sort"),
    (0, 2, "standard", "l02_standard_mean", "the learn stage"),
    (0, 2, "standard", "l02_standard_var", "the standard deviation's second pass"),
    (0, 3, "onehot", "l03_onehot", "the learn stage"),
]
"""What the chain reports learning, whatever the dataset."""

TEXT_OF = {"nan": "null"}
"""The text dataset each number dataset is paired with, where not its own."""


def datasets() -> list[tuple[str, str, str, dict[str, tuple]]]:
    """Return each dataset: its name, its number and text columns' names,
    and the columns."""
    labels = {d.name: d for d in _cases.labels()}
    out = []
    for numbers in _cases.numbers():
        text = labels[TEXT_OF.get(numbers.name, numbers.name)]
        name = "order" if text.column == numbers.column else text.column
        out.append(
            (
                numbers.name,
                numbers.column,
                name,
                {numbers.column: numbers.values, name: text.values},
            )
        )
    return out


def unseen(number: str, text: str) -> dict[str, tuple]:
    """Return 1,000 rows the chain never learned from: numbers drawn as the
    learned ones, a tenth NULL and a tenth NaN; the words and one never
    learned, a tenth NULL."""
    rng = np.random.default_rng(_cases.SEED)
    numbers = [float(v) for v in rng.normal(1_000.0, 100.0, 1_000)]
    numbers = _cases._gaps(rng, _cases._gaps(rng, numbers, None), math.nan)
    words = [str(w) for w in rng.choice((*_cases.WORDS, _encoders.UNSEEN_WORD), 1_000)]
    return {number: tuple(numbers), text: tuple(_cases._gaps(rng, words, None))}


def chain() -> list[sq.Step]:
    """Return the chain, each step with its default columns."""
    return [sq.impute.median(), sq.scale.standard(), sq.encode.onehot()]


def sqlearn_side(
    columns: dict[str, tuple], kinds: dict[str, str], applied: list[dict[str, tuple]]
) -> tuple[list[sq.Step], dict[str, object], list[pd.DataFrame]]:
    """Learn the chain on the columns and apply it to each of `applied`: the
    steps, the report and each output."""
    steps = chain()
    report: dict[str, object] = engine.chain_learn(
        steps, _cases.sqlearn_table(columns, kinds)
    )
    outs = []
    for data in applied:
        frame = engine.chain_apply(steps, _cases.sqlearn_table(data, kinds), "pandas")
        assert isinstance(frame, pd.DataFrame)
        outs.append(frame)
    return steps, report, outs


def _frame(number: str, text: str, columns: dict[str, tuple]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            number: _cases.as_nan(columns[number]),
            text: [math.nan if v is None else v for v in columns[text]],
        }
    )


def sklearn_side(
    number: str, text: str, columns: dict[str, tuple], applied: list[dict[str, tuple]]
) -> list[pd.DataFrame]:
    """Fit scikit-learn's pipeline on the columns and transform each of
    `applied`, its one-hot columns named as sqlearn names them."""

    def only(name: str, step: object, column: str) -> ColumnTransformer:
        return ColumnTransformer(
            [(name, step, [column])],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )

    pipe = Pipeline(
        [
            ("impute", only("impute", SimpleImputer(strategy="median"), number)),
            ("scale", only("scale", StandardScaler(), number)),
            (
                "onehot",
                only(
                    "onehot",
                    OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                    text,
                ),
            ),
        ]
    ).set_output(transform="pandas")
    pipe.fit(_frame(number, text, columns))
    named = {f"{text}_nan": f"{text}_NULL"}
    return [
        pipe.transform(_frame(number, text, data)).rename(columns=named)
        for data in applied
    ]


def _mpf(value: Fraction) -> mpmath.mpf:
    return mpmath.mpf(value.numerator) / value.denominator


def exact_scaled(learned: tuple, applied: tuple) -> tuple[list, Fraction, object]:
    """Return the exact scaled values of `applied`, and the exact centre and
    divisor, as the chain learns them from `learned`: each missing value
    filled with the double nearest the exact median."""
    fill = Fraction(float(_cases.exact_median(_cases.present(learned))))

    def filled(values: tuple) -> list[Fraction]:
        return [fill if _cases.is_missing(v) else Fraction(v) for v in values]

    column = filled(learned)
    mean = _cases.exact_mean(column)  # ty: ignore[invalid-argument-type]
    with mpmath.workdps(_cases.DIGITS):
        spread = _cases.exact_stddev_pop(column)  # ty: ignore[invalid-argument-type]
        divisor = spread if spread != 0 else mpmath.mpf(1)
        values = [(_mpf(v) - _mpf(mean)) / divisor for v in filled(applied)]
    return values, mean, divisor


def _scaled_case(reference: str, ours: np.ndarray, exact: list, head: dict) -> dict:
    """Measure one side's scaled column against the exact values: the worst
    absolute error in units of 2^-52, and in ULPs at the value."""
    with mpmath.workdps(_cases.DIGITS):
        errors = [
            abs(mpmath.mpf(float(a)) - e) for a, e in zip(ours, exact, strict=True)
        ]
    worst = max(range(len(errors)), key=lambda at: errors[at])
    distance = math.ceil(float(errors[worst]) / 2**-52)
    at_value = max(
        _cases.ulps(float(a), _cases.nearest(e))
        for a, e in zip(ours, exact, strict=True)
    )
    case = _cases._head(reference=reference, note=SCALED_NOTE, **head)
    case |= {
        "value": float(ours[worst]),
        "canonical": _cases.nearest(exact[worst]),
        "abs_error": float(errors[worst]),
        "rel_error": float(errors[worst] / abs(exact[worst])) if exact[worst] else 0.0,
        "ulps": distance,
        "ulps_at_value": at_value,
        "result": _cases.judge(reference, distance, head["bound"]),
    }
    return case


def _learned_cases(
    name: str, number: str, steps: list[sq.Step], learned: tuple
) -> list:
    """The chain's scaler's centre and divisor against the exact ones, at the
    scaler's own bounds."""
    _, mean, divisor = exact_scaled(learned, ())
    scaler = steps[1].learned[number]
    head = {"step": "chain", "dataset": name, "rows": len(learned), "type": "DOUBLE"}
    return [
        _cases.case(
            formula=f"{what} after the fill",
            reference="sqlearn",
            value=value,
            exact=exact,
            bound=validate_scale.BOUNDS["mean", what],
            note="the scaler's value as the chain learns it, at the scaler's bound",
            **head,
        )
        for what, value, exact in (
            ("center", scaler.center, mean),
            ("scale", scaler.scale, divisor),
        )
    ]


def _indicator_cases(
    ours: pd.DataFrame, theirs: pd.DataFrame, text: str, head: dict, suffix: str
) -> list[dict]:
    """Each 0/1 column of either side, value by value; a column only one side
    has counts each of its rows."""
    out = []
    names = [c for c in ours.columns if c.startswith(f"{text}_")]
    names += [c for c in theirs.columns if c.startswith(f"{text}_") and c not in names]
    for column in names:
        if column in ours.columns and column in theirs.columns:
            misses = int((ours[column].to_numpy() != theirs[column].to_numpy()).sum())
            note = "every 0/1 value"
        else:
            misses = len(ours)
            side = "sqlearn" if column in ours.columns else "scikit-learn"
            note = f"a column only {side} has"
        out.append(
            _cases.exact_case(
                formula=f"{column}{suffix}",
                mismatches=misses,
                cells=len(ours),
                compared_with=COMPARED_WITH,
                note=note,
                **{**head, "type": "INTEGER"},
            )
        )
    return out


def _refused(name: str, rows: int, columns: dict, kinds: dict) -> dict:
    """Record a dataset of no rows: sqlearn must refuse it."""
    try:
        sqlearn_side(columns, kinds, [])
    except sq.errors.SqlearnError as exc:
        result, note = "pass", f"refused, as specified: {_cases.first_line(exc)}"
    else:
        result, note = "fail", "no rows to learn from, yet sqlearn learned"
    return _cases.skipped(
        step="chain",
        formula="the chain",
        dataset=name,
        rows=rows,
        type="DOUBLE",
        reference="sqlearn",
        note=f"{note}; scikit-learn refuses no rows too (ValueError)",
        bound=0,
        result=result,
    )


def cases() -> list[dict]:
    """Return the chain's cases: its runs and passes, its scaler's values,
    and each output column, applied to the learned data and to unseen data,
    on every dataset."""
    out: list[dict] = []
    for name, number, text, columns in datasets():
        kinds = {number: "DOUBLE", text: "VARCHAR"}
        rows = len(columns[number])
        if not rows:
            out.append(_refused(name, rows, columns, kinds))
            continue
        applied = [columns, unseen(number, text)]
        steps, report, ours = sqlearn_side(columns, kinds, applied)
        theirs = sklearn_side(number, text, columns, applied)
        out.append(
            _cases.exact_case(
                step="chain",
                formula="runs and passes",
                dataset=name,
                rows=rows,
                type="DOUBLE",
                mismatches=int(report != {"runs": RUNS, "passes": PASSES}),
                cells=1,
                compared_with="the planner's rule (ADR 0074)",
                note=f"{RUNS} runs and {len(PASSES)} passes, each with its reason",
            )
        )
        out += _learned_cases(name, number, steps, columns[number])
        for data, mine, sklearns, suffix in zip(
            applied, ours, theirs, ("", ", unseen"), strict=True
        ):
            head = {"step": "chain", "dataset": name, "rows": len(data[number])}
            exact, _, _ = exact_scaled(columns[number], data[number])
            scaled = {**head, "formula": f"{number} scaled{suffix}", "type": "DOUBLE"}
            scaled["bound"] = BOUND
            out.append(_scaled_case("sqlearn", mine[number].to_numpy(), exact, scaled))
            out.append(
                _scaled_case("scikit-learn", sklearns[number].to_numpy(), exact, scaled)
            )
            out += _indicator_cases(mine, sklearns, text, head, suffix)
    return out
