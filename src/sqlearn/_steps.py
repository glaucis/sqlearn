"""A step: what it learns from data, and how it applies what it learned.

The rules are the engine's (``engine/src/step``, ``engine/src/compose``,
bound in ``engine/src/bindings/steps.cpp``); this module hands each call to
them. Only what Python alone holds stays here: the class a user subclasses.
"""

from collections.abc import Callable, Mapping, Sequence

import duckdb

from sqlearn._native import (
    Learned,
    Selector,
    step_apply,
    step_class,
    step_learn,
    step_learned,
    step_repr,
)

__all__ = ["Learned", "Step"]


class Step:
    """A step: learn values from data, then apply them to data.

    A step of your own says, for one column, what to learn (``to_learn``)
    and how to apply it (``to_apply``); sqlearn builds one SQL query from
    them, run inside DuckDB. Subclass it, or pass the two as callables.

    Parameters
    ----------
    cols : Selector or str or sequence of str, optional
        The columns the step works on; None means every column reaching it.
    to_learn : callable, optional
        ``to_learn(x)`` returning a mapping of learned name to an aggregate
        over the column `x`; it replaces the method for this step. A step
        with none learns nothing, and applies without ``learn``.
    to_apply : callable, optional
        ``to_apply(x, learned)``, or ``to_apply(x)`` when it reads nothing
        learned, returning one expression (it replaces the column), a
        mapping ``{label: expression}`` (new columns ``<column>_<label>``,
        ``""`` the column itself), or ``(label, expression)`` pairs; it
        replaces the method for this step.
    keep : bool, default False
        Keep each column the step reads under its own name and add the
        output beside it, named ``<column>_<suffix>``; the suffix defaults to
        the step's name, ``default_name()`` (ADR 0035): ``age_step`` for a
        plain step. A name the data already has is numbered: ``_2``, ``_3``.
    suffix : str, optional
        The suffix of the output `keep` adds; refused without `keep`, which
        it names.

    Examples
    --------
    >>> import numpy as np
    >>> import sqlearn as sq
    >>> class Clip(sq.Step):
    ...     def to_learn(self, x):
    ...         return {"low": sq.agg.min(x), "high": sq.agg.max(x)}
    ...
    ...     def to_apply(self, x, learned):
    ...         return sq.fn.least(sq.fn.greatest(x, learned.low), learned.high)
    >>> clip = Clip(["age"]).learn({"age": np.array([1, 50, 100])})
    >>> clip.learned.high
    {'age': 100}
    >>> clip.apply({"age": np.array([-5, 500])}).fetchall()
    [(1,), (100,)]

    A step that learns nothing applies straight away:

    >>> upper = sq.Step(to_apply=lambda x: sq.fn.upper(x))
    >>> upper.apply({"name": np.array(["a"])}).fetchall()
    [('A',)]
    """

    def __init__(
        self,
        cols: Selector | str | Sequence[str] | None = None,
        *,
        to_learn: Callable[[duckdb.Expression], Mapping[str, duckdb.Expression]]
        | None = None,
        to_apply: Callable[..., object] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> None:
        self.cols = cols
        if to_learn is not None:
            self.to_learn = to_learn
        if to_apply is not None:
            # On the instance, in place of the method, as a setting.
            vars(self)["to_apply"] = to_apply
        self.keep = keep
        self.suffix = suffix

    def __init_subclass__(cls, **kwargs: object) -> None:
        """Refuse a step defining ``learn`` or ``apply``, sqlearn's own actions.

        Parameters
        ----------
        **kwargs : object
            The class's keywords, passed on to ``object``.

        Raises
        ------
        StepError
            When the class defines either, naming the method to define instead.
        """
        super().__init_subclass__(**kwargs)
        step_class(cls.__name__, list(vars(cls)))

    def to_apply(self, x: duckdb.Expression, learned: Learned) -> object:
        """Say how to apply the step to one column; the default keeps it.

        Parameters
        ----------
        x : duckdb.Expression
            The column.
        learned : Learned
            The column's learned values, each an expression.

        Returns
        -------
        duckdb.Expression or mapping or sequence of pairs
            The column itself.

        Examples
        --------
        >>> import duckdb
        >>> import sqlearn as sq
        >>> str(sq.Step().to_apply(duckdb.ColumnExpression("a"), None))
        '"a"'
        """
        return x

    def default_name(self) -> str:
        """Return the step's name: "step", unless a subclass names itself.

        The name labels the output ``keep`` adds (``age_step``) and names the
        step in its errors. Override it to name a step of your own.

        Returns
        -------
        str
            The name.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.Step().default_name()
        'step'
        """
        return "step"

    def learn(self, data: object) -> "Step":
        """Learn the step's values from data, in one query.

        Learning again replaces what was learned.

        Parameters
        ----------
        data : object
            Any input sqlearn reads: a DuckDB relation, a data frame, a table
            name, a file path.

        Returns
        -------
        Step
            The step itself, so calls chain.

        Examples
        --------
        >>> import numpy as np
        >>> import sqlearn as sq
        >>> step = sq.Step(to_learn=lambda x: {"top": sq.agg.max(x)})
        >>> step.learn({"a": np.array([3])}) is step
        True
        """
        step_learn(self, data)
        return self

    def apply(self, data: object, out: object = None) -> object:
        """Apply what the step learned to data.

        Columns the step does not touch pass through, in their order.

        Parameters
        ----------
        data : object
            Any input sqlearn reads.
        out : {"pandas", "polars", "numpy", "arrow"} or Output or None
            The form the result is handed back in: None takes the session's
            default (``sq.set_config(out=...)``), itself DuckDB's lazy
            relation unless set; a name converts it by DuckDB's own
            conversion (``"numpy"`` is a dict of column name to array); an
            output such as ``sq.out.parquet(path)`` has DuckDB write the
            file.

        Returns
        -------
        object
            The lazy relation, the learned values written in; its conversion;
            or the path of the file written.

        Raises
        ------
        StepError
            When the step learns and has not learned yet, or the data lacks
            a column it learned on.
        SqlearnError
            When `out` is no output kind, or names a library not installed.

        Examples
        --------
        >>> import numpy as np
        >>> import sqlearn as sq
        >>> step = sq.Step(to_apply=lambda x: x + 1)
        >>> step.apply({"a": np.array([1])}).fetchall()
        [(2,)]
        """
        return step_apply(self, data, out)

    @property
    def learned(self) -> Learned:
        """What the step learned; empty for a step that learns nothing.

        Returns
        -------
        Learned
            The values learned, read by name (``learned.<name>``) or by
            column (``learned["<column>"]``).

        Raises
        ------
        StepError
            When the step learns and has not learned yet.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.Step().learned
        step learns nothing.
        """
        return step_learned(self)

    def after_learn(self, learned: Learned) -> None:
        """Be told what the step learned, once after ``learn``; does nothing.

        Override it to check the values, raising to refuse them.

        Parameters
        ----------
        learned : Learned
            What the step learned.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.Step().after_learn(sq.Step().learned) is None
        True
        """

    def __repr__(self) -> str:
        """Return the step's settings, and what it learned once it has."""
        return step_repr(self)
