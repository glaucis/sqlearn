"""clangd's compile database, from Bazel's own compile lines.

Run as `tools/bin/bazel run //engine/bazel:compile_commands`: Bazel gives it
the file of each unit of the clang-tidy tests (engine/bazel/tidy.bzl's
`<name>_unit.json`, gathered by engine/bazel/checks.bzl's `:compile_units`,
the one list its `:tidied_files` is made from), and it writes
`compile_commands.json` at the checkout's root (`BUILD_WORKSPACE_DIRECTORY`),
one entry a unit:

- `directory`: the execution root, found through the checkout's `bazel-out`
  link (`<output base>/execroot/_main/bazel-out`), where Bazel's own folders
  on the line (`bazel-out/...`, `external/...`) lie;
- `file`: the source's absolute path in the checkout;
- `arguments`: the unit's line through compile_lines.rewrite, as clang-tidy
  reads it (each group's headers read at their source paths, `-Iengine/src`
  before its `_virtual_includes` folder; the layering check's arguments
  gone), then every include folder of the source tree and the source made
  absolute in the checkout, so clangd opens a header at the path the editor
  has, never at a link Bazel made; the compiler, absolute under the
  execution root (the one a wrapper of ours runs, when it is one).

It writes nothing else, and nothing at all when it refuses: a run outside
`bazel run`, a checkout with no `bazel-out` link, a unit the mapping cannot
place (compile_lines.UnplacedError), or two units of one source, each with
its `Fix:` line.
"""

import json
import os
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import compile_lines

BAZELS = ("bazel-out/", "external/")
"""The folders of a line that lie in the execution root, not the checkout."""


class RefusedError(Exception):
    """A database the writer will not write, with its `Fix:` line."""


def execution_root(checkout: Path) -> Path:
    """Return the execution root the checkout's `bazel-out` link leads into.

    Parameters
    ----------
    checkout : Path
        The checkout's root.

    Returns
    -------
    Path
        The folder that holds the link's target, `bazel-out`.

    Raises
    ------
    RefusedError
        When the checkout has no such link, or it leads nowhere. Under
        `bazel run` the build makes the link first, so this guards a run by
        hand and a run with Bazel's convenience links turned off
        (`--experimental_convenience_symlinks=ignore`, or a
        `--symlink_prefix` that puts them elsewhere).
    """
    link = checkout / "bazel-out"
    if not link.is_symlink() or not link.resolve().is_dir():
        message = (
            f"{link} is no link into Bazel's execution root, where the compile "
            "lines' own folders lie.\nFix: tools/bin/bazel build //..."
        )
        raise RefusedError(message)
    return link.resolve().parent


def _in(folder: str, checkout: Path) -> str:
    """Return a line's folder or file, in the checkout unless it is Bazel's."""
    if folder.startswith(("/", *BAZELS)):
        return folder
    return str(checkout) if folder == "." else str(checkout / folder)


def arguments(unit: Mapping, execroot: Path, checkout: Path) -> list[str]:
    """Return a unit's line for clangd.

    Parameters
    ----------
    unit : mapping
        The unit's file: its `arguments` and its `inputs`.
    execroot : Path
        The execution root the line's Bazel folders are relative to.
    checkout : Path
        The checkout, where the source tree's folders are made absolute.

    Returns
    -------
    list of str
        compile_lines.rewrite's line, the source tree's include folders and
        the source in the checkout, the compiler under the execution root.
    """
    line = compile_lines.rewrite(unit["arguments"], unit["inputs"])
    out = [compile_lines.compiler(execroot / unit["arguments"][0])]
    index = 1
    while index < len(line):
        argument = line[index]
        if argument in (*compile_lines.INCLUDES, "-c") and index + 1 < len(line):
            out += [argument, _in(line[index + 1], checkout)]
            index += 2
            continue
        if argument.startswith("-I") and argument != "-I":
            out.append("-I" + _in(argument[2:], checkout))
        else:
            out.append(argument)
        index += 1
    return out


def entries(units: Sequence[Mapping], execroot: Path, checkout: Path) -> list[dict]:
    """Return the database's entries, one a unit, in the units' order.

    Parameters
    ----------
    units : sequence of mapping
        The units' files.
    execroot : Path
        The execution root, each entry's `directory`.
    checkout : Path
        The checkout, where each entry's `file` lies.

    Returns
    -------
    list of dict
        Each entry's `directory`, `file` and `arguments`.

    Raises
    ------
    RefusedError
        When two units compile one source.
    compile_lines.UnplacedError
        For a unit the mapping cannot place.
    """
    counted = Counter(unit["source"] for unit in units)
    twice = sorted(source for source, count in counted.items() if count > 1)
    if twice:
        message = (
            f"These sources are the units of more than one clang-tidy test: "
            f"{', '.join(twice)}.\nFix: give each source one sq_tidy_test "
            "(engine/bazel/tidy.bzl), so clangd reads one line of it"
        )
        raise RefusedError(message)
    return [
        {
            "directory": str(execroot),
            "file": str(checkout / unit["source"]),
            "arguments": arguments(unit, execroot, checkout),
        }
        for unit in units
    ]


def main(paths: Iterable[str], environ: Mapping[str, str]) -> int:
    """Write the database at the checkout's root, or print the refusal."""
    place = environ.get("BUILD_WORKSPACE_DIRECTORY")
    if not place:
        print(  # noqa: T201
            "The compile database is written at the checkout's root, which "
            "Bazel names to a run alone (BUILD_WORKSPACE_DIRECTORY).\n"
            "Fix: tools/bin/bazel run //engine/bazel:compile_commands",
            file=sys.stderr,
        )
        return 1
    checkout = Path(place)
    units = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    try:
        written = entries(units, execution_root(checkout), checkout)
    except (RefusedError, compile_lines.UnplacedError) as refused:
        print(refused, file=sys.stderr)  # noqa: T201
        return 1
    database = checkout / "compile_commands.json"
    database.write_text(json.dumps(written, indent=2) + "\n", encoding="utf-8")
    print(f"{database}: {len(written)} entries, one a unit")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
