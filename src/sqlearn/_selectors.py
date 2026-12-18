"""Column selectors: choose columns by name or by kind, and combine choices.

`Selector` and `to_selector` are the engine's (``engine/src/select``, bound
in ``engine/src/bindings/selectors.cpp``); `cols` hands each call to them.
"""

from duckdb.sqltypes import DuckDBPyType

from sqlearn._native import (
    Selector,
    numeric_columns,
    publish_as,
    text_columns,
    to_selector,
)

__all__ = ["Schema", "Selector", "cols", "to_selector"]

# Public signatures name the type as `sqlearn.Selector`, where it is exported.
publish_as(Selector, "sqlearn")

Schema = list[tuple[str, DuckDBPyType]]
"""An ordered list of ``(name, type)`` pairs, as a relation reports them."""


class _ColsGroup:
    """Choose columns by name, or by kind with ``cols.numeric()``.

    Call it with names to choose those columns; its methods choose by kind.
    The result is a `Selector`, which combines with ``|``, ``&``, ``-`` and
    ``~``.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.cols("age", "income")
    cols('age', 'income')
    >>> sq.cols.numeric() - sq.cols("id")
    (numeric() - cols('id'))
    """

    def __call__(self, *names: str) -> Selector:
        """Choose columns by name.

        Parameters
        ----------
        *names : str
            The column names.

        Returns
        -------
        Selector
            A selector that chooses these columns when they exist.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.cols("age", "income")
        cols('age', 'income')
        """
        return to_selector(names)

    def numeric(self) -> Selector:
        """Choose every numeric column.

        Integers of any width (signed or unsigned), FLOAT, DOUBLE and DECIMAL
        of any precision count as numeric.

        Returns
        -------
        Selector
            The numeric-columns selector.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.cols.numeric()
        numeric()
        """
        return numeric_columns()

    def string(self) -> Selector:
        """Choose every text column: VARCHAR and ENUM.

        Returns
        -------
        Selector
            The text-columns selector.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.cols.string()
        string()
        """
        return text_columns()

    def __repr__(self) -> str:
        return "sq.cols"


cols = _ColsGroup()
"""The column chooser: ``sq.cols("a", "b")``, ``sq.cols.numeric()``."""
