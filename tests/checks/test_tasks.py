"""Tests of the selection behind the recipes, in scratch repositories.

The real recipe of a type (``_check-lint``) is run, with stand-ins for the site's
build and the docstrings' part; the tools are stand-ins on ``PATH`` that log
their arguments, so no real check runs.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _justfile
from validation import _checks, _groups

REPO = Path(__file__).resolve().parents[2]

OVERRIDES = """set allow-duplicate-recipes
import 'real.just'

_site-pages:
    @echo '["_site-pages"]' >> "$CALLS"

_docstring-args *files:
    @echo '["_docstring-args"]' >> "$CALLS"

_leaks-run:
    @echo '["_leaks-run"]' >> "$CALLS"; exit "${FAIL:-0}"

_fuzz-run:
    @echo '["_fuzz-run"]' >> "$CALLS"; exit "${FAIL:-0}"

_mutate-run:
    @echo '["_mutate-run"]' >> "$CALLS"; exit "${FAIL:-0}"

_coverage-run:
    @echo '["_coverage-run"]' >> "$CALLS"; exit "${FAIL:-0}"

_package-run:
    @echo '["_package-run"]' >> "$CALLS"; mkdir -p dist; echo checked > dist/a.whl
    @git hash-object dist/*.whl > dist/.checked
"""

TOOL = """#!{python}
import json, os, sys
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]) + "\\n")
"""

NINJA = """#!/bin/sh
# Called as: ninja -C <build> -t commands _duckdb, or -t deps <object>.
[ "$4" = deps ] && exit 1
printf 'echo first\\n'
cat "$2/link.txt"
"""

FILES = {
    ".gitignore": "calls.log\nbuild/\ndist/\n",
    ".python-version": "3.12\n",
    "pyproject.toml": "[project]\nname = 'scratch'\n",
    "uv.lock": "lock\n",
    "commitlint.config.mjs": "export default {};\n",
    ".githooks/pre-commit": "#!/bin/sh\n",
    "src/sqlearn/a.py": "a = 1\n",
    "src/sqlearn/b.py": "b = 2\n",
    "tests/test_a.py": "def test_a():\n    pass\n",
    "docs/guide/notes.md": "# Notes\n",
    "docs/conf.py": "project = 'scratch'\n",
    "docs/architecture/engine-inventory.md": "| `a.py` | 1 |\n",
    "engine/extension/src/sqlearn_extension.cpp": "// the extension\n",
    "engine/extension/test/sql/sqlearn_version.test": "require sqlearn\n",
    "engine/src/core/version.cpp": "// core\n",
    "engine/src/raw/buffer.hpp": "// raw\n",
    "engine/sqllogic/CMakeLists.txt": "# the runner's build\n",
    "engine/cmake/sql_tests.cmake": "# a helper\n",
}


def build(repo):
    """Write the wheel's build of the scratch engine: group ``core``.

    ``sq_groups.json``, ``compile_commands.json`` naming the real compiler
    and ``link.txt``, which the ``ninja`` stand-in prints (git-ignored).
    """
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("c++ is needed: just doctor")
    out = repo / _groups.WHEEL_BUILD
    out.mkdir(parents=True)
    source = repo / "engine" / "src" / "core" / "version.cpp"
    manifest = {
        "groups": [
            {
                "name": name,
                "dir": f"engine/src/{name}",
                "depends": [],
                "python_tests": [],
                "validation": [],
                "bench": [],
            }
            for name in ("core", "raw")
        ],
        "shared": ["engine/extension"],
    }
    (out / "sq_groups.json").write_text(json.dumps(manifest))
    argv = [compiler, "-std=c++23", "-o", "version.o", "-c", str(source)]
    entry = {
        "directory": str(out),
        "command": shlex.join(argv),
        "file": str(source),
        "output": str(out / "version.o"),
    }
    (out / "compile_commands.json").write_text(json.dumps([entry]))
    (out / "link.txt").write_text(f"{compiler} -bundle -o _duckdb.so version.o\n")


def git(cwd, *args, env):
    """Run git in cwd."""
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def scratch(tmp_path):
    """A committed scratch repository, its environment, and its tools' log."""
    repo = tmp_path / "repo"
    for name, text in FILES.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _justfile.copy(repo, "real.just")
    (repo / "justfile").write_text(OVERRIDES)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ninja").write_text(NINJA)
    (bin_dir / "ninja").chmod(0o755)
    build(repo)
    for tool in ("ruff", "typos", "rumdl", "numpydoc", "ty", "mypy", "uv"):
        (bin_dir / tool).write_text(TOOL.format(python=sys.executable))
        (bin_dir / tool).chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    ambient = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = {
        **ambient,
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": f"{bin_dir}{os.pathsep}{ambient['PATH']}",
        "PYTHONPATH": os.pathsep.join([str(REPO / "tests" / "assumed"), str(REPO)]),
        "CALLS": str(tmp_path / "calls.log"),
    }
    git(repo, "init", "-b", "main", env=env)
    git(repo, "add", "-A", env=env)
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    git(repo, *who, "commit", "-qm", "start", env=env)
    return repo, env


SLOW = ("leaks", "fuzz", "mutate", "coverage")
WHERE = {"docs": "build", "package": "build"} | dict.fromkeys(("sql", *SLOW), "test")
"""The task a type is of, when it is not ``check``."""


def just(repo, env, name, depth="fast"):
    """Run the type `name` in the scratch repository, with this environment."""
    checks = f"{sys.executable} -m validation._checks"
    recipe = f"_{WHERE.get(name, 'check')}-{name}"
    done = subprocess.run(
        [
            "just",
            "--set",
            "checks",
            checks,
            "--set",
            "bare_checks",
            checks,
            recipe,
            depth,
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def calls(env):
    """Return and forget the tools' calls since the last look, argv each."""
    log = Path(env["CALLS"])
    if not log.exists():
        return []
    lines = log.read_text().splitlines()
    log.unlink()
    return [json.loads(line) for line in lines]


SQL = ["uv", "run", "--locked", "python", "-m", "validation._ctest", "sqllogic"]
"""The SQL tests' step: the runner's own records then decide."""


def test_a_docs_only_change_rebuilds_the_docs_alone(scratch):
    """An edited guide page is an input of the docs and of no test."""
    repo, env = scratch
    just(repo, env, "sql")
    just(repo, env, "docs")
    assert calls(env) == [SQL, ["_site-pages"]]
    (repo / "docs" / "guide" / "notes.md").write_text("# Notes, edited\n")
    assert "sql: unchanged since a passed run" in just(repo, env, "sql")
    just(repo, env, "docs")
    assert calls(env) == [["_site-pages"]]


def test_a_change_to_one_python_file_lints_only_that_file(scratch):
    """One edited module: each lint tool that takes Python checks it alone."""
    repo, env = scratch
    for name in ("lint", "spelling", "format"):
        just(repo, env, name)
    first = calls(env)
    assert [c[:3] for c in first] == [
        ["ruff", "check", "--force-exclude"],
        ["rumdl", "check", "docs/architecture/engine-inventory.md"],
        ["typos", "--force-exclude", ".githooks/pre-commit"],
        ["ruff", "format", "--check"],
        ["rumdl", "fmt", "--check"],
    ]
    assert {"src/sqlearn/a.py", "src/sqlearn/b.py"} <= set(first[0])
    (repo / "src" / "sqlearn" / "a.py").write_text("a = 10\n")
    for name in ("lint", "spelling", "format"):
        just(repo, env, name)
    assert calls(env) == [
        ["ruff", "check", "--force-exclude", "src/sqlearn/a.py"],
        ["typos", "--force-exclude", "src/sqlearn/a.py"],
        ["ruff", "format", "--check", "--force-exclude", "src/sqlearn/a.py"],
    ]


def test_an_edit_of_an_imported_recipe_file_lints_every_file_again(scratch):
    """The recipes under ``just/`` are settings, as the root justfile is."""
    repo, env = scratch
    just(repo, env, "lint")
    calls(env)
    recipes = repo / "just" / "check.just"
    recipes.write_text(recipes.read_text() + "\n# a comment\n")
    just(repo, env, "lint")
    ruff = next(c for c in calls(env) if c[0] == "ruff")
    assert "src/sqlearn/a.py" in ruff
    assert "src/sqlearn/b.py" in ruff


@pytest.mark.parametrize(
    "changed",
    [
        "engine/extension/src/sqlearn_extension.cpp",
        "engine/extension/test/sql/sqlearn_version.test",
        "engine/extension/test/sql/new.test",
        "engine/src/core/version.cpp",
        "engine/sqllogic/CMakeLists.txt",
        "engine/cmake/sql_tests.cmake",
    ],
)
def test_a_change_to_the_extension_reruns_its_sql_tests(scratch, changed):
    """the SQL tests runs the SQL tests once, skips them on a docs edit, and
    runs them again when the extension's or our C++ code, a .test file or the
    runner's build changed (a C++ comment alone does not: see below)."""
    repo, env = scratch
    just(repo, env, "sql")
    assert calls(env) == [SQL]
    (repo / "docs" / "guide" / "notes.md").write_text("# Notes, edited\n")
    assert "sql: unchanged since a passed run" in just(repo, env, "sql")
    assert calls(env) == []
    path = repo / changed
    added = "int changed;\n" if path.suffix == ".cpp" else "// changed\n"
    path.write_text((path.read_text() if path.exists() else "") + added)
    just(repo, env, "sql")
    assert calls(env) == [SQL]


def _pin(repo, env, number):
    """Bump duckdb-python, a real submodule of two commits, to commit `number`.

    The module's fingerprint reads what is checked out (``git submodule
    status``), so a bump checks the commit out and stages it, as a real one
    does.
    """
    origin = repo.parent / "duckdb-origin"
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    if not origin.exists():
        origin.mkdir()
        git(origin, "init", "-q", env=env)
        for n in (1, 2):
            (origin / "f.txt").write_text(f"{n}\n")
            git(origin, "add", ".", env=env)
            git(origin, *who, "commit", "-qm", str(n), env=env)
    commits = subprocess.run(
        ["git", "rev-list", "--reverse", "HEAD"],
        cwd=origin,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    sub = repo / "engine" / "duckdb-python"
    if not sub.exists():
        git(
            repo,
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            "-q",
            str(origin),
            "engine/duckdb-python",
            env=env,
        )
    git(sub, "checkout", "-q", commits[number - 1], env=env)
    git(repo, "add", "engine/duckdb-python", env=env)


def test_a_duckdb_bump_reruns_the_sql_tests(scratch):
    """A new commit of duckdb-python's gitlink, which pins DuckDB's, reruns
    the SQL tests."""
    repo, env = scratch
    _pin(repo, env, 1)
    just(repo, env, "sql")
    assert calls(env) == [SQL]
    assert "sql: unchanged since a passed run" in just(repo, env, "sql")
    _pin(repo, env, 2)
    just(repo, env, "sql")
    assert calls(env) == [SQL]


@pytest.mark.parametrize(
    ("task", "first"),
    [("docs", "_site-pages"), ("typing", "ty"), ("docstrings", "numpydoc")],
)
def test_a_duckdb_bump_reruns_what_runs_on_the_engine(scratch, task, first):
    """The docs build runs its doctests on the built module and ty and mypy
    read its stubs; the docstring checks are keyed the same way. A new commit
    of duckdb-python's gitlink reruns each."""
    repo, env = scratch
    _pin(repo, env, 1)
    just(repo, env, task)
    assert calls(env)[0][0] == first
    assert f"{task}: unchanged since a passed run" in just(repo, env, task)
    assert calls(env) == []
    _pin(repo, env, 2)
    just(repo, env, task)
    assert calls(env)[0][0] == first


@pytest.mark.parametrize(
    ("task", "first"),
    [("docs", "_site-pages"), ("typing", "ty"), ("docstrings", "numpydoc")],
)
@pytest.mark.parametrize(
    "changed",
    [
        "engine/src/core/version.cpp",
        "engine/extension/src/sqlearn_extension.cpp",
    ],
)
def test_a_core_change_reruns_sql_and_docs(scratch, task, first, changed):
    """A code change in the engine rebuilds the module, so the checks that
    run on it run again; the SQL tests too (below)."""
    repo, env = scratch
    just(repo, env, task)
    calls(env)
    path = repo / changed
    path.write_text(path.read_text() + "int changed;\n")
    just(repo, env, task)
    assert calls(env)[0][0] == first


@pytest.mark.parametrize(
    ("task", "first"),
    [
        ("docs", "_site-pages"),
        ("typing", "ty"),
        ("docstrings", "numpydoc"),
        ("sql", "uv"),
    ],
)
@pytest.mark.parametrize(
    "changed",
    [
        "engine/src/core/version.cpp",
        "engine/extension/src/sqlearn_extension.cpp",
    ],
)
def test_a_cpp_comment_edit_keeps_the_docs_record(scratch, task, first, changed):
    """A comment edited within its line changes no fingerprint: the docs
    build, the type checks, the docstring checks and the SQL tests stay
    unchanged since a passed run."""
    repo, env = scratch
    just(repo, env, task)
    calls(env)
    path = repo / changed
    path.write_text(path.read_text().replace("//", "// edited"))
    assert f"{task}: unchanged since a passed run" in just(repo, env, task)
    assert calls(env) == []


@pytest.mark.parametrize("task", ["docs", "typing", "docstrings"])
def test_a_cmake_text_edit_keeps_what_runs_on_the_module(scratch, task):
    """CMake text reaches the module only through what it makes the build do
    (the compile entries, the link command), so a comment there reruns
    none of them."""
    repo, env = scratch
    just(repo, env, task)
    calls(env)
    path = repo / "engine" / "cmake" / "sql_tests.cmake"
    path.write_text(path.read_text() + "# changed\n")
    assert f"{task}: unchanged since a passed run" in just(repo, env, task)


def test_a_cpp_comment_under_engine_src_keeps_the_sql_digest(scratch, monkeypatch):
    """``sql`` reads the C++ through the module's fingerprint: a comment
    changes no digest, a code change in ``core`` changes it."""
    repo, env = scratch
    monkeypatch.setenv("PATH", env["PATH"])
    sql = _checks.TASKS["sql"]
    before = _checks.digest(sql, repo)
    path = repo / "engine" / "src" / "core" / "version.cpp"
    path.write_text(path.read_text().replace("//", "// edited"))
    assert _checks.digest(sql, repo) == before
    path.write_text(path.read_text() + "int changed;\n")
    assert _checks.digest(sql, repo) != before


@pytest.mark.parametrize("task", ["docs", "typing", "docstrings", "sql"])
def test_unreadable_fingerprints_rerun_the_task_and_record_nothing_matching(
    scratch, task
):
    """No manifest: the reason is printed and the task runs each time."""
    repo, env = scratch
    (repo / _groups.WHEEL_BUILD / "sq_groups.json").unlink()
    out = just(repo, env, task)
    assert "sq_groups.json" in out
    assert calls(env)
    assert f"{task}: unchanged" not in just(repo, env, task)
    assert calls(env)


def test_every_cache_key_under_engine_reaches_a_fingerprint():
    """pyproject's ``tool.uv.cache-keys`` under ``engine/`` is what uv
    rebuilds the module on. Each reaches a fingerprint: a group's directory
    or a shared one (the real manifest), or the CMake files, which reach it
    through the compile entries and the link command. The pins are the
    shared part's. The compiler stamp is a git-ignored file no digest can
    see: the tasks name the compiler as a tool instead."""
    import tomllib

    from validation import _groups

    keys = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["uv"][
        "cache-keys"
    ]
    paths = {
        k["file"].removesuffix("/**")
        for k in keys
        if "file" in k and k["file"].startswith("engine/")
    }
    paths.discard("engine/.compiler-stamp")
    groups, shared = _groups.load(_groups.installed_build(REPO))
    held = {g.dir for g in groups.values()} | set(shared)
    cmake = {"engine/CMakeLists.txt", "engine/cmake"}

    def reached(path):
        """Whether the fingerprint holds `path`: it is, or sits under, a
        group's or a shared directory, or every directory under it is."""
        if any(path == h or path.startswith(f"{h}/") for h in held):
            return True
        below = [h for h in held if h.startswith(f"{path}/")]
        subdirs = {
            d.relative_to(REPO).as_posix()
            for d in (REPO / path).iterdir()
            if d.is_dir() and any(d.rglob("*.[ch]pp"))
        }
        return bool(below) and subdirs <= held

    assert [p for p in paths - cmake if not reached(p)] == []
    assert cmake <= paths
    links = _checks._gitlinks(("engine",), REPO)
    assert links, "the engine pins its submodules"


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_deep_sql_runs_every_sql_test(scratch, depth):
    """Whatever the record says, and the runner's own records too."""
    repo, env = scratch
    just(repo, env, "sql")
    just(repo, env, "sql", depth)
    assert calls(env) == [SQL, [*SQL, "--all"]]


@pytest.mark.parametrize("name", SLOW)
def test_a_slow_tool_runs_once_then_is_skipped(scratch, name):
    """Tens of minutes together, they run only for a change they can see."""
    repo, env = scratch
    just(repo, env, name)
    assert calls(env) == [[f"_{name}-run"]]
    assert f"{name}: unchanged since a passed run" in just(repo, env, name)
    assert calls(env) == []
    just(repo, env, name, "deep")
    assert calls(env) == [[f"_{name}-run"]]


@pytest.mark.parametrize("name", ["leaks", "fuzz", "mutate"])
@pytest.mark.parametrize(
    "changed", ["src/sqlearn/a.py", "tests/test_a.py", "docs/guide/notes.md"]
)
def test_a_python_or_docs_change_runs_no_slow_cxx_tool(scratch, name, changed):
    """None of them reads it."""
    repo, env = scratch
    just(repo, env, name)
    calls(env)
    (repo / changed).write_text("a = 10\n")
    just(repo, env, name)
    assert calls(env) == []


@pytest.mark.parametrize("changed", ["src/sqlearn/a.py", "tests/test_a.py"])
def test_a_python_change_runs_the_coverage_gates(scratch, changed):
    """One of the two gates is the Python's."""
    repo, env = scratch
    just(repo, env, "coverage")
    calls(env)
    (repo / changed).write_text("a = 10\n")
    just(repo, env, "coverage")
    assert calls(env) == [["_coverage-run"]]


@pytest.mark.parametrize("name", SLOW)
def test_a_code_change_in_a_group_runs_its_slow_tools(scratch, name):
    """Its fingerprint is not that of the last pass."""
    repo, env = scratch
    just(repo, env, name)
    calls(env)
    path = repo / "engine" / "src" / "core" / "version.cpp"
    path.write_text(path.read_text() + "int changed;\n")
    just(repo, env, name)
    assert calls(env) == [[f"_{name}-run"]]


def test_a_comment_in_a_group_runs_mutation_testing(scratch):
    """mull.yml names a survivor by line and column, which a comment moves."""
    repo, env = scratch
    just(repo, env, "mutate")
    calls(env)
    path = repo / "engine" / "src" / "core" / "version.cpp"
    path.write_text(path.read_text().replace("//", "// edited"))
    just(repo, env, "mutate")
    assert calls(env) == [["_mutate-run"]]


@pytest.mark.parametrize("name", ["leaks", "fuzz"])
def test_a_comment_in_a_group_runs_no_slow_cxx_tool(scratch, name):
    """A fingerprint leaves comments out."""
    repo, env = scratch
    just(repo, env, name)
    calls(env)
    path = repo / "engine" / "src" / "core" / "version.cpp"
    path.write_text(path.read_text().replace("//", "// edited"))
    just(repo, env, name)
    assert calls(env) == []


@pytest.mark.parametrize("name", SLOW)
def test_a_slow_tool_that_failed_is_not_remembered(scratch, name):
    """A failure just seen is never skipped."""
    repo, env = scratch
    recipe = ["just", "--set", "checks", f"{sys.executable} -m validation._checks"]
    done = subprocess.run(
        [*recipe, f"_test-{name}", "fast"],
        cwd=repo,
        env={**env, "FAIL": "3"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    calls(env)
    just(repo, env, name)
    assert calls(env) == [[f"_{name}-run"]]


def test_fuzzing_for_a_time_of_its_own_fuzzes(scratch):
    """seconds= asks for a run: it is never skipped."""
    repo, env = scratch
    just(repo, env, "fuzz")
    calls(env)
    just(repo, {**env, "SQ_SECONDS": "120"}, "fuzz")
    assert calls(env) == [["_fuzz-run"]]


def test_fuzzing_for_a_time_of_its_own_is_not_remembered(scratch):
    """A second of fuzzing is no minute's pass."""
    repo, env = scratch
    just(repo, {**env, "SQ_SECONDS": "1"}, "fuzz")
    calls(env)
    just(repo, env, "fuzz")
    assert calls(env) == [["_fuzz-run"]]


def test_a_new_fuzz_input_is_no_change_of_the_fuzzed_code(scratch):
    """Each run adds to the corpus: it is the run's output."""
    repo, env = scratch
    just(repo, env, "fuzz")
    calls(env)
    corpus = repo / "engine" / "fuzz" / "corpus" / "parse_version"
    corpus.mkdir(parents=True)
    (corpus / "new").write_text("1.2")
    just(repo, env, "fuzz")
    assert calls(env) == []


def test_the_wheel_is_built_again_only_for_a_change_or_when_it_is_gone(scratch):
    """A skip must leave a wheel to use."""
    repo, env = scratch
    just(repo, env, "package")
    just(repo, env, "package")
    assert calls(env) == [["_package-run"]]
    (repo / "dist" / "a.whl").unlink()
    just(repo, env, "package")
    assert calls(env) == [["_package-run"]]
    (repo / "dist" / "a.whl").write_text("another wheel, never checked")
    just(repo, env, "package")
    assert calls(env) == [["_package-run"]]
    (repo / "src" / "sqlearn" / "a.py").write_text("a = 10\n")
    just(repo, env, "package")
    assert calls(env) == [["_package-run"]]


def test_a_cpp_code_edit_while_a_check_runs_is_not_recorded(
    scratch, monkeypatch, capsys
):
    """A step that edits a core code line mid-run: the module moved, so the
    pass is not recorded and the next run runs again."""
    repo, env = scratch
    monkeypatch.setenv("PATH", env["PATH"])
    source = repo / "engine" / "src" / "core" / "version.cpp"
    edit = (
        f"import pathlib; p = pathlib.Path({str(source)!r}); "
        "p.write_text(p.read_text() + 'int moved;\\n')"
    )
    task = _checks.Task(
        name="moves",
        inputs=("docs",),
        config=(),
        steps=(_checks.Step((sys.executable, "-c", edit)),),
        per_file=False,
        module=("core",),
    )
    monkeypatch.setitem(_checks.TASKS, "moves", task)
    capsys.readouterr()
    assert _checks.run("moves", repo) == 0
    assert "moves: not recorded" in capsys.readouterr().out
    assert _checks.load(_checks.record_dir(repo), "moves") == []


@pytest.mark.parametrize("recipe", ["check", "test", "build", "verify", "bench"])
def test_every_task_that_builds_writes_the_compiler_stamp_first(recipe):
    """Before the first uv run, which rebuilds the module when it changed."""
    depends = _justfile.dump()["recipes"][recipe]["dependencies"]
    assert [d["recipe"] for d in depends] == ["_compiler-stamp"]


def _recipe_text(recipe):
    """The recipe as ``just`` prints it."""
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "--show", recipe],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


SETUP_FETCH = (
    "git submodule update --init\n"
    "git -C engine/duckdb-python submodule update --init external/duckdb"
)


def test_doctor_names_llvm_by_the_justfile_variable():
    """``doctor`` finds clang through ``llvm``, not a second literal path."""
    assert "/opt/homebrew/opt/llvm" not in _recipe_text("doctor")


def test_setup_fetches_no_nested_submodule_but_duckdbs():
    """``setup`` fetches the top-level submodules and DuckDB, nested in
    duckdb-python; RapidCheck's ``ext/`` stays unfetched."""
    body = _recipe_text("setup")
    assert "--recursive" not in body
    assert SETUP_FETCH in "\n".join(line.strip() for line in body.splitlines())


def test_only_the_coverage_gate_writes_the_tests_report():
    """The floor's whole run, with coverage; a version's own run has neither."""
    gate = [x for x in _recipe_text("_coverage-run").splitlines() if "--suite" in x]
    others = [x for x in _recipe_text("_test-python").splitlines() if "--suite" in x]
    assert len(gate) == len(others) == 1
    assert "--coverage --report" in gate[0]
    assert "--report" not in others[0]
    assert "--coverage" not in others[0]
