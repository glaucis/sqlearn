"""Tests of how the justfile is laid out: the root and the files it imports."""

import os
import re
import shutil
import subprocess

import pytest

from tests import _justfile
from validation import _command, _words


def test_every_file_under_just_is_imported():
    """The root imports each file under ``just/``, and no other."""
    root = (_justfile.REPO / "justfile").read_text(encoding="utf-8")
    imported = re.findall(r"^import '(just/[a-z-]+\.just)'$", root, re.MULTILINE)
    present = [f"just/{path.name}" for path in _justfile.files()[1:]]
    assert present
    assert sorted(imported) == present


def test_no_file_of_recipes_passes_two_hundred_and_twenty_lines():
    """A file that grows past reading is cut by subject."""
    for path in _justfile.files():
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= 220, f"{path.name} has {lines} lines"


TYPES = {
    "fmt": ["python", "markdown", "engine", "bazel"],
    "fetch": ["mathjax", "inventories", "mull"],
    "check": [
        *("format", "lint", "spelling", "typing", "docstrings", "analysis"),
        *("includes", "headers", "links", "libraries", "lockfile", "secrets"),
        "devdata",
        *("stubs", "commits", "attribution", "workflows", "leftovers", "files"),
        "vulnerabilities",
    ],
    "test": [
        *("python", "engine", "sql", "sanitize", "leaks", "fuzz", "mutate"),
        "coverage",
    ],
    "build": [
        *("engine", "module", "package", "docs", "site", "stubs", "api"),
        *("results", "database"),
    ],
    "validate": ["gram", "linalg"],
    "bench": [
        "bench_buffer",
        "bench_hardening",
        "duckdb_builds",
        "gram",
        "linalg",
        "bench_linalg",
    ],
    "clean": ["stale", "builds", "caches"],
}
"""Each task's types, in the order the spec gives them."""


@pytest.mark.parametrize("task", TYPES)
def test_a_task_has_the_types_the_spec_gives_it(task):
    """One private recipe a type, and the task's own recipe beside them."""
    assert list(_command.types(_justfile.REPO, task)) == TYPES[task]
    assert not _justfile.dump()["recipes"][task]["private"]


def test_the_benchmarks_are_the_programs_there_are():
    """A type each, the C++ programs and the page scripts, so ``all`` has all."""
    programs = (_justfile.REPO / "engine" / "bench").glob("bench_*.cpp")
    scripts = (_justfile.REPO / "validation" / "benchmarks").glob("[!_]*.py")
    names = [p.stem for p in programs] + [p.stem for p in scripts]
    assert sorted(TYPES["bench"]) == sorted(names)


def test_a_benchmark_is_built_before_the_queue_asks_if_it_is_due():
    """fast builds what the item measures, in release and, for a program, in
    profile, before the queue reads its bytes: the bytes of an edit not yet
    built would match the last record."""
    text = (_justfile.REPO / "just" / "bench.just").read_text(encoding="utf-8")
    fast = text[text.index("if [ {{ depth }} = fast ]") :]
    fast = fast[: fast.index("validation._queue run")]
    assert "build release" in fast
    assert re.search(r"bench_\*\).*build profile", fast, re.DOTALL)
    assert "flavors" not in fast


def test_verify_leaves_out_only_what_changes_a_committed_file_or_repeats():
    """A proof changes no committed file: the by-hand types are the ones
    that write one (stubs, api, results) or a file of the user's (the site,
    clangd's database), and verify leaves out exactly those."""
    kinds = [k for t in TYPES for k in _command.types(_justfile.REPO, t).values()]
    out = {f"{k.task} {k.name}" for k in kinds if k.by_hand}
    assert out == {
        *("build stubs", "build api", "build site"),
        *("build results", "build database"),
    }
    proved = [k for t in _command.VERIFIED for k in kinds if k.task == t]
    verified = _command.verified(_justfile.REPO, _command.VERIFIED)
    assert {f"{k.task} {k.name}" for k in verified} == {
        f"{k.task} {k.name}" for k in proved
    } - out


def test_verify_runs_the_full_tiers_types_at_deep_alone():
    """A type whose every target is the full tier's runs at deep alone
    (ruling 8 of part 7a): full.sh's rows' types and the wheel."""
    kinds = _command.verified(_justfile.REPO, _command.VERIFIED)
    deep = {f"{k.task} {k.name}" for k in kinds if k.rows or k.full}
    assert deep == {
        *("test sanitize", "test leaks", "test fuzz", "test mutate"),
        *("test coverage", "build package"),
    }


def test_verify_never_runs_a_benchmark():
    """No check runs a benchmark (ADR 0072): bench is no task verify runs."""
    assert "bench" not in _command.VERIFIED
    assert not [
        k
        for k in _command.verified(_justfile.REPO, _command.VERIFIED)
        if k.task == "bench"
    ]


def test_no_type_of_check_test_or_build_says_it_remembers():
    """Bazel's caches are the only memory of a check, a test or a build
    (ruling 5 of part 7a): no type of theirs says it remembers anything of
    its own; a benchmark's queue alone does (``bench``)."""
    for task in ("check", "test", "build"):
        for kind in _command.types(_justfile.REPO, task).values():
            assert not kind.memory, f"{task} {kind.name}"


def test_every_option_and_system_a_type_names_exists():
    """A slip in the metadata would be a fact about nothing."""
    for task in TYPES:
        for kind in _command.types(_justfile.REPO, task).values():
            assert set(kind.options) <= set(_command.OPTIONS) - {"dry"}
            assert set(kind.systems) <= set(_words.SYSTEMS)


def test_no_recipe_of_the_old_names_is_left():
    """A deleted name is kept as no alias."""
    found = _justfile.dump()
    assert found["aliases"] == {}
    assert _justfile.OLD & set(found["recipes"]) == set()


def test_each_option_is_a_variable_exported_with_its_default():
    """An option holds when a recipe starts another, and an unknown one stops
    the command before anything runs (just's own rule for a variable)."""
    found = _justfile.dump()["assignments"]
    for name, default in _command.OPTIONS.items():
        variable = f"SQ_{name.upper()}"
        assert found[name]["value"] == ["call", "env", variable, default]
        assert found[variable]["export"]
        assert found[variable]["value"] == ["variable", name]


FETCHED = {
    "mathjax": ["docs/_static/mathjax/tex-chtml.js"],
    "inventories": ["docs/_inventories/python.inv", "docs/_inventories/duckdb.inv"],
}

CURL = """#!/bin/sh
echo curl >> "$CALLS"
exit 7
"""


@pytest.mark.parametrize("name", FETCHED)
@pytest.mark.parametrize("depth", ["fast", "deep"])
def test_fast_skips_a_download_that_is_there_and_deep_takes_it_again(
    tmp_path, name, depth
):
    """The stand-in curl logs that it was asked, and fails."""
    _justfile.copy(tmp_path)
    for path in FETCHED[name]:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("there\n")
    pins = [
        _justfile.dump()["assignments"][v]["value"]
        for v in ("mathjax_version", "mathjax_integrity", "font_integrity")
    ]
    if name == "mathjax":
        (tmp_path / "docs/_static/mathjax/.pinned").write_text("\n".join(pins) + "\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "curl").write_text(CURL)
    (tools / "curl").chmod(0o755)
    report = tmp_path / "report"
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls.log"),
        "SQ_REPORT": str(report),
        "SQ_PIECE": f"fetch-{name}",
    }
    done = subprocess.run(
        ["just", f"_fetch-{name}", depth],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    asked = (tmp_path / "calls.log").exists()
    assert asked == (depth == "deep"), done.stdout + done.stderr
    assert (done.returncode == 0) == (depth == "fast")
    assert report.exists() == (depth == "fast")


def _opening(path):
    """Return the comment a file opens with, without its ``#``."""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        lines.append(line.removeprefix("#").removeprefix(" "))
    return "\n".join(lines)


@pytest.mark.parametrize("task", [t for t in TYPES if TYPES[t]])
def test_a_files_opening_comment_names_every_type_its_task_takes(task):
    """Each with a line on what it runs, so the files are the manual."""
    files = [p for p in _justfile.files() if f"\n{task} *words" in p.read_text()]
    assert len(files) == 1
    opening = _opening(files[0])
    for name in TYPES[task]:
        line = rf"^ +{re.escape(name)} {{2,}}\S"
        assert re.search(line, opening, re.MULTILINE), f"{task} {name}"


def test_every_file_opens_with_what_it_holds():
    """Someone who opens one file can use it."""
    for path in _justfile.files():
        assert len(_opening(path).splitlines()) >= 3, path.name


def test_a_files_comment_names_every_option_its_types_read():
    """With what each is for."""
    for task in TYPES:
        for kind in _command.types(_justfile.REPO, task).values():
            path = next(
                p for p in _justfile.files() if f"\n{kind.recipe} " in p.read_text()
            )
            for option in kind.options:
                assert f"{option}=" in _opening(path), f"{task} {kind.name}"


def test_the_roots_comment_names_every_task_and_plain_command():
    """Someone who reads only that comment can type any command."""
    opening = _opening(_justfile.REPO / "justfile")
    public = {
        name
        for name, recipe in _justfile.dump()["recipes"].items()
        if not recipe["private"] and name != "default"
    }
    for name in public:
        assert re.search(rf"^ +{re.escape(name)}\b", opening, re.MULTILINE), name
    for option in _command.OPTIONS:
        assert f"{option}=" in opening, option
    for word in (*_words.DEPTHS, *_words.PLACES):
        assert re.search(rf"^ +{word}\b", opening, re.MULTILINE), word


def test_every_recipe_says_what_it_does():
    """Its comment's last line is what `just --list` and the help show."""
    for name, recipe in _justfile.dump()["recipes"].items():
        assert recipe["doc"], name
        assert len(recipe["doc"]) <= 130, f"{name}: the last line is long"


@pytest.fixture
def work(tmp_path):
    """The justfile in a scratch repository, uv a stand-in that logs its calls."""
    _justfile.copy(tmp_path)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "uv").write_text('#!/bin/sh\necho "$*" >> "$CALLS"\n')
    (tools / "uv").chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    def run(recipe, *args, **options):
        env = {
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(tmp_path / "calls.log"),
            **{f"SQ_{k.upper()}": v for k, v in options.items()},
        }
        return subprocess.run(
            ["just", recipe, *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    return run, tmp_path


@pytest.mark.parametrize("out", ["", "docs", ".", "..", "/", "just", "sub/../docs"])
def test_the_site_is_never_laid_over_what_it_did_not_make(work, out):
    """The folder is emptied first, so it must be the site's own."""
    run, root = work
    (root / "docs").mkdir()
    (root / "docs" / "mine.md").write_text("mine\n")
    done = run("_site-lay", out=out)
    assert done.returncode != 0, done.stdout
    assert "Fix: just out=_site" in done.stderr
    assert (root / "docs" / "mine.md").exists()
    assert (root / "just").exists()


@pytest.mark.parametrize("out", ["_site", "new", "sub/new"])
def test_the_site_is_laid_out_in_a_folder_of_its_own(work, out):
    """And again over itself: the redirect at its root, an empty dev/ for
    //:site's pages, what an earlier run left gone."""
    run, root = work
    (root / "docs/_redirect").mkdir(parents=True)
    (root / "docs/_redirect/index.html").write_text("redirect")
    for _ in range(2):
        done = run("_site-lay", out=out)
        assert done.returncode == 0, done.stderr
        assert list((root / out / "dev").iterdir()) == []
        (root / out / "dev" / "index.html").write_text("a page")
    assert (root / out / "index.html").read_text() == "redirect"


def test_the_site_is_never_laid_outside_the_checkout(work):
    """/tmp/site: refused as today, nothing made there."""
    run, root = work
    done = run("_site-lay", out=str(root.parent / "elsewhere"))
    assert done.returncode != 0
    assert "Fix: just out=_site" in done.stderr
    assert not (root.parent / "elsewhere").exists()


@pytest.mark.parametrize(
    ("recipe", "module"),
    [("_test-engine", "_bazel"), ("_test-sanitize", "_bazel")],
)
def test_the_cpp_tests_build_no_module(tmp_path, recipe, module):
    """They are sqlearn's own C++, with no DuckDB: a `uv run` that installs the
    project would compile it first (928 of 996 seconds, run 46461583835). The
    recipe is run with a stand-in `uv` that keeps its arguments."""
    if os.name == "nt":
        pytest.skip("the recipe runs cmake itself on Windows")
    uv = tmp_path / "uv"
    uv.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/calls"\n')
    uv.chmod(0o755)
    _justfile.copy(tmp_path)
    (tmp_path / "engine").mkdir()
    done = subprocess.run(
        ["just", "--justfile", str(tmp_path / "justfile"), recipe, "fast"],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls
    started = f"run --no-project python -m validation.{module} "
    assert all(call.startswith(started) for call in calls)


def test_the_hooks_checks_hold_buildifiers_formatting():
    """A commit of a Bazel file is clean by the hook alone (ruling 12 of part
    7a): ``pre-commit`` runs ``_bazel-format``."""
    recipe = _justfile.dump()["recipes"]["pre-commit"]
    assert "_bazel-format" in [d["recipe"] for d in recipe["dependencies"]]


@pytest.mark.skipif(
    shutil.which("buildifier") is None,
    reason="the locked buildifier (bash tools/fetch.sh)",
)
def test_fmt_bazel_formats_gits_bazel_files_and_no_other(work):
    """buildifier, its lint off, over the Bazel files git lists or would
    take: a misformatted ``.bzl`` and ``BUILD.bazel`` are rewritten; an
    ignored one and a file of another kind are left."""
    run, root = work
    misformatted = 'x=struct(a=1,b="two")\n'
    (root / ".gitignore").write_text("ignored/\n")
    for path in ("defs.bzl", "pkg/BUILD.bazel", "ignored/BUILD.bazel", "a.txt"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(misformatted)
    done = run("_fmt-bazel")
    assert done.returncode == 0, done.stderr
    # A BUILD file's call takes a line an argument; a .bzl's need not.
    assert (root / "defs.bzl").read_text() == 'x = struct(a = 1, b = "two")\n'
    assert (root / "pkg/BUILD.bazel").read_text() == (
        'x = struct(\n    a = 1,\n    b = "two",\n)\n'
    )
    assert (root / "ignored/BUILD.bazel").read_text() == misformatted
    assert (root / "a.txt").read_text() == misformatted


def _recipe_text(recipe):
    """The recipe as ``just`` prints it."""
    return subprocess.run(
        ["just", "--justfile", str(_justfile.REPO / "justfile"), "--show", recipe],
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


def test_just_names_one_llvm_prefix():
    """The justfile's LLVM tools come from the same SQ_LLVM_ROOT."""
    done = subprocess.run(
        ["just", "--evaluate", "llvm"],
        cwd=_justfile.REPO,
        env={**os.environ, "SQ_LLVM_ROOT": "/x"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "/x/bin"


@pytest.mark.parametrize("recipe", ["_lockfile", "upgrade"])
def test_a_recipe_that_locks_installs_the_build_tools_first(recipe):
    """uv reads sqlearn's version from its build backend to lock, and without
    isolation finds the backend only in the project's environment: a recipe
    that locks installs the build group first, so it works in an empty one."""
    recipes = _justfile.dump()["recipes"]
    assert [d["recipe"] for d in recipes[recipe]["dependencies"]] == ["_tools-build"]
    body = recipes["_tools-build"]["body"]
    assert ["".join(str(part) for part in line).strip() for line in body] == [
        "uv sync --frozen --inexact --only-group build"
    ]
