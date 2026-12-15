"""The aggregates, `sq.agg`, through the engine's binding: each a value a step
takes and, given a column, the expression the old Python built."""

import copy
import gc
import inspect
import pickle

import _duckdb
import duckdb
import numpy as np
import pytest
from duckdb import CaseExpression, CoalesceOperator, ColumnExpression
from duckdb import ConstantExpression as C
from duckdb import FunctionExpression as F

import sqlearn as sq
from sqlearn import _native
from sqlearn.agg.aggregates import METHODS, lookup, present
from sqlearn.errors import SqlearnError

engine = _native.load(_duckdb.__file__)
"""The engine's module itself, with its test hooks (`_live_aggregates`)."""

A = ColumnExpression("a")

EVERY = [
    "approx_quantile",
    "count",
    "distinct",
    "iqr",
    "max",
    "maxabs",
    "mean",
    "median",
    "min",
    "mode",
    "quantile",
    "range",
    "std",
    "var",
]
"""Every built-in aggregate, by name."""


def _old_present(x):
    """The old `present`, built by DuckDB's Python constructors."""
    missing = x.isnull() | F("isnan", x.cast("DOUBLE"))
    return CaseExpression(missing, C(None)).otherwise(x.cast("DOUBLE"))


def _old_present_value(x):
    """The old `_present_value`, built by DuckDB's Python constructors."""
    floating = F("typeof", x).isin(C("FLOAT"), C("DOUBLE"))
    nan = floating & F("isnan", x.try_cast("DOUBLE"))
    return CaseExpression(nan, C(None)).otherwise(x)


def _old_quantile(x, q, method="linear"):
    return F("__sqlearn_quantile", _old_present(x), C(float(q)), C(method))


def _old_approx(x, q):
    return F("approx_quantile", _old_present(x), C(float(q)).cast("FLOAT"))


OLD = {
    "approx_quantile": lambda x: _old_approx(x, 0.3),
    "count": lambda x: F("count", _old_present_value(x)),
    "distinct": lambda x: CoalesceOperator(
        F("list_sort", F("map_keys", F("histogram", _old_present_value(x)))), C([])
    ),
    "iqr": lambda x: _old_quantile(x, 0.75) - _old_quantile(x, 0.25),
    "max": lambda x: F("max", _old_present_value(x)),
    "maxabs": lambda x: F("max", F("abs", _old_present(x))),
    "mean": lambda x: F("favg", _old_present(x)),
    "median": lambda x: _old_quantile(x, 0.5),
    "min": lambda x: F("min", _old_present_value(x)),
    "mode": lambda x: F("__sqlearn_mode", _old_present_value(x)),
    "quantile": lambda x: _old_quantile(x, 0.3),
    "range": lambda x: F("max", _old_present(x)) - F("min", _old_present(x)),
    "std": lambda x: F("__sqlearn_std", _old_present(x)),
    "var": lambda x: F("__sqlearn_var", _old_present(x)),
}
"""Each aggregate's old expression, built as the old `sq.agg` built it, with
q=0.3 where a q must be given."""


def _given(name):
    """The aggregate `name`, with q=0.3 where it must be given."""
    aggregate = getattr(sq.agg, name)
    return aggregate(q=0.3) if name in {"quantile", "approx_quantile"} else aggregate


@pytest.mark.parametrize("name", EVERY)
def test_each_aggregate_builds_the_old_expression(name):
    """Given a column, each aggregate is the old expression, byte for byte."""
    assert str(_given(name)(A)) == str(OLD[name](A))


@pytest.mark.parametrize("name", EVERY)
def test_each_aggregate_keeps_a_hostile_column_name(name):
    """The column's name reaches the expression exactly, quotes and all."""
    hostile = ColumnExpression('se"lect')
    assert str(_given(name)(hostile)) == str(OLD[name](hostile))


@pytest.mark.parametrize(
    ("build", "old"),
    [
        (lambda: sq.agg.median(A, approx=True), lambda: _old_approx(A, 0.5)),
        (
            lambda: sq.agg.iqr(A, q=(0.1, 0.9)),
            lambda: _old_quantile(A, 0.9) - _old_quantile(A, 0.1),
        ),
        (
            lambda: sq.agg.quantile(A, q=1e-05, method="averaged_inverted_cdf"),
            lambda: _old_quantile(A, 1e-05, "averaged_inverted_cdf"),
        ),
        (lambda: sq.agg.quantile(A, q=1), lambda: _old_quantile(A, 1.0)),
        (lambda: sq.agg.approx_quantile(A, q=0), lambda: _old_approx(A, 0.0)),
    ],
)
def test_params_reach_the_expression(build, old):
    """Each param given reaches the expression as the old code put it."""
    assert str(build()) == str(old())


def test_the_old_docstring_examples_hold():
    """The old examples: a repr, equality with a default spelled out, favg."""
    assert repr(sq.agg.quantile(q=0.9)) == "sq.agg.quantile(q=0.9)"
    assert sq.agg.quantile(q=0.9) == sq.agg.quantile(q=0.9, method="linear")
    assert str(sq.agg.mean(duckdb.col("a"))).startswith("favg(")
    assert str(sq.agg.quantile(A, q=0.25)).startswith("__sqlearn_quantile(")
    assert str(sq.agg.quantile(A, q=0.9)).endswith("0.9::DOUBLE, 'linear')")


def test_an_aggregate_is_a_value_and_a_builder():
    """Without a column it is a value; with one it is the expression."""
    assert repr(sq.agg.median) == "sq.agg.median"
    assert isinstance(sq.agg.quantile(A, q=0.9), duckdb.Expression)
    assert isinstance(sq.agg.quantile(q=0.9)(A), duckdb.Expression)
    assert sq.agg.quantile(q=0.9)(method="averaged_inverted_cdf") == sq.agg.quantile(
        method="averaged_inverted_cdf", q=0.9
    )
    assert isinstance(sq.agg.median, sq.agg.Aggregate)


def test_the_repr_sorts_params_and_leaves_defaults_out():
    """Defaults are not printed; the rest is sorted by name."""
    assert repr(sq.agg.quantile(q=0.9, method="linear")) == "sq.agg.quantile(q=0.9)"
    assert (
        repr(sq.agg.quantile(q=0.5, method="averaged_inverted_cdf"))
        == "sq.agg.quantile(method='averaged_inverted_cdf', q=0.5)"
    )
    assert repr(sq.agg.iqr(q=(0.25, 0.75))) == "sq.agg.iqr"
    assert repr(sq.agg.iqr(q=[0.1, 0.9])) == "sq.agg.iqr(q=(0.1, 0.9))"
    assert repr(sq.agg.median(approx=False)) == "sq.agg.median"
    assert repr(sq.agg.median(approx=True)) == "sq.agg.median(approx=True)"
    assert repr(sq.agg.quantile(q=1)) == "sq.agg.quantile(q=1.0)"
    assert repr(sq.agg.quantile(q=1e-05)) == "sq.agg.quantile(q=1e-05)"


def test_equal_aggregates_hash_alike_whatever_the_params_order():
    """An aggregate is a key: equal params in any order, defaults given or not."""
    a = sq.agg.quantile(q=0.9)
    b = sq.agg.quantile(method="linear", q=0.9)
    assert a == b
    assert hash(a) == hash(b)
    assert len({a, b, sq.agg.quantile(q=0.9, method="linear")}) == 1
    assert sq.agg.quantile(q=0.9) != sq.agg.quantile(q=0.8)
    assert sq.agg.quantile(q=1) == sq.agg.quantile(q=1.0)
    assert sq.agg.quantile(q=np.float64(0.5)) == sq.agg.quantile(q=0.5)
    assert sq.agg.iqr(q=[0.1, 0.9]) == sq.agg.iqr(q=(0.1, 0.9))
    assert sq.agg.min != sq.agg.max


def test_an_aggregate_equals_only_aggregates():
    """A string is not an aggregate: lookup turns one into it."""
    assert sq.agg.median != "median"
    assert (sq.agg.median == 1) is False


def test_the_params_set_are_a_dict_defaults_left_out():
    """`params` holds what was set, normalised; `name` and `numeric_only` too."""
    assert sq.agg.quantile(q=1, method="linear").params == {"q": 1.0}
    assert sq.agg.iqr(q=[0.1, 0.9]).params == {"q": (0.1, 0.9)}
    assert sq.agg.median(approx=True).params == {"approx": True}
    assert sq.agg.mean.params == {}
    general = {"mode", "min", "max", "count", "distinct"}
    for name in EVERY:
        aggregate = getattr(sq.agg, name)
        assert aggregate.name == name
        assert lookup(name) is aggregate
        assert aggregate.numeric_only is (name not in general)


def test_strings_name_aggregates():
    """A string naming an aggregate is that aggregate; others are not."""
    assert lookup("median") is sq.agg.median
    assert lookup("Median") is None
    assert lookup("present") is None
    assert lookup(3) is None  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError, match="unhashable"):
        lookup([])  # ty: ignore[invalid-argument-type]


def test_the_methods_are_numpys_names():
    """The quantile methods built, by numpy's names."""
    assert METHODS == ("linear", "averaged_inverted_cdf")


def _refusal(build):
    with pytest.raises(SqlearnError) as caught:
        build()
    return str(caught.value)


def _not_a_q(name, shown):
    """The old `_check_q`'s message for `shown` given to `sq.agg.<name>`."""
    return (
        f"sq.agg.{name} got q={shown}, which is not a number between 0 and 1. "
        "Why: q is the share of the values at or below the quantile. "
        f"Fix: give q as a number such as sq.agg.{name}(q=0.9)."
    )


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: sq.agg.quantile(q=2), _not_a_q("quantile", "2")),
        (lambda: sq.agg.quantile(q=True), _not_a_q("quantile", "True")),
        (
            lambda: sq.agg.approx_quantile(q=np.int64(1)),
            _not_a_q("approx_quantile", "np.int64(1)"),
        ),
        (lambda: sq.agg.quantile(q=10**400), _not_a_q("quantile", repr(10**400))),
        (lambda: sq.agg.iqr(q=[0.1, "x"]), _not_a_q("iqr", "'x'")),
        (
            lambda: sq.agg.quantile(q=0.5, method="nearest"),
            "sq.agg.quantile got method='nearest', which is not built. "
            "Why: the methods built are 'linear' and 'averaged_inverted_cdf', "
            "by numpy's names. Fix: use one of them.",
        ),
        (
            lambda: sq.agg.median(q=0.5),
            "sq.agg.median got the param 'q', which it does not take. "
            "Why: the params it takes are: 'approx'. Fix: remove 'q'.",
        ),
        (
            lambda: sq.agg.mean(z=1, b=2),
            "sq.agg.mean got the param 'b', which it does not take. "
            "Why: the params it takes are: none. Fix: remove 'b'.",
        ),
        (
            lambda: sq.agg.iqr(q=0.5),
            "sq.agg.iqr got q=0.5, which is not a pair. "
            "Why: the spread is between a low and a high quantile. "
            "Fix: give sq.agg.iqr(q=(0.25, 0.75)).",
        ),
        (
            lambda: sq.agg.iqr(q=(0.75, 0.25)),
            "sq.agg.iqr got q=(0.75, 0.25), a pair whose low quantile is above "
            "its high one. Why: the spread is the high one less the low one. "
            "Fix: give the low one first, such as sq.agg.iqr(q=(0.25, 0.75)).",
        ),
        (
            lambda: sq.agg.median(approx="yes"),
            "sq.agg.median got approx='yes', which is not True or False. "
            "Why: approx chooses between the exact median and DuckDB's "
            "approximate one. Fix: give approx=True or approx=False.",
        ),
        (
            lambda: sq.agg.quantile(0.9),  # ty: ignore[no-matching-overload]
            "sq.agg.quantile got 0.9 where a column expression goes. "
            "Why: the column comes first and every param by keyword. "
            "Fix: give params by keyword, such as sq.agg.quantile(q=0.9), "
            "or a column, such as sq.agg.quantile(x).",
        ),
        (
            lambda: sq.agg.quantile(A),
            "sq.agg.quantile needs the param 'q', which was not given. "
            "Why: it has no default. "
            "Fix: give it by keyword, such as sq.agg.quantile(x, q=0.9).",
        ),
    ],
)
def test_a_mistake_is_refused_in_the_old_words(build, message):
    """Each check's refusal is the old message, byte for byte."""
    assert _refusal(build) == message


def test_a_param_is_checked_before_the_column():
    """A bad param is named first, as the old code merged params first."""
    refused = _refusal(
        lambda: sq.agg.quantile("a", method="x")  # ty: ignore[no-matching-overload]
    )
    assert "method='x'" in refused


class _LoneSurrogate:
    """A value whose repr holds a lone surrogate, which UTF-8 cannot hold."""

    def __repr__(self) -> str:
        return "\ud800"


def test_a_refusal_shows_a_lone_surrogate_in_its_repr_escaped():
    """A param whose repr holds a lone surrogate is refused for what it is,
    its repr shown as Python prints it (backslashreplace), never a second
    error about the text."""
    assert _refusal(lambda: sq.agg.quantile(q=_LoneSurrogate())) == _not_a_q(
        "quantile", "\\ud800"
    )


@pytest.mark.parametrize(
    "aggregate",
    [
        sq.agg.median,
        sq.agg.quantile(q=0.9),
        sq.agg.iqr(q=(0.1, 0.9)),
        sq.agg.median(approx=True),
    ],
    ids=repr,
)
def test_an_aggregate_pickles_and_copies_by_name_and_params(aggregate):
    """A step holding an aggregate can be pickled or copied: it comes back equal."""
    back = pickle.loads(pickle.dumps(aggregate))
    assert back == aggregate
    assert repr(back) == repr(aggregate)
    assert copy.copy(aggregate) == aggregate
    assert copy.deepcopy(aggregate) == aggregate
    name, args = aggregate.__reduce__()[:2]
    assert (name.__module__, name.__name__) == ("sqlearn.agg.aggregates", "_rebuild")
    assert args == (aggregate.name, aggregate.params)


def test_an_aggregate_keeps_its_docstring_when_params_are_set():
    """`sq.agg.median(approx=True)` is documented as `sq.agg.median` is."""
    assert "median" in (sq.agg.median.__doc__ or "")
    assert sq.agg.median(approx=True).__doc__ == sq.agg.median.__doc__
    assert (
        pickle.loads(pickle.dumps(sq.agg.iqr(q=(0.1, 0.9)))).__doc__
        == sq.agg.iqr.__doc__
    )


def test_present_is_the_value_as_double_or_null():
    """NaN and NULL both become NULL; the rest is DOUBLE."""
    assert str(present(A)) == str(_old_present(A))
    rel = duckdb.connect().sql("SELECT * FROM (VALUES (1), (NULL), (3)) t(a)")
    assert rel.select(present(A)).fetchall() == [(1.0,), (None,), (3.0,)]
    with pytest.raises(AttributeError, match="isnull"):
        present("a")  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("aggregate", "expected"),
    [
        (sq.agg.count, 3),
        (sq.agg.distinct, [-2.0, 1.0, 4.0]),
        (sq.agg.max, 4.0),
        (sq.agg.maxabs, 4.0),
        (sq.agg.mean, 1.0),
        (sq.agg.min, -2.0),
        (sq.agg.range, 6.0),
        (sq.agg.median(approx=True), 1.0),
        (sq.agg.approx_quantile(q=0.5), 1.0),
    ],
    ids=repr,
)
def test_nan_beside_null_is_left_out(aggregate, expected):
    """A float column's NaN and NULL are both left out of every aggregate."""
    rel = duckdb.connect().sql(
        "SELECT * FROM (VALUES (1.0::DOUBLE), (NULL), ('NaN'::DOUBLE), (4.0), (-2.0))"
        " t(a)"
    )
    assert rel.aggregate([aggregate(A)]).fetchall() == [(expected,)]


def test_text_keeps_its_type_and_null_is_left_out():
    """min, max, count and distinct take text, NULL left out."""
    rel = duckdb.connect().sql("SELECT * FROM (VALUES ('b'), ('a'), (NULL)) t(a)")
    out = rel.aggregate(
        [sq.agg.min(A), sq.agg.max(A), sq.agg.count(A), sq.agg.distinct(A)]
    )
    assert out.fetchall() == [("a", "b", 2, ["a", "b"])]


def test_no_present_value_gives_null_and_a_count_of_zero():
    """Every value missing: NULL, an empty list for distinct, 0 for count."""
    rel = duckdb.connect().sql(
        "SELECT * FROM (VALUES (NULL::DOUBLE), ('NaN'::DOUBLE)) t(a)"
    )
    out = rel.aggregate([sq.agg.mean(A), sq.agg.distinct(A), sq.agg.count(A)])
    assert out.fetchall() == [(None, [], 0)]


def test_no_aggregate_outlives_its_last_reference():
    """Every bound aggregate is freed when Python drops it."""
    gc.collect()
    before = engine._live_aggregates()
    made = [sq.agg.quantile(q=0.5) for _ in range(100)]
    assert engine._live_aggregates() >= before + 100
    del made
    gc.collect()
    assert engine._live_aggregates() == before


class _OldAggregate:
    """The old `Aggregate.__call__`'s signature, as the old module wrote it."""

    # The old module's names, which this test does not define: only the
    # string matters.
    def __call__(self, x: object = None, **params: object) -> "Expression | Aggregate":  # noqa: F821  # ty: ignore[unresolved-reference]
        """Stand in for the old call."""
        raise NotImplementedError


@pytest.mark.parametrize(
    "aggregate",
    [
        sq.agg.quantile,
        sq.agg.quantile(q=0.9),
        sq.agg.median(approx=True)(approx=False),
        pickle.loads(pickle.dumps(sq.agg.iqr(q=(0.1, 0.9)))),
    ],
    ids=repr,
)
def test_an_aggregate_keeps_the_old_call_signature(aggregate):
    """`inspect.signature` gives the old `__call__`'s, set or derived alike."""
    assert inspect.signature(aggregate) == inspect.signature(_OldAggregate())
    assert str(inspect.signature(aggregate)) == (
        "(x: object = None, **params: object) -> 'Expression | Aggregate'"
    )
