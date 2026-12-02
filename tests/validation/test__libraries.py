"""The libraries' review check (``just check local libraries``): every library
the repository pulls in has a row on ``docs/architecture/libraries.md``, and
every row names a library that is still pulled in."""

from pathlib import Path

import pytest

from validation import _libraries

ROOT = Path(__file__).resolve().parents[2]

PYPROJECT = """[project]
name = "x"
dependencies = ["numpy>=2"]

[dependency-groups]
test = [
    "catboost>=1.2.10; sys_platform != 'win32'",
    "pytest>=9 ; python_version > '3.12'",
]
lint = ["ruff==0.17", "rich[jupyter]>=1"]
"""

PIXI = """[workspace]
name = "tools"

[dependencies]
cmake = "==4.5.1"

[target.osx-arm64.dependencies]
libcxx-devel = "==23.1.6"
"""

GITMODULES = """[submodule "engine/third_party/catch2"]
\tpath = engine/third_party/catch2
\turl = https://example.com/catch2
"""

THIRD_PARTY = """# Third-party code

## Compiled into the wheel

| Library | Version | Licence |
| --- | --- | --- |
| DuckDB | 2.0.1 | MIT |

## Development only, never shipped

| Library | Version | Licence | Licence text |
| --- | --- | --- | --- |
| Catch2 | 3.16.1 | BSL-1.0 | [LICENSE](x) |
"""

NAMES = {
    "numpy",
    "catboost",
    "pytest",
    "ruff",
    "rich",
    "cmake",
    "libcxx-devel",
    "catch2",
    "DuckDB",
    "Catch2",
}


def page(*names):
    """Return a review page with one table holding `names`."""
    rows = "".join(f"| {n} | Kept | A reason. | — |\n" for n in names)
    return (
        "# Libraries\n\n| Library | Kept or replaced | Why | Issue |\n"
        f"| --- | --- | --- | --- |\n{rows}"
    )


@pytest.fixture
def tree(tmp_path):
    """A repository with each of the four sources, and a page naming all."""
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    (tmp_path / ".gitmodules").write_text(GITMODULES)
    (tmp_path / "THIRD_PARTY.md").write_text(THIRD_PARTY)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "pixi.toml").write_text(PIXI)
    (tmp_path / "docs" / "architecture").mkdir(parents=True)
    write_page(tmp_path, *NAMES)
    return tmp_path


def write_page(root, *names):
    """Write the review page of `root` with a row for each of `names`."""
    (root / _libraries.PAGE).write_text(page(*sorted(names)))


def test_the_four_sources_are_read_each_as_it_spells_the_name(tree):
    """THIRD_PARTY.md, the submodules, the locked tools and the packages."""
    assert _libraries.used(tree) == NAMES


def test_markers_and_versions_are_not_part_of_the_name(tree):
    """``catboost>=1; sys_platform != 'win32'`` is ``catboost``."""
    found = _libraries.used(tree)
    assert {"catboost", "pytest", "ruff", "rich"} <= found
    assert not any(c in n for n in found for c in ">=;[ ")


def test_a_library_with_no_row_is_named(tree, monkeypatch, capsys):
    """A package of a group the page lacks fails the check, with a fix."""
    write_page(tree, *(NAMES - {"rich"}))
    monkeypatch.chdir(tree)
    assert _libraries.cli([]) == 1
    out = capsys.readouterr()
    text = out.out + out.err
    assert "rich: pulled in" in text
    assert "Fix:" in text


def test_a_row_for_a_library_gone_is_named(tree, monkeypatch, capsys):
    """A row no source names fails the check, with a fix."""
    write_page(tree, *NAMES, "left-pad")
    monkeypatch.chdir(tree)
    assert _libraries.cli([]) == 1
    out = capsys.readouterr()
    text = out.out + out.err
    assert "left-pad: a row" in text
    assert "Fix:" in text


def test_a_page_with_a_row_for_each_library_passes(tree, monkeypatch):
    """The page's rows are the libraries pulled in."""
    monkeypatch.chdir(tree)
    assert _libraries.reviewed(tree) == NAMES
    assert _libraries.cli([]) == 0


def test_the_repository_page_names_every_library():
    """The real page, against the real files."""
    assert _libraries.used(ROOT) == _libraries.reviewed(ROOT)
