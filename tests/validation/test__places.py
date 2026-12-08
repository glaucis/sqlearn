"""Tests of the table of GitHub's places (``validation._places``).

The justfile read is the repository's own: what the table names must exist.
"""

from pathlib import Path

import pytest

from validation import _command, _places, _words

REPO = Path(__file__).resolve().parents[2]
LOCKED = REPO / "tools" / ".pixi" / "envs" / "default" / "bin"
EVERY = [f"{s}-{p}" for s, ps in _words.SYSTEMS.items() for p in ps]


def test_the_places_are_the_words_places():
    """The places are the words places."""
    assert list(_places.PLACES) == EVERY


@pytest.mark.parametrize(
    ("place", "runner"),
    [
        ("macos-arm64", "xcode-27"),
        ("linux-x64", "ubuntu-24.04"),
        ("linux-arm64", "ubuntu-24.04-arm"),
        ("windows-x64", "windows-2025"),
        ("windows-arm64", "windows-11-arm"),
    ],
)
def test_a_place_is_one_of_githubs_runners(place, runner):
    """A place is one of githubs runners."""
    assert _places.PLACES[place].runner == runner


@pytest.mark.parametrize(
    ("place", "env"),
    [
        ("macos-arm64", {}),
        (
            "linux-x64",
            {"CC": f"{LOCKED}/clang", "CXX": f"{LOCKED}/clang++"},
        ),
        ("windows-arm64", {"CC": "cl", "CXX": "cl", "CMAKE_GENERATOR": "Ninja"}),
    ],
)
def test_a_place_has_the_compilers_it_had(place, env):
    """A place has the compilers it had."""
    assert dict(_places.PLACES[place].env) == env


def test_a_linux_place_names_one_compiler():
    """Both processors, C and C++, one Clang; nothing names another LLVM."""
    x64, arm64 = (_places.PLACES[f"linux-{p}"].env for p in ("x64", "arm64"))
    assert dict(x64) == dict(arm64)
    assert {str(Path(program).parent) for program in x64.values()} == {str(LOCKED)}


def test_everywhere_leaves_out_the_staged_places():
    """Everywhere leaves out the staged places."""
    assert _places.chosen(EVERY) == (
        ["macos-arm64", "linux-x64", "linux-arm64"],
        ["windows-x64", "windows-arm64"],
    )


@pytest.mark.parametrize("named", [["windows-x64"], ["windows-x64", "windows-arm64"]])
def test_a_staged_place_runs_by_its_own_name(named):
    """A staged place runs by its own name."""
    assert _places.chosen(named) == (named, [])


def test_bazel_has_macos_linux_and_windows_each_runner_once():
    """bazel.yml's places (macOS since part 7b's task 11): each a place of
    the table, and no runner's label serves two of them."""
    assert _places.BAZEL == (
        "macos-arm64",
        "linux-x64",
        "linux-arm64",
        "windows-x64",
        "windows-arm64",
    )
    runners = [_places.PLACES[name].runner for name in _places.BAZEL]
    assert runners == [
        "xcode-27",
        "ubuntu-24.04",
        "ubuntu-24.04-arm",
        "windows-2025",
        "windows-11-arm",
    ]


def test_windows_stays_staged():
    """Outside everywhere until #89's stages 3 and 4 (ruling 27)."""
    assert [n for n, p in _places.PLACES.items() if p.staged] == [
        "windows-x64",
        "windows-arm64",
    ]


def test_a_places_environment_is_written_for_the_steps_after(tmp_path):
    """The prepare action's `just runner env`: appended to the job's file,
    once a name."""
    out = tmp_path / "github.env"
    out.write_text("before=1\n")
    env = {"GITHUB_ENV": str(out)}
    assert _places.cli(["env", "windows-x64"], env) == 0
    assert out.read_text() == "before=1\nCC=cl\nCXX=cl\nCMAKE_GENERATOR=Ninja\n"


@pytest.mark.parametrize("argv", [["env", "mars-x64"], ["run", "x"], ["env"]])
def test_words_that_name_no_places_environment_write_nothing(tmp_path, argv):
    """Refused with the commands' code, and nothing written."""
    out = tmp_path / "github.env"
    assert _places.cli(argv, {"GITHUB_ENV": str(out)}) == _command.REFUSED
    assert not out.exists()
