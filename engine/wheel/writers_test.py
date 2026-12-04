"""The two writers refuse what they cannot write, each with a Fix: line.

//engine/wheel:writers_test loads engine/bazel/wheel.py (the packer) and
engine/bazel/metadata.py by path and gives each a bad input: the packer a
scratch site folder of each bad shape, metadata.py a bad [project]. It runs
pytest on this file:

    writers_test.py <wheel.py> <metadata.py>
"""

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

PROJECT = {
    "name": "sqlearn",
    "dynamic": ["version"],
    "description": "A summary.",
    "readme": "README.md",
    "license": "Apache-2.0",
    "requires-python": ">=3.12",
    "authors": [{"name": "A Name", "email": "a@example.org"}],
}
"""A [project] metadata.py writes."""

TAG = "cp312-abi3-macosx_27_0_arm64"


def _load(name: str) -> ModuleType:
    """Return the writer `name` (wheel, metadata) loaded from its path."""
    spec = importlib.util.spec_from_file_location(
        name, os.environ[f"SQ_{name.upper()}"]
    )
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """Return a site folder the packer packs: METADATA alone, and the binary."""
    folder = tmp_path / "site"
    (folder / "sqlearn-1.0.dist-info").mkdir(parents=True)
    (folder / "sqlearn-1.0.dist-info" / "METADATA").write_text("M\n")
    (folder / "_duckdb.abi3.so").write_bytes(b"binary")
    return folder


@pytest.fixture
def licence(tmp_path: Path) -> Path:
    """Return one licence file."""
    path = tmp_path / "LICENSE"
    path.write_text("L\n")
    return path


def _packer_refuses(site: Path, licences: list[Path], said: str) -> None:
    """members() stops with `said` and a Fix: line."""
    with pytest.raises(SystemExit) as raised:
        _load("wheel").members(site, "1.0", TAG, licences)
    assert "Fix:" in str(raised.value.code)
    assert said in str(raised.value.code)


def test_a_sound_site_is_packed(site: Path, licence: Path) -> None:
    """The site's files, WHEEL and the licence."""
    assert sorted(_load("wheel").members(site, "1.0", TAG, [licence])) == [
        "_duckdb.abi3.so",
        "sqlearn-1.0.dist-info/METADATA",
        "sqlearn-1.0.dist-info/WHEEL",
        "sqlearn-1.0.dist-info/licenses/LICENSE",
    ]


def test_a_dist_info_of_another_version_is_refused(site: Path, licence: Path) -> None:
    """The site's dist-info names another version than the wheel's."""
    (site / "sqlearn-1.0.dist-info").rename(site / "sqlearn-2.0.dist-info")
    _packer_refuses(site, [licence], "sqlearn-2.0.dist-info")


def test_a_dist_info_holding_more_than_metadata_is_refused(
    site: Path, licence: Path
) -> None:
    """The wheel writes WHEEL itself: the site's would be a second."""
    (site / "sqlearn-1.0.dist-info" / "WHEEL").write_text("W\n")
    _packer_refuses(site, [licence], "not METADATA alone")


def test_two_licences_of_one_name_are_refused(
    site: Path, licence: Path, tmp_path: Path
) -> None:
    """Both would land at one place under licenses/."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "LICENSE").write_text("L2\n")
    _packer_refuses(site, [licence, other / "LICENSE"], "Two licences")


def test_a_site_without_the_binary_is_refused(site: Path, licence: Path) -> None:
    """No _duckdb.abi3.so: no sqlearn to run."""
    (site / "_duckdb.abi3.so").unlink()
    _packer_refuses(site, [licence], "_duckdb.abi3.so")


def _metadata_refuses(project: dict, said: str) -> None:
    """metadata() stops with `said` and a Fix: line."""
    with pytest.raises(SystemExit) as raised:
        _load("metadata").metadata(project, "readme\n", "1.0")
    assert "Fix:" in str(raised.value.code)
    assert said in str(raised.value.code)


def test_a_sound_project_is_written() -> None:
    """Its author and licence, each one line."""
    text = _load("metadata").metadata(PROJECT, "readme\n", "1.0")
    assert "Author-Email: A Name <a@example.org>\n" in text
    assert "License-Expression: Apache-2.0\n" in text


def test_a_licence_that_is_not_a_string_is_refused() -> None:
    """A table ({text = ...}) is no SPDX expression."""
    _metadata_refuses({**PROJECT, "license": {"text": "Apache-2.0"}}, "license")


@pytest.mark.parametrize("name", ["Name, Jr", "Name <x>", "Name >"])
def test_an_author_name_with_a_comma_or_bracket_is_refused(name: str) -> None:
    """Author-Email is one list of "name <email>", split on commas."""
    authors = [{"name": name, "email": "a@example.org"}]
    _metadata_refuses({**PROJECT, "authors": authors}, name)


if __name__ == "__main__":
    os.environ["SQ_WHEEL"] = str(Path(sys.argv[1]).absolute())
    os.environ["SQ_METADATA"] = str(Path(sys.argv[2]).absolute())
    here = Path(__file__).absolute()
    sys.exit(
        pytest.main(
            [
                str(here),
                "-p",
                "no:cacheprovider",
                "--rootdir",
                str(here.parent),
                # pytest's temporary folders in the test's own, as
                # engine/bazel/pytest_main.py puts them: the shared default
                # root's clean-up races other runs.
                "--basetemp",
                str(Path(os.environ["TEST_TMPDIR"]) / "pytest"),
            ]
        )
    )
