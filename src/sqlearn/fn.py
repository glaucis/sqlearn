"""Column functions: build expressions steps use, such as ``sq.fn.ln``."""

from duckdb import Expression

from sqlearn._native import (
    fn_abs,
    fn_coalesce,
    fn_const,
    fn_exp,
    fn_greatest,
    fn_is_missing,
    fn_least,
    fn_ln,
    fn_log10,
    fn_lower,
    fn_sqrt,
    fn_upper,
)

__all__ = [
    "abs",
    "coalesce",
    "const",
    "exp",
    "greatest",
    "is_missing",
    "least",
    "ln",
    "log10",
    "lower",
    "sqrt",
    "upper",
]


def ln(x: Expression | object) -> Expression:
    """Return the natural logarithm of `x`.

    Parameters
    ----------
    x : duckdb.Expression or object
        The column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``ln(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.ln(duckdb.ColumnExpression("a")))
    'ln("a")'
    """
    return fn_ln(x)


def log10(x: Expression | object) -> Expression:
    """Return the base-10 logarithm of `x`.

    Parameters
    ----------
    x : duckdb.Expression or object
        The column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``log10(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.log10(duckdb.ColumnExpression("a")))
    'log10("a")'
    """
    return fn_log10(x)


def exp(x: Expression | object) -> Expression:
    """Return e raised to `x`.

    Parameters
    ----------
    x : duckdb.Expression or object
        The column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``exp(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.exp(duckdb.ColumnExpression("a")))
    'exp("a")'
    """
    return fn_exp(x)


def sqrt(x: Expression | object) -> Expression:
    """Return the square root of `x`.

    Parameters
    ----------
    x : duckdb.Expression or object
        The column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``sqrt(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.sqrt(duckdb.ColumnExpression("a")))
    'sqrt("a")'
    """
    return fn_sqrt(x)


def abs(x: Expression | object) -> Expression:
    """Return the absolute value of `x`.

    Parameters
    ----------
    x : duckdb.Expression or object
        The column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``abs(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.abs(duckdb.ColumnExpression("a")))
    'abs("a")'
    """
    return fn_abs(x)


def least(*xs: Expression | object) -> Expression:
    """Return the smallest of the values in each row.

    Parameters
    ----------
    *xs : duckdb.Expression or object
        The columns, expressions or plain values to compare.

    Returns
    -------
    duckdb.Expression
        ``least(x, ...)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.least(duckdb.ColumnExpression("a"), 10))
    'least("a", 10)'
    """
    return fn_least(*xs)


def greatest(*xs: Expression | object) -> Expression:
    """Return the largest of the values in each row.

    Parameters
    ----------
    *xs : duckdb.Expression or object
        The columns, expressions or plain values to compare.

    Returns
    -------
    duckdb.Expression
        ``greatest(x, ...)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.greatest(duckdb.ColumnExpression("a"), 0))
    'greatest("a", 0)'
    """
    return fn_greatest(*xs)


def lower(x: Expression | object) -> Expression:
    """Return `x` in lower case.

    Parameters
    ----------
    x : duckdb.Expression or object
        The text column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``lower(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.lower(duckdb.ColumnExpression("city")))
    'lower("city")'
    """
    return fn_lower(x)


def upper(x: Expression | object) -> Expression:
    """Return `x` in upper case.

    Parameters
    ----------
    x : duckdb.Expression or object
        The text column or expression (a plain value becomes a constant).

    Returns
    -------
    duckdb.Expression
        ``upper(x)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.upper(duckdb.ColumnExpression("city")))
    'upper("city")'
    """
    return fn_upper(x)


def coalesce(*xs: Expression | object) -> Expression:
    """Return the first value in each row that is not NULL.

    Parameters
    ----------
    *xs : duckdb.Expression or object
        The columns, expressions or plain values, in order of preference.

    Returns
    -------
    duckdb.Expression
        ``COALESCE(x, ...)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.coalesce(duckdb.ColumnExpression("a"), 0))
    'COALESCE("a", 0)'
    """
    return fn_coalesce(*xs)


def is_missing(x: Expression) -> Expression:
    """Return whether `x` is NULL or NaN.

    Parameters
    ----------
    x : duckdb.Expression
        The column or expression to test.

    Returns
    -------
    duckdb.Expression
        ``x IS NULL OR isnan(x::DOUBLE)``.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> con = duckdb.connect()
    >>> rel = con.sql("SELECT * FROM (VALUES (1.0), (NULL)) t(a)")
    >>> rel.select(sq.fn.is_missing(duckdb.ColumnExpression("a"))).fetchall()
    [(False,), (True,)]
    """
    return fn_is_missing(x)


def const(v: object) -> Expression:
    """Return the constant `v` as an expression.

    Parameters
    ----------
    v : object
        The Python value.

    Returns
    -------
    duckdb.Expression
        The constant.

    Examples
    --------
    >>> import duckdb
    >>> import sqlearn as sq
    >>> str(sq.fn.const(3))
    '3'
    """
    return fn_const(v)
