"""The coverage gate of our C++: the programs it measures, the totals it
reads from llvm-cov, the sources no program compiles, and the floor."""

from pathlib import Path

import pytest

from validation import _coverage


def _export(files: dict[str, tuple[int, int]], totals: dict[str, tuple[int, int]]):
    """Return an llvm-cov export: covered and count of each file's lines, and
    of the totals' lines, regions and branches."""

    def summary(covered: int, count: int) -> dict[str, float]:
        percent = 100.0 * covered / count if count else 0.0
        return {"count": count, "covered": covered, "percent": percent}

    return {
        "type": "llvm.coverage.json.export",
        "data": [
            {
                "files": [
                    {"filename": name, "summary": {"lines": summary(*lines)}}
                    for name, lines in files.items()
                ],
                "totals": {kind: summary(*pair) for kind, pair in totals.items()},
            }
        ],
    }


def test_the_programs_are_the_tests_that_run_a_program_of_the_build(tmp_path):
    """Each test whose command runs a program of the build, once; never a
    must-not-compile test, whose command is cmake."""
    build = tmp_path / "build"
    (build / "fuzz").mkdir(parents=True)
    for name in ("test_core", "test_raw", "fuzz/replay"):
        (build / name).write_text("")
    listing = {
        "tests": [
            {"name": "test_core", "command": [str(build / "test_core")]},
            {"name": "test_raw", "command": [str(build / "test_raw")]},
            {"name": "replay", "command": [str(build / "fuzz/replay"), "/corpus/a"]},
            {"name": "again", "command": [str(build / "test_core"), "--order", "rand"]},
            {"name": "must_not_compile.x", "command": ["/bin/cmake", "--build", "."]},
            {"name": "disabled"},
        ]
    }
    assert _coverage.programs(listing, build) == [
        build / "fuzz/replay",
        build / "test_core",
        build / "test_raw",
    ]


def test_the_totals_are_lines_regions_and_branches():
    """Each kind's covered and count, as llvm-cov counts them."""
    export = _export(
        {"/e/src/core/a.cpp": (9, 10)},
        {"lines": (9, 10), "regions": (3, 4), "branches": (1, 2), "functions": (1, 1)},
    )
    assert _coverage.totals(export) == {
        "lines": (9, 10),
        "regions": (3, 4),
        "branches": (1, 2),
    }


def test_a_source_no_program_compiles_is_unmeasured(tmp_path):
    """A .cpp of engine/src outside bindings/ that is in no program would be
    left out of the totals unseen, so it is named."""
    src = tmp_path / "engine" / "src"
    for name in (
        "core/a.cpp",
        "core/a.hpp",
        "raw/b.cpp",
        "bindings/m.cpp",
        "new/c.cpp",
    ):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text("")
    export = _export(
        {str(src / "core/a.cpp"): (1, 1), str(src / "raw/b.cpp"): (1, 1)},
        {"lines": (2, 2)},
    )
    assert _coverage.unmeasured(src, export) == [src / "new/c.cpp"]


@pytest.mark.parametrize(
    ("platform", "named"), [("darwin", []), ("linux", []), ("win32", ["c_windows"])]
)
def test_a_source_of_another_platform_is_not_unmeasured(
    tmp_path, monkeypatch, platform, named
):
    """No build here compiles a Windows source, so no program here can; on
    Windows one that no program compiles is named like any other."""
    monkeypatch.setattr(_coverage._groups.sys, "platform", platform)
    src = tmp_path / "engine" / "src"
    (src / "raw").mkdir(parents=True)
    (src / "raw" / "c_windows.cpp").write_text("")
    found = _coverage.unmeasured(src, _export({}, {"lines": (2, 2)}))
    assert [path.stem for path in found] == named


def test_the_gate_fails_below_the_floor_of_lines():
    """95 % of lines passes, a line fewer fails; the regions and branches are
    printed, never gated."""
    assert _coverage.passes(
        {"lines": (95, 100), "regions": (0, 10), "branches": (0, 4)}
    )
    assert not _coverage.passes({"lines": (94, 100), "regions": (10, 10)})
    assert not _coverage.passes({"lines": (0, 0)})


def test_the_report_leaves_out_the_bindings_tests_and_libraries():
    """The report reads engine/src alone (so no test, fuzz, bench or
    third-party file), and its regex drops the bindings."""
    arguments = _coverage.report_arguments(
        Path("/e"), Path("/e/build/coverage/x.profdata"), [Path("/p/a"), Path("/p/b")]
    )
    assert arguments == [
        "-instr-profile=/e/build/coverage/x.profdata",
        "-ignore-filename-regex=/src/bindings/",
        "/p/a",
        "-object",
        "/p/b",
        "/e/src",
    ]


def test_a_header_of_the_virtual_includes_counts_under_its_source_path():
    """Bazel compiles a group's header from its _virtual_includes folder, so
    llvm-cov names it there; each such folder maps back to the group's own
    folder under engine/src, and nothing else is mapped."""
    root = Path("/r")
    built = "/r/bazel-out/darwin_arm64-fastbuild-coverage/bin/engine/src"
    names = [
        f"{built}/raw/_virtual_includes/raw/raw/borrowed.hpp",
        f"{built}/raw/_virtual_includes/raw/raw/buffer.hpp",
        f"{built}/core/_virtual_includes/core_isolated_headers/core/version.hpp",
        f"{built}/core/_virtual_includes/build_identity/build_identity.hpp",
        "/r/engine/src/raw/buffer.cpp",
        "/r/engine/tests/raw/test_buffer.cpp",
    ]
    assert _coverage.equivalences(names, root) == [
        f"-path-equivalence={built}/core/_virtual_includes/core_isolated_headers/core,"
        "/r/engine/src/core",
        f"-path-equivalence={built}/raw/_virtual_includes/raw/raw,/r/engine/src/raw",
    ]


def test_a_profile_folder_with_no_profile_fails_as_nothing_ran(tmp_path, capsys):
    """No program wrote a profile, so nothing was measured: the gate fails
    before it reads anything, rather than pass on no line."""
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    program = tmp_path / "test_core"
    program.write_text("")
    found = _coverage.measure(
        profiles, [program], tmp_path / "engine" / "src", tmp_path / "work"
    )
    assert found == 1
    assert "nothing was measured" in capsys.readouterr().err


def test_a_gate_with_no_program_fails_as_nothing_ran(tmp_path, capsys):
    """A profile with no program to read it measures nothing either."""
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "1-2.profraw").write_text("")
    found = _coverage.measure(profiles, [], tmp_path / "src", tmp_path / "work")
    assert found == 1
    assert "nothing was measured" in capsys.readouterr().err


def test_a_report_of_no_line_says_it_measured_no_file():
    """llvm-cov's totals of no line (no file of engine/src matched) fail with
    their own reason, not as a share below the floor."""
    assert _coverage.why_failed({"lines": (0, 0)}) == "no file"
    assert _coverage.why_failed({"lines": (94, 100)}) == "below the floor"
    assert _coverage.why_failed({"lines": (95, 100)}) is None


def test_the_programs_run_with_their_profiles_and_without_bazels_protocol(
    tmp_path, monkeypatch
):
    """Each program runs with its arguments, its profile in the folder given
    (one file a process and a module), and without Bazel's test protocol,
    whose one XML report and exit file every program would share."""
    monkeypatch.setenv("XML_OUTPUT_FILE", str(tmp_path / "test.xml"))
    monkeypatch.setenv("TEST_PREMATURE_EXIT_FILE", str(tmp_path / "exit"))
    seen = tmp_path / "seen"
    program = tmp_path / "program"
    program.write_text(
        "#!/bin/sh\n"
        f'echo "$* ${{LLVM_PROFILE_FILE}} ${{XML_OUTPUT_FILE:-none}} '
        f'${{TEST_PREMATURE_EXIT_FILE:-none}}" >> {seen}\n'
    )
    program.chmod(0o755)
    profiles = tmp_path / "profiles"
    assert _coverage.run_programs([[program], [program, "a", "b"]], profiles) == 0
    profile = profiles / "%p-%m.profraw"
    assert seen.read_text().splitlines() == [
        f" {profile} none none",
        f"a b {profile} none none",
    ]


def test_a_program_that_fails_fails_the_gate(tmp_path, capsys):
    """A failing test program fails the gate with its code, naming it."""
    program = tmp_path / "test_raw"
    program.write_text("#!/bin/sh\nexit 3\n")
    program.chmod(0o755)
    found = _coverage.run_programs([[program]], tmp_path / "profiles")
    assert found == 3
    assert "test_raw" in capsys.readouterr().err


def test_a_header_the_mapping_cannot_place_is_named(tmp_path):
    """A header of a group's _virtual_includes whose include prefix is not
    the group's name would be left out of the totals unseen: it is named; a
    header Bazel generates, with no file in the group's folder, is not."""
    built = f"{tmp_path}/bazel-out/x/bin/engine/src"
    (tmp_path / "engine" / "src" / "raw").mkdir(parents=True)
    (tmp_path / "engine" / "src" / "raw" / "buffer.hpp").write_text("")
    names = [
        f"{built}/raw/_virtual_includes/raw/raw/buffer.hpp",
        f"{built}/raw/_virtual_includes/raw_other/other/buffer.hpp",
        f"{built}/core/_virtual_includes/build_identity/build_identity.hpp",
    ]
    assert _coverage.unplaced(names, tmp_path) == [
        f"{built}/raw/_virtual_includes/raw_other/other/buffer.hpp"
    ]
