"""Tests of how the justfile is laid out: the root and the files it imports."""

import os
import re
import subprocess

import pytest

from tests import _justfile
from validation import _checks, _command, _words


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
    "fmt": ["python", "markdown", "engine"],
    "fetch": ["mathjax", "inventories", "mull"],
    "check": [
        *("format", "lint", "spelling", "typing", "docstrings", "analysis"),
        *("includes", "headers", "links", "lockfile", "secrets", "devdata"),
        *("stubs", "commits", "attribution", "workflows", "leftovers", "files"),
        "vulnerabilities",
    ],
    "test": [
        *("python", "engine", "sql", "sanitize", "leaks", "fuzz", "mutate"),
        "coverage",
    ],
    "build": ["engine", "module", "package", "docs", "site", "stubs", "api"],
    "validate": [],
    "bench": ["bench_buffer"],
    "clean": ["stale", "builds", "caches"],
}
"""Each task's types, in the order the spec gives them."""


@pytest.mark.parametrize("task", TYPES)
def test_a_task_has_the_types_the_spec_gives_it(task):
    """One private recipe a type, and the task's own recipe beside them."""
    assert list(_command.types(_justfile.REPO, task)) == TYPES[task]
    assert not _justfile.dump()["recipes"][task]["private"]


def test_the_benchmarks_are_the_programs_there_are():
    """A type each, so none is forgotten by ``all``."""
    programs = (_justfile.REPO / "engine" / "bench").glob("bench_*.cpp")
    assert sorted(TYPES["bench"]) == sorted(p.stem for p in programs)


def test_verify_leaves_out_only_what_changes_a_committed_file_or_repeats():
    """A proof changes none of the user's files."""
    kinds = [k for t in TYPES for k in _command.types(_justfile.REPO, t).values()]
    out = {f"{k.task} {k.name}" for k in kinds if k.by_hand}
    assert out == {"build stubs", "build api", "build site"}


def test_every_type_of_the_selection_says_it_remembers():
    """The metadata and the memory agree, type by type."""
    for task in ("check", "test", "build"):
        for kind in _command.types(_justfile.REPO, task).values():
            known = kind.name in _checks.TASKS or (
                kind.name in (*("python", "engine", "sanitize"),) and task == "test"
            )
            assert kind.memory == known, f"{task} {kind.name}"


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
    assert OLD & set(found["recipes"]) == set()


OLD = frozenset(
    [
        "affected",
        "api-snapshot",
        "audit-groups",
        "bench-engine",
        "bench-queue",
        "benchmarks-due",
        "build-docs",
        "build-engine",
        "build-package",
        "build-site",
        "build-tools",
        "cache-hash",
        "check-docstring-args",
        "check-docstrings",
        "check-licences",
        "check-lockfile",
        "check-no-devdata",
        "check-platform",
        "check-release-assets",
        "check-release-tag",
        "check-secrets",
        "check-spelling",
        "check-stubs",
        "check-types",
        "check-types-mypy",
        "check-wheel",
        "checkable-tree",
        "ci-msvc-env",
        "ci-tools-linux",
        "ci-tools-macos",
        "ci-tools-windows",
        "clean-github-caches",
        "clean-stale",
        "compiler-stamp",
        "coverage-engine",
        "docs",
        "docstrings",
        "done",
        "fetch-inventories",
        "fetch-mathjax",
        "fetch-mull",
        "fmt-engine",
        "fmt-markdown",
        "fmt-python",
        "format",
        "full",
        "fuzz",
        "headers-alone",
        "iwyu-engine",
        "leaks-engine",
        "links",
        "lint",
        "lint-markdown",
        "lint-python",
        "mutate-engine",
        "place",
        "probe-cxx26",
        "profile",
        "release-assets",
        "remember-tree",
        "sanitize",
        "sql",
        "stores-stale",
        "stubs",
        "sweep",
        "sweep-stale",
        "test-all",
        "test-engine",
        "test-engine-changed",
        "test-hooks",
        "test-python-versions",
        "test-sql",
        "tidy",
        "tidy-engine",
        "types",
        "upgrade-dependencies",
        "validate-all",
        "verify-checks",
        "verify-engine",
        "verify-linux",
        "verify-mutate",
        "verify-windows",
        "verify-windows-engine",
    ]
)
"""Names the grammar replaced."""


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


CURRENT = (
    "CLAUDE.md",
    "README.md",
    "THIRD_PARTY.md",
    "docs/architecture/*.md",
    ".github/**/*.yml",
    ".githooks/*",
    "engine/CMakeLists.txt",
    "engine/cmake/*.cmake",
    "pyproject.toml",
    "validation/*.py",
    "just/*.just",
)
"""What describes the commands as they are; a spec or a plan is history."""


def test_nothing_that_is_current_names_a_command_that_is_gone():
    """``just <word>`` is a public recipe, and no old name stands in backticks;
    and a task is never named as a whole command, which says no place."""
    recipes = _justfile.dump()["recipes"]
    dashed = [name for name in OLD if "-" in name]
    gone = re.compile(rf"`(?:{'|'.join(map(re.escape, dashed))})`")
    typed = re.compile(r"[`'\"(]just ((?:[a-z]+=\S+ )*)([a-z_][a-z0-9_-]*)")
    bare = re.compile(rf"`just (?:{'|'.join((*TYPES, 'verify'))})`")
    wrong = []
    for spec in CURRENT:
        for path in sorted(_justfile.REPO.glob(spec)):
            text = path.read_text(encoding="utf-8")
            for match in typed.finditer(text):
                if match.group(2) not in recipes:
                    wrong.append(f"{path.name}: {match.group(0)}")
            for other in (gone, bare):
                wrong += [f"{path.name}: {m.group(0)}" for m in other.finditer(text)]
    assert not wrong, "\n".join(wrong)
