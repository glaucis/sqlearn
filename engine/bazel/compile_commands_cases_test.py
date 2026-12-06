"""clangd's compile database, as Bazel's run target writes it.

engine/bazel/compile_commands.py writes `compile_commands.json` at the
checkout's root from the units of the clang-tidy tests (engine/bazel/tidy.bzl,
the one list engine/bazel/checks.bzl gathers). These cases hold, on a fixture
of two units: each entry's three fields (`directory` the execution root found
through the checkout's `bazel-out` link, `file` the source in the checkout,
`arguments` the unit's line through compile_lines.rewrite, the source tree's
folders in the checkout); a group's headers read at their source paths; a
run outside `bazel run`, a checkout with no `bazel-out` link, and a unit the
mapping cannot place, each refused with its `Fix:` line and nothing written.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import compile_commands
import pytest

OUT = "bazel-out/darwin_arm64-fastbuild-dev/bin"
CORE = f"{OUT}/engine/src/core/_virtual_includes/core"
RAW = f"{OUT}/engine/src/raw/_virtual_includes/raw"
COMPILER = "external/+sq_apple_clang+sq_apple_clang/bin/clang++"


def _unit(source: str, *includes: str, inputs: list[str]) -> dict:
    """Return a unit's file as tidy.bzl writes it, its runfiles left out."""
    return {
        "arguments": [
            COMPILER,
            "-iquote",
            ".",
            "-iquote",
            OUT,
            *includes,
            "-std=c++23",
            "-c",
            source,
            "-o",
            f"{OUT}/{source}.o",
            "-Xclang",
            f"-fmodule-map-file={OUT}/engine/src/core/core.cppmap",
            "-fmodules-strict-decluse",
        ],
        "inputs": {path: f"_main/{path}" for path in [source, *inputs]},
        "source": source,
    }


ERROR = _unit(
    "engine/src/core/error.cpp",
    f"-I{CORE}",
    inputs=[f"{CORE}/core/error.hpp", "engine/src/core/error.hpp"],
)
BUFFER = _unit(
    "engine/tests/raw/test_buffer.cpp",
    f"-I{CORE}",
    f"-I{RAW}",
    inputs=[
        f"{CORE}/core/error.hpp",
        "engine/src/core/error.hpp",
        f"{RAW}/raw/buffer.hpp",
        "engine/src/raw/buffer.hpp",
    ],
)


@pytest.fixture
def places(tmp_path: Path) -> tuple[Path, Path]:
    """Return a checkout whose `bazel-out` link leads into an execution root."""
    execroot = tmp_path / "output" / "execroot" / "_main"
    (execroot / "bazel-out").mkdir(parents=True)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "bazel-out").symlink_to(execroot / "bazel-out")
    return checkout, execroot


def test_the_execution_root_is_found_through_the_bazel_out_link(
    places: tuple[Path, Path],
) -> None:
    """The link's target's folder is the execution root."""
    checkout, execroot = places
    assert compile_commands.execution_root(checkout) == execroot.resolve()


def test_each_unit_gives_one_entry_of_three_fields(places: tuple[Path, Path]) -> None:
    """directory, file and arguments, the file the source in the checkout."""
    checkout, execroot = places
    entries = compile_commands.entries([ERROR, BUFFER], execroot, checkout)
    assert [sorted(e) for e in entries] == [["arguments", "directory", "file"]] * 2
    assert [e["directory"] for e in entries] == [str(execroot)] * 2
    assert [e["file"] for e in entries] == [
        str(checkout / "engine/src/core/error.cpp"),
        str(checkout / "engine/tests/raw/test_buffer.cpp"),
    ]


def test_a_groups_headers_are_read_at_their_source_paths_in_the_checkout(
    places: tuple[Path, Path],
) -> None:
    """engine/src in the checkout, before the groups' virtual folders."""
    checkout, execroot = places
    line = compile_commands.entries([BUFFER], execroot, checkout)[0]["arguments"]
    sources = f"-I{checkout}/engine/src"
    assert line.count(sources) == 1
    assert line.index(sources) < line.index(f"-I{CORE}") < line.index(f"-I{RAW}")
    assert line[line.index("-c") + 1] == str(
        checkout / "engine/tests/raw/test_buffer.cpp"
    )


def test_the_layering_goes_and_bazels_own_folders_stay_in_the_execution_root(
    places: tuple[Path, Path],
) -> None:
    """No module map; bazel-out relative; `.` and the compiler absolute."""
    checkout, execroot = places
    line = compile_commands.entries([ERROR], execroot, checkout)[0]["arguments"]
    assert not [a for a in line if a.startswith("-fmodule") or a == "-Xclang"]
    quoted = [line[i + 1] for i, a in enumerate(line) if a == "-iquote"]
    assert quoted == [str(checkout), OUT]
    assert f"-I{CORE}" in line
    assert line[0] == str(execroot / COMPILER)


def test_a_unit_the_mapping_cannot_place_is_refused(places: tuple[Path, Path]) -> None:
    """compile_lines' refusal reaches the writer."""
    checkout, execroot = places
    unplaced = _unit(
        "engine/src/raw/buffer.cpp",
        f"-I{RAW}",
        inputs=[f"{RAW}/prefixed/raw/buffer.hpp", "engine/src/raw/buffer.hpp"],
    )
    with pytest.raises(compile_commands.compile_lines.UnplacedError):
        compile_commands.entries([unplaced], execroot, checkout)


def test_two_units_of_one_source_are_refused(places: tuple[Path, Path]) -> None:
    """One source, one entry: a second unit of it is refused."""
    checkout, execroot = places
    with pytest.raises(compile_commands.RefusedError, match="Fix:"):
        compile_commands.entries([ERROR, ERROR], execroot, checkout)


def _run(
    units: list[dict], tmp_path: Path, env: dict[str, str]
) -> subprocess.CompletedProcess:
    paths = []
    for index, unit in enumerate(units):
        path = tmp_path / f"unit_{index}.json"
        path.write_text(json.dumps(unit))
        paths.append(str(path))
    return subprocess.run(
        [sys.executable, str(Path(str(compile_commands.__file__))), *paths],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_run_writes_the_database_at_the_checkouts_root(
    places: tuple[Path, Path], tmp_path: Path
) -> None:
    """The run writes the entries there, and nothing else."""
    checkout, execroot = places
    done = _run([ERROR, BUFFER], tmp_path, {"BUILD_WORKSPACE_DIRECTORY": str(checkout)})
    assert done.returncode == 0, done.stderr
    written = json.loads((checkout / "compile_commands.json").read_text())
    assert written == compile_commands.entries(
        [ERROR, BUFFER], execroot.resolve(), checkout
    )
    assert sorted(p.name for p in checkout.iterdir()) == [
        "bazel-out",
        "compile_commands.json",
    ]


def test_a_run_outside_bazel_run_is_refused(tmp_path: Path) -> None:
    """With no BUILD_WORKSPACE_DIRECTORY, the Fix: names bazel run."""
    done = _run([ERROR], tmp_path, {})
    assert done.returncode == 1
    assert "Fix: tools/bin/bazel run //engine/bazel:compile_commands" in done.stderr


def test_a_checkout_with_no_bazel_out_link_is_refused(tmp_path: Path) -> None:
    """With no bazel-out link, the Fix: names bazel build; nothing written."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    done = _run([ERROR], tmp_path, {"BUILD_WORKSPACE_DIRECTORY": str(checkout)})
    assert done.returncode == 1
    assert "Fix: tools/bin/bazel build //..." in done.stderr
    assert list(checkout.iterdir()) == []


def test_a_refused_unit_writes_nothing(
    places: tuple[Path, Path], tmp_path: Path
) -> None:
    """A refusal leaves no database behind."""
    checkout, _ = places
    done = _run([ERROR, ERROR], tmp_path, {"BUILD_WORKSPACE_DIRECTORY": str(checkout)})
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert not (checkout / "compile_commands.json").exists()


if __name__ == "__main__":
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    sys.exit(
        pytest.main(
            [__file__, "-p", "no:cacheprovider", "-q", "--basetemp", str(basetemp)]
        )
    )
