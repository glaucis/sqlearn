"""The release wheel: one abi3 wheel per platform, built in isolation, holding
sqlearn, its DuckDB and the one module."""

import base64
import hashlib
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


STAND_IN = {
    "_duckdb.abi3.so": "",
    "duckdb/__init__.py": (
        "class _Result:\n"
        "    def fetchall(self):\n"
        "        return [(n,) for n in ('core_functions', 'json', 'parquet', 'icu')]\n"
        "\n\n"
        "class _Connection:\n"
        "    def execute(self, query):\n"
        "        return _Result()\n"
        "\n\n"
        "def connect():\n"
        "    return _Connection()\n"
    ),
    "sqlearn/__init__.py": (
        "import sq_dependency\n\n\n"
        "def version():\n"
        "    return 'sqlearn 0.1.dev9, DuckDB 2.0.1'\n"
    ),
    "sqlearn-0.1.dev9.dist-info/METADATA": (
        "Metadata-Version: 2.4\nName: sqlearn\nVersion: 0.1.dev9\n"
    ),
}
"""A stand-in sqlearn and duckdb that answer `_wheel.SMOKE`; sqlearn imports
a dependency, found only through the site-packages folders given."""

STAND_IN_NAME = "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl"


def _hash(data: bytes) -> str:
    """A RECORD's hash of `data`: sha256, urlsafe base64 without padding."""
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _recorded_wheel(
    tmp_path: Path,
    members: dict[str, str],
    unrecorded: dict[str, str] | None = None,
    hashes: dict[str, str] | None = None,
) -> Path:
    """A wheel of `members` with its RECORD, and `unrecorded` beside them.

    `hashes` gives a member a hash in RECORD other than its own.
    """
    path = tmp_path / STAND_IN_NAME
    record = "sqlearn-0.1.dev9.dist-info/RECORD"
    lines = []
    with zipfile.ZipFile(path, "w") as archive:
        for member, text in members.items():
            data = text.encode()
            archive.writestr(member, data)
            lines.append(
                f"{member},{(hashes or {}).get(member, _hash(data))},{len(data)}"
            )
        for member, text in (unrecorded or {}).items():
            archive.writestr(member, text)
        archive.writestr(record, "".join(f"{x}\n" for x in [*lines, f"{record},,"]))
    return path


def _dependency(tmp_path: Path) -> Path:
    """A site-packages folder holding the stand-in's one dependency."""
    folder = tmp_path / "dependencies"
    folder.mkdir()
    (folder / "sq_dependency.py").write_text("")
    return folder


def _failing_uv(tmp_path: Path, monkeypatch) -> Path:
    """A `uv` first on PATH that fails and leaves a mark when it is run."""
    folder = tmp_path / "uv_bin"
    folder.mkdir()
    mark = tmp_path / "uv_ran"
    uv = folder / "uv"
    uv.write_text(f"#!/bin/sh\ntouch '{mark}'\nexit 97\n")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return mark


def test_a_wheel_is_installed_from_its_record_without_uv(tmp_path, capsys, monkeypatch):
    """With --site-packages the wheel is installed from its RECORD into an
    environment of this Python's, its dependencies beside it, and the smoke
    runs there: no uv is started."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    mark = _failing_uv(tmp_path, monkeypatch)
    # The stand-in's module is no binary abi3audit can read.
    monkeypatch.setattr(_wheel, "_abi3audit", lambda path: [])
    argv = ["--site-packages", str(_dependency(tmp_path)), str(wheel)]
    assert _wheel.main(argv) == 0, capsys.readouterr().out
    assert capsys.readouterr().out == f"{STAND_IN_NAME}: sound\n"
    assert not mark.exists()


def test_an_installed_wheel_is_its_members_and_its_dependencies(tmp_path):
    """install writes each member into the environment's site-packages and
    names the folders given in sq_dependencies.pth; it returns its Python."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    dependencies = _dependency(tmp_path)
    python = _wheel.install(wheel, tmp_path / "env", [dependencies])
    done = subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "import sqlearn, sq_dependency; print(sqlearn.__file__); "
            "print(sq_dependency.__file__)",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    sqlearn_file, dependency_file = done.stdout.splitlines()
    site = Path(sqlearn_file).parents[1]
    assert site.parts[-1] == "site-packages"
    assert Path(sqlearn_file).is_relative_to(tmp_path / "env")
    assert Path(dependency_file) == dependencies / "sq_dependency.py"
    assert (site / "sq_dependencies.pth").read_text() == f"{dependencies}\n"
    for member, text in STAND_IN.items():
        assert (site / member).read_text() == text


def test_a_member_not_in_the_record_is_refused(tmp_path):
    """A member RECORD does not name is refused, naming it, before anything
    is installed."""
    wheel = _recorded_wheel(tmp_path, STAND_IN, unrecorded={"sqlearn/extra.py": ""})
    with pytest.raises(ValueError, match="Fix:") as raised:
        _wheel.install(wheel, tmp_path / "env", [])
    assert "sqlearn/extra.py" in str(raised.value)
    assert not (tmp_path / "env").exists()


def test_a_member_whose_hash_differs_is_refused(tmp_path):
    """A member whose bytes are not RECORD's hash is refused, naming it,
    before anything is installed."""
    wrong = _hash(b"something else")
    wheel = _recorded_wheel(tmp_path, STAND_IN, hashes={"sqlearn/__init__.py": wrong})
    with pytest.raises(ValueError, match="Fix:") as raised:
        _wheel.install(wheel, tmp_path / "env", [])
    assert "sqlearn/__init__.py" in str(raised.value)
    assert not (tmp_path / "env").exists()


def test_a_record_row_whose_file_is_missing_is_refused(tmp_path):
    """A file RECORD names but the wheel does not hold is refused, naming
    it, before anything is installed."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    with zipfile.ZipFile(wheel) as archive:
        kept = {n: archive.read(n) for n in archive.namelist()}
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, data in kept.items():
            if name != "sqlearn/__init__.py":
                archive.writestr(name, data)
    with pytest.raises(ValueError, match="Fix:") as raised:
        _wheel.install(wheel, tmp_path / "env", [])
    assert "sqlearn/__init__.py" in str(raised.value)
    assert not (tmp_path / "env").exists()


def test_an_environment_that_exists_is_not_installed_into(tmp_path):
    """install makes its environment: a folder already there is refused,
    and left as it was."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    there = tmp_path / "env"
    there.mkdir()
    (there / "kept").write_text("kept")
    with pytest.raises(FileExistsError, match="Fix:"):
        _wheel.install(wheel, there, [])
    assert [p.name for p in there.iterdir()] == ["kept"]


def test_the_installed_check_imports_nothing_of_the_checkout(
    tmp_path, capsys, monkeypatch
):
    """A sqlearn/ and a duckdb/ in the current folder, as in the checkout,
    are not the ones the smoke imports."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    here = tmp_path / "checkout"
    for package in ("sqlearn", "duckdb"):
        (here / package).mkdir(parents=True)
        (here / package / "__init__.py").write_text(
            f"raise SystemExit('the checkout\\'s {package} was imported')\n"
        )
    monkeypatch.chdir(here)
    # A PYTHONPATH naming the checkout too: the smoke's -I ignores it.
    monkeypatch.setenv("PYTHONPATH", str(here))
    monkeypatch.setattr(_wheel, "_abi3audit", lambda path: [])
    argv = ["--site-packages", str(_dependency(tmp_path)), str(wheel)]
    assert _wheel.main(argv) == 0, capsys.readouterr().out
