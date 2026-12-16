"""The global configuration: the output kind, the connection, the memory budget.

The engine keeps it, in the process's one session; each function here is one
call into it.
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb

from sqlearn._native import UNSET as _UNSET
from sqlearn._native import get_config as _get_config
from sqlearn._native import set_config as _set_config

__all__ = ["Config", "get_config", "set_config"]


@dataclass(frozen=True)
class Config:
    """The settings `set_config` changes.

    Attributes
    ----------
    out : str or Output or None
        The default output kind, or None for the library's default.
    connection : duckdb.DuckDBPyConnection or None
        The connection to compute in, or None for a shared in-memory one.
    memory : int or None
        The memory budget in bytes, or None for 80% of physical memory.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.get_config().out is None
    True
    """

    out: object | None = None
    connection: duckdb.DuckDBPyConnection | None = None
    memory: int | None = None


def set_config(
    *,
    out: object | None = _UNSET,
    connection: duckdb.DuckDBPyConnection | object | None = _UNSET,
    memory: int | str | object | None = _UNSET,
) -> None:
    """Set the global configuration; a field left out keeps its value.

    Parameters
    ----------
    out : str or Output, optional
        The default output kind; None restores the library's default.
    connection : duckdb.DuckDBPyConnection, optional
        The connection to compute in; None restores the shared in-memory one.
        sqlearn never changes a connection passed here, save one addition:
        the first stream read as an input (an Arrow reader or capsule, which
        can be read once, so is copied) or the first streamed prediction
        attaches ``__sqlearn_feed``, a private in-memory database that stays
        attached and holds those copies and the predictions. The
        connection's ``memory_limit`` counts as at most half
        the memory budget; when it is above half, a `SqlearnWarning` says
        so, once per process.
    memory : int or str, optional
        The memory budget the process shares between DuckDB and the data
        handed to a model: bytes, or a size DuckDB reads (``"8GB"``,
        ``"512MiB"``); None restores the default, 80% of physical memory.
        sqlearn's own connection is given half of it as DuckDB's
        ``memory_limit``; a fold that would not fit in the rest is refused
        before it is fetched, never swapped.

    Raises
    ------
    SqlearnError
        If `memory` is not a positive number of bytes nor a size.
    TypeError
        If `connection` is neither a DuckDB connection nor None.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.set_config(out="pandas")
    >>> sq.get_config().out
    'pandas'
    >>> sq.set_config(out=None)
    """
    _set_config(out, connection, memory)


def get_config() -> Config:
    """Return the current configuration.

    Returns
    -------
    Config
        The frozen configuration.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.get_config().connection is None
    True
    """
    return Config(*_get_config())
