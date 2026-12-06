"""A translation unit's compile line, as the C++ checks read it.

The line is Bazel's own: the arguments of the unit's CppCompile action,
read through an aspect (engine/bazel/tidy.bzl). Two things of it are the
build's alone, and `rewrite` changes them:

- A group's headers are read by Bazel's compile from the group's
  `_virtual_includes` folder (`<bazel-out>/engine/src/<group>/
  _virtual_includes/<target>/<group>/<header>`), links Bazel makes to the
  sources. Read there, a finding names a path no reader opens, and
  engine/.clang-tidy, which leaves Bazel's output folder out of its
  findings, shows none. So the folder's include
  root, where its headers lie as sources, is put before the first `-I` of
  such a folder (`-Iengine/src` for a group, as `sq_group`'s
  `strip_include_prefix = "/engine/src"` makes it), and the folder is kept
  after it for a header Bazel generates (core's `build_identity.hpp`). The
  root is read from the action's inputs: the source of the folder's package
  whose path ends as the folder's file does (several such roots are
  refused). A folder of generated headers alone is kept as it is;
  a folder with a header whose source lies at no root the folder maps to
  is refused (`UnplacedError`), with its `Fix:` line, as
  validation/_coverage.py's `unplaced` refuses a header it cannot count.
- The layering check's arguments (`-fmodule-map-file=`, `-fmodule-name=`,
  `-fmodules-strict-decluse`, each with its `-Xclang`): their module maps
  name the virtual paths, and the layering is the build's check, not
  clang-tidy's.

With `root`, the action's execution root rebuilt elsewhere, every include
folder and the source become absolute under it, so every header is named by
an absolute path, which `HeaderFilterRegex` (`.*/engine/...`) matches: a
header found by a relative path, beside a relative source among them, is
named relative to the root, and no finding in it would be shown.

`compiler(path)` names the tool a wrapper of ours runs
(engine/bazel/toolchain/wrapper.sh): the compiler that compiled the unit,
whose place finds its own standard library and settings.

Run as `compile_lines.py rewrite <line.json> [--root <folder>]`, the file
holding `arguments` and `inputs`: prints the arguments, one a line, or exits
1 with the refusal.
"""

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

VIRTUAL = "/_virtual_includes/"
"""What names a folder of Bazel's include links."""

LAYERING = ("-fmodule-map-file=", "-fmodule-name=", "-fmodules-strict-decluse")
"""The layering check's arguments, each dropped with the -Xclang before it."""

INCLUDES = ("-I", "-iquote", "-isystem", "-idirafter")
"""The options that name an include folder."""

WRAPPER = re.compile(r'^\s*exec "(?P<tool>[^"]+)" "\$@"\s*$', re.MULTILINE)
"""The line of a wrapper of ours that runs its tool."""


class UnplacedError(Exception):
    """A `_virtual_includes` folder whose headers' sources no root places."""


def _package(folder: str) -> str:
    """Return the package path of a `<out>/<package>/_virtual_includes/<t>` folder."""
    built = folder.partition(VIRTUAL)[0]
    match = re.match(r"^(?:.*/)?bazel-out/[^/]+/bin/(?P<package>.+)$", built)
    return match["package"] if match else built


def place(folder: str, inputs: Iterable[str]) -> str | None:
    """Return the include root of a `_virtual_includes` folder, or None.

    Parameters
    ----------
    folder : str
        The folder, as an include option names it.
    inputs : iterable of str
        The action's inputs, by their execution paths.

    Returns
    -------
    str or None
        The folder under which each of its headers lies as a source, at the
        same path under it; None for a folder of generated headers alone.

    Raises
    ------
    UnplacedError
        When a header of the folder has a source of its name in the
        folder's package that lies at no such root.
    """
    names = list(inputs)
    package = _package(folder)
    sources = [n for n in names if not n.startswith(folder + "/") and VIRTUAL not in n]
    roots = set()
    missed = []
    for name in names:
        if not name.startswith(folder + "/"):
            continue
        included = name[len(folder) + 1 :]
        # A target's headers lie in its own package: a source of the same
        # path in another package is not this header's.
        twins = [
            s
            for s in sources
            if s.endswith("/" + included) and s.startswith(package + "/")
        ]
        roots.update(t[: -len(included) - 1] for t in twins)
        if twins:
            continue
        base = included.rpartition("/")[2]
        if any(s.startswith(package + "/") and s.endswith("/" + base) for s in sources):
            missed.append(name)
    if missed or len(roots) > 1:
        raise UnplacedError(
            f"The include folder {folder} cannot be placed: "
            + (
                f"its headers {', '.join(sorted(missed))} have a source of their "
                "name that lies at no path the folder maps to"
                if missed
                else f"its headers lie under several roots, {', '.join(sorted(roots))}"
            )
            + ".\nFix: give its target strip_include_prefix alone, no "
            "include_prefix, so each header lies at its include path under one "
            "folder (engine/bazel/group.bzl's sq_group), or teach "
            "engine/bazel/compile_lines.py's place this layout"
        )
    return roots.pop() if roots else None


def read_virtually(read: Iterable[str], inputs: Iterable[str]) -> list[str]:
    """Return the headers of `read` a compile read at a virtual path.

    Parameters
    ----------
    read : iterable of str
        The headers a compile read, by their paths under the execution root.
    inputs : iterable of str
        The action's inputs, by their execution paths.

    Returns
    -------
    list of str
        Each one under a `_virtual_includes` folder that `place` places, its
        source among the inputs: read there, it escaped the mapping. A
        header Bazel generates has no source, and is not one. Sorted.
    """
    names = list(inputs)
    found = []
    for path in read:
        if VIRTUAL not in path:
            continue
        built, _, rest = path.partition(VIRTUAL)
        target, _, included = rest.partition("/")
        folder = f"{built}{VIRTUAL}{target}"
        try:
            source_root = place(folder, names)
        except UnplacedError:
            source_root = None
        if source_root is not None and f"{source_root}/{included}" in names:
            found.append(path)
    return sorted(set(found))


def _include(arguments: Sequence[str], index: int) -> tuple[str, str, int] | None:
    """Return the include option at `index`, its folder and its width, or None."""
    argument = arguments[index]
    for option in INCLUDES:
        if argument == option and index + 1 < len(arguments):
            return option, arguments[index + 1], 2
        if argument.startswith(option) and argument != option and option == "-I":
            return option, argument[len(option) :], 1
    return None


def _dropped(argument: str) -> bool:
    return argument.startswith(LAYERING)


def rewrite(
    arguments: Sequence[str], inputs: Iterable[str], root: str | None = None
) -> list[str]:
    """Return a unit's compile line as the C++ checks read it.

    Parameters
    ----------
    arguments : sequence of str
        The CppCompile action's arguments, its tool first.
    inputs : iterable of str
        The action's inputs, by their execution paths.
    root : str, optional
        The execution root the line is run in: every include folder and the
        source (`-c`) are made absolute under it.

    Returns
    -------
    list of str
        The arguments, each group's include root before the first of its
        `_virtual_includes` folders, the layering check's arguments gone.

    Raises
    ------
    UnplacedError
        For a `_virtual_includes` folder `place` cannot place.
    """
    names = list(inputs)
    out: list[str] = []
    rooted: set[str] = set()
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if (
            argument == "-Xclang"
            and index + 1 < len(arguments)
            and _dropped(arguments[index + 1])
        ):
            index += 2
            continue
        if _dropped(argument):
            index += 1
            continue
        if argument == "-c" and index + 1 < len(arguments):
            out += [argument, _under(arguments[index + 1], root)]
            index += 2
            continue
        found = _include(arguments, index)
        if found is None:
            out.append(argument)
            index += 1
            continue
        option, folder, width = found
        if VIRTUAL in folder:
            source_root = place(folder, names)
            if source_root is not None and source_root not in rooted:
                rooted.add(source_root)
                out.append("-I" + _under(source_root, root))
        folder = _under(folder, root)
        out += [option + folder] if width == 1 else [option, folder]
        index += width
    return out


def _under(folder: str, root: str | None) -> str:
    """Return `folder` under `root` when it is relative and a root is given."""
    if root is None or folder.startswith("/"):
        return folder
    return root if folder == "." else f"{root}/{folder}"


def compiler(path: Path) -> str:
    """Return the tool a wrapper of ours runs, or `path` when it is no wrapper.

    Parameters
    ----------
    path : Path
        The line's first argument, where it lies.

    Returns
    -------
    str
        The tool wrapper.sh runs (its `exec "<tool>" "$@"`), else the path.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return str(path)
    match = WRAPPER.search(text)
    return match["tool"] if match else str(path)


def main(argv: Sequence[str]) -> int:
    """Print a unit's rewritten line, one argument a line, or its refusal."""
    parser = argparse.ArgumentParser(
        description="A unit's compile line for the checks."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("rewrite")
    command.add_argument("line", help="a JSON file of arguments and inputs")
    command.add_argument("--root", default=None)
    given = parser.parse_args(argv)
    line = json.loads(Path(given.line).read_text(encoding="utf-8"))
    try:
        out = rewrite(line["arguments"], line["inputs"], given.root)
    except UnplacedError as refused:
        print(refused, file=sys.stderr)  # noqa: T201
        return 1
    print("\n".join(out))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
