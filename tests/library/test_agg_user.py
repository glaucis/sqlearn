"""An aggregate built by the user, `sq.agg.Aggregate(name, build, ...)`: the
user's build and checks are Python's, every rule (params merged and checked,
equality, hash, repr) the engine's, as the old `agg/aggregates.py` had them."""

import copy
import gc
import inspect
import pickle
from collections.abc import Callable, Mapping
from decimal import Decimal
from fractions import Fraction

import _duckdb
import duckdb
import numpy as np
import pytest
from duckdb import ConstantExpression as C
from duckdb import Expression
from duckdb import FunctionExpression as F

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError

engine = _native.load(_duckdb.__file__)
"""The engine's module itself, with its test hooks (`_live_aggregates`)."""

A = duckdb.col("a")


def _scaled(x, p):
    """A build taking a param: the mean times `p`."""
    return F("avg", x) * C(p)


def _positive(name, value):
    """A user's check: a positive number, as a float."""
    if not isinstance(value, int | float) or value <= 0:
        msg = f"{name} needs p above 0, not {value!r}"
        raise ValueError(msg)
    return float(value)


def test_a_user_aggregate_builds_its_expression():
    """Called on a column, the user's build gives the expression; its check
    refuses a bad param with the user's message; two alike are equal."""
    double_mean = sq.agg.Aggregate("double_mean", build=lambda x: 2 * F("avg", x))
    assert str(double_mean(duckdb.col("a"))) == '(2 * avg("a"))'
    checked = sq.agg.Aggregate(
        "scaled", _scaled, defaults={"p": 1.0}, checks={"p": _positive}
    )
    with pytest.raises(ValueError, match=r"^scaled needs p above 0, not -1$"):
        checked(p=-1)
    again = sq.agg.Aggregate("double_mean", build=lambda x: 2 * F("avg", x))
    assert double_mean == again
    assert hash(double_mean) == hash(again)


def test_a_user_aggregate_is_an_aggregate():
    """It is an `sq.agg.Aggregate`, with its name, params and numeric_only."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1}, numeric_only=False)
    assert isinstance(mine, sq.agg.Aggregate)
    assert mine.name == "mine"
    assert mine.params == {}
    assert mine.numeric_only is False
    assert sq.agg.Aggregate("mine", _scaled).numeric_only is True


def test_its_params_reach_the_build_as_given():
    """A param no check takes reaches the build as given; the defaults fill
    the rest."""
    seen = []

    def build(x, p, k):
        seen.append((p, k))
        return F("avg", x)

    mine = sq.agg.Aggregate("mine", build, defaults={"p": 1, "k": "a"})
    marker = object()
    mine(A, p=marker)
    mine(p=2)(A)
    assert seen[0][0] is marker
    assert seen[0][1] == "a"
    assert seen[1] == (2, "a")
    assert type(seen[1][0]) is int


def test_its_repr_is_the_name_and_the_params_set_sorted():
    """It prints as the old `repr`: params sorted, each by its own repr, a
    param given its default left out."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1, "b": None})
    assert repr(mine) == "sq.agg.mine"
    assert repr(mine(p=2, b="x")) == "sq.agg.mine(b='x', p=2)"
    assert repr(mine(p=np.float64(0.5))) == "sq.agg.mine(p=np.float64(0.5))"
    assert repr(mine(p=1)) == "sq.agg.mine"
    assert repr(mine(p=2)(p=1)) == "sq.agg.mine"


class _LoneSurrogate:
    """A value whose repr holds a lone surrogate, which UTF-8 cannot hold."""

    def __repr__(self) -> str:
        return "\ud800"


def test_its_repr_shows_a_lone_surrogate_escaped():
    """A repr never raises: a param whose repr holds a lone surrogate prints
    it as Python does (backslashreplace)."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1})
    assert repr(mine(p=_LoneSurrogate())) == "sq.agg.mine(p=\\ud800)"


def test_its_params_given_at_construction_are_kept_as_given():
    """`params=` is kept as given: neither checked nor dropped, as the old."""
    mine = sq.agg.Aggregate(
        "mine",
        _scaled,
        defaults={"p": 1},
        params={"p": 1, "z": [1]},
        checks={"p": _positive},
    )
    assert repr(mine) == "sq.agg.mine(p=1, z=[1])"
    assert mine.params == {"p": 1, "z": [1]}


def test_its_own_check_normalises_a_param():
    """The user's check returns the value kept, and runs on each param given."""
    mine = sq.agg.Aggregate(
        "scaled", _scaled, defaults={"p": 1.0}, checks={"p": _positive}
    )
    assert mine(p=2).params == {"p": 2.0}
    assert repr(mine(p=2)) == "sq.agg.scaled(p=2.0)"
    assert str(mine(A, p=2)) == str(_scaled(A, 2.0))


def test_its_param_named_q_is_checked_as_the_built_ins():
    """A param named q, method or approx gets the built-ins' check, unless the
    user gives one, as the old `{**_CHECKS, **checks}`."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"q": 0.5})
    with pytest.raises(SqlearnError) as refused:
        mine(q=2)
    assert str(refused.value) == (
        "sq.agg.mine got q=2, which is not a number between 0 and 1. Why: q is the "
        "share of the values at or below the quantile. Fix: give q as a number such "
        "as sq.agg.mine(q=0.9)."
    )
    assert repr(mine(q=1)) == "sq.agg.mine(q=1.0)"
    own = sq.agg.Aggregate("own", _scaled, defaults={"q": 0.5}, checks={"q": _positive})
    assert repr(own(q=2)) == "sq.agg.own(q=2.0)"


def test_an_unknown_param_is_refused_in_the_old_words():
    """A param it does not take is refused, as the built-ins' are."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1, "b": 2})
    with pytest.raises(SqlearnError) as refused:
        mine(z=1, c=2)
    assert str(refused.value) == (
        "sq.agg.mine got the param 'c', which it does not take. Why: the params it "
        "takes are: 'b', 'p'. Fix: remove 'c'."
    )
    with pytest.raises(SqlearnError, match=r"takes are: none\. Fix: remove 'z'\.$"):
        sq.agg.Aggregate("bare", _scaled)(z=1)


def test_a_value_where_the_column_goes_is_refused_in_the_old_words():
    """No expression where the column goes: the old refusal."""
    mine = sq.agg.Aggregate("mine", lambda x: F("avg", x))
    with pytest.raises(SqlearnError) as refused:
        mine("a")  # ty: ignore[no-matching-overload]
    assert str(refused.value) == (
        "sq.agg.mine got 'a' where a column expression goes. Why: the column comes "
        "first and every param by keyword. Fix: give params by keyword, such as "
        "sq.agg.mine(q=0.9), or a column, such as sq.agg.mine(x)."
    )


def test_a_build_returning_no_expression_is_refused():
    """The user's build must return an expression; anything else is the user's
    mistake, named."""
    mine = sq.agg.Aggregate("mine", lambda x: "avg(a)")
    with pytest.raises(SqlearnError) as refused:
        mine(A)
    assert str(refused.value) == (
        "sq.agg.mine's build returned 'avg(a)', which is not a column expression. "
        "Why: an aggregate's build returns the expression a step learns, a "
        "duckdb.Expression. Fix: return one from build, such as "
        'duckdb.FunctionExpression("avg", x).'
    )


def test_what_the_users_code_raises_passes_as_it_is():
    """A build or check raising: its own exception, unchanged."""

    def broken(x):
        raise KeyError("mine")

    with pytest.raises(KeyError, match="mine"):
        sq.agg.Aggregate("mine", broken)(A)
    with pytest.raises(TypeError):
        sq.agg.Aggregate("mine", 3)(A)


def test_aggregates_of_one_name_and_params_are_equal():
    """Equal by name and params alone, as the old: the build is not compared;
    equal values hash alike, whatever their type."""
    one = sq.agg.Aggregate("mine", _scaled, defaults={"p": None})
    other = sq.agg.Aggregate("mine", lambda x, p: F("avg", x), defaults={"p": 5})
    assert one == other
    assert one(p=2) == other(p=2.0)
    assert hash(one(p=2)) == hash(other(p=2.0))
    assert one(p=True) == other(p=1.0)
    assert hash(one(p=True)) == hash(other(p=1.0))
    assert one(p="a") == other(p="a")
    assert hash(one(p="a")) == hash(other(p="a"))
    assert one(p=(1, 2)) == other(p=(1.0, 2.0))
    assert hash(one(p=(1, 2))) == hash(other(p=(1.0, 2.0)))
    assert one(p=2) != one(p=3)
    assert one != sq.agg.Aggregate("yours", _scaled, defaults={"p": None})
    assert one != "mine"


@pytest.mark.parametrize(
    ("value", "plain"),
    [
        (np.float32(0.5), 0.5),
        (np.float64(0.25), 0.25),
        (np.int64(2), 2),
        (np.int64(2), 2.0),
        (np.True_, True),
        (np.True_, 1.0),
        (Fraction(1, 2), 0.5),
        (Decimal("0.5"), 0.5),
        (complex(2, 0), 2.0),
        ((np.float32(0.5), np.int64(3)), (0.5, 3)),
        ((Fraction(1, 4), Decimal(1)), (0.25, 1.0)),
    ],
)
def test_equal_params_hash_alike_whatever_their_type(value, plain):
    """A param equal to a plain one, whatever its type, makes an equal
    aggregate that hashes alike, as the old hashed with Python's hash."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": None})
    assert mine(p=value) == mine(p=plain)
    assert hash(mine(p=value)) == hash(mine(p=plain))


@pytest.mark.parametrize(
    ("value", "plain"),
    [
        (np.float64(0.1), 0.2),
        (Decimal("0.1"), 0.1),
        (Fraction(1, 3), 1 / 3),
        (complex(2, 1), 2.0),
        ((Decimal("0.1"), 1), (0.1, 1)),
    ],
)
def test_unequal_params_stay_unequal(value, plain):
    """A value Python finds unequal to a plain one stays unequal."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": None})
    assert mine(p=value) != mine(p=plain)


def test_an_unhashable_number_keeps_the_aggregate_unhashable():
    """An array, a number of sorts, is unhashable, as the old tuple was."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": None})
    with pytest.raises(TypeError, match="unhashable"):
        hash(mine(p=np.array([0.5])))


def test_a_user_quantile_equals_the_built_in_one():
    """A user's aggregate of a built-in's name and params equals it, as the
    old compared name and params only."""
    mine = sq.agg.Aggregate(
        "quantile", _scaled, defaults={"q": None, "method": "linear"}
    )
    assert mine(q=0.9) == sq.agg.quantile(q=0.9)
    assert hash(mine(q=0.9)) == hash(sq.agg.quantile(q=0.9))


def test_an_unhashable_param_makes_the_aggregate_unhashable():
    """A list as a param: equal still, unhashable as the old tuple was."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1})
    assert mine(p=[1]) == mine(p=[1])
    with pytest.raises(TypeError, match="unhashable"):
        hash(mine(p=[1]))


def test_its_docstring_is_the_one_given_or_the_class_one():
    """No doc: the class docstring, as the old; a doc given is kept, and
    aggregates made from it keep it."""
    double = sq.agg.Aggregate("double", lambda x: x * sq.fn.const(2))
    assert repr(double) == "sq.agg.double"
    assert str(double(A)) == '("a" * 2)'
    assert double.__doc__ == sq.agg.Aggregate.__doc__
    documented = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1}, doc="Mine.")
    assert documented.__doc__ == "Mine."
    assert documented(p=2).__doc__ == "Mine."


def test_the_class_and_its_aggregates_keep_the_old_signatures():
    """The constructor's signature is the old one; an aggregate's, its call's."""

    def old(
        name: str,
        build: Callable[..., Expression],
        *,
        defaults: Mapping[str, object] | None = None,
        numeric_only: bool = True,
        params: Mapping[str, object] | None = None,
        checks: Mapping[str, Callable[[str, object], object]] | None = None,
        doc: str | None = None,
    ) -> None: ...

    assert inspect.signature(sq.agg.Aggregate) == inspect.signature(old)
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1})
    assert inspect.signature(mine) == inspect.signature(sq.agg.mean)
    assert inspect.signature(mine(p=2)) == inspect.signature(sq.agg.mean)
    with pytest.raises(TypeError):
        sq.agg.Aggregate("mine", _scaled, {"p": 1})  # ty: ignore[too-many-positional-arguments]


def test_it_pickles_by_name_and_params_as_the_old():
    """As the old: pickled by name and params, so only a built-in's name comes
    back; a name of the user's own is unknown when loaded."""
    mine = sq.agg.Aggregate("mine", _scaled, defaults={"p": 1})
    with pytest.raises(KeyError, match="mine"):
        pickle.loads(pickle.dumps(mine))
    with pytest.raises(KeyError, match="mine"):
        copy.deepcopy(mine)


def test_an_aggregate_whose_build_holds_it_is_collected():
    """A build closing over its own aggregate makes a cycle the collector
    frees: none outlives it."""
    gc.collect()
    before = engine._live_aggregates()

    def make():
        holder = {}

        def build(x):
            return holder["self"].name and F("avg", x)

        holder["self"] = sq.agg.Aggregate("cyclic", build)
        holder["self"](A)

    for _ in range(50):
        make()
    gc.collect()
    assert engine._live_aggregates() == before


def test_an_aggregate_dropped_without_the_gil_frees_its_params():
    """A user's aggregate dropped on a thread that does not hold the GIL (as
    a step's learned aggregates may be, after a query run without it) takes
    the GIL to free its params: the last reference to a param goes, and its
    finaliser runs, with no crash."""
    freed = []

    class Tracked:
        """A param whose finaliser records that it ran."""

        def __del__(self) -> None:
            freed.append(True)

    engine._drop_without_gil(Tracked)
    assert freed == [True]
