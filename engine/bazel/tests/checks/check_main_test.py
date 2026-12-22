"""The main every per-directory check runs (engine/bazel/check_main.py).

The main's test (//engine/bazel/tests/checks:check_main_test): each case
writes a scratch copy in the test's own folder, as sq_checks' copy holds its
directory's files and their settings, runs the main as a child on it, and
reads its exit code and its output. Each tool fails a file out of form and
names it, and passes the same file in form; a run given no file fails; the
settings are the copy's, not the checkout's; a step that fails does not stop
the next.

The paths come from the target's environment: SQ_MAIN, SQ_CLANG_FORMAT and
SQ_BUILDIFIER.
"""

import importlib.util
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

PYPROJECT = """\
[tool.ruff]
line-length = 88

[tool.ruff.lint]
select = ["E", "F"]

[tool.rumdl]
enable = ["MD013"]

[tool.rumdl.MD013]
line-length = 80
code-blocks = false
tables = false
reflow = true

[tool.numpydoc_validation]
checks = ["PR01", "SS03"]

[tool.pydoclint]
style = "numpy"
arg-type-hints-in-docstring = false
check-return-types = false
skip-checking-raises = true

[tool.ty.src]
include = ["src"]

[tool.mypy]
strict = true
files = ["src"]
"""
"""The copy's settings: ruff's, rumdl's, numpydoc's, pydoclint's, ty's and
mypy's, and typos' defaults."""

CLANG_FORMAT = "BasedOnStyle: LLVM\n"
ACTIONLINT = "self-hosted-runner:\n  labels: []\n"
GERSEMIRC = "indent: 2\nline_length: 100\n"
WARNINGS = "load\nunused-variable  # a reason, after a hash\n"

LONG = " ".join(["word"] * 22) + "\n"
"""A prose line of 109 columns: rumdl's MD013 refuses it, rumdl fmt rewraps it."""


@dataclass(frozen=True)
class Run:
    """What one run of the main gave."""

    code: int
    output: str


def _given(name: str) -> str:
    return str(Path(os.environ[name]).absolute())


def _of(entry: str, package: str | None) -> bool:
    """Whether an import path entry is a hub package's (`..._<package>_...`)."""
    parts = Path(entry).parts
    return bool(package) and len(parts) >= 2 and f"_{package}_" in parts[-2]


def _copy(root: Path, files: dict[str, str]) -> Path:
    """Write a scratch copy holding `files`, each at its place."""
    for place, text in files.items():
        path = root / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def _run(
    tmp_path: Path,
    kind: str,
    files: dict[str, str],
    *options: str,
    pyproject: str = PYPROJECT,
    settings: dict[str, str] | None = None,
    declared: list[str] | None = None,
    warnings: bool = True,
    without: str | None = None,
    placed: dict[str, str] | None = None,
) -> Run:
    """Run the main on a copy of `files` and the settings.

    Each of `files` is a --file, and each settings file a --settings.
    `settings` replaces a settings file's text by its place; `declared`, when
    given, is the --settings named in place of every settings file;
    `warnings` False gives no --buildifier-warnings; `without` drops from the
    child's import path every entry naming that package, and its site's.
    `placed` is written into the copy and given as nothing, as sq_check's
    `placed` (MathJax, under the docs).
    """
    every = {
        "pyproject.toml": pyproject,
        "engine/.clang-format": CLANG_FORMAT,
        ".gersemirc": GERSEMIRC,
        "engine/bazel/buildifier_warnings.txt": WARNINGS,
        ".github/actionlint.yaml": ACTIONLINT,
        **(settings or {}),
    }
    root = _copy(tmp_path / "copy", {**every, **files, **(placed or {})})
    scratch = tmp_path / "test_tmpdir"
    scratch.mkdir()
    # -S: no site folder of the interpreter's own, whose .pth files would
    # put every package back on the import path the case narrowed.
    command = [
        sys.executable,
        *(["-S"] if without else []),
        _given("SQ_MAIN"),
        "--kind",
        kind,
        "--root",
        str(root),
        "--clang-format",
        _given("SQ_CLANG_FORMAT"),
        "--buildifier",
        _given("SQ_BUILDIFIER"),
        "--actionlint",
        _given("SQ_ACTIONLINT"),
        "--zizmor",
        _given("SQ_ZIZMOR"),
    ]
    if kind in ("typing", "docs"):
        # No module here: the cases' Python imports nothing of sqlearn's.
        site = tmp_path / "site"
        site.mkdir(exist_ok=True)
        command += ["--site", str(site)]
    if warnings:
        command += ["--buildifier-warnings", "engine/bazel/buildifier_warnings.txt"]
    named = list(every) if declared is None else declared
    if named:
        command += ["--settings", *named]
    for place in files:
        command += ["--file", place]
    imports = [p for p in sys.path if p and not _of(p, without)]
    done = subprocess.run(
        [*command, *options],
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(imports),
            "TEST_TMPDIR": str(scratch),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return Run(done.returncode, done.stdout + done.stderr)


DOCUMENTED = '''"""A module."""


def f(a: int, b: int) -> None:
    """Do nothing.

    Parameters
    ----------
    a : the first.
    b : the second.
    """
'''
"""A function whose docstring names each parameter: numpydoc's PR01 and
pydoclint's DOC101 refuse it with one left out."""

WORKFLOW = """\
name: w
on: push
permissions: {{}}
jobs:
  j:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@{ref}
        with:
          persist-credentials: false
"""
"""A workflow of one action: zizmor refuses it at a tag, takes it at a commit."""

PINNED = "3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"

# Each tool's case: the kind, the file's place, its text out of form, in form.
CASES = {
    "ruff format": (
        "format",
        "src/pkg/mod.py",
        "x=1\n",
        "x = 1\n",
    ),
    "rumdl fmt": (
        "format",
        "docs/page.md",
        "# Title\n\n" + LONG,
        "# Title\n\nA short line.\n",
    ),
    "clang-format": (
        "format",
        "engine/src/core/x.cpp",
        "int f(){return 0;}\n",
        "int f() { return 0; }\n",
    ),
    "gersemi": (
        "format",
        "engine/CMakeLists.txt",
        "project(   x )\n",
        "project(x)\n",
    ),
    "buildifier": (
        "format",
        "engine/BUILD.bazel",
        "x=1\n",
        "x = 1\n",
    ),
    "ruff check": (
        "lint",
        "src/pkg/mod.py",
        "import os\n",
        "x = 1\n",
    ),
    "rumdl check": (
        "lint",
        "docs/page.md",
        "# Title\n\n" + LONG,
        "# Title\n\nA short line.\n",
    ),
    "buildifier lint": (
        "lint",
        "engine/defs.bzl",
        'load(":other.bzl", "unused")\n',
        '"""A file of Bazel\'s."""\n',
    ),
    "typos": (
        "spelling",
        "README.md",
        # Built here, so this file's own spelling test does not find it.
        "T" + "eh word.\n",
        "The word.\n",
    ),
    "docstrings": (
        "docstrings",
        "src/pkg/mod.py",
        DOCUMENTED.replace("    b : the second.\n", ""),
        DOCUMENTED,
    ),
    "typing": (
        "typing",
        "src/pkg/mod.py",
        'x: int = "a"\n',
        "x: int = 1\n",
    ),
    "devdata": (
        "devdata",
        "src/sqlearn/mod.py",
        "# " + "dev" + "data\n",
        "# data\n",
    ),
    "workflows": (
        "workflows",
        ".github/workflows/w.yml",
        WORKFLOW.format(ref="v4"),
        WORKFLOW.format(ref=PINNED),
    ),
}


@pytest.mark.parametrize("tool", list(CASES))
def test_a_file_out_of_form_fails_naming_it(tmp_path: Path, tool: str) -> None:
    """Each tool's kind fails on the file, and its output names the file."""
    kind, place, bad, _ = CASES[tool]
    run = _run(tmp_path, kind, {place: bad})
    assert run.code == 1, run.output
    assert Path(place).name in run.output, run.output


@pytest.mark.parametrize("tool", list(CASES))
def test_the_same_file_in_form_passes(tmp_path: Path, tool: str) -> None:
    """The same place in form passes, so the failure was the form's."""
    kind, place, _, good = CASES[tool]
    run = _run(tmp_path, kind, {place: good})
    assert run.code == 0, run.output
    assert f"{kind}: 1 files passed" in run.output, run.output


# Each failed step's own Fix: line, its files filled in.
FIX_OF = {
    "ruff format": "Fix: just fmt local all",
    "rumdl fmt": "Fix: just fmt local all",
    "clang-format": "Fix: just fmt local all",
    "gersemi": "Fix: just fmt local all",
    "buildifier": "Fix: just fmt local bazel",
    "ruff check": "Fix: edit at each line ruff check named above",
    "rumdl check": "Fix: just fmt local all, then edit",
    "buildifier lint": "Fix: tools/bin/buildifier -lint=fix",
    "typos": "Fix: correct each word typos named above",
    "docstrings": "Fix: edit each docstring",
    "typing": "Fix: edit at each line",
    "devdata": "Fix: move what names it out of src/",
    "workflows": "Fix: edit each workflow line",
}


@pytest.mark.parametrize("tool", list(CASES))
def test_a_failed_step_prints_its_own_fix_line(tmp_path: Path, tool: str) -> None:
    """After a failed step its own Fix: line, so the reader knows the next step."""
    kind, place, bad, _ = CASES[tool]
    run = _run(tmp_path, kind, {place: bad})
    assert run.code == 1, run.output
    assert FIX_OF[tool] in run.output, run.output


def test_buildifier_lint_names_its_files_in_its_fix_line(tmp_path: Path) -> None:
    """The lint's Fix: line runs buildifier's own fixes on the files refused."""
    _, place, bad, _ = CASES["buildifier lint"]
    run = _run(tmp_path, "lint", {place: bad})
    assert f"-lint=fix {place}" in run.output, run.output


@pytest.mark.parametrize(
    "kind",
    [
        "format",
        "lint",
        "spelling",
        "docstrings",
        "typing",
        "devdata",
        "workflows",
        "docs",
    ],
)
def test_a_run_given_no_file_fails(tmp_path: Path, kind: str) -> None:
    """A check that checked nothing never passes."""
    run = _run(tmp_path, kind, {})
    assert run.code == 1, run.output
    assert "nothing was checked" in run.output and "Fix:" in run.output, run.output


def test_the_settings_are_those_of_the_copy(tmp_path: Path) -> None:
    """Ruff reads the copy's line-length, not the checkout's.

    A line of 95 columns fails at 88 and passes once the copy's is 100.
    """
    place = "src/pkg/mod.py"
    line = "x = " + repr("a" * 89) + "\n"
    assert len(line.rstrip("\n")) == 95
    run = _run(tmp_path / "at88", "lint", {place: line})
    assert run.code == 1 and "E501" in run.output, run.output
    wider = PYPROJECT.replace("line-length = 88", "line-length = 100")
    run = _run(tmp_path / "at100", "lint", {place: line}, pyproject=wider)
    assert run.code == 0, run.output


def test_a_step_that_fails_does_not_stop_the_next(tmp_path: Path) -> None:
    """Each format tool runs after ruff fails, and names its own file."""
    files = {place: bad for kind, place, bad, _ in CASES.values() if kind == "format"}
    run = _run(tmp_path, "format", files)
    assert run.code == 1, run.output
    for step in ("ruff format", "rumdl fmt", "clang-format", "gersemi", "buildifier"):
        assert f"== {step}:" in run.output, run.output
    for place in files:
        assert Path(place).name in run.output, run.output


def test_a_file_no_tool_takes_is_refused(tmp_path: Path) -> None:
    """A format check given a file of no format tool's fails, naming it."""
    run = _run(tmp_path, "format", {"docs/notes.txt": "text\n"})
    assert run.code == 1 and "docs/notes.txt" in run.output, run.output
    assert "Fix:" in run.output, run.output


def test_a_cxx_file_with_no_clang_format_above_is_refused(tmp_path: Path) -> None:
    """Clang-format never checks with its defaults.

    A C++ file outside the folder of the copy's .clang-format fails, named.
    """
    run = _run(tmp_path, "format", {"src/x.cpp": "int f() { return 0; }\n"})
    assert run.code == 1 and "src/x.cpp" in run.output, run.output
    assert "No .clang-format" in run.output, run.output


def test_a_settings_file_missing_from_the_copy_is_refused(tmp_path: Path) -> None:
    """A settings file named and not in the copy fails, named."""
    run = _run(
        tmp_path, "spelling", {"README.md": "The word.\n"}, "--settings", "typos.toml"
    )
    assert run.code == 1 and "typos.toml is not in the copy" in run.output, run.output


# Each tool's setting in the copy, and a file whose verdict it flips: the
# file fails under the first text and passes under the second.
SETTINGS_READ = {
    "rumdl check": (
        "lint",
        "docs/page.md",
        "# Title\n\n" + LONG,
        "pyproject.toml",
        PYPROJECT,
        PYPROJECT.replace("line-length = 80", "line-length = 120"),
    ),
    "typos": (
        "spelling",
        "README.md",
        "T" + "eh word.\n",
        "pyproject.toml",
        PYPROJECT,
        PYPROJECT
        + '\n[tool.typos.default.extend-words]\n{0} = "{0}"\n'.format("t" + "eh"),
    ),
    "clang-format": (
        "format",
        "engine/src/core/x.cpp",
        "int f() {\n    int x = 0;\n    return x;\n}\n",
        "engine/.clang-format",
        CLANG_FORMAT,
        "BasedOnStyle: LLVM\nIndentWidth: 4\n",
    ),
    "gersemi": (
        "format",
        "engine/CMakeLists.txt",
        'message(STATUS "a message of some length")\n',
        ".gersemirc",
        "indent: 2\nline_length: 20\n",
        GERSEMIRC,
    ),
    "numpydoc lint": (
        "docstrings",
        "src/pkg/mod.py",
        '"""A module."""\n\n\ndef f() -> None:\n    """Do nothing"""\n',
        "pyproject.toml",
        PYPROJECT,
        PYPROJECT.replace('checks = ["PR01", "SS03"]', 'checks = ["PR01"]'),
    ),
    "pydoclint": (
        "docstrings",
        "src/pkg/mod.py",
        DOCUMENTED.replace('    """\n', '    """\n    raise ValueError(a + b)\n'),
        "pyproject.toml",
        PYPROJECT.replace(
            "skip-checking-raises = true", "skip-checking-raises = false"
        ),
        PYPROJECT,
    ),
    "mypy": (
        "typing",
        "src/pkg/mod.py",
        "def f(a):\n    return a\n",
        "pyproject.toml",
        PYPROJECT,
        PYPROJECT.replace("strict = true", "strict = false"),
    ),
    "actionlint": (
        "workflows",
        ".github/workflows/w.yml",
        WORKFLOW.format(ref=PINNED).replace("ubuntu-24.04", "xcode-27"),
        ".github/actionlint.yaml",
        ACTIONLINT,
        "self-hosted-runner:\n  labels: [xcode-27]\n",
    ),
    "buildifier lint": (
        "lint",
        "engine/defs.bzl",
        '"""A file of Bazel\'s."""\n\nload(":other.bzl", "unused")\n',
        "engine/bazel/buildifier_warnings.txt",
        WARNINGS,
        "unused-variable\n",
    ),
}


@pytest.mark.parametrize("tool", list(SETTINGS_READ))
def test_each_tool_reads_the_settings_of_the_copy(tmp_path: Path, tool: str) -> None:
    """A setting changed in the copy flips the tool's verdict on one file."""
    kind, place, text, setting, refusing, taking = SETTINGS_READ[tool]
    run = _run(tmp_path / "a", kind, {place: text}, settings={setting: refusing})
    assert run.code == 1 and Path(place).name in run.output, run.output
    run = _run(tmp_path / "b", kind, {place: text}, settings={setting: taking})
    assert run.code == 0, run.output


@pytest.mark.parametrize(
    ("kind", "place", "text", "setting"),
    [
        ("lint", "src/pkg/mod.py", "x = 1\n", "pyproject.toml"),
        ("format", "docs/page.md", "# Title\n", "pyproject.toml"),
        ("spelling", "README.md", "The word.\n", "pyproject.toml"),
        ("format", "engine/CMakeLists.txt", "project(x)\n", ".gersemirc"),
    ],
)
def test_a_tool_whose_settings_were_not_declared_is_refused(
    tmp_path: Path, kind: str, place: str, text: str, setting: str
) -> None:
    """A settings file in the copy but not named fails: it would be unread."""
    run = _run(tmp_path, kind, {place: text}, declared=[])
    assert run.code == 1, run.output
    assert f"no {setting} among the settings" in run.output, run.output


def test_buildifier_lint_with_no_warnings_list_is_refused(tmp_path: Path) -> None:
    """Its lint never runs buildifier's default set unseen."""
    run = _run(tmp_path, "lint", {"engine/defs.bzl": '"""A."""\n'}, warnings=False)
    assert run.code == 1, run.output
    assert "no list of warnings" in run.output and "Fix:" in run.output, run.output


@pytest.mark.parametrize(
    ("kind", "place", "text", "package"),
    [
        ("lint", "src/pkg/mod.py", "x = 1\n", "ruff"),
        ("format", "docs/page.md", "# Title\n", "rumdl"),
        ("spelling", "README.md", "The word.\n", "typos"),
    ],
)
def test_a_program_not_among_the_lock_packages_is_refused(
    tmp_path: Path, kind: str, place: str, text: str, package: str
) -> None:
    """Never a program of the same name from elsewhere: named, with a fix."""
    run = _run(tmp_path, kind, {place: text}, without=package)
    assert run.code == 1, run.output
    assert f"{package} is not among the lock's packages" in run.output, run.output
    assert "Fix: add @sqlearn_pypi//" + package + " to //engine/bazel:check_tools" in (
        run.output
    ), run.output


def test_ty_missing_is_refused_naming_the_typing_tools(tmp_path: Path) -> None:
    """Ty's home is //engine/bazel:typing_tools, not the format tools'."""
    run = _run(tmp_path, "typing", {"src/pkg/mod.py": "x = 1\n"}, without="ty")
    assert run.code == 1, run.output
    assert "Fix: add @sqlearn_pypi//ty to //engine/bazel:typing_tools" in run.output


def test_ty_reads_the_settings_of_the_copy(tmp_path: Path) -> None:
    """Ty checks the folders the copy's [tool.ty.src] names, and no other.

    A wrong annotation under docs/ fails once docs/ is among them; mypy
    reads src/ alone, so the verdict is ty's.
    """
    files = {"src/pkg/__init__.py": "", "docs/x.py": 'x: int = "a"\n'}
    run = _run(tmp_path / "a", "typing", files)
    assert run.code == 0, run.output
    wider = PYPROJECT.replace('include = ["src"]', 'include = ["src", "docs"]')
    run = _run(tmp_path / "b", "typing", files, pyproject=wider)
    assert run.code == 1 and "docs/x.py" in run.output, run.output


def test_typing_resolves_the_lock_packages_and_nothing_else(tmp_path: Path) -> None:
    """An import of a package of the environment passes; one it lacks fails.

    pytest is among the test's packages (typed: py.typed), so it resolves in
    the environment made of them; a module that is nowhere does not.
    """
    run = _run(tmp_path / "a", "typing", {"src/pkg/mod.py": "import pytest\n"})
    assert run.code == 0, run.output
    text = "import not_a_module_anywhere\n"
    run = _run(tmp_path / "b", "typing", {"src/pkg/mod.py": text})
    assert run.code == 1 and "not_a_module_anywhere" in run.output, run.output


def _main_module() -> ModuleType:
    """Import the main by its path, for its functions alone."""
    spec = importlib.util.spec_from_file_location("check_main", _given("SQ_MAIN"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_two_packages_with_one_file_are_refused_naming_both(tmp_path: Path) -> None:
    """The environment never keeps the first of two files silently.

    Two folders that share a folder are merged; two files of one name and
    the same bytes are one; two of one name and other bytes are refused,
    each named.
    """
    main = _main_module()
    for name in ("a", "b"):
        (tmp_path / name / "shared").mkdir(parents=True)
        (tmp_path / name / "shared" / f"{name}.py").write_text("")
        (tmp_path / name / "same.py").write_text(name)
        (tmp_path / name / "twin.py").write_text("one text")
    target = tmp_path / "env"
    target.mkdir()
    main._link_into(target, tmp_path / "a" / "shared")
    main._link_into(target, tmp_path / "b" / "shared")
    assert sorted(p.name for p in (target / "shared").iterdir()) == ["a.py", "b.py"]
    main._link_into(target, tmp_path / "a" / "twin.py")
    main._link_into(target, tmp_path / "b" / "twin.py")
    main._link_into(target, tmp_path / "a" / "same.py")
    with pytest.raises(SystemExit) as refused:
        main._link_into(target, tmp_path / "b" / "same.py")
    text = str(refused.value)
    assert str(tmp_path / "a" / "same.py") in text, text
    assert str(tmp_path / "b" / "same.py") in text and "Fix:" in text, text


def test_a_parameter_type_in_the_docstring_alone_passes(tmp_path: Path) -> None:
    """Pydoclint's DOC111 is numpydoc's own style, never a finding."""
    typed = DOCUMENTED.replace("a : the first.", "a : int\n        The first.")
    run = _run(tmp_path, "docstrings", {"src/pkg/mod.py": typed})
    assert "DOC111" not in run.output or run.code == 0, run.output
    assert run.code == 0, run.output


def test_the_docstring_tools_import_nothing_they_check(tmp_path: Path) -> None:
    """Numpydoc and pydoclint read the file with ast: they never import it.

    The file imports a module that is nowhere and stops whoever runs it,
    yet passes: so the docstrings checks need no module of sqlearn's.
    """
    text = DOCUMENTED.replace(
        '"""A module."""\n',
        '"""A module."""\n\nimport not_a_module_anywhere  # noqa: F401\n\n'
        "raise SystemExit(3)\n",
    )
    run = _run(tmp_path, "docstrings", {"src/pkg/mod.py": text})
    assert run.code == 0, run.output


def test_the_development_data_named_is_refused_as_today(tmp_path: Path) -> None:
    """Today's _devdata message: the line, then ADR 0053's rule."""
    word = "dev" + "data"
    run = _run(tmp_path, "devdata", {"src/sqlearn/mod.py": f"x = 1\n# {word}\n"})
    assert run.code == 1, run.output
    assert f"src/sqlearn/mod.py:2:# {word}" in run.output, run.output
    assert f"src/ names {word}/, which never ships (ADR 0053)" in run.output


SITE_CONF = (
    'extensions = ["sphinx.ext.doctest"]\nexclude_patterns = ["_build"]\n'
    'html_static_path = ["_static"]\n'
)
"""A site of Sphinx's own theme, with doctests: the docs kind's cases."""

MATHJAX = {"docs/_static/mathjax/tex-chtml.js": "// MathJax\n"}
"""MathJax's script where docs/conf.py's mathjax_path finds it, placed."""

PAGE = """\
Title
=====

.. doctest::

   >>> 1 + 1
   {answer}
"""
"""A page of one doctest, its expected output given."""


def test_a_doctest_with_another_answer_fails_naming_its_page(tmp_path: Path) -> None:
    """Sphinx's doctest builder fails the docs, naming the page, after html."""
    files = {"docs/conf.py": SITE_CONF, "docs/index.rst": PAGE.format(answer="3")}
    run = _run(tmp_path, "docs", files, placed=MATHJAX)
    assert run.code == 1, run.output
    assert "== sphinx html:" in run.output and "== sphinx doctest:" in run.output
    assert "index.rst" in run.output and "1 failure" in run.output, run.output


def test_the_same_page_with_its_answer_passes(tmp_path: Path) -> None:
    """The same page with the right answer passes both builders."""
    files = {"docs/conf.py": SITE_CONF, "docs/index.rst": PAGE.format(answer="2")}
    run = _run(tmp_path, "docs", files, placed=MATHJAX)
    assert run.code == 0, run.output
    # Sphinx 9.2's summary says "1 test" (9.1 wrote "1 tests").
    assert "    1 test\n" in run.output and "docs: 2 files passed" in run.output


def test_a_site_without_mathjax_fails_naming_its_script(tmp_path: Path) -> None:
    """The same site with MathJax not placed builds, yet fails the docs.

    Sphinx says nothing of a static folder that lacks MathJax: the pages
    would load a script that is not there.
    """
    files = {"docs/conf.py": SITE_CONF, "docs/index.rst": PAGE.format(answer="2")}
    static = {"docs/_static/switcher.json": "[]\n"}
    run = _run(tmp_path, "docs", files, placed=static)
    assert run.code == 1, run.output
    assert "_static/mathjax/tex-chtml.js is not in the html build" in run.output
    assert "docs: sphinx html failed" in run.output, run.output


def test_a_warning_fails_the_docs(tmp_path: Path) -> None:
    """A toctree naming a missing page is a warning, and warnings fail (-W)."""
    page = PAGE.format(answer="2") + "\n.. toctree::\n\n   missing\n"
    files = {"docs/conf.py": SITE_CONF, "docs/index.rst": page}
    run = _run(tmp_path, "docs", files)
    assert run.code == 1, run.output
    assert "nonexisting document 'missing'" in run.output, run.output


def test_the_docs_take_docs_and_sqlearn_alone(tmp_path: Path) -> None:
    """A file outside docs/ and src/sqlearn/ is no file of the docs kind's."""
    files = {"docs/conf.py": SITE_CONF, "README.md": "# Title\n"}
    run = _run(tmp_path, "docs", files)
    assert run.code == 1 and "README.md is no file a docs tool takes" in run.output


def test_the_docs_with_no_site_are_refused(tmp_path: Path) -> None:
    """With no --site, sqlearn would be imported from wherever: refused."""
    files = {"docs/conf.py": SITE_CONF, "docs/index.rst": PAGE.format(answer="2")}
    command = ["--site", ""]
    run = _run(tmp_path, "docs", files, *command)
    assert run.code == 1 and "sphinx html runs with no --site" in run.output


def test_no_tool_writes_the_copy(tmp_path: Path) -> None:
    """The copy given is left as it was: the checks run from a copy of it."""
    kind, place, bad, _ = CASES["ruff format"]
    _run(tmp_path, kind, {place: bad})
    assert (tmp_path / "copy" / place).read_text() == bad
    assert not (tmp_path / "copy" / ".ruff_cache").exists()


if __name__ == "__main__":
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    sys.exit(
        pytest.main(
            [__file__, "-p", "no:cacheprovider", "-q", "--basetemp", str(basetemp)]
        )
    )
