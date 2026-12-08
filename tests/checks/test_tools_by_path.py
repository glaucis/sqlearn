"""Every recipe, check and hook takes the tools from the checkout's lock, whatever
else the PATH holds, and says how to fetch them when they are not there (ADR 0084).
"""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from tests import _justfile
from validation import _command, _llvm, _remote, _tools

REPO = Path(__file__).resolve().parents[2]

mac = pytest.mark.skipif(
    sys.platform != "darwin", reason="what only macOS has: the SDK, libc++"
)
fetched = pytest.mark.skipif(
    not (REPO / "tools" / "bin").is_dir(), reason="bash tools/fetch.sh"
)


GCC = "SQ_LINUX_" + "GCC"
"""What once kept GCC for the release, in two parts so that no file holds it."""


def _program(folder: Path, name: str, says: str) -> None:
    """Write a program that says who it is."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\necho {says}\n")
    (folder / name).chmod(0o755)


def _evaluate(name: str, **env: str) -> str:
    """A variable of the justfile, with SQ_TOOLS and SQ_LLVM_ROOT as `env` says."""
    ambient = {
        k: v for k, v in os.environ.items() if k not in ("SQ_TOOLS", "SQ_LLVM_ROOT")
    }
    return subprocess.run(
        ["just", "--evaluate", name],
        cwd=REPO,
        env={**ambient, **env},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_the_tools_are_the_checkouts(tmp_path: Path) -> None:
    """Its own by default; SQ_TOOLS names another's, as a scratch copy needs."""
    assert _evaluate("tools") == str(REPO / "tools" / "bin")
    assert _evaluate("tools", SQ_TOOLS=str(tmp_path)) == str(tmp_path)


def test_an_empty_variable_is_none() -> None:
    """As Python and CMake read it: an empty SQ_TOOLS would put the current folder
    first on the PATH."""
    assert _evaluate("tools", SQ_TOOLS="") == str(REPO / "tools" / "bin")
    assert _evaluate("llvm", SQ_LLVM_ROOT="") == _evaluate("llvm")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
def test_a_relative_folder_of_tools_is_refused() -> None:
    """A recipe that changes folder would find another CMake, and the proof,
    which does not, would have passed."""
    done = subprocess.run(
        ["just", "--evaluate", "tools"],
        cwd=REPO,
        env={**os.environ, "SQ_TOOLS": "tools/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert "SQ_TOOLS" in done.stderr
    assert "Fix:" in done.stderr


def test_a_module_ignores_a_relative_folder_of_tools() -> None:
    """For the same reason."""
    done = subprocess.run(
        [sys.executable, "-c", "import validation, os; print(os.environ['PATH'])"],
        cwd=REPO,
        env={"PATH": "/usr/bin:/bin", "SQ_TOOLS": "tools/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "/usr/bin:/bin\n"


def test_the_recipes_llvm_is_the_locked_one(tmp_path: Path) -> None:
    """The environment beside the tools, in a checkout and in a copy of one."""
    llvm = REPO / "tools" / ".pixi" / "envs" / "default" / "bin"
    assert _evaluate("llvm") == str(llvm)
    other = tmp_path / "tools" / "bin"
    assert _evaluate("llvm", SQ_TOOLS=str(other)) == str(
        tmp_path / "tools" / ".pixi" / "envs" / "default" / "bin"
    )
    assert _evaluate("llvm", SQ_LLVM_ROOT="/x") == "/x/bin"


def _recipe(tmp_path: Path, body: str, **env: str) -> str:
    """What a recipe of a copy of the justfile prints."""
    for name in ("justfile", "just"):
        source = REPO / name
        if source.is_dir():
            shutil.copytree(source, tmp_path / name)
        else:
            shutil.copy(source, tmp_path / name)
    with (tmp_path / "justfile").open("a") as out:
        out.write(f"\n[private]\n_probe:\n    @{body}\n")
    ambient = {k: v for k, v in os.environ.items() if k != "SQ_TOOLS"}
    return subprocess.run(
        ["just", "_probe"],
        cwd=tmp_path,
        env={**ambient, **env},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
def test_a_recipe_finds_the_locked_cmake_before_any_other(tmp_path: Path) -> None:
    """A runner's own, older CMake once came first (ab16701)."""
    _program(tmp_path / "tools" / "bin", "cmake", "locked")
    _program(tmp_path / "other", "cmake", "other")
    path = f"{tmp_path / 'other'}{os.pathsep}{os.environ['PATH']}"
    assert _recipe(tmp_path, "cmake", PATH=path) == "locked\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
def test_a_recipe_of_a_recipe_keeps_the_tools(tmp_path: Path) -> None:
    """just starting just, in another folder, passes them on."""
    _program(tmp_path / "tools" / "bin", "cmake", "locked")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "justfile").write_text("_p:\n    @cmake; echo $SQ_TOOLS\n")
    _program(tmp_path / "other", "cmake", "other")
    path = f"{tmp_path / 'other'}{os.pathsep}{os.environ['PATH']}"
    said = _recipe(tmp_path, f"just --justfile {elsewhere}/justfile _p", PATH=path)
    assert said == f"locked\n{tmp_path / 'tools' / 'bin'}\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
def test_uv_run_does_not_put_another_cmake_first(tmp_path: Path) -> None:
    """uv puts its Python's folder first: the checks' modules put the tools before
    it again."""
    _program(tmp_path / "tools", "cmake", "locked")
    _program(tmp_path / "python", "cmake", "python's")
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import validation, shutil; print(shutil.which('cmake'))",
        ],
        cwd=REPO,
        env={
            "PATH": f"{tmp_path / 'python'}{os.pathsep}/usr/bin:/bin",
            "SQ_TOOLS": str(tmp_path / "tools"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == f"{tmp_path / 'tools' / 'cmake'}\n"


def test_without_the_variable_the_modules_leave_the_path(tmp_path: Path) -> None:
    """A check run by hand keeps the PATH it was given."""
    path = f"{tmp_path}{os.pathsep}/usr/bin:/bin"
    done = subprocess.run(
        [sys.executable, "-c", "import validation, os; print(os.environ['PATH'])"],
        cwd=REPO,
        env={"PATH": path},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == f"{path}\n"


@pytest.fixture
def unproved(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """On macOS, in a command that proved nothing yet and runs nothing; whether
    each proof was deep."""
    asked: list[bool] = []
    monkeypatch.delenv("SQ_PROVED", raising=False)
    monkeypatch.delenv("SQ_TOOLS", raising=False)
    monkeypatch.setattr(_command.sys, "platform", "darwin")
    monkeypatch.setattr(_command, "_run_here", lambda *_: 0)
    monkeypatch.setattr(
        _tools, "problems", lambda root, *, deep: (asked.append(deep), [])[1]
    )
    return asked


WORK = {
    "check": ["local", "format"],
    "test": ["local", "python"],
    "build": ["local", "module"],
    "fmt": ["local", "python"],
    "verify": ["local"],
}
"""Tasks that use the tools, each with words it takes."""


@pytest.mark.parametrize("task", WORK)
def test_a_command_without_the_tools_says_how_to_fetch_them(
    task: str,
    unproved: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Never with another tool of the same name: nothing runs."""
    monkeypatch.setattr(_tools, "problems", lambda root, *, deep: ["no tools"])
    monkeypatch.setattr(_command, "_run_here", lambda *_: pytest.fail("it ran"))
    assert _command.cli([task, *WORK[task]]) == _command.REFUSED
    said = capsys.readouterr().err
    assert "no tools" in said
    assert "Fix: bash tools/fetch.sh" in said


def test_the_tools_are_proved_once_a_command(unproved: list[bool]) -> None:
    """The recipes a command starts do not prove them again."""
    assert _command.cli(["test", "local", "python"]) == 0
    assert _command.cli(["test", "local", "python"]) == 0
    assert unproved == [False]


@pytest.mark.parametrize("left", ["1", "yes", "/other/tools/bin abc"])
def test_what_another_shell_proved_proves_nothing(
    unproved: list[bool], monkeypatch: pytest.MonkeyPatch, left: str
) -> None:
    """A variable left in the environment names these tools and this lock, or it is
    asked again."""
    monkeypatch.setenv("SQ_PROVED", left)
    assert _command.cli(["test", "local", "python"]) == 0
    assert unproved == [False]


def test_another_lock_is_proved_again(
    unproved: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What was proved is what the lock named then."""
    assert _command.cli(["test", "local", "python"]) == 0
    monkeypatch.setattr(_tools, "identity", lambda root: "another")
    assert _command.cli(["test", "local", "python"]) == 0
    assert unproved == [False, False]


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_deep_command_proves_every_file(unproved: list[bool], depth: str) -> None:
    """Deep skips nothing, the tools' files among it."""
    assert _command.cli(["verify", "local", depth]) == 0
    assert unproved == [True]


def test_a_deep_command_trusts_no_earlier_proof(unproved: list[bool]) -> None:
    """A fast one before it hashed what had changed, and no more."""
    assert _command.cli(["verify", "local"]) == 0
    assert _command.cli(["verify", "local", "deep"]) == 0
    assert unproved == [False, True]


@pytest.mark.parametrize(
    "words", [["clean", "local", "stale"], ["fetch", "local", "mathjax"]]
)
def test_what_uses_no_tool_needs_none(words: list[str], unproved: list[bool]) -> None:
    """Cleaning and fetching work in a checkout without them."""
    assert _command.cli(words) == 0
    assert unproved == []


def test_a_command_on_another_place_needs_no_tools_here(
    unproved: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub does the work."""
    monkeypatch.setattr(_remote, "run", lambda *_, **__: 0)
    assert _command.cli(["check", "linux", "x64", "format"]) == 0
    assert unproved == []


@pytest.mark.parametrize(("platform", "asked"), [("linux", [False]), ("win32", [])])
def test_linux_asks_and_windows_does_not(
    platform: str,
    asked: list[bool],
    unproved: list[bool],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux's tools are the lock's, as macOS's; Windows keeps its own."""
    monkeypatch.setattr(_command.sys, "platform", platform)
    assert _command.cli(["test", "local", "python"]) == 0
    assert unproved == asked


def test_another_llvm_is_said(
    unproved: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SQ_LLVM_ROOT may name one that is not locked, and no proof covers it."""
    monkeypatch.setenv("SQ_LLVM_ROOT", "/opt/homebrew/opt/llvm")
    assert _command.cli(["test", "local", "python"]) == 0
    assert "/opt/homebrew/opt/llvm" in capsys.readouterr().out
    monkeypatch.setenv("SQ_LLVM_ROOT", str(REPO / "tools/.pixi/envs/default"))
    assert _command.cli(["test", "local", "python"]) == 0
    assert capsys.readouterr().out == ""


def test_the_hooks_checks_prove_the_tools_too() -> None:
    """`just pre-commit` is no command of the tasks', so it asks itself, first."""
    recipes = _justfile.dump()["recipes"]
    first = recipes["pre-commit"]["dependencies"][0]["recipe"]
    assert first == "_prove"


def _prove(root: Path, tools: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Prove the tools of one checkout from another's copy of the files.

    The caller's DEVELOPER_DIR goes with it: a runner chooses its Xcode so,
    beside a default the proof refuses (run 46837428121).
    """
    chosen = {
        name: os.environ[name] for name in ("DEVELOPER_DIR",) if name in os.environ
    }
    return subprocess.run(
        [sys.executable, "-m", "validation._tools"],
        cwd=root,
        env={"PATH": "/usr/bin:/bin", "SQ_TOOLS": str(tools), **chosen, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def _copy_of_the_files(root: Path) -> None:
    """Copy what a commit's export has of the tools."""
    shutil.copytree(REPO / "validation", root / "validation")
    (root / "tools").mkdir()
    for name in ("pixi.lock", "checksums.txt", "links.txt", "commitlint"):
        shutil.copy(REPO / "tools" / name, root / "tools" / name)


@fetched
@pytest.mark.skipif(sys.platform != "darwin", reason="Xcode is macOS's")
def test_the_proof_takes_the_xcode_the_caller_chose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner chooses its Xcode by DEVELOPER_DIR, beside a default it does not
    accept: the proof must see the one chosen (run 46837428121)."""
    chosen = tmp_path / "Xcode_chosen.app" / "Contents" / "Developer"
    chosen.mkdir(parents=True)
    monkeypatch.setenv("DEVELOPER_DIR", str(chosen))
    done = _prove(REPO, REPO / "tools" / "bin")
    assert done.returncode == 1
    assert str(chosen) in done.stderr


@fetched
def test_the_proof_is_of_the_tools_that_are_used(tmp_path: Path) -> None:
    """The hook's checks run on a copy of the files: SQ_TOOLS says whose tools."""
    _copy_of_the_files(tmp_path)
    done = _prove(tmp_path, REPO / "tools" / "bin")
    assert done.returncode == 0, done.stderr
    assert _prove(tmp_path, tmp_path / "tools" / "bin").returncode == 1


@fetched
@pytest.mark.parametrize(
    "name", ["pixi.lock", "checksums.txt", "links.txt", "commitlint"]
)
def test_lent_tools_are_the_ones_these_files_lock(tmp_path: Path, name: str) -> None:
    """Another checkout's tools are of its lock: with another lock here, as in a
    commit that moves a version, they are not the ones asked for."""
    _copy_of_the_files(tmp_path)
    with (tmp_path / "tools" / name).open("a") as out:
        out.write("\n")
    done = _prove(tmp_path, REPO / "tools" / "bin")
    assert done.returncode == 1
    assert f"tools/{name}" in done.stderr
    assert "Fix:" in done.stderr


@fetched
def test_what_the_command_proved_the_recipes_do_not_ask_again(tmp_path: Path) -> None:
    """By the same word, and by no other."""
    tools = REPO / "tools" / "bin"
    said = {**os.environ, "SQ_TOOLS": str(tools)}
    token = subprocess.run(
        [sys.executable, "-c", "from validation import _tools; print(_tools.token())"],
        cwd=REPO,
        env=said,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert "locked" not in _prove(REPO, tools, SQ_PROVED=token).stdout
    assert "locked" in _prove(REPO, tools, SQ_PROVED="1").stdout


def test_the_locked_llvm_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The environment beside the tools, on macOS and on Linux."""
    monkeypatch.delenv("SQ_LLVM_ROOT", raising=False)
    monkeypatch.delenv("SQ_TOOLS", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert _llvm.root() == REPO / "tools" / ".pixi" / "envs" / "default"
    monkeypatch.setenv("SQ_TOOLS", "/c/tools/bin")
    assert _llvm.root() == Path("/c/tools/.pixi/envs/default")


@pytest.mark.parametrize("layout", ["lib/c++", "lib"])
def test_libcxx_is_found_in_either_layout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, layout: str
) -> None:
    """conda-forge keeps it in lib/, Homebrew in lib/c++/."""
    (tmp_path / layout).mkdir(parents=True)
    monkeypatch.setenv("SQ_LLVM_ROOT", str(tmp_path))
    assert _llvm.libcxx_dir() == tmp_path / layout


def test_nothing_asks_for_gcc() -> None:
    """Clang alone compiles on Linux (ADR 0085)."""
    done = subprocess.run(
        ["git", "grep", "-l", GCC, "--", ":!docs", ":!*.md"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stdout) == (1, "")


def test_no_other_builder_is_set_up() -> None:
    """The wheel is uv build's on every system."""
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "cibuildwheel" not in tomllib.loads(text)["tool"]


def test_every_linux_job_that_uses_the_tools_fetches_them() -> None:
    """A command there refuses without them."""
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text())["jobs"].items():
            steps = job.get("steps", [])
            runs = [str(step.get("run", "")) for step in steps]
            if not any(re.search(r"just (check|test|build|verify)", x) for x in runs):
                continue
            fetched = any("runner tools" in x for x in runs) or any(
                step.get("uses") == "./.github/actions/prepare" for step in steps
            )
            assert fetched, f"{path.name}: {name}"


@pytest.mark.parametrize("system", ["darwin24", "linux-gnu"])
def test_a_hook_takes_no_other_commitlint(tmp_path: Path, system: str) -> None:
    """Where the tools are locked, whatever the system is called."""
    _program(tmp_path / "other", "commitlint", "other")
    path = f"{tmp_path / 'other'}:/usr/bin:/bin"
    done = _hook(tmp_path, PATH=path, OSTYPE=system)
    assert done.returncode == 1
    assert "Fix: bash tools/fetch.sh" in done.stderr


def test_setup_doctor_and_the_hook_prove_the_tools_on_linux() -> None:
    """Every system but Windows takes them from the lock; just has no way to be
    told that it runs on another one."""
    texts = [(REPO / "just" / f"{n}.just").read_text() for n in ("setup", "verify")]
    assert [text.count('"{{ os() }}" = macos') for text in texts] == [0, 0]
    assert [text.count('"{{ os() }}" != macos') for text in texts] == [0, 0]
    assert texts[0].count('[ "{{ os() }}" != windows ]') == 2
    assert texts[1].count('[ "{{ os() }}" = windows ] || uv run') == 1


def test_a_linux_runner_fetches_the_locked_tools(tmp_path: Path) -> None:
    """As macOS's does, and puts them on the job's PATH; nothing from apt."""
    recipes = (REPO / "just" / "tools.just").read_text()
    recipe = recipes.partition("\n_tools-linux:\n")[2].partition("\n\n")[0]
    assert [line.strip() for line in recipe.strip().splitlines()] == [
        "bash tools/fetch.sh",
        'echo "{{ tools }}" >> "$GITHUB_PATH"',
    ]


def _folder(tmp_path: Path, cmake: str) -> subprocess.CompletedProcess[str]:
    """Configure a project that checks its tools, with one cmake or another."""
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.29)\n"
        f'include("{REPO}/engine/cmake/tools.cmake")\n'
        "sq_check_tools()\n"
        "project(scratch LANGUAGES NONE)\n"
    )
    return subprocess.run(
        [cmake, "-S", str(project), "-B", str(tmp_path / "build"), "-G", "Ninja"],
        capture_output=True,
        text=True,
        check=False,
    )


def _another_cmake(tmp_path: Path) -> str:
    """The same CMake under another path, as Homebrew's is."""
    real = shutil.which("cmake")
    assert real is not None
    root = Path(real).resolve().parents[1]
    other = tmp_path / "other"
    (other / "bin").mkdir(parents=True)
    shutil.copy(root / "bin" / "cmake", other / "bin" / "cmake")
    share = next(p for p in (root / "share").glob("cmake*") if (p / "Modules").is_dir())
    (other / "share").mkdir()
    (other / "share" / share.name).symlink_to(share)
    (other / "lib").symlink_to(root / "lib")
    return str(other / "bin" / "cmake")


def test_a_folder_goes_on_with_the_tools_it_was_made_with(tmp_path: Path) -> None:
    """Configured again, and again."""
    for _ in range(2):
        done = _folder(tmp_path, "cmake")
        assert done.returncode == 0, done.stderr


@fetched
def test_a_folder_of_other_tools_is_refused(tmp_path: Path) -> None:
    """A folder remembers its ccache, its Ninja and its archiver: with another
    CMake it would go on with those, and say nothing."""
    assert _folder(tmp_path, "cmake").returncode == 0
    done = _folder(tmp_path, _another_cmake(tmp_path))
    assert done.returncode != 0
    assert "Fix:" in done.stderr
    assert str(tmp_path / "build") in done.stderr


@fetched
def test_a_symlinked_way_to_the_same_cmake_is_the_same(tmp_path: Path) -> None:
    """`just --justfile` through a link names the tools by the link."""
    assert _folder(tmp_path, "cmake").returncode == 0
    (tmp_path / "way").symlink_to(REPO / "tools" / ".pixi" / "envs" / "default")
    done = _folder(tmp_path, str(tmp_path / "way" / "bin" / "cmake"))
    assert done.returncode == 0, done.stderr


@fetched
@pytest.mark.parametrize(
    "how",
    [
        {"CMAKE_PREFIX_PATH": "{other}"},
        {"CMAKE_PROGRAM_PATH": "{other}/bin"},
        {"PATH": "{other}/bin:/usr/bin:/bin"},
    ],
    ids=["prefix", "program", "path"],
)
@pytest.mark.parametrize("tool", ["ninja", "ccache"])
def test_the_locked_cmake_takes_no_other_tool(
    tmp_path: Path, how: dict[str, str], tool: str
) -> None:
    """CMake looks in more places than the PATH, and may be called by its own."""
    other = tmp_path / "other"
    real = REPO / "tools" / ".pixi" / "envs" / "default" / "bin"
    (other / "bin").mkdir(parents=True)
    (other / "bin" / tool).write_text(f'#!/bin/sh\nexec "{real / tool}" "$@"\n')
    (other / "bin" / tool).chmod(0o755)
    project = tmp_path / "project"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.29)\n"
        f'include("{REPO}/engine/cmake/tools.cmake")\n'
        f'include("{REPO}/engine/cmake/ccache.cmake")\n'
        "sq_check_tools()\nproject(scratch LANGUAGES NONE)\n"
        "sq_ccache()\nsq_check_found()\n"
    )
    env = {"PATH": f"{REPO}/tools/bin:/usr/bin:/bin", "HOME": str(tmp_path)}
    env |= {name: value.format(other=other) for name, value in how.items()}
    done = subprocess.run(
        [str(real / "cmake"), "-S", str(project), "-B", str(tmp_path / "b"), "-GNinja"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    said = " ".join(done.stderr.split())
    assert done.returncode != 0, done.stdout
    assert str(other / "bin" / tool) in said.replace(" ", "") or "Ninja" in said


@fetched
def test_the_locked_cmake_finds_its_own(tmp_path: Path) -> None:
    """With the tools first on the PATH, as a recipe has them."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.29)\n"
        f'include("{REPO}/engine/cmake/tools.cmake")\n'
        f'include("{REPO}/engine/cmake/ccache.cmake")\n'
        "sq_check_tools()\nproject(scratch LANGUAGES NONE)\n"
        "sq_ccache()\nsq_check_found()\n"
    )
    done = subprocess.run(
        ["cmake", "-S", str(project), "-B", str(tmp_path / "b"), "-GNinja"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_a_folder_that_does_not_say_its_tools_is_refused(tmp_path: Path) -> None:
    """It was made before the tools were locked."""
    assert _folder(tmp_path, "cmake").returncode == 0
    cache = tmp_path / "build" / "CMakeCache.txt"
    kept = [x for x in cache.read_text().splitlines() if "SQ_CONFIGURED_WITH" not in x]
    cache.write_text("\n".join(kept) + "\n")
    done = _folder(tmp_path, "cmake")
    assert done.returncode != 0
    assert "Fix:" in done.stderr


def _hook(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the commit-msg hook of a scratch checkout on a good message."""
    repo = tmp_path / "repo"
    (repo / ".githooks").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / ".githooks" / "commit-msg", repo / ".githooks")
    shutil.copy(REPO / "commitlint.config.mjs", repo)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (tmp_path / "message").write_text("feat: a message\n")
    return subprocess.run(
        ["bash", str(repo / ".githooks" / "commit-msg"), str(tmp_path / "message")],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **env},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
def test_a_hook_with_a_bare_path_finds_the_tools(tmp_path: Path) -> None:
    """A git client's PATH may lack every folder of tools but the system's."""
    folder = tmp_path / "repo" / "tools" / "bin"
    folder.mkdir(parents=True)
    (folder / "commitlint").write_text(
        f"#!/bin/sh\necho ran > {tmp_path}/said\nexit 0\n"
    )
    (folder / "commitlint").chmod(0o755)
    done = _hook(tmp_path)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "said").read_text() == "ran\n"


def test_a_hook_without_the_tools_takes_no_other(tmp_path: Path) -> None:
    """Another commitlint on the PATH is not the locked one."""
    _program(tmp_path / "other", "commitlint", "other")
    done = _hook(tmp_path, PATH=f"{tmp_path / 'other'}:/usr/bin:/bin")
    assert done.returncode == 1
    assert "Fix: bash tools/fetch.sh" in done.stderr


@mac
@fetched
def test_the_plugin_names_the_locked_llvm(tmp_path: Path) -> None:
    """Mull's plugin, built for Homebrew's LLVM, is led to the one it runs in, and
    again when that one moves."""
    mull = REPO / "engine" / "build" / "mull"
    plugins = list(mull.glob("*/lib/mull-ir-frontend-23"))
    if not plugins:
        pytest.skip("just fetch local mull")
    linked = subprocess.run(
        ["otool", "-L", str(plugins[0])], capture_output=True, text=True, check=True
    ).stdout
    assert "/opt/homebrew" not in linked
    for library in ("libLLVM", "libclang-cpp"):
        assert f"{REPO}/tools/.pixi/envs/default/lib/{library}.23.1.dylib" in linked
    subprocess.run(["codesign", "--verify", str(plugins[0])], check=True)
    root = plugins[0].parents[1] / "llvm-root"
    assert root.read_text() == f"{REPO}/tools/.pixi/envs/default\n"


def test_mull_is_fetched_again_when_the_llvm_moved() -> None:
    """What is there is kept only for the LLVM it was led to."""
    body = _justfile.dump()["recipes"]["_fetch-mull"]["body"]
    text = "\n".join(str(line) for line in body)
    assert "llvm-root" in text
    assert "install_name_tool" in text
    assert "codesign" in text


def _macos_runner(tmp_path: Path, developer: Path) -> tuple[int, str, str, str]:
    """Run the macOS runner's tools recipe in a copy of the checkout whose
    tools/expected.toml names `developer`: its code, its error, the job's PATH
    and environment files."""
    tmp_path.mkdir()
    for name in ("justfile", "just"):
        source = REPO / name
        if source.is_dir():
            shutil.copytree(source, tmp_path / name)
        else:
            shutil.copy(source, tmp_path / name)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "fetch.sh").write_text("exit 0\n")
    (tmp_path / "tools" / "expected.toml").write_text(
        f'[xcode]\nbuilds = ["27B52"]\nrunner = "{developer}"\n'
    )
    path, env = tmp_path / "path.txt", tmp_path / "env.txt"
    path.write_text("")
    env.write_text("")
    done = subprocess.run(
        ["just", "_tools-macos"],
        cwd=tmp_path,
        env={
            **{k: v for k, v in os.environ.items() if k != "SQ_TOOLS"},
            "GITHUB_PATH": str(path),
            "GITHUB_ENV": str(env),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stderr, path.read_text(), env.read_text()


def test_the_macos_runner_fetches_the_locked_tools_and_takes_the_written_xcode(
    tmp_path: Path,
) -> None:
    """GitHub's takes the tools as the Mac does, puts them on the job's PATH for
    the steps that are no recipe, and gives every later step the Xcode
    tools/expected.toml names: the image's default is another."""
    developer = tmp_path / "Xcode_27.2.app" / "Contents" / "Developer"
    developer.mkdir(parents=True)
    code, err, path, env = _macos_runner(tmp_path / "repo", developer)
    assert (code, err) == (0, "")
    assert path == f"{tmp_path / 'repo' / 'tools' / 'bin'}\n"
    assert env == f"DEVELOPER_DIR={developer}\n"


def test_a_runner_without_the_written_xcode_stops(tmp_path: Path) -> None:
    """GitHub removed it from the image: the job stops at once, saying where to
    look, and gives no step another Xcode."""
    gone = tmp_path / "Xcode_27.2.app" / "Contents" / "Developer"
    code, err, _, env = _macos_runner(tmp_path / "repo", gone)
    assert code != 0
    assert str(gone) in err
    assert "Fix:" in err
    assert "tools/expected.toml" in err.partition("Fix:")[2]
    assert env == ""


def test_the_runners_xcode_is_one_of_the_accepted_builds() -> None:
    """GitHub's image puts Xcode 27.2, build 27B52, at this folder
    (xcode-27-arm64 20261123.0387's table)."""
    import tomllib

    written = tomllib.loads((REPO / "tools" / "expected.toml").read_text())["xcode"]
    assert written["runner"] == "/Applications/Xcode_27.2.app/Contents/Developer"
    assert "27B52" in written["builds"]


def _recipe_lines(name: str) -> list[str]:
    """A recipe's body, as `just` prints it."""
    text = subprocess.run(
        ["just", "--show", name], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout
    return [x for x in text.partition(":\n")[2].splitlines() if x.strip()]


@pytest.mark.parametrize("broken", ["fetch", "proof"])
def test_setup_builds_nothing_without_the_tools(tmp_path: Path, broken: str) -> None:
    """A folder made with Homebrew's would be refused ever after."""
    for name in ("justfile", "just"):
        source = REPO / name
        if source.is_dir():
            shutil.copytree(source, tmp_path / name)
        else:
            shutil.copy(source, tmp_path / name)
    (tmp_path / "tools").mkdir()
    code = 1 if broken == "fetch" else 0
    (tmp_path / "tools" / "fetch.sh").write_text(f"exit {code}\n")
    log = tmp_path / "uv.log"
    proof = 1 if broken == "proof" else 0
    _program(tmp_path / "bin", "git", "git")
    (tmp_path / "bin" / "uv").write_text(
        f'#!/bin/sh\necho "$@" >> {log}\ncase "$*" in *_tools*) exit {proof} ;; esac\n'
    )
    (tmp_path / "bin" / "uv").chmod(0o755)
    done = subprocess.run(
        ["just", "setup"],
        cwd=tmp_path,
        env={
            **{k: v for k, v in os.environ.items() if k != "SQ_TOOLS"},
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    asked = log.read_text() if log.exists() else ""
    assert "sync" not in asked


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its own tools")
@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_tests_run_with_borrowed_tools(tmp_path: Path, system: str) -> None:
    """A worktree without its own runs the tests with the tools it was lent."""
    lent = tmp_path / "lent" / "bin"
    _program(lent, "cmake", "lent")
    shutil.copy(REPO / "tests" / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "validation").mkdir()
    shutil.copy(REPO / "validation" / "_tools.py", tmp_path / "validation")
    (tmp_path / "validation" / "__init__.py").write_text("")
    (tmp_path / "tests").mkdir()
    shutil.move(tmp_path / "conftest.py", tmp_path / "tests" / "conftest.py")
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; sys.path.insert(0, '.'); sys.platform = '{system}'\n"
            "import tests.conftest, os, shutil\n"
            "print(shutil.which('cmake'), os.environ['SQ_LLVM_ROOT'])",
        ],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "SQ_TOOLS": str(lent)},
        capture_output=True,
        text=True,
        check=True,
    )
    llvm = tmp_path / "lent" / ".pixi" / "envs" / "default"
    assert done.stdout == f"{lent / 'cmake'} {llvm}\n"


# DuckDB's step takes ccache from engine/cmake/ccache.cmake: its launcher's
# compiler check, and the packages that name the locked Clang.


def _launcher(tmp_path: Path, before: str) -> str:
    """Return the C++ launcher ``sq_ccache`` sets, from `before`, ccache faked."""
    fake = tmp_path / "bin" / "ccache"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    script = tmp_path / "run.cmake"
    script.write_text(
        f'include("{(REPO / "engine" / "cmake" / "ccache.cmake").as_posix()}")\n'
        f"{before}\n"
        f'sq_ccache("{fake.parent.as_posix()}")\n'
        'message(STATUS "CXX=${CMAKE_CXX_COMPILER_LAUNCHER}")\n'
        'message(STATUS "C=${CMAKE_C_COMPILER_LAUNCHER}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=True
    )
    return done.stdout


def test_ccache_asks_the_compiler_behind_a_shim_for_its_version(
    tmp_path: Path,
) -> None:
    """ccache's default check is the compiler's file and time: /usr/bin/c++, the
    xcrun shim, stays the same through an Xcode update, so old objects would
    serve the new compiler. ``sq_ccache`` sets the check to its --version."""
    fake = (tmp_path / "bin" / "ccache").as_posix()
    check = "CCACHE_COMPILERCHECK=%compiler% --version"
    for before in ("", f'set(CMAKE_CXX_COMPILER_LAUNCHER "{fake}")'):
        out = _launcher(tmp_path, before)
        for language in ("CXX", "C"):
            line = next(x for x in out.splitlines() if f"-- {language}=" in x)
            assert check in line, (before, line)
            assert line.endswith(fake), line
    other = _launcher(tmp_path, 'set(CMAKE_CXX_COMPILER_LAUNCHER "/bin/distcc")')
    assert "-- CXX=/bin/distcc" in other


def _locked_clang(tmp_path: Path, packages: list[str]) -> Path:
    """A prefix that holds a compiler and the records of its packages."""
    prefix = tmp_path / "prefix"
    shutil.rmtree(prefix / "conda-meta", ignore_errors=True)
    (prefix / "conda-meta").mkdir(parents=True)
    for name in packages:
        (prefix / "conda-meta" / f"{name}.json").write_text("{}")
    (prefix / "bin").mkdir(exist_ok=True)
    # The locked Clang, as the machine's c++ is GCC on Linux: by this name ccache
    # gives it an option that is Clang's alone (run 46761096827).
    real = _llvm.bin_dir() / "clang++"
    if not real.exists():
        pytest.skip("bash tools/fetch.sh")
    compiler = prefix / "bin" / "clang++"
    if not compiler.exists():
        compiler.write_text(f'#!/bin/sh\nexec "{real}" "$@"\n')
        compiler.chmod(0o755)
    return compiler


PACKAGES = [
    "clang-23-23.1.6-h1_1",
    "libclang-cpp23.1-23.1.6-h1_1",
    "ccache-4.14.3-h1_0",
]
"""The records of a locked Clang's packages, as conda-meta holds them."""


@pytest.mark.parametrize("folder", ["pla[i]n", "pla*n", "pla?n", "a space"])
def test_a_checkouts_name_hides_no_package(tmp_path: Path, folder: str) -> None:
    """CMake reads some letters of a path as a pattern."""
    place = tmp_path / folder
    place.mkdir()
    first = _packages_word(_locked_clang(place, PACKAGES))
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert _packages_word(_locked_clang(place, [*PACKAGES, "more-1.0-h1_0"])) != first


def test_a_clang_reached_by_a_link_is_the_same(tmp_path: Path) -> None:
    """Its packages are beside the program the link leads to."""
    compiler = _locked_clang(tmp_path, PACKAGES)
    link = tmp_path / "elsewhere" / "clang++"
    link.parent.mkdir()
    link.symlink_to(compiler)
    assert _packages_word(link) == _packages_word(compiler) != ""


def test_an_environment_without_records_is_refused(tmp_path: Path) -> None:
    """Nothing would say when its compiler moved."""
    with pytest.raises(subprocess.CalledProcessError) as raised:
        _packages_word(_locked_clang(tmp_path, []))
    assert "Fix: bash tools/fetch.sh deep" in " ".join(raised.value.stderr.split())


def _packages_word(compiler: Path) -> str:
    """What names the packages of a compiler."""
    script = compiler.parent / "say.cmake"
    script.write_text(
        f'include("{(REPO / "engine" / "cmake" / "ccache.cmake").as_posix()}")\n'
        f'set(CMAKE_CXX_COMPILER "{compiler.as_posix()}")\n'
        'sq_compiler_packages(found)\nmessage("${found}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=True
    )
    return done.stderr.strip()
