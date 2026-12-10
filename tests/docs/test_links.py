"""Every relative link in the checked Markdown, and every `related:` path in
its frontmatter, names a checked file.

The test reads what its target declares (tests/docs/BUILD.bazel): the Markdown
files, and ``checked_paths.txt``, the paths of every file the checks take
(//:checked_paths). No git: a path outside that list is missing, as it is in a
fresh clone.

Known gap: a link into a `SKIPPED` tree (the submodules and `old_python/`,
which Bazel never lists) is not looked for here. test__licences reads
THIRD_PARTY.md's "Compiled into the wheel" table alone, so its licence links
there are held; the test-only rows' links (Catch2, RapidCheck, nanobench) and
the links into `old_python/` are checked by nothing.
"""

import posixpath
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SKIPPED = ("engine/duckdb-python/", "engine/third_party/", "old_python/")
"""Trees whose Markdown is not ours to keep: others' sources, the old Python."""

LINK = re.compile(r"!?\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)[^)]*\)")
"""An inline link or image; its target is group 1."""

DEFINITION = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)")
"""A reference definition, ``[name]: target``; its target is group 1."""

SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
"""A target with a scheme (``https:``, ``mailto:``) is not a file."""


def listed(root: Path) -> set[str]:
    """Return the paths of the checked files, from `root`'s ``checked_paths.txt``."""
    return set((root / "checked_paths.txt").read_text().splitlines())


def markdown(root: Path) -> list[str]:
    """Return the Markdown files under `root`, as paths from it, sorted.

    The test's copy holds the checked Markdown files and no other
    (//tests/docs), so every ``*.md`` of it is one.
    """
    return sorted(m.relative_to(root).as_posix() for m in root.rglob("*.md"))


def _prose(text: str) -> list[tuple[int, str]]:
    """Return each line, numbered from 1, with code blanked out.

    Fenced code goes whole; inline code goes too, even where a span runs
    over a line break (never over a blank line), its line breaks kept.
    """
    kept = []
    fence = None
    for line in text.splitlines():
        opened = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence is None and opened:
            fence = opened.group(1)
            kept.append("")
        elif fence is not None:
            if line.strip().startswith(fence):
                fence = None
            kept.append("")
        else:
            kept.append(line)
    prose = re.sub(
        r"(`+)(?:(?!\n\s*\n).)*?\1",
        lambda span: "\n" * span.group(0).count("\n"),
        "\n".join(kept),
        flags=re.S,
    )
    return list(enumerate(prose.split("\n"), 1))


def _resolves(files: set[str], source: str, target: str) -> bool:
    """Return whether a link `target` written in `source` names a checked file.

    A folder counts when a checked file lies under it. A file the checks do
    not take (a build output, git's ignored files, a left-out folder) is
    missing, as in a fresh clone. The one exception is a `SKIPPED` tree, which
    Bazel never lists (the submodules, the old Python): a link into it is not
    looked for.
    """
    path = target.strip("<>").split("#", 1)[0]
    if not path:
        return True
    start = "" if path.startswith("/") else posixpath.dirname(source)
    place = posixpath.normpath(posixpath.join(start, path.lstrip("/")))
    if place == "." or (place + "/").startswith(SKIPPED):
        return True
    return place in files or any(f.startswith(place + "/") for f in files)


def broken_links(root: Path, files: set[str]) -> list[str]:
    """Return each relative link that names no file, as ``file:line: target``.

    Links with a scheme and bare ``#anchor`` links are skipped; an anchor is
    cut off before the file is looked for. Code, fenced or inline, holds no
    links.
    """
    broken = []
    for source in markdown(root):
        for number, line in _prose((root / source).read_text()):
            targets = [m.group(1) for m in LINK.finditer(line)]
            targets += [m.group(1) for m in DEFINITION.finditer(line)]
            broken.extend(
                f"{source}:{number}: {target}"
                for target in targets
                if not SCHEME.match(target.strip("<>"))
                and not _resolves(files, source, target)
            )
    return broken


def _related(text: str) -> list[tuple[int, str]]:
    """Return each ``related:`` entry of the frontmatter, with its line."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    entries: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            break
        found = re.match(r"^related:\s*(.*)$", line)
        if found:
            value = found.group(1).strip()
            inside = not value
            if value.startswith("["):
                entries += [
                    (number, e.strip().strip("'\""))
                    for e in value.strip("[]").split(",")
                    if e.strip()
                ]
        elif inside and re.match(r"^\s*-\s+", line):
            entries.append((number, re.sub(r"^\s*-\s+", "", line).strip("'\" ")))
        elif inside:
            inside = False
    return entries


def missing_related(root: Path, files: set[str]) -> list[str]:
    """Return each ``related:`` path that names no file, as ``file:line: path``.

    A ``related:`` entry is a path from the repository's root. One git
    ignores is not among the checked files, so it counts as missing: a fresh
    clone has no such file.
    """
    return [
        f"{source}:{number}: {entry}"
        for source in markdown(root)
        for number, entry in _related((root / source).read_text())
        if not _resolves(files, "", entry)
    ]


def test_every_relative_link_resolves():
    """A relative link in any checked Markdown file names a checked file."""
    broken = broken_links(REPO, listed(REPO))
    assert broken == [], "\n".join(broken)


def test_every_related_path_exists():
    """Every path in a file's `related:` frontmatter names a checked file."""
    missing = missing_related(REPO, listed(REPO))
    assert missing == [], "\n".join(missing)


def test_a_related_path_git_ignores_is_found(tmp_path):
    """A `related:` path the checks do not take is missing from a fresh clone."""
    (tmp_path / "built").mkdir()
    (tmp_path / "built" / "x.js").write_text("")
    (tmp_path / "a.md").write_text("---\nrelated: [built, a.md]\n---\n# A\n")
    assert missing_related(tmp_path, {"a.md"}) == ["a.md:2: built"]


def test_a_link_into_a_skipped_tree_is_not_looked_for():
    """The old Python and the submodules are never listed, so a link into one passes."""
    assert _resolves(set(), "docs/a.md", "../old_python/x.md")
    assert _resolves(set(), "a.md", "engine/third_party/openblas/LICENSE")
    assert not _resolves(set(), "a.md", "engine/other.md")


def test_a_broken_link_is_found(tmp_path):
    """The check finds a link to a missing file, with its line."""
    (tmp_path / "a.md").write_text("See [b](b.md) and [a](a.md).\n")
    assert broken_links(tmp_path, {"a.md"}) == ["a.md:1: b.md"]
