"""What the groups share: how a group method reads its columns and prints.

The rules are the engine's (``engine/src/group``, bound in
``engine/src/bindings/group.cpp``); this module hands each call to them. Only
what Python alone holds stays here: `Unset`, told from the same text by
identity, and `Group`, the base of the groups.
"""

from sqlearn._native import (
    call_repr,
    column_names,
    columns_arg,
    refuse_positionals,
    refuse_setting_beside_dict,
)

__all__ = [
    "Group",
    "Unset",
    "call_repr",
    "column_names",
    "columns_arg",
    "refuse_positionals",
    "refuse_setting_beside_dict",
]


class Unset(str):
    """A text setting's default, told apart from the same text given.

    It is the text itself, so the step reads it as given; only ``is`` tells
    it from a value passed, which lets a group refuse a setting given beside
    a dict that sets it per column.

    Examples
    --------
    >>> from sqlearn._group import Unset
    >>> median = Unset("median")
    >>> median == "median", median is str(median)
    (True, False)
    """

    __slots__ = ()


class Group:
    """Base of the step groups (``sq.scale``, ``sq.impute`` and so on).

    A group prints as ``sq.<name>`` and lists its shortcuts in ``dir()``.

    Parameters
    ----------
    name : str
        The group's name after ``sq.``.

    Examples
    --------
    >>> from sqlearn._group import Group
    >>> Group("scale")
    sq.scale
    """

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return f"sq.{self._name}"

    def __dir__(self) -> list[str]:
        """List the group's shortcuts (its public methods)."""
        return sorted(
            n for n in set(dir(type(self))) | set(vars(self)) if not n.startswith("_")
        )
