"""The aggregates: what a step learns from a column, each by one name.

An aggregate is a value a step takes (``sq.impute("age", value=sq.agg.median)``)
and, given a column, the expression a step learns
(``{"m": sq.agg.median(x)}``). Missing values (NULL, and NaN in a float
column) are left out of every one. The exact quantiles, the mode, the
standard deviation and the variance are markers the compositor computes in
stages of its own.

The catalogue, the params' checks, the expressions, ``repr``, equality and
hashing are the engine's (``engine/src/agg``, ``engine/src/expr``, bound in
``engine/src/bindings/agg.cpp``); this module gives each its name and
docstring.
"""

import inspect
from collections.abc import Callable, Mapping

from duckdb import Expression

from sqlearn._native import (
    Aggregate,
    agg_builtin,
    agg_lookup,
    agg_methods,
    agg_present,
    publish_as,
)

# Public signatures name the type as `sqlearn.agg.Aggregate`, where it is
# exported.
publish_as(Aggregate, "sqlearn.agg")

__all__ = [
    "Aggregate",
    "approx_quantile",
    "count",
    "distinct",
    "iqr",
    "lookup",
    "max",
    "maxabs",
    "mean",
    "median",
    "min",
    "mode",
    "present",
    "quantile",
    "range",
    "std",
    "var",
]

METHODS: tuple[str, ...] = agg_methods()
"""The quantile methods built, by numpy's names."""


def present(x: Expression) -> Expression:
    """Return `x` as DOUBLE, or NULL where it is missing (NULL or NaN).

    Aggregates skip NULL, so wrapping a column in this makes an aggregate run
    over the non-missing values only. Every aggregate taking numbers does so.

    Parameters
    ----------
    x : duckdb.Expression
        The column.

    Returns
    -------
    duckdb.Expression
        ``CASE WHEN is_missing(x) THEN NULL ELSE x::DOUBLE END``.

    Examples
    --------
    >>> import duckdb
    >>> from sqlearn.agg.aggregates import present
    >>> rel = duckdb.sql("SELECT * FROM (VALUES (1), (NULL)) t(a)")
    >>> rel.select(present(duckdb.ColumnExpression("a"))).fetchall()
    [(1.0,), (None,)]
    """
    return agg_present(x)


_SIGNATURE = inspect.Signature(
    [
        inspect.Parameter(
            "x",
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            default=None,
            annotation=object,
        ),
        inspect.Parameter("params", inspect.Parameter.VAR_KEYWORD, annotation=object),
    ],
    return_annotation="Expression | Aggregate",
)
"""What `inspect.signature` gives for an aggregate: the old ``__call__``'s,
which the engine's overloads hide."""


def _constructor(
    name: str,
    build: Callable[..., Expression],
    *,
    defaults: Mapping[str, object] | None = None,
    numeric_only: bool = True,
    params: Mapping[str, object] | None = None,
    checks: Mapping[str, Callable[[str, object], object]] | None = None,
    doc: str | None = None,
) -> None:
    """Stand for the old ``Aggregate.__init__``, whose signature the engine's hides."""


Aggregate.__signature__ = inspect.signature(_constructor)


def _built_in(name: str, doc: str) -> Aggregate:
    """Return the engine's aggregate `name`, documented by `doc`.

    Its signature is the old one; an aggregate made from it keeps both.
    """
    aggregate = agg_builtin(name)
    aggregate.__doc__ = doc
    aggregate.__signature__ = _SIGNATURE
    return aggregate


def _rebuild(name: str, params: dict[str, object]) -> Aggregate:
    """Return the aggregate `name` with `params` set (unpickling)."""
    return _BY_NAME[name](None, **params)


mean = _built_in(
    "mean",
    """The mean, summed with compensation (DuckDB's ``favg``, ADR 0033).

    It lands on the double nearest the exact mean where the plain ``avg``
    drifted by 119 ULPs (``validation/``). DOUBLE; as DuckDB 2.0's ``favg``
    answers, ±infinity when the sum overflows or the data holds infinities of
    one sign, and NaN when it holds both.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> sq.agg.mean
    sq.agg.mean
    >>> str(sq.agg.mean(duckdb.ColumnExpression("a"))).startswith("favg(")
    True
    """,
)

median = _built_in(
    "median",
    """The median: exact by sorting by default (ADR 0032), or approximate.

    ``quantile(q=0.5)``: the middle value, or halfway between the two middle
    ones, as DOUBLE. It may sit anywhere in a learned expression. The sort
    learns several times past memory; the reach is measured in
    ``docs/benchmarks/median-reach.md``.

    Param ``approx``, default False. ``approx=True`` is DuckDB's
    ``approx_quantile(x, 0.5)``: constant memory, close but not equal to the
    exact median (and so to scikit-learn's). On 100,000 normal values it sits
    within 0.01 standard deviations of numpy's median
    (``validation/``). sqlearn never switches to it by itself (ADR 0046).

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> sq.agg.median
    sq.agg.median
    >>> sq.agg.median(approx=True)
    sq.agg.median(approx=True)
    >>> str(sq.agg.median(duckdb.ColumnExpression("a"))).startswith(
    ...     "__sqlearn_quantile("
    ... )
    True
    """,
)

quantile = _built_in(
    "quantile",
    """The exact quantile `q`, by sorting; it learns several times beyond memory.

    The reach is measured in ``docs/benchmarks/median-reach.md``.

    Params: ``q``, between 0 and 1; ``method``, numpy's name of how a
    quantile between two values is found: ``"linear"`` (numpy's default) or
    ``"averaged_inverted_cdf"`` (scikit-learn's ``KBinsDiscretizer``). Every
    quantile of a learn stage shares one sort. DOUBLE.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> sq.agg.quantile(q=0.9)
    sq.agg.quantile(q=0.9)
    >>> expr = sq.agg.quantile(duckdb.ColumnExpression("a"), q=0.9)
    >>> str(expr).endswith("0.9::DOUBLE, 'linear')")
    True
    """,
)

approx_quantile = _built_in(
    "approx_quantile",
    """DuckDB's approximate quantile `q`: never chosen for the user.

    Its error against the exact quantile is measured in ``validation/``; it
    has no bound. ``approx_quantile(q=0.5)`` is the approximate median.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.agg.approx_quantile(duckdb.ColumnExpression("a"), q=0.5)).startswith(
    ...     "approx_quantile("
    ... )
    True
    """,
)

iqr = _built_in(
    "iqr",
    """The spread between two exact quantiles: ``quantile(q[1]) - quantile(q[0])``.

    ``q`` defaults to ``(0.25, 0.75)``, the interquartile range, as
    scikit-learn's ``RobustScaler`` has its ``quantile_range``; both use the
    linear method.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.agg.iqr(q=(0.1, 0.9))
    sq.agg.iqr(q=(0.1, 0.9))
    """,
)

mode = _built_in(
    "mode",
    """The most frequent value; a tie goes to the smallest, as scikit-learn.

    The smallest in the column's own order: for an ENUM, its declared order.
    Counted with a ``GROUP BY``, which spills to disk. Any type; the result
    keeps the column's type.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.agg.mode(duckdb.ColumnExpression("a"))).startswith("__sqlearn_mode(")
    True
    """,
)

min = _built_in(
    "min",
    """The smallest value. Any type; the result keeps the column's type.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.agg.min.numeric_only
    False
    """,
)

max = _built_in(
    "max",
    """The largest value. Any type; the result keeps the column's type.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.agg.max.numeric_only
    False
    """,
)

range = _built_in(
    "range",
    """The largest value less the smallest, as DOUBLE (MinMaxScaler's spread).

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.agg.range
    sq.agg.range
    """,
)

maxabs = _built_in(
    "maxabs",
    """The largest absolute value, as DOUBLE (MaxAbsScaler's spread).

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.agg.maxabs
    sq.agg.maxabs
    """,
)

std = _built_in(
    "std",
    """The population standard deviation (``ddof=0``), in two compensated passes.

    As StandardScaler's: the mean with ``favg`` (as `mean`), then
    ``sqrt(favg((x - mean) ^ 2))``, each pass a stage of its own (issue #28).
    It lands within 1 ULP of the exact value where DuckDB's one-pass
    ``stddev_pop`` drifted 12 (``validation/``). Exactly 0 when every value
    is the same. It may sit anywhere in a learned expression.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.agg.std(duckdb.ColumnExpression("a"))).startswith("__sqlearn_std(")
    True
    """,
)

var = _built_in(
    "var",
    """The population variance (``ddof=0``), in two compensated passes.

    The same passes as `std`, without the root (issue #42): ``favg((x - mean)
    ^ 2)``. It lands within 1 ULP of the exact value where DuckDB's one-pass
    ``var_pop`` drifted 20 (``validation/``). Exactly 0 when every value is
    the same. It may sit anywhere in a learned expression.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.agg.var(duckdb.ColumnExpression("a"))).startswith("__sqlearn_var(")
    True
    """,
)

count = _built_in(
    "count",
    """The number of present values (neither NULL nor NaN). Any type.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> rel = duckdb.sql("SELECT * FROM (VALUES ('a'), (NULL)) t(c)")
    >>> rel.aggregate([sq.agg.count(duckdb.ColumnExpression("c"))]).fetchall()
    [(1,)]
    """,
)

distinct = _built_in(
    "distinct",
    """The sorted distinct values, without NULL and NaN; an empty list for none.

    Counted in a hash table (``histogram``), so the memory grows with the
    number of distinct values, not of rows: the encoders' categories.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> rel = duckdb.sql("SELECT * FROM (VALUES ('b'), ('a'), (NULL)) t(c)")
    >>> rel.aggregate([sq.agg.distinct(duckdb.ColumnExpression("c"))]).fetchall()
    [(['a', 'b'],)]
    """,
)

_BY_NAME: dict[str, Aggregate] = {
    a.name: a
    for a in (
        mean,
        median,
        quantile,
        approx_quantile,
        iqr,
        mode,
        min,
        max,
        range,
        maxabs,
        std,
        var,
        count,
        distinct,
    )
}


def lookup(name: str) -> Aggregate | None:
    """Return the aggregate a string names, or None when it names none.

    Parameters
    ----------
    name : str
        A name such as ``"median"``.

    Returns
    -------
    Aggregate or None
        The aggregate (``"median"`` is ``sq.agg.median``); None for any other
        string, which a step reads as a constant.

    Examples
    --------
    >>> from sqlearn.agg.aggregates import lookup
    >>> lookup("median")
    sq.agg.median
    >>> lookup("Median") is None
    True
    """
    found = agg_lookup(name)
    return None if found is None else _BY_NAME[found]
