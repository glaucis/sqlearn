"""The release wheel: one abi3 wheel per platform, built in isolation, holding
sqlearn, its DuckDB and the one module."""

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests import _justfile
from validation import _wheel

REPO = Path(__file__).resolve().parents[2]

GOOD = (
    "sqlearn/__init__.py",
    "sqlearn/_native.pyi",
    "duckdb/__init__.py",
    "_duckdb.abi3.so",
    "sqlearn-0.1.dev9.dist-info/METADATA",
)


def _wheel_file(tmp_path: Path, name: str, members: tuple[str, ...]) -> Path:
    """A zip named `name` holding `members`, each empty."""
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as archive:
        for member in members:
            archive.writestr(member, "")
    return path


def test_check_wheel_refuses_a_wheel_without_the_module(tmp_path, capsys):
    """No _duckdb binary: no sqlearn to run."""
    wheel = _wheel_file(
        tmp_path,
        "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl",
        tuple(m for m in GOOD if not m.startswith("_duckdb")),
    )
    assert _wheel.main([str(wheel)]) == 1
    out = capsys.readouterr().out
    assert "_duckdb" in out
    assert "Fix:" in out


def test_check_wheel_refuses_two_modules(tmp_path, capsys):
    """Two _duckdb binaries: which one loads depends on the platform."""
    wheel = _wheel_file(
        tmp_path,
        "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl",
        (*GOOD, "_duckdb.cpython-312-darwin.so"),
    )
    assert _wheel.main([str(wheel)]) == 1
    assert "Fix:" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name",
    [
        "sqlearn-0.1.dev9-cp313-cp313-macosx_27_0_arm64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-macosx_14_0_arm64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-macosx_15_0_arm64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_x86_64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-linux_x86_64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-win32.whl",
        "sqlearn-0.1.dev9-cp313-cp313-win_amd64.whl",
    ],
)
def test_check_wheel_refuses_a_wheel_not_tagged_for_release(tmp_path, capsys, name):
    """Not cp312-abi3 on macOS 27 arm64 or manylinux: refused, naming the tag."""
    wheel = _wheel_file(tmp_path, name, GOOD)
    assert _wheel.main([str(wheel)]) == 1
    out = capsys.readouterr().out
    assert name in out
    assert "Fix:" in out


@pytest.mark.parametrize(
    "name",
    [
        "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-manylinux_2_28_aarch64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-win_amd64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-win_arm64.whl",
    ],
)
def test_a_release_tag_passes_the_static_checks(name):
    """The five platforms' tags, the module and the packages there: no
    finding."""
    assert _wheel.static_findings(name, GOOD) == []


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        (
            "sqlearn-1.0.0-cp312-abi3-macosx_27_0_arm64.whl",
            "sqlearn-1.0.0-macosx_27_0_arm64",
        ),
        (
            "sqlearn-1.0.0-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
            "sqlearn-1.0.0-manylinux_2_28_x86_64",
        ),
        ("sqlearn-1.0.0-cp312-abi3-win_arm64.whl", "sqlearn-1.0.0-win_arm64"),
    ],
)
def test_a_release_map_is_named_after_its_wheel(name, stem):
    """The map a release attaches says the version and the platform it is
    of, the newest manylinux tag for Linux's."""
    assert _wheel.asset_stem(name) == stem


def test_release_assets_copy_the_map_and_write_its_build_line(tmp_path, monkeypatch):
    """The map is copied under its release name, and its build line, the
    wheel's sq.version() installed, is written beside it."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-1.0.0-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )
    linker_map = tmp_path / "_duckdb.map"
    linker_map.write_text("# Path: _duckdb.abi3.so\n")
    out = tmp_path / "out"
    monkeypatch.setattr(
        _wheel, "_build_line", lambda path: "sqlearn 1.0.0, DuckDB 2.0.1"
    )
    assert _wheel.main(["--assets", str(wheel), str(linker_map), str(out)]) == 0
    stem = "sqlearn-1.0.0-macosx_27_0_arm64"
    assert (out / f"{stem}.map").read_text() == "# Path: _duckdb.abi3.so\n"
    assert (out / f"{stem}.map.build").read_text() == "sqlearn 1.0.0, DuckDB 2.0.1\n"


@pytest.mark.parametrize("program", ["abi3audit", "sqlearn"])
def test_a_check_that_dies_without_a_word_is_a_failure(
    tmp_path, capsys, monkeypatch, program
):
    """A module that crashes on import says nothing on its way."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )

    def run(command, **given):
        dies = ("abi3audit" in command) == (program == "abi3audit")
        return subprocess.CompletedProcess(command, -11 if dies else 0, "", "")

    monkeypatch.setattr(_wheel.subprocess, "run", run)
    assert _wheel.main([str(wheel)]) == 1
    out = capsys.readouterr().out
    assert "exit -11" in out
    assert "Fix:" in out


def test_both_of_a_failed_checks_streams_are_said(tmp_path, capsys, monkeypatch):
    """abi3audit writes its findings to one, and a trace goes to the other."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )
    monkeypatch.setattr(
        _wheel.subprocess,
        "run",
        lambda command, **given: subprocess.CompletedProcess(
            command, 1, "found\n", "traced\n"
        ),
    )
    assert _wheel.main([str(wheel)]) == 1
    assert capsys.readouterr().out.splitlines()[:4] == [
        *("abi3audit: found", "abi3audit: traced"),
        *("installed: found", "installed: traced"),
    ]


def test_the_wheel_is_checked_installed_by_uv_alone(tmp_path, capsys):
    """The manylinux image has a trial of its own: no flag says it is installed."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )
    assert _wheel.main(["--installed", str(wheel)]) == 1
    assert capsys.readouterr().out.startswith("Fix: ")


def test_a_wheel_that_is_wrong_is_built_again_by_the_one_command(tmp_path, capsys):
    """On every system."""
    assert _wheel.main([str(_wheel_file(tmp_path, "wrong.whl", GOOD))]) == 1
    fix = capsys.readouterr().out.splitlines()[-1]
    assert (
        fix
        == "Fix: build the wheel with just build local package, from a clean checkout"
    )


def _recipe(*args: str) -> subprocess.CompletedProcess[str]:
    """`just <args>`, run from the repository."""
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPO,
    )


def _package(
    tmp_path: Path, system: str, codes: dict[str, int]
) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
    """Run the package's recipe on one system, with a stand-in uv that builds a
    wheel and answers each check by its code; what ran, with the wheel it saw."""
    tools = tmp_path / "bin"
    tools.mkdir()
    checks = {name: code for name, code in codes.items() if name != "--ready"}
    cases = "".join(f"  {name}) exit {code} ;;\n" for name, code in checks.items())
    # The manylinux step puts the wheel it tagged in the built one's place.
    (tools / "uv").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = build ]; then echo "$*" >> "{tmp_path}/calls"; '
        "echo built > dist/a-linux.whl; exit; fi\n"
        'while [ "$1" != python ]; do shift; done\n'
        f'echo "$3 $4" >> "{tmp_path}/calls"\n'
        f'if [ "$4" = --ready ]; then exit {codes.get("--ready", 0)}; fi\n'
        f'if [ "$3" = validation._manylinux ] && '
        f"[ {codes.get('validation._manylinux', 0)} = 0 ]; "
        "then rm dist/a-linux.whl; echo tagged > dist/a-manylinux.whl; fi\n"
        f'case "$3" in\n{cases}esac\n'
    )
    (tools / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    work = tmp_path / "work"
    (work / "dist").mkdir(parents=True)
    (work / "dist" / "old.whl").write_text("an earlier wheel")
    _justfile.copy(work)
    done = subprocess.run(
        ["just", "_package-run"],
        cwd=work,
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return done, (tmp_path / "calls").read_text().splitlines(), work / "dist"


def test_linuxs_wheel_is_tagged_and_tried_before_it_is_checked(tmp_path):
    """What is checked, and remembered, is the wheel that the image left."""
    done, calls, dist = _package(tmp_path, "Linux", {})
    assert done.returncode == 0, done.stderr
    assert calls == [
        "validation._manylinux --ready",
        "build --wheel --no-config",
        "validation._manylinux dist/a-linux.whl",
        "validation._wheel dist/a-manylinux.whl",
        "validation._licences ",
    ]
    assert sorted(p.name for p in dist.iterdir()) == [".checked", "a-manylinux.whl"]
    digest = subprocess.run(
        ["git", "hash-object", str(dist / "a-manylinux.whl")],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert (dist / ".checked").read_text() == digest


def test_no_other_systems_wheel_goes_to_an_image(tmp_path):
    """macOS's is as it was."""
    done, calls, dist = _package(tmp_path, "Darwin", {})
    assert done.returncode == 0, done.stderr
    assert calls[1:] == ["validation._wheel dist/a-linux.whl", "validation._licences "]
    assert (dist / ".checked").exists()


def test_a_linux_wheel_that_was_not_tried_fails(tmp_path):
    """Whatever the other checks say, and by its own code; they run all the same,
    and nothing is remembered."""
    codes = {"validation._manylinux": 3, "validation._wheel": 1}
    done, calls, dist = _package(tmp_path, "Linux", codes)
    assert done.returncode == 3
    assert calls[3:] == ["validation._wheel dist/a-linux.whl", "validation._licences "]
    assert not (dist / ".checked").exists()


def test_a_linux_wheel_that_cannot_be_tried_is_not_built(tmp_path):
    """The build is most of the time: the image comes first."""
    done, calls, _ = _package(tmp_path, "Linux", {"--ready": 1})
    assert done.returncode == 1
    assert calls == ["validation._manylinux --ready"]


@pytest.mark.parametrize("failed", ["_wheel", "_licences"])
@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_a_check_after_it_that_fails_fails_the_package(tmp_path, system, failed):
    """With its code, and nothing is remembered."""
    done, _, dist = _package(tmp_path, system, {f"validation.{failed}": 4})
    assert done.returncode == 4
    assert not (dist / ".checked").exists()


def test_the_package_type_checks_the_wheel_it_builds(tmp_path):
    """A stand-in uv builds a wheel without the module: the real checks refuse
    it, the licences are read all the same, and the type fails."""
    name = "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl"
    bad = _wheel_file(
        tmp_path, name, tuple(m for m in GOOD if not m.startswith("_duckdb"))
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "uname").write_text("#!/bin/sh\necho Darwin\n")
    (tools / "uname").chmod(0o755)
    (tools / "uv").write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{tmp_path}/calls"\n'
        f'if [ "$1" = build ]; then mkdir -p dist; cp "{bad}" dist/; exit; fi\n'
        'while [ "$1" != python ]; do shift; done; shift\n'
        'if [ "$2" = validation._licences ]; then exit 0; fi\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    (tools / "uv").chmod(0o755)
    work = tmp_path / "work"
    (work / "dist").mkdir(parents=True)
    (work / "dist" / "old.whl").write_text("an earlier wheel")
    _justfile.copy(work)
    done = subprocess.run(
        ["just", "_package-run"],
        cwd=work,
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(REPO),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "_duckdb" in done.stdout
    assert "Fix:" in done.stdout
    assert "validation._licences" in (tmp_path / "calls").read_text()
    assert [p.name for p in (work / "dist").iterdir()] == [name]


def test_what_tags_and_tries_the_wheel_reruns_it():
    """A change of the image, of what is asked in it, or of how readelf is found."""
    from validation import _checks

    assert {
        "validation/_manylinux.py",
        "validation/_wheel.py",
        "validation/_llvm.py",
        "tools/images.txt",
    } <= set(_checks.TASKS["package"].inputs)


def test_the_release_assets_recipe_reaches_the_copy(tmp_path):
    """`just release assets` runs validation._wheel, which copies the map:
    a map that is not there stops it there, not in uv's argument parsing."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-1.0.0-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )
    done = _recipe(
        "release",
        "assets",
        str(wheel),
        str(tmp_path / "absent.map"),
        str(tmp_path / "out"),
    )
    assert done.returncode != 0
    assert "FileNotFoundError" in done.stderr, done.stderr
