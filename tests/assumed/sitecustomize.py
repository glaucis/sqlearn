"""What a test takes for granted of the tools, in the processes it starts.

On their ``PYTHONPATH``, where a test puts this folder, so each Python reads it first. A
scratch repository's tools are fakes, whose passes the checks would not record:
``validation._tools`` says there what the fixture says in the test's own process.
Nothing of the package knows this file, so nothing outside a test is led by it.
"""

import importlib.abc
import importlib.machinery
import sys
from collections.abc import Sequence
from types import ModuleType

NAME = "validation._tools"


class _Loader(importlib.abc.Loader):
    """The module's own loader, then the two words a test takes for granted."""

    def __init__(self, own: importlib.abc.Loader) -> None:
        self.own = own

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType | None:
        """Make the module as its own loader does."""
        return self.own.create_module(spec)

    def exec_module(self, module: ModuleType) -> None:
        """Run it, then say that the tools are the tests'."""
        self.own.exec_module(module)
        vars(module).update(in_use=lambda: "the tests' tools", trusted=lambda: True)


class _Finder(importlib.abc.MetaPathFinder):
    """Finds the one module as Python does, and gives it the loader above."""

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,
        target: ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        """Find it, and nothing else."""
        if fullname != NAME:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        # Run with -m, the module is the program, which runpy loads by itself.
        if spec is not None and spec.loader is not None and NAME not in sys.orig_argv:
            spec.loader = _Loader(spec.loader)
        return spec


sys.meta_path.insert(0, _Finder())
