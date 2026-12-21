"""Files a result is written to: ``out=sq.out.parquet(path)`` and its kin.

DuckDB writes each file itself (``COPY ... TO``), streaming, never through
Python's memory; ``apply`` hands back the path written.
"""

from os import PathLike

from sqlearn._native import Output, out_file, publish_as

__all__ = ["csv", "json", "parquet"]

# Public signatures name the type as `sqlearn.out.Output`, where it is found.
publish_as(Output, "sqlearn.out")


def parquet(path: str | PathLike[str]) -> Output:
    """Write the result to a Parquet file.

    Parameters
    ----------
    path : str or pathlib.Path
        The file to write.

    Returns
    -------
    Output
        The output, to pass as ``out=``.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.out.parquet("prepared.parquet").format
    'parquet'
    """
    return out_file(path, "parquet")


def csv(path: str | PathLike[str]) -> Output:
    """Write the result to a CSV file, with a header row.

    Parameters
    ----------
    path : str or pathlib.Path
        The file to write.

    Returns
    -------
    Output
        The output, to pass as ``out=``.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.out.csv("prepared.csv").format
    'csv'
    """
    return out_file(path, "csv")


def json(path: str | PathLike[str]) -> Output:
    """Write the result to a JSON file, one object per line.

    Parameters
    ----------
    path : str or pathlib.Path
        The file to write.

    Returns
    -------
    Output
        The output, to pass as ``out=``.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.out.json("prepared.json").format
    'json'
    """
    return out_file(path, "json")
