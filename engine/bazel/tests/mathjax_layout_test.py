"""Hold Bazel's MathJax laid out as just/fetch.just's recipe lays it out.

`@sq_mathjax` (engine/bazel/toolchain/mathjax.bzl) keeps the two npm
packages it downloads, whole, under `npm/<name>/`, and lays out under
`mathjax/` what the docs read at `docs/_static/mathjax/`. This test reads
`_fetch-mathjax`'s copy lines (the `cp` lines after `out="$tmp/out"`, each
`$tmp/<name>/<path>` a file or a folder of the package the recipe's
`fetch <name> ...` line unpacked), applies them to the packages the
repository holds, and fails, naming each file, when the repository's
`mathjax/` holds a file the recipe would not write or lacks one it would.
The recipe's `.pinned` stamp is no copy, so it is not among them.

    mathjax_layout_test.py <a file of mathjax/, at mathjax/tex-chtml.js>
        <the justfiles ...>

Before reading the repository it proves the comparison sees a folder left
out: the recipe's tree less its `a11y/` must differ from the recipe's tree.
"""

import shlex
import sys
from pathlib import Path, PurePosixPath

RECIPE = "_fetch-mathjax"
FETCH = "just/fetch.just"
FIX_RULE = "Fix: lay it out in engine/bazel/toolchain/mathjax.bzl as the recipe does"


def recipe_lines(text: str) -> list[str]:
    """Return the body of `_fetch-mathjax`, one line each, stripped."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith(RECIPE + " ")),
        None,
    )
    if start is None:
        sys.exit(f"{FETCH} has no recipe {RECIPE}.\nFix: point this test at its home")
    body = []
    for line in lines[start + 1 :]:
        if line and not line[0].isspace():
            break
        body.append(line.strip())
    return body


def copies(body: list[str]) -> tuple[list[str], list[tuple[bool, list[str], str]]]:
    """Return the packages' names and each copy: (folders?, sources, target).

    A source is `<name>/<path>` in a package; a target is a folder under the
    tree the recipe writes, `""` for its top.
    """
    names, found, out = [], [], False
    for line in body:
        # The two kinds of line read; another may end in a continuation, which
        # shlex refuses.
        words = shlex.split(line) if line.startswith(("fetch ", "cp ")) else []
        if words[:1] == ["fetch"] and len(words) == 5:
            names.append(words[1])
        if line.startswith('out="$tmp/out"'):
            out = True
            continue
        if not out or words[:1] != ["cp"]:
            continue
        folders = words[1] == "-R"
        places = words[2:] if folders else words[1:]
        sources = []
        for place in places[:-1]:
            if not place.startswith("$tmp/"):
                sys.exit(f"{FETCH}: a copy from outside $tmp: {line}\n{FIX_RULE}")
            sources.append(place.removeprefix("$tmp/"))
        target = places[-1]
        if not target.startswith("$out"):
            sys.exit(f"{FETCH}: a copy outside $out: {line}\n{FIX_RULE}")
        found.append((folders, sources, target.removeprefix("$out").strip("/")))
    if not names or not found:
        sys.exit(
            f"{FETCH}'s {RECIPE} names no package or no copy: the test would "
            f"compare nothing.\nFix: point this test at the recipe's lines"
        )
    return names, found


def expected_tree(
    packages: dict[str, set[str]], copied: list[tuple[bool, list[str], str]]
) -> set[str]:
    """Return every file the copies write, from each package's file list."""
    tree = set()
    for folders, sources, target in copied:
        for source in sources:
            name, _, path = source.partition("/")
            files = packages.get(name)
            if files is None:
                sys.exit(f"{FETCH} copies from {name}, no package it fetched")
            base = PurePosixPath(target)
            leaf = PurePosixPath(path).name
            if folders and any(f.startswith(path + "/") for f in files):
                tree |= {
                    str(base / leaf / f.removeprefix(path + "/"))
                    for f in files
                    if f.startswith(path + "/")
                }
            elif path in files:
                tree.add(str(base / leaf))
            else:
                sys.exit(f"{FETCH} copies {source}, which the package {name} lacks")
    return tree


def differences(expected: set[str], actual: set[str]) -> list[str]:
    """Return a line for each file one tree has and the other lacks."""
    return [f"missing: {p}" for p in sorted(expected - actual)] + [
        f"not the recipe's: {p}" for p in sorted(actual - expected)
    ]


def files_under(folder: Path) -> set[str]:
    """Return the paths of every file under a folder, links followed."""
    return {
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name != ".DS_Store"
    }


def main(argv: list[str]) -> int:
    """Compare the repository's layout with the recipe's; return 0 when equal."""
    marker, *justfiles = argv
    fetch = next((Path(f) for f in justfiles if f.endswith(FETCH)), None)
    if fetch is None:
        sys.exit(f"{FETCH} is not among {justfiles}.\nFix: give it (//:justfiles)")
    names, copied = copies(recipe_lines(fetch.read_text(encoding="utf-8")))

    repository = Path(marker).parent.parent
    packages = {name: files_under(repository / "npm" / name) for name in names}
    for name, files in packages.items():
        if not files:
            sys.exit(f"@sq_mathjax holds no npm/{name}/.\n{FIX_RULE}")
    expected = expected_tree(packages, copied)

    # The comparison sees a folder left out.
    if not differences(expected, {p for p in expected if not p.startswith("a11y/")}):
        sys.exit(
            "The comparison found nothing amiss in a tree with no a11y/: it is "
            "blind.\nFix: engine/bazel/tests/mathjax_layout_test.py"
        )

    found = differences(expected, files_under(repository / "mathjax"))
    if found:
        print("\n".join(found), file=sys.stderr)  # noqa: T201
        print(  # noqa: T201
            f"@sq_mathjax's mathjax/ is not the tree {FETCH}'s {RECIPE} writes.\n"
            f"{FIX_RULE}",
            file=sys.stderr,
        )
        return 1
    print(f"@sq_mathjax lays out {len(expected)} files as {RECIPE} does")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
