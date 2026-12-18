"""A step: what it learns from data, and how it applies what it learned.

The rules are the engine's (``engine/src/step``, ``engine/src/compose``,
bound in ``engine/src/bindings/steps.cpp``); this module hands each call to
them. Only what Python alone holds stays here: the class a user subclasses,
and the classes and groups of the engine's own steps (``engine/src/steps``),
each naming its C++ step in ``_sqlearn_native``.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import cast

import duckdb

from sqlearn import agg
from sqlearn._group import Group, Unset, columns_arg, refuse_setting_beside_dict
from sqlearn._native import (
    Aggregate,
    Learned,
    Selector,
    impute_settings,
    scale_settings,
    step_apply,
    step_class,
    step_learn,
    step_learned,
    step_method,
    step_name,
    step_repr,
)

__all__ = [
    "EncodeGroup",
    "Impute",
    "ImputeGroup",
    "Learned",
    "OneHot",
    "Scale",
    "ScaleGroup",
    "Step",
    "encode",
    "impute",
    "scale",
]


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
        plain step. A name the data learned on already has is numbered:
        ``_2``, ``_3``; applied, the output keeps the name it learned, and
        data to apply holding a column of that name is refused.
    suffix : str, optional
        The suffix of the output `keep` adds; refused without `keep`, which
        it names, and refused empty, which names nothing.

    Notes
    -----
    A step is static when its output columns do not depend on what it
    learns, dynamic when they do (a one-hot encoder's columns are its
    categories). sqlearn finds out by itself: it calls ``to_apply`` once
    with placeholders for the learned values, and one expression back means
    static; outputs back, or any error (``if learned.low == 0`` cannot be
    answered before learning), means dynamic. The answer is remembered for
    the session by the step's class and settings; a step with a function
    among its settings, or whose ``__init__`` takes ``*args`` or
    ``**kwargs``, is asked again each time. Once learned, a dynamic
    step's ``to_apply`` is given its learned values as Python values, so
    ``if learned.low == 0`` works there; a static step's stay expressions,
    each of its exact type.

    A step's output is fixed when it learns: ``learn`` calls ``to_apply``
    once a column with the real learned values, besides the inspection's
    and learning's calls with placeholders, and keeps the expressions it
    returns, the same ones the steps after it learned on; ``apply`` builds
    from those alone, calling none of the step's methods. ``to_learn`` is
    called once a column for each learn, besides the inspection's calls the
    first time a class and its settings are met in a session: once on the
    first column, then once a column for the learned values' types. A step changed
    after ``learn`` (its settings, a global it reads) applies what it
    learned until it learns again.

    A step may say instead, as an attribute of its class or, when a setting
    decides it, of the instance: ``static = True`` or ``dynamic = True``
    (declaring both is refused); ``creates``, the type of the columns a
    dynamic step creates, a DuckDB type or its name (``"INTEGER"``);
    ``keeps_inputs = True`` when a dynamic step's outputs include each column
    it reads under its own name; ``copies_inputs = True`` when, with
    ``keep``, it also creates a copy of each column it reads, of that
    column's type. A declared step is trusted, and ``to_apply`` is not
    called to find out. For a step declared or planned dynamic,
    ``creates``, ``keeps_inputs`` (when set, ``True`` or ``False``) and
    ``copies_inputs`` are checked against the columns it makes once they are
    known and a later step reads them, before that step learns on them, the
    types compared as DuckDB reads them (``"INT"`` is ``"INTEGER"``); one
    they do not describe is refused, naming the step and the column. Left
    unset, ``keeps_inputs`` says nothing: a column written back is one of
    those it creates. A step that builds SQL text or column names from its
    learned values, or needs them as real values on some columns only,
    should declare ``dynamic = True``: the one call that finds out is made
    on the first column the step reads alone.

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
        """Refuse a step defining ``learn`` or ``apply``, or extending sqlearn's own.

        ``learn`` and ``apply`` are sqlearn's own actions; a step of sqlearn's
        own, such as ``sq.scale.standard``'s, learns and applies in the
        engine, which would never call a subclass's methods.

        Parameters
        ----------
        **kwargs : object
            The class's keywords, passed on to ``object``.

        Raises
        ------
        StepError
            When the class defines either, naming the method to define instead,
            or extends a step of sqlearn's own.
        """
        super().__init_subclass__(**kwargs)
        step_class(cls)

    def to_apply(self, x: duckdb.Expression, learned: Learned) -> object:
        """Say how to apply the step to one column; the default keeps it.

        Parameters
        ----------
        x : duckdb.Expression
            The column.
        learned : Learned
            The column's learned values, each an expression (a list a
            Python list); for a dynamic step, once learned, each a Python
            value.

        Returns
        -------
        duckdb.Expression or mapping or sequence of pairs
            The column itself.

        Raises
        ------
        StepError
            For a step of sqlearn's own (``sq.scale.standard``), which applies
            in the engine, not through this method.

        Examples
        --------
        >>> import duckdb
        >>> import sqlearn as sq
        >>> str(sq.Step().to_apply(duckdb.ColumnExpression("a"), None))
        '"a"'
        """
        step_method(self, "to_apply")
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
        return step_name(self)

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

        Columns the step does not touch pass through, in their order. A
        learned step applies the expressions its ``to_apply`` gave when it
        learned; none of its methods is called.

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

        Warns
        -----
        SqlearnWarning
            When the relation handed back is so deep (a chain of about 125
            steps) that a thread of a 1 MiB stack reading it could overflow
            its stack in DuckDB's binder.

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

        Override it to check the values, raising to refuse them. In a
        pipeline every step's values are read first, then each step is told,
        the last step first, so a later step's refusal leaves no earlier step
        told.

        Parameters
        ----------
        learned : Learned
            What the step learned.

        Raises
        ------
        StepError
            For a step of sqlearn's own (``sq.scale.standard``), which checks
            what it learned in the engine, not through this method.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.Step().after_learn(sq.Step().learned) is None
        True
        """
        step_method(self, "after_learn")

    def __repr__(self) -> str:
        """Return the step's settings, and what it learned once it has."""
        return step_repr(self)


class Scale(Step):
    """Centre numeric columns and divide them by their spread.

    Build it with ``sq.scale.standard``. Each column becomes
    ``(x - center) / scale`` and then, with `feature_range` ``(a, b)``,
    ``* (b - a) + a``, as DOUBLE. By default, as scikit-learn's
    ``StandardScaler``, the centre is the mean and the spread the population
    standard deviation, learned over the column's present values (neither
    NULL nor NaN). A spread at the level of rounding counts as 1, as
    scikit-learn judges it (the standard deviation by its variance's rounding
    bound, any other spread below ten machine epsilons), so a constant
    column scales to 0. A column every value of which is missing, or one
    holding infinity, is refused at ``learn``.

    Parameters
    ----------
    cols : Selector or str or sequence of str, optional
        The columns to scale; by default the numeric ones.
    center : Aggregate, str or None, default "default"
        What to subtract: an aggregate (``sq.agg.median``), its name
        (``"median"``), or None for 0. ``"default"`` takes the mean. A value
        equal to the method's own is stored as ``"default"``, so a step
        prints and compares as the plain one.
    spread : Aggregate, str or None, default "default"
        What to divide by, as `center`; None for 1. ``"default"`` takes the
        population standard deviation.
    feature_range : tuple of (float, float) or None, default "default"
        The range ``(a, b)``, ``a`` below ``b``, to stretch the scaled values
        onto; None, as ``"default"``, leaves them.
    keep : bool, default False
        Keep the input column and add the scaled one beside it.
    suffix : str, optional
        Suffix of the scaled column when `keep` is True; defaults to the
        step's name. Refused empty.

    Examples
    --------
    >>> import numpy as np
    >>> import sqlearn as sq
    >>> data = {"x": np.array([1.0, 2.0, 3.0, 4.0])}
    >>> scaler = sq.scale.standard().learn(data)
    >>> scaler.learned.center
    {'x': 2.5}
    >>> scaler.apply(data, out="numpy")["x"].round(3).tolist()
    [-1.342, -0.447, 0.447, 1.342]
    >>> robust = sq.scale.standard(center=sq.agg.median, spread="iqr")
    >>> robust.learn(data).learned
    column  center  scale
    x       2.5     1.5
    """

    _sqlearn_native = "scale.standard"

    def __init__(
        self,
        cols: Selector | str | Sequence[str] | None = None,
        *,
        center: Aggregate | str | None = "default",
        spread: Aggregate | str | None = "default",
        feature_range: tuple[float, float] | list[float] | str | None = "default",
        keep: bool = False,
        suffix: str | None = None,
    ) -> None:
        super().__init__(cols, keep=keep, suffix=suffix)
        self.center, self.spread, self.feature_range = scale_settings(
            center, spread, feature_range
        )


class ScaleGroup(Group):
    """Scale numeric columns: ``sq.scale.standard`` and, later, its kin.

    Each shortcut is a method building one step.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.scale.standard("age")
    sq.scale.standard(cols='age')
    """

    def standard(
        self,
        *names: object,
        cols: Selector | str | Sequence[str] | None = None,
        center: Aggregate | str | None = "default",
        spread: Aggregate | str | None = "default",
        feature_range: tuple[float, float] | list[float] | str | None = "default",
        keep: bool = False,
        suffix: str | None = None,
    ) -> Scale:
        """Subtract the mean, divide by the standard deviation.

        As scikit-learn's ``StandardScaler``: the population standard
        deviation; a column whose variance is within rounding of 0 is
        constant and divided by 1, as scikit-learn's.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default the numeric ones.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        center : Aggregate, str or None, default "default"
            What to subtract (see `Scale`); the mean by default.
        spread : Aggregate, str or None, default "default"
            What to divide by; the standard deviation by default.
        feature_range : tuple of (float, float) or None, default "default"
            The range to stretch the result onto; none by default.
        keep : bool, default False
            Keep the input column beside the scaled one.
        suffix : str, optional
            Suffix of the scaled column when `keep` is True; refused empty.

        Returns
        -------
        Scale
            The step.

        Raises
        ------
        SqlearnError
            If `center` or `spread` is no aggregate, its name or None, or
            `feature_range` is no pair of finite numbers, the low one first.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.scale.standard("age")
        sq.scale.standard(cols='age')
        """
        chosen = cast(
            "Selector | str | Sequence[str] | None",
            columns_arg(names, cols, allow_dict=False),
        )
        return Scale(
            chosen,
            center=center,
            spread=spread,
            feature_range=feature_range,
            keep=keep,
            suffix=suffix,
        )


scale = ScaleGroup("scale")
"""The scaling steps: ``sq.scale.standard(...)``."""


class Impute(Step):
    """Fill the missing values (NULL, or NaN in a float column) of columns.

    Build it with ``sq.impute`` or one of its shortcuts. The fill value is
    learned with an aggregate (the median, mean or mode of the present
    values) or is a constant; a dict gives each column its own. Filled by an
    aggregate of numbers or by a number, the column comes out DOUBLE, as
    scikit-learn returns floats; filled by text, a date, a bool, a timestamp,
    the mode, ``min`` or ``max``, it keeps its type, an ENUM included. NaN is
    missing only in FLOAT and DOUBLE columns; text is filled where it is
    NULL. A column filled by an aggregate every value of which is missing,
    or one holding infinity filled by an aggregate of numbers, is refused at
    ``learn``. With `indicator` it also creates ``<column>_missing`` (1 where
    the value was missing, else 0) for each column that had a missing value
    at ``learn``, as scikit-learn's ``add_indicator=True``; the step is then
    dynamic, its columns known once it learns.

    Parameters
    ----------
    cols : Selector or str or sequence of str, optional
        The columns to fill; by default those the value suits: numbers for
        an aggregate of numbers or a number, columns of its own type for any
        other constant (text, a bool, a date, a timestamp), every column for
        the mode, ``min``, ``max`` or None. With a dict, its keys.
    value : Aggregate, str, constant, None or dict, default "median"
        What to fill with: an aggregate (``sq.agg.median``), a string naming
        one (``"median"``), a constant (any other string, a number, a bool,
        a date, a timestamp, or ``sq.fn.const(...)``), or None to leave the
        values missing. A dict maps each column to its own value. Stored
        resolved: ``"median"`` is kept as ``sq.agg.median``.
    indicator : bool, default False
        Also create ``<column>_missing`` (INTEGER 0/1) for each column with a
        missing value at ``learn``, learned as ``missing``. Not with a dict,
        which is one static step.
    keep : bool, default False
        Keep the input column and add the filled one beside it; with
        `indicator` and no value, the column alone stays beside its flag.
    suffix : str, optional
        Suffix of the filled column when `keep` is True; defaults to the
        step's name. Refused empty.

    Examples
    --------
    >>> import numpy as np
    >>> import sqlearn as sq
    >>> data = {"age": np.array([10.0, np.nan, 30.0, 40.0])}
    >>> imputer = sq.impute.median().learn(data)
    >>> imputer.learned.value
    {'age': 30.0}
    >>> imputer.apply(data, out="numpy")["age"].tolist()
    [10.0, 30.0, 30.0, 40.0]
    """

    _sqlearn_native = "impute"

    def __init__(
        self,
        cols: Selector | str | Sequence[str] | None = None,
        *,
        value: object = "median",
        indicator: bool = False,
        keep: bool = False,
        suffix: str | None = None,
    ) -> None:
        chosen, value = impute_settings(cols, value, False, indicator)
        super().__init__(
            cast("Selector | str | Sequence[str] | None", chosen),
            keep=keep,
            suffix=suffix,
        )
        self.value = value
        self.indicator = indicator


_MEDIAN = Unset("median")
"""The default value of `sq.impute`, told apart from ``value="median"`` given."""


class ImputeGroup(Group):
    """Fill missing values: ``sq.impute(*names, value=...)`` and its shortcuts.

    Called, it is the general form: ``value`` is an aggregate, its name, a
    constant or None, and a dict as the first argument gives each column its
    own. Each shortcut is a preset of ``value``, and builds exactly the step
    the general form builds with it.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.impute.median("age")
    sq.impute.median(cols='age')
    >>> sq.impute("age", value="median")
    sq.impute.median(cols='age')
    >>> sq.impute({"age": "median", "city": "unknown"})
    sq.impute({'age': sq.agg.median, 'city': 'unknown'})
    >>> sq.impute.indicator("age")
    sq.impute.indicator(cols='age')
    """

    def __call__(
        self,
        *names: object,
        value: object = _MEDIAN,
        indicator: bool = False,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> Impute:
        """Build the step that fills missing values with `value`.

        Parameters
        ----------
        *names : str, list of str or dict
            The columns: names, one list, or one dict of column to value.
        value : Aggregate, str, constant or None, default "median"
            The fill value (see `Impute`); not given with a dict.
        indicator : bool, default False
            Also create ``<column>_missing`` where a value was missing at
            ``learn``; not with a dict.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the filled one.
        suffix : str, optional
            Suffix of the filled column when `keep` is True; refused empty.

        Returns
        -------
        Impute
            The step.

        Raises
        ------
        SqlearnError
            If names and `cols` are both given, a dict and `value`, a dict
            and `indicator`, an `indicator` that is not a bool, or a value
            that is no fill value; at ``learn``, a `suffix` with `keep`,
            `indicator` and no value, which names nothing.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute("age", value=sq.agg.quantile(q=0.9))
        sq.impute(cols='age', value=sq.agg.quantile(q=0.9))
        """
        chosen = columns_arg(names, cols, allow_dict=True)
        if isinstance(chosen, dict):
            refuse_setting_beside_dict("sq.impute", "value", chosen, value, _MEDIAN)
            return Impute(value=chosen, indicator=indicator, keep=keep, suffix=suffix)
        return Impute(
            cast("Selector | str | Sequence[str] | None", chosen),
            value=value,
            indicator=indicator,
            keep=keep,
            suffix=suffix,
        )

    def mean(
        self,
        *names: object,
        indicator: bool = False,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> Impute:
        """Fill with the mean of the present values (``value=sq.agg.mean``).

        As scikit-learn's ``SimpleImputer(strategy="mean")``.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default the numeric ones.
        indicator : bool, default False
            Also create ``<column>_missing`` where a value was missing.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the filled one.
        suffix : str, optional
            Suffix of the filled column when `keep` is True; refused empty.

        Returns
        -------
        Impute
            The step.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute.mean("age")
        sq.impute.mean(cols='age')
        """
        return self(
            *names,
            value=agg.mean,
            indicator=indicator,
            cols=cols,
            keep=keep,
            suffix=suffix,
        )

    def median(
        self,
        *names: object,
        approx: bool = False,
        indicator: bool = False,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> Impute:
        """Fill with the median of the present values (``sq.agg.median``).

        As scikit-learn's ``SimpleImputer(strategy="median")``: exact, by
        sorting, unless ``approx=True``.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default the numeric ones.
        approx : bool, default False
            Use DuckDB's approximate median: constant memory, close but not
            equal to the exact one; never chosen for you.
        indicator : bool, default False
            Also create ``<column>_missing`` where a value was missing.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the filled one.
        suffix : str, optional
            Suffix of the filled column when `keep` is True; refused empty.

        Returns
        -------
        Impute
            The step.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute.median(approx=True)
        sq.impute.median(approx=True)
        """
        value = agg.median(approx=approx)
        return self(
            *names,
            value=value,
            indicator=indicator,
            cols=cols,
            keep=keep,
            suffix=suffix,
        )

    def mode(
        self,
        *names: object,
        indicator: bool = False,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> Impute:
        """Fill with the most frequent value, text too (``sq.agg.mode``).

        As scikit-learn's ``SimpleImputer(strategy="most_frequent")``: a tie
        goes to the smallest value in the column's own order, which for an
        ENUM is its declared order; the column keeps its type.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default every column.
        indicator : bool, default False
            Also create ``<column>_missing`` where a value was missing.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the filled one.
        suffix : str, optional
            Suffix of the filled column when `keep` is True; refused empty.

        Returns
        -------
        Impute
            The step.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute.mode("city")
        sq.impute.mode(cols='city')
        """
        return self(
            *names,
            value=agg.mode,
            indicator=indicator,
            cols=cols,
            keep=keep,
            suffix=suffix,
        )

    def constant(
        self,
        v: object,
        *names: object,
        indicator: bool = False,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
        suffix: str | None = None,
    ) -> Impute:
        """Fill with the constant `v`.

        As scikit-learn's ``SimpleImputer(strategy="constant", fill_value=v)``.
        A string here is always text, even one naming an aggregate.

        Parameters
        ----------
        v : str, number or other constant
            The fill value.
        *names : str or list of str
            The columns; by default those of `v`'s kind (numbers or text).
        indicator : bool, default False
            Also create ``<column>_missing`` where a value was missing.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the filled one.
        suffix : str, optional
            Suffix of the filled column when `keep` is True; refused empty.

        Returns
        -------
        Impute
            The step.

        Raises
        ------
        SqlearnError
            If `v` is an aggregate, or no fill value, or `indicator` is not
            a bool.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute.constant("unknown", "city")
        sq.impute.constant('unknown', cols='city')
        """
        _, value = impute_settings(None, v, True, False)
        return self(
            *names,
            value=value,
            indicator=indicator,
            cols=cols,
            keep=keep,
            suffix=suffix,
        )

    def indicator(
        self,
        *names: object,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
    ) -> Impute:
        """Flag missing values without filling (``value=None, indicator=True``).

        As scikit-learn's ``MissingIndicator``: ``<column>_missing`` is
        created only for the columns with a missing value at ``learn``; the
        columns themselves stay as they are.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default every column.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep each column beside its flag: the same columns, since
            nothing is filled.

        Returns
        -------
        Impute
            The step.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.impute.indicator("age")
        sq.impute.indicator(cols='age')
        """
        return self(*names, value=None, indicator=True, cols=cols, keep=keep)


impute = ImputeGroup("impute")
"""The imputing steps: ``sq.impute(...)``, ``sq.impute.median(...)`` and so on."""


class OneHot(Step):
    """Replace a column by one 0/1 integer column per category.

    Build it with ``sq.encode.onehot``. Learns the distinct values of each
    column, sorted, and creates a column named ``<column>_<value>`` for each,
    an INTEGER holding 1 where the row has that value and 0 elsewhere. A
    value not seen when learning gives 0 in every column, as scikit-learn's
    ``OneHotEncoder(handle_unknown="ignore")`` does. NULL is its own
    category, named ``<column>_NULL``, only if NULL was seen when learning;
    NaN in a float column is a category, ``<column>_nan``. Non-text values
    are named by their text (``x_1``, ``x_2.5``, ``b_True``), and the empty
    text by nothing: ``<column>_``. Names that clash, compared
    without regard to case, are numbered in the sorted order of their labels
    (their text, which for an ENUM may differ from its declared order), never
    refused, and a column the data already holds is never renamed:
    ``Oslo`` and ``oslo`` give ``city_Oslo`` and ``city_oslo_2``; the text
    ``'NULL'`` beside a real NULL gives ``city_NULL`` and ``city_NULL_2``
    (ADR 0035). The step is dynamic: its columns are known once it learns.
    It takes no ``suffix``: each new column is named by its category.

    Parameters
    ----------
    cols : Selector or str or sequence of str, optional
        The columns to encode; by default the text columns (VARCHAR, ENUM).
    keep : bool, default False
        Keep the input column beside the new ones.

    Examples
    --------
    >>> import numpy as np
    >>> import sqlearn as sq
    >>> data = {"city": np.array(["rome", "oslo", "rome"])}
    >>> hot = sq.encode.onehot().learn(data)
    >>> hot.learned.categories
    {'city': ['oslo', 'rome']}
    >>> hot.apply(data, out="pandas").to_dict("list")
    {'city_oslo': [0, 1, 0], 'city_rome': [1, 0, 1]}
    """

    _sqlearn_native = "encode.onehot"

    def __init__(
        self,
        cols: Selector | str | Sequence[str] | None = None,
        *,
        keep: bool = False,
    ) -> None:
        super().__init__(cols, keep=keep)


class EncodeGroup(Group):
    """Encode columns as numbers: ``sq.encode.onehot`` and, later, its kin.

    Each shortcut is a method building one step.

    Examples
    --------
    >>> import sqlearn as sq
    >>> sq.encode.onehot("city")
    sq.encode.onehot(cols='city')
    """

    def onehot(
        self,
        *names: object,
        cols: Selector | str | Sequence[str] | None = None,
        keep: bool = False,
    ) -> OneHot:
        """Replace each column by one 0/1 integer column per category.

        As scikit-learn's ``OneHotEncoder(handle_unknown="ignore")``: an
        unseen value gives 0 in every column; NULL is a category of its own
        only when seen when learning.

        Parameters
        ----------
        *names : str or list of str
            The columns; by default the text ones.
        cols : Selector or str or sequence of str, optional
            The columns, as a selector; not given with `names`.
        keep : bool, default False
            Keep the input column beside the new ones.

        Returns
        -------
        OneHot
            The step.

        Examples
        --------
        >>> import sqlearn as sq
        >>> sq.encode.onehot(keep=True)
        sq.encode.onehot(keep=True)
        """
        chosen = cast(
            "Selector | str | Sequence[str] | None",
            columns_arg(names, cols, allow_dict=False),
        )
        return OneHot(chosen, keep=keep)


encode = EncodeGroup("encode")
"""The encoding steps: ``sq.encode.onehot(...)``."""

# Public signatures name the built-in steps' classes as `sqlearn.Scale` and so
# on, where `sqlearn` exports them (a step pickles by that name).
for _step_class in (Scale, Impute, OneHot):
    _step_class.__module__ = "sqlearn"
