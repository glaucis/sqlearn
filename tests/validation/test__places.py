"""Tests of the table of GitHub's places (``validation._places``).

The justfile read is the repository's own: what the table names must exist.
"""

from pathlib import Path

import pytest

from validation import _command, _places, _words

REPO = Path(__file__).resolve().parents[2]
LOCKED = REPO / "tools" / ".pixi" / "envs" / "default" / "bin"
EVERY = [f"{s}-{p}" for s, ps in _words.SYSTEMS.items() for p in ps]


def pieces(place):
    """Each ``task type`` the place's machines run, ``all`` spelled out."""
    found = set()
    for machine in _places.PLACES[place].machines:
        for stage in machine.stages:
            for one in stage:
                task, *named = one.words
                types = list(_command.types(REPO, task)) if "all" in named else named
                found |= {f"{task} {name}" for name in types}
    return found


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


@pytest.mark.parametrize("place", EVERY)
def test_every_piece_exists_there(place):
    """A type that does not exist on a system would be left out, silently. The
    checks on macOS are asked for whole, and macOS has every one of them."""
    system = place.partition("-")[0]
    for piece in pieces(place):
        task, name = piece.split()
        assert system in _command.types(REPO, task)[name].systems, piece


@pytest.mark.parametrize("place", EVERY)
def test_every_option_is_one_a_command_takes(place):
    """Every option is one a command takes."""
    for machine in _places.PLACES[place].machines:
        for one in (one for stage in machine.stages for one in stage):
            for option in one.options:
                assert option.partition("=")[0] in _command.OPTIONS


def test_no_machines_name_begins_another():
    """A cache is found by the beginning of its key (§6.5)."""
    names = {m.name for p in _places.PLACES.values() for m in p.machines}
    names |= set(_places.SLOTS)
    assert not [
        (a, b) for a in names for b in names if a != b and b.startswith(f"{a}-")
    ]
    assert all(name.isalpha() for name in names)


def test_macos_proves_everything_verify_runs():
    """A type added later is in a machine, or this fails. The wheel has its own
    workflow."""
    everything = {
        f"{task} {kind.name}"
        for task in _command.VERIFIED
        for kind in _command.types(REPO, task).values()
        if not kind.by_hand
    }
    assert pieces("macos-arm64") == everything - {"build package"}


@pytest.mark.parametrize("place", ["linux-x64", "linux-arm64"])
def test_linux_runs_what_it_ran(place):
    """Linux runs what it ran."""
    assert pieces(place) == {
        "build module",
        "check lockfile",
        "test engine",
        "test sanitize",
        "test python",
    }


@pytest.mark.parametrize("place", ["windows-x64", "windows-arm64"])
def test_windows_runs_its_three_builds_and_the_python(place):
    """Windows runs its three builds and the python."""
    (machine,) = _places.PLACES[place].machines
    assert pieces(place) == {"build module", "test engine", "test python"}
    assert [
        one.options
        for stage in machine.stages
        for one in stage
        if one.words == ("test", "engine")
    ] == [("flavor=release",), ("flavor=debug",), ("flavor=dev",)]


@pytest.mark.parametrize("place", EVERY)
def test_the_module_is_built_before_anything(place):
    """The module is built before anything."""
    for machine in _places.PLACES[place].machines:
        assert [one.words for one in machine.stages[0]] == [("build", "module")]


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


def test_a_machine_is_found_by_its_place_and_name():
    """A machine is found by its place and name."""
    assert _places.machine("macos-arm64", "slow").name == "slow"


@pytest.mark.parametrize(
    ("place", "name"), [("linux-x64", "slow"), ("mars-x64", "proof")]
)
def test_a_machine_that_is_not_there_is_refused(place, name):
    """A machine that is not there is refused."""
    with pytest.raises(_words.Refused, match=f"{place} has no machine {name}"):
        _places.machine(place, name)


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
