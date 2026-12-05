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

CHECKSUMS = """\
0000000000000000000000000000000000000000000000000000000000000000  https://github.com/prefix-dev/pixi/releases/download/v1/pixi-x.tar.gz
1111111111111111111111111111111111111111111111111111111111111111  pixi-x.tar.gz:pixi
2222222222222222222222222222222222222222222222222222222222222222  https://github.com/bazelbuild/bazel/releases/download/9/bazel-9-x
"""

MODULE = """module(name = "x")

bazel_dep(name = "rules_cc", version = "0.2.29")
bazel_dep(
    name = "rules_testing",
    version = "0.9.0",
    dev_dependency = True,
)

pip = use_extension("@rules_python//python/extensions:pip.bzl", "pip")
"""

NAMES = {
    "THIRD_PARTY.md": {"DuckDB", "Catch2"},
    "Submodules": {"catch2"},
    "Locked tools": {"cmake", "libcxx-devel"},
    "Python packages": {"numpy", "catboost", "pytest", "ruff", "rich"},
    "Pinned programs": {"pixi", "bazel"},
    "Bazel's rule sets": {"rules_cc", "rules_testing"},
}


def page(names):
    """Return a review page with one table under each source of `names`."""
    out = ["# Libraries\n"]
    for source, found in names.items():
        out.append(f"## {source}\n")
        if source == "Bazel's rule sets":
            # The page's own header for it.
            out.append("| Rule set | Version | Why |")
            out.append("| --- | --- | --- |")
            out.extend(f"| {n} | 1.0 | A reason. |" for n in sorted(found))
            out.append("")
            continue
        out.append("| Library | Kept or replaced | Why | Issue |")
        out.append("| --- | --- | --- | --- |")
        out.extend(f"| {n} | Kept | A reason. | — |" for n in sorted(found))
        out.append("")
    return "\n".join(out)


def write_page(root, names):
    """Write the review page of `root`."""
    (root / _libraries.PAGE).write_text(page(names))


def without(source, name):
    """Return NAMES with `name` left out of `source`'s table."""
    return {s: found - {name} if s == source else found for s, found in NAMES.items()}


@pytest.fixture
def tree(tmp_path):
    """A repository with each of the six sources, and a page naming all."""
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    (tmp_path / ".gitmodules").write_text(GITMODULES)
    (tmp_path / "THIRD_PARTY.md").write_text(THIRD_PARTY)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "pixi.toml").write_text(PIXI)
    (tmp_path / "tools" / "checksums.txt").write_text(CHECKSUMS)
    (tmp_path / "MODULE.bazel").write_text(MODULE)
    (tmp_path / "docs" / "architecture").mkdir(parents=True)
    write_page(tmp_path, NAMES)
    return tmp_path


def problems(tree, monkeypatch, capsys):
    """Run the check in `tree`; return its exit code and all its output."""
    monkeypatch.chdir(tree)
    code = _libraries.cli([])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_the_six_sources_are_read_each_as_it_spells_the_name(tree):
    """THIRD_PARTY.md, the submodules, the locked tools, the packages, the
    programs ``tools/checksums.txt`` pins, each by its project's name, and
    the rule sets ``MODULE.bazel`` depends on."""
    assert _libraries.used(tree) == NAMES


def test_markers_and_versions_are_not_part_of_the_name(tree):
    """``catboost>=1; sys_platform != 'win32'`` is ``catboost``."""
    found = _libraries.used(tree)["Python packages"]
    assert {"catboost", "pytest", "ruff", "rich"} <= found
    assert not any(c in n for n in found for c in ">=;[ ")


def test_a_library_with_no_row_is_named(tree, monkeypatch, capsys):
    """A package of a group the page lacks fails the check, with a fix."""
    write_page(tree, without("Python packages", "rich"))
    code, text = problems(tree, monkeypatch, capsys)
    assert code == 1
    assert "rich: named by Python packages" in text
    assert "Fix:" in text


def test_a_row_for_a_library_gone_is_named(tree, monkeypatch, capsys):
    """A row no source names fails the check, with a fix."""
    names = {**NAMES, "Locked tools": {*NAMES["Locked tools"], "left-pad"}}
    write_page(tree, names)
    code, text = problems(tree, monkeypatch, capsys)
    assert code == 1
    assert "left-pad: a row under Locked tools" in text
    assert "Fix:" in text


def test_a_name_two_sources_hold_needs_a_row_in_each_table(tree, monkeypatch, capsys):
    """``catch2`` is a submodule and a package here; a row in one table only
    is named as missing from the other's."""
    (tree / "pyproject.toml").write_text(
        PYPROJECT.replace('"numpy>=2"', '"numpy>=2", "catch2"')
    )
    both = {**NAMES, "Python packages": {*NAMES["Python packages"], "catch2"}}
    write_page(tree, both)
    monkeypatch.chdir(tree)
    assert _libraries.cli([]) == 0
    write_page(tree, without("Python packages", "catch2"))
    code, text = problems(tree, monkeypatch, capsys)
    assert code == 1
    assert "catch2: named by Python packages" in text
    assert "Submodules" not in text


def test_a_page_with_a_row_for_each_library_passes(tree, monkeypatch, capsys):
    """Each table is its source's names."""
    assert _libraries.reviewed(tree) == NAMES
    code, _ = problems(tree, monkeypatch, capsys)
    assert code == 0


def test_a_bazel_dep_with_no_row_is_named(tree, monkeypatch, capsys):
    """A rule set MODULE.bazel depends on needs its row under Bazel's rule sets."""
    write_page(tree, without("Bazel's rule sets", "rules_testing"))
    code, text = problems(tree, monkeypatch, capsys)
    assert code == 1
    assert "rules_testing: named by Bazel's rule sets" in text
    assert "Fix:" in text


def test_a_rule_set_row_with_no_bazel_dep_is_named(tree, monkeypatch, capsys):
    """A row under Bazel's rule sets that MODULE.bazel no longer depends on."""
    (tree / "MODULE.bazel").write_text(
        MODULE.replace('bazel_dep(name = "rules_cc", version = "0.2.29")\n', "")
    )
    code, text = problems(tree, monkeypatch, capsys)
    assert code == 1
    assert "rules_cc: a row under Bazel's rule sets" in text
    assert "Rule set" not in text


def test_a_commented_out_bazel_dep_is_no_rule_set(tree):
    """Only a ``bazel_dep`` at a line's start counts, never one in a comment."""
    (tree / "MODULE.bazel").write_text(
        MODULE + '# bazel_dep(name = "rules_old", version = "1.0")\n'
    )
    assert "rules_old" not in _libraries.used(tree)[_libraries.RULE_SETS]


def test_the_repository_page_names_every_library():
    """The real page, against the real files."""
    assert _libraries.used(ROOT) == _libraries.reviewed(ROOT)


def test_bazel_has_a_row_among_the_pinned_programs():
    """Bazel 9.3.3, its release binary pinned beside pixi and gitleaks, has its
    verdict."""
    assert "bazel" in _libraries.used(ROOT)[_libraries.PROGRAMS]
    assert "bazel" in _libraries.reviewed(ROOT)[_libraries.PROGRAMS]
