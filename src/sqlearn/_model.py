"""Models from other libraries: the wrapper the user makes.

sqlearn prepares the data in DuckDB and hands it to a model the user brings
(ADR 0017): any object with scikit-learn's ``fit`` and ``predict``. The rules
are the engine's (``engine/src/feed/model.cpp``, bound in
``engine/src/bindings/models.cpp``); this module holds the class alone.
"""

from dataclasses import dataclass
from typing import Any

from sqlearn._native import model_check, model_repr

__all__ = ["Model"]


@dataclass(frozen=True, init=False, eq=False, repr=False)
class Model:
    """A model from another library, with sqlearn's settings for it.

    Any object with scikit-learn's ``fit`` and ``predict`` is a model. Wrap
    it to choose the form its data is handed to it in (ADR 0041):

    ============  ========================  ==================  ===============
    ``feed=``     ``fit(X, y)`` gets        text columns        needs
    ============  ========================  ==================  ===============
    ``"numpy"``   a 2-D float64 array       refused             numpy
    ``"pandas"``  a ``DataFrame`` and a     ``category`` dtype  pandas
                  ``Series``
    ``"polars"``  a ``DataFrame`` and a     ``Enum``            polars, pyarrow
                  ``Series``
    ``"arrow"``   a ``pyarrow.Table`` and   dictionary-encoded  pyarrow
                  a ``ChunkedArray``
    ``"stream"``  batches as numpy,         refused             numpy
                  through ``partial_fit``
    ============  ========================  ==================  ===============

    sqlearn installs none of these packages: install the ones the form your
    model reads needs. Each is imported only when it is used.

    The target goes over in the same form as the features. A NULL stays
    missing (NaN or null), never a category of its own. Predictions are
    asked for in the same form, one batch at a time; a text column's
    categories are those of the training rows, sorted, with values new at
    predict after them, so each value keeps its code.

    Parameters
    ----------
    estimator : object
        The model: an object with ``fit(X, y)`` and ``predict(X)``, made
        from its class. It is kept as given, neither copied nor changed.
    feed : {"numpy", "pandas", "polars", "arrow", "stream"}, default "numpy"
        The form the prepared data is handed over in, as in the table above.
    rows : int, optional
        With ``feed="stream"`` only: the rows in each batch. The stream
        calls ``partial_fit(X, y)`` once per batch, the first call with
        ``classes=`` (the sorted distinct targets) when it takes them.
    megabytes : int, optional
        With ``feed="stream"`` only: about how large each batch is; about
        100 MB when neither this nor `rows` is given.
    epochs : int, default 1
        With ``feed="stream"`` only: how many times the rows are streamed.
    shuffle : bool, default True
        With ``feed="stream"`` only: whether each epoch streams the rows in
        a new order.
    seed : int, default 0
        With ``feed="stream"`` only: the seed of that order, an int of
        64 bits, negative or not.

    Attributes
    ----------
    estimator : object
        The model, as given.
    feed : str
        The form of the hand-over.
    rows, megabytes, epochs, shuffle, seed
        The stream's settings, as given.

    Raises
    ------
    SqlearnError
        If the estimator lacks ``fit`` or ``predict``, is a class or is a
        `Model` already, `feed` is not a form, a setting of the stream is
        given with another feed, `rows` and `megabytes` are both given,
        `rows`, `megabytes` or `epochs` is not a positive int of 64 bits,
        `shuffle` is not a bool, or `seed` is not an int of 64 bits.

    Notes
    -----
    The attributes are read-only: make another `Model` to change one.

    Examples
    --------
    >>> import sqlearn as sq
    >>> class Zero:
    ...     def fit(self, X, y):
    ...         return self
    ...
    ...     def predict(self, X):
    ...         return [0] * len(X)
    ...
    ...     def __repr__(self):
    ...         return "Zero()"
    >>> sq.Model(Zero())
    Model(Zero())
    >>> sq.Model(Zero(), feed="stream", rows=500)
    Model(Zero(), feed='stream', rows=500)
    """

    estimator: Any
    feed: str
    rows: int | None
    megabytes: int | None
    epochs: int
    shuffle: bool
    seed: int

    def __init__(
        self,
        estimator: object,
        feed: str = "numpy",
        *,
        rows: int | None = None,
        megabytes: int | None = None,
        epochs: int = 1,
        shuffle: bool = True,
        seed: int = 0,
    ) -> None:
        model_check(estimator, feed, rows, megabytes, epochs, shuffle, seed)
        # Past the frozen class's refusal, once, when all is checked.
        vars(self).update(
            estimator=estimator,
            feed=feed,
            rows=rows,
            megabytes=megabytes,
            epochs=epochs,
            shuffle=shuffle,
            seed=seed,
        )

    def __repr__(self) -> str:
        """Return the estimator's own repr and what differs from the defaults."""
        return model_repr(self)
