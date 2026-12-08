"""The release wheel: one abi3 wheel per platform, built in isolation, holding
sqlearn, its DuckDB and the one module."""

import base64
import hashlib
import os
import subprocess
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
    linker_map.write_text(BAZEL_MAP)
    out = tmp_path / "out"
    monkeypatch.setattr(
        _wheel, "_build_line", lambda path: "sqlearn 1.0.0, DuckDB 2.0.1"
    )
    assert _wheel.main(["--assets", str(wheel), str(linker_map), str(out)]) == 0
    stem = "sqlearn-1.0.0-macosx_27_0_arm64"
    assert (out / f"{stem}.map").read_text() == BAZEL_MAP
    assert (out / f"{stem}.map.build").read_text() == "sqlearn 1.0.0, DuckDB 2.0.1\n"


BAZEL_MAP = (
    "# Path: bazel-out/darwin_arm64-fastbuild-release/bin/engine/module/"
    "_duckdb.abi3.so\n# Object files:\n"
    "[  1] bazel-out/darwin_arm64-fastbuild-release/bin/engine/module/"
    "libregistration.lo(registration_loader.o)\n"
)
"""The head of Bazel's map of the module (//engine/module:_duckdb.map)."""


@pytest.mark.parametrize(
    "text",
    [
        "# Path: /w/build/cpython-312/_duckdb.abi3.so\n# Object files:\n"
        "[  1] CMakeFiles/_duckdb.dir/registration_loader.o\n",
        "",
    ],
    ids=["cmakes", "empty"],
)
def test_a_release_map_is_bazels_map_of_the_module(tmp_path, monkeypatch, capsys, text):
    """A map that is not Bazel's link of the module (CMake's, or none) is
    refused, nothing written: the crash report reads Bazel's object paths."""
    wheel = _wheel_file(
        tmp_path, "sqlearn-1.0.0-cp312-abi3-macosx_27_0_arm64.whl", GOOD
    )
    linker_map = tmp_path / "_duckdb.map"
    linker_map.write_text(text)
    out = tmp_path / "out"
    monkeypatch.setattr(_wheel, "_build_line", lambda path: "unused")
    assert _wheel.main(["--assets", str(wheel), str(linker_map), str(out)]) == 1
    said = capsys.readouterr().out
    assert "is not Bazel's map of the module" in said
    assert "Fix:" in said
    assert not out.exists()


@pytest.mark.parametrize("program", ["abi3audit", "sqlearn"])
def test_a_check_that_dies_without_a_word_is_a_failure(
    tmp_path, capsys, monkeypatch, program
):
    """A module that crashes on import says nothing on its way."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)

    def run(command, **given):
        dies = ("abi3audit" in command) == (program == "abi3audit")
        return subprocess.CompletedProcess(command, -11 if dies else 0, "", "")

    monkeypatch.setattr(_wheel.subprocess, "run", run)
    argv = ["--site-packages", str(_dependency(tmp_path)), str(wheel)]
    assert _wheel.main(argv) == 1
    out = capsys.readouterr().out
    assert "exit -11" in out
    assert "Fix:" in out


def test_both_of_a_failed_checks_streams_are_said(tmp_path, capsys, monkeypatch):
    """abi3audit writes its findings to one, and a trace goes to the other."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    monkeypatch.setattr(
        _wheel.subprocess,
        "run",
        lambda command, **given: subprocess.CompletedProcess(
            command, 1, "found\n", "traced\n"
        ),
    )
    argv = ["--site-packages", str(_dependency(tmp_path)), str(wheel)]
    assert _wheel.main(argv) == 1
    assert capsys.readouterr().out.splitlines()[:4] == [
        *("abi3audit: found", "abi3audit: traced"),
        *("installed: found", "installed: traced"),
    ]


def test_no_flag_says_the_wheel_is_installed(tmp_path, capsys):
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


WHEEL = "sqlearn-0+unknown-cp312-abi3-macosx_27_0_arm64.whl"
"""The wheel the stand-in Bazel packed, unstamped as a build of the checkout."""

BAZEL = """#!/bin/sh
echo "bazel $*" >> "{calls}"
case "$1" in
  test) exit {test} ;;
  cquery) echo bazel-out/x/bin/engine/wheel/{wheel} ;;
  info) echo "{root}" ;;
esac
"""

UV = """#!/bin/sh
while [ "$1" != python ]; do shift; done; shift
if [ "$1" = -c ]; then exit 0; fi
echo "$2 $3${{4:+ $4}}" >> "{calls}"
case "$3" in --ready) exit {ready} ;; --tried) exit {tried} ;; esac
"""


def _package(
    tmp_path: Path, system: str, codes: dict[str, int], depth: str = "fast"
) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
    """Run ``_build-package`` on one system, with a stand-in Bazel that packed
    a wheel (read-only, as Bazel's outputs are) and answers its tests by
    `codes`'s ``test``, and a stand-in uv that answers the image's steps by
    ``--ready`` and ``--tried``; what ran, and dist/."""
    calls = tmp_path / "calls"
    root = tmp_path / "execroot"
    packed = root / "bazel-out" / "x" / "bin" / "engine" / "wheel" / WHEEL
    packed.parent.mkdir(parents=True)
    packed.write_text("the wheel Bazel packed")
    packed.chmod(0o444)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "bazel").write_text(
        BAZEL.format(calls=calls, test=codes.get("test", 0), wheel=WHEEL, root=root)
    )
    (tools / "uv").write_text(
        UV.format(
            calls=calls, ready=codes.get("--ready", 0), tried=codes.get("--tried", 0)
        )
    )
    (tools / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    work = tmp_path / "work"
    (work / "dist").mkdir(parents=True)
    (work / "dist" / "old.whl").write_text("an earlier wheel")
    (work / "dist" / ".checked").write_text("an earlier hash")
    _justfile.copy(work)
    done = subprocess.run(
        ["just", "_build-package", depth],
        cwd=work,
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "SQ_BAZEL": str(tools / "bazel"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    ran = calls.read_text().splitlines() if calls.exists() else []
    return done, ran, work / "dist"


TESTED = (
    "bazel test --test_output=errors //engine/wheel:all "
    "//tests/validation:test__licences"
)
"""The wheel's tests (what it holds, its METADATA, _wheel.py's check
installed without uv, its two installs) and the licence check of Bazel's
graph."""

PACKED = [
    "bazel cquery --output=files //engine/wheel:wheel",
    "bazel info execution_root",
]


def _git_hash(path: Path) -> str:
    """git's hash of `path`, as dist/.checked holds it."""
    return subprocess.run(
        ["git", "hash-object", str(path)], capture_output=True, text=True, check=True
    ).stdout


def test_the_package_is_bazels_wheel_once_its_tests_passed(tmp_path):
    """dist/ holds Bazel's wheel alone, writable, and .checked its hash."""
    done, calls, dist = _package(tmp_path, "Darwin", {})
    assert done.returncode == 0, done.stderr
    assert calls == [TESTED, *PACKED]
    assert sorted(p.name for p in dist.iterdir()) == [".checked", WHEEL]
    assert (dist / WHEEL).read_text() == "the wheel Bazel packed"
    assert (dist / ".checked").read_text() == _git_hash(dist / WHEEL)
    (dist / WHEEL).write_text("writable")


def test_deep_reruns_the_wheels_tests(tmp_path):
    """Bazel's cached passes are not taken."""
    done, calls, _ = _package(tmp_path, "Darwin", {}, "deep")
    assert done.returncode == 0, done.stderr
    assert calls[0] == TESTED.replace("errors", "errors --nocache_test_results")


def test_linuxs_wheel_is_tried_in_the_image_before_it_is_remembered(tmp_path):
    """The image is asked for first: without it the build would be for
    nothing; the wheel tried is the one in dist/."""
    done, calls, dist = _package(tmp_path, "Linux", {})
    assert done.returncode == 0, done.stderr
    assert calls == [
        "validation._manylinux --ready",
        TESTED,
        *PACKED,
        f"validation._manylinux --tried dist/{WHEEL}",
    ]
    assert (dist / ".checked").read_text() == _git_hash(dist / WHEEL)


def test_a_failed_test_of_the_wheel_fails_the_package(tmp_path):
    """With Bazel's code; no wheel is copied, nothing is remembered."""
    done, calls, dist = _package(tmp_path, "Darwin", {"test": 3})
    assert done.returncode == 3
    assert calls == [TESTED]
    assert list(dist.iterdir()) == []


def test_a_linux_wheel_that_was_not_tried_fails(tmp_path):
    """By its own code, and nothing is remembered."""
    done, _, dist = _package(tmp_path, "Linux", {"--tried": 5})
    assert done.returncode == 5
    assert not (dist / ".checked").exists()


def test_a_linux_wheel_that_cannot_be_tried_is_not_built(tmp_path):
    """The build is most of the time: the image comes first."""
    done, calls, _ = _package(tmp_path, "Linux", {"--ready": 1})
    assert done.returncode == 1
    assert calls == ["validation._manylinux --ready"]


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


def test_no_uv_checks_the_wheel(tmp_path, capsys, monkeypatch):
    """The one way a wheel is checked installed is our installer's: with no
    folder of its dependencies named, it is refused, saying how, and no uv
    is started."""
    wheel = _recorded_wheel(tmp_path, STAND_IN)
    mark = _failing_uv(tmp_path, monkeypatch)
    monkeypatch.setattr(_wheel, "_abi3audit", lambda path: [])
    assert _wheel.main([str(wheel)]) == 1
    out = capsys.readouterr().out
    assert "--site-packages" in out
    assert "Fix:" in out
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
