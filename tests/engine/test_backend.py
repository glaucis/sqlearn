"""sqlearn's build backend: `uv sync` installs sqlearn editable and compiles
nothing; the module comes from Bazel (`just build local module`)."""

import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VERSION = "1.2.3.dev4+gabcdef0"
FIX = "Fix: just build local package (the wheel is Bazel's)"
# What a build of the module would start: each a stand-in that fails.
TOOLS = ("cc", "c++", "clang", "clang++", "cmake", "ninja", "ccache")


def _backend():
    """The backend, imported from the checkout as uv imports it."""
    path = REPO / "engine" / "backend" / "sqlearn_backend.py"
    spec = importlib.util.spec_from_file_location("sqlearn_backend", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def backend(monkeypatch):
    """The backend, its version setuptools-scm's stand-in `VERSION`."""
    monkeypatch.setenv("SETUPTOOLS_SCM_PRETEND_VERSION", VERSION)
    monkeypatch.delenv("SQ_BACKEND_MARK", raising=False)
    return _backend()


def _members(wheel: Path) -> dict[str, bytes]:
    """The wheel's files and their bytes."""
    with zipfile.ZipFile(wheel) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_the_editable_wheel_holds_the_pth_and_the_dist_info_alone(backend, tmp_path):
    """No module, no package: a path file and sqlearn's metadata."""
    name = backend.build_editable(str(tmp_path))
    assert name == f"sqlearn-{VERSION}-py3-none-any.whl"
    assert sorted(_members(tmp_path / name)) == [
        f"sqlearn-{VERSION}.dist-info/METADATA",
        f"sqlearn-{VERSION}.dist-info/RECORD",
        f"sqlearn-{VERSION}.dist-info/WHEEL",
        "sqlearn.pth",
    ]


def test_the_pth_names_the_sources_then_the_module(backend, tmp_path):
    """`import sqlearn` is the source tree's; `_duckdb` is Bazel's module, as
    `just build local module` places it."""
    members = _members(tmp_path / backend.build_editable(str(tmp_path)))
    assert members["sqlearn.pth"].decode().splitlines() == [
        str(REPO / "src"),
        str(REPO / "build" / "module"),
    ]


def test_the_record_lists_every_other_file_with_its_hash(backend, tmp_path):
    """A wheel's RECORD lists each file, itself without a hash."""
    members = _members(tmp_path / backend.build_editable(str(tmp_path)))
    record = members.pop(f"sqlearn-{VERSION}.dist-info/RECORD").decode()
    rows = sorted(line.split(",")[0] for line in record.splitlines())
    assert rows == sorted([*members, f"sqlearn-{VERSION}.dist-info/RECORD"])
    assert f"sqlearn-{VERSION}.dist-info/RECORD,," in record.splitlines()


def test_both_metadata_hooks_write_the_wheels_metadata(backend, tmp_path):
    """uv locks from the wheel's hook and installs from the editable's: one
    METADATA, the version setuptools-scm's."""
    wheel_dir, editable_dir = tmp_path / "wheel", tmp_path / "editable"
    wheel_dir.mkdir()
    editable_dir.mkdir()
    info = f"sqlearn-{VERSION}.dist-info"
    assert backend.prepare_metadata_for_build_wheel(str(wheel_dir)) == info
    assert backend.prepare_metadata_for_build_editable(str(editable_dir)) == info
    metadata = (wheel_dir / info / "METADATA").read_bytes()
    assert (editable_dir / info / "METADATA").read_bytes() == metadata
    built = _members(tmp_path / backend.build_editable(str(tmp_path)))
    assert built[f"{info}/METADATA"] == metadata
    lines = metadata.decode().splitlines()
    assert lines[:3] == [
        "Metadata-Version: 2.4",
        "Name: sqlearn",
        f"Version: {VERSION}",
    ]
    assert "Requires-Dist: numpy>=2.5.4" in lines


def test_nothing_is_required_to_build(backend):
    """The backend's one requirement, setuptools-scm, is the build group's."""
    assert backend.get_requires_for_build_editable() == []
    assert backend.get_requires_for_build_wheel() == []


@pytest.mark.parametrize("hook", ["build_wheel", "build_sdist"])
def test_a_wheel_or_an_sdist_is_refused(backend, tmp_path, hook):
    """The wheel is Bazel's: uv never builds one."""
    with pytest.raises(RuntimeError) as raised:
        getattr(backend, hook)(str(tmp_path))
    assert str(raised.value).endswith(FIX)
    assert list(tmp_path.iterdir()) == []


def test_the_mark_names_the_build_that_ran(backend, tmp_path, monkeypatch):
    """The proof that uv ran the backend, not a cached build."""
    mark = tmp_path / "mark"
    monkeypatch.setenv("SQ_BACKEND_MARK", str(mark))
    (tmp_path / "out").mkdir()
    backend.build_editable(str(tmp_path / "out"))
    assert mark.is_file()


def test_the_build_group_is_the_build_systems_requirements():
    """Installed in the project's environment, where sqlearn builds
    (no-build-isolation-package): the two lists change together."""
    config = tomllib.loads((REPO / "pyproject.toml").read_text())
    assert config["build-system"] == {
        "requires": ["setuptools-scm==10.3.4"],
        "build-backend": "sqlearn_backend",
        "backend-path": ["engine/backend"],
    }
    assert config["dependency-groups"]["build"] == config["build-system"]["requires"]
    assert config["tool"]["uv"]["no-build-isolation-package"] == ["sqlearn"]
    assert "build" in config["tool"]["uv"]["default-groups"]


def test_no_cache_key_names_the_engines_sources():
    """uv rebuilds the editable install on a commit, a tag or the backend,
    never on the C++, which Bazel builds."""
    config = tomllib.loads((REPO / "pyproject.toml").read_text())
    assert config["tool"]["uv"]["cache-keys"] == [
        {"file": "pyproject.toml"},
        {"git": {"commit": True, "tags": True}},
        {"file": "engine/backend/**"},
    ]
    assert "scikit-build" not in config["tool"]
    assert "dynamic-metadata" not in config["tool"]


def _copy_distribution(name: str, site: Path) -> None:
    """Copy the installed distribution `name` into `site`, as installed."""
    found = importlib.metadata.distribution(name)
    for file in found.files or []:
        source = Path(str(found.locate_file(file)))
        if source.is_file():
            target = site / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def _site_packages(environment: Path) -> Path:
    """The environment's site-packages."""
    if sys.platform == "win32":
        return environment / "Lib" / "site-packages"
    found = sorted((environment / "lib").glob("python3.*/site-packages"))
    assert len(found) == 1, found
    return found[0]


@pytest.mark.slow
def test_uv_sync_runs_the_backend_and_compiles_nothing(tmp_path):
    """With an empty cache, so uv must build sqlearn, `uv sync --locked`
    passes, the backend having run, and no compiler, CMake, Ninja or ccache
    is started: each is a stand-in on PATH that fails and leaves a file."""
    tools = tmp_path / "tools"
    called = tmp_path / "called"
    tools.mkdir()
    called.mkdir()
    for tool in TOOLS:
        stand_in = tools / tool
        stand_in.write_text(f'#!/bin/sh\ntouch "{called / tool}"\nexit 1\n')
        stand_in.chmod(0o755)
    environment = tmp_path / "env"
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "UV_CACHE_DIR": str(tmp_path / "cache"),
        "UV_PROJECT_ENVIRONMENT": str(environment),
        "UV_PYTHON": sys.executable,
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_OFFLINE": "1",
        "SQ_BACKEND_MARK": str(tmp_path / "mark"),
    }
    for key in ("VIRTUAL_ENV", "SETUPTOOLS_SCM_PRETEND_VERSION"):
        env.pop(key, None)
    subprocess.run(
        ["uv", "venv", "--quiet", str(environment)], cwd=REPO, env=env, check=True
    )
    # The network is off for a test: the backend's requirements are put in
    # the environment beforehand, so uv installs sqlearn alone. The cache
    # stays empty of any build of it.
    site = _site_packages(environment)
    for name in ("setuptools-scm", "packaging", "setuptools", "vcs-versioning"):
        _copy_distribution(name, site)
    done = subprocess.run(
        [
            "uv",
            "sync",
            "--locked",
            "--no-default-groups",
            "--group",
            "build",
            "--no-install-package",
            "numpy",
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in called.iterdir()) == []
    assert (tmp_path / "mark").is_file(), done.stderr
    assert (site / "sqlearn.pth").read_text().splitlines() == [
        str(REPO / "src"),
        str(REPO / "build" / "module"),
    ]


def test_uvs_older_copies_of_this_backends_wheel_are_trimmed(backend, tmp_path):
    """``just``'s trim knows the wheel this backend builds as this checkout's:
    the editable wheel holds only ``sqlearn.pth``, naming the sources."""
    from validation import _stores

    project = tmp_path / "uv" / "sdists-v11" / "editable" / "p"
    for number in range(3):
        copy = project / f"copy{number}"
        copy.mkdir(parents=True)
        backend.build_editable(str(copy))
        when = 1_700_000_000 + number
        os.utime(copy, (when, when))
    removed = _stores.trim(1, tmp_path / "uv", backend.CHECKOUT)
    assert sorted(p.name for p in removed) == ["copy0", "copy1"]
    assert [p.name for p in project.iterdir()] == ["copy2"]


def test_another_checkouts_copies_are_never_trimmed(backend, tmp_path):
    """A wheel whose ``sqlearn.pth`` names another checkout's sources stays."""
    from validation import _stores

    project = tmp_path / "uv" / "sdists-v11" / "editable" / "p"
    for number in range(2):
        copy = project / f"copy{number}"
        copy.mkdir(parents=True)
        backend.build_editable(str(copy))
    other = tmp_path / "elsewhere"
    assert _stores.trim(1, tmp_path / "uv", other) == []
    assert len(list(project.iterdir())) == 2
