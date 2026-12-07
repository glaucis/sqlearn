"""The main of every per-directory check (engine/bazel/checks.bzl).

Run as:

    check_main.py --kind <format | lint | spelling | docstrings | typing
            | devdata | workflows | docs> --root <copy>
        --file <place> ... [--settings <place> ...]
        [--clang-format <program>] [--buildifier <program>]
        [--buildifier-warnings <place>] [--site <folder>]
        [--actionlint <program>] [--zizmor <program>]

`--root` is the copy of what the target declares (engine/bazel/tree.bzl):
its files and its settings, each at its place in the repository. The copy
is copied again into TEST_TMPDIR, or, when a folder above that holds a
settings file a tool searches upward for, into a folder of tempfile's, so
no tool reads the checkout's settings through Bazel's execution root.

Each kind's tools run in order on the files they take, each whatever another
gave, as `validation/_checks.py`'s `run` does today:

- format: `ruff format --check --force-exclude` (Python),
  `rumdl fmt --check` (Markdown), the locked `clang-format --dry-run
  -Werror` (C++), `gersemi --check` (CMake), `buildifier -mode=check`
  (Bazel's own files);
- lint: `ruff check --force-exclude`, `rumdl check`, `buildifier -lint=warn
  -mode=check --warnings=<the list>`, the list read from
  `--buildifier-warnings` (a warning a line, `#` and what follows a reason);
- spelling: `typos --force-exclude`, every file;
- docstrings: `numpydoc lint`, then pydoclint through today's filter
  (`just/parts.just`'s `_docstring-args`): a line naming a DOC code other
  than DOC111 (types written in the docstring, numpydoc's own style) is a
  finding, and a failure with no DOC line at all is one too. Both read the
  files with `ast` and import nothing, so no module is needed;
- typing: `ty check`, then `mypy`, each with no file named, as today: ty
  checks what `[tool.ty.src]` names, mypy what `[tool.mypy] files` names.
  They read the packages from an environment made in TEST_TMPDIR, a
  `site-packages/` of links to each package of the test's import path and
  to `--site` (the module, duckdb and its stubs), less `sqlearn/`, which is
  src/'s, as today's editable install has it; mypy runs on that
  environment's Python, its cache in TEST_TMPDIR;
- devdata: the word `devdata` in no `.py` file given (ADR 0053): each line
  that holds it printed as `<file>:<line>:<text>`, then today's message,
  exit 1; a file it cannot read, exit 2, as grep's;
- workflows: the locked `actionlint -no-color` on the workflow files, with
  `.github/actionlint.yaml` (a copy has no `.git` for it to find its project
  by) and with no shellcheck or pyflakes (no lock holds them), then the
  locked `zizmor --offline` over `.github` at today's level;
- docs: Sphinx's html builder, then its doctest builder, each `-W
  --keep-going --fresh-env` from `docs` into a folder of TEST_TMPDIR (//:site
  runs the first into the site's folder: site_main.py), on this Python with
  the test's import path behind the copy's `src/` (imported first, as today's
  editable install) and `--site` (the binary, duckdb, sqlearn's metadata).
  The `{code-cell}` blocks run in a kernel `python3` of this Python, its
  kernelspec written in the test's own Jupyter folder, the first Jupyter
  searches, so no kernelspec of the machine's is taken. The html step fails
  too when its build lacks `_static/mathjax/tex-chtml.js` (docs/conf.py's
  `mathjax_path`), which Sphinx never checks: the pages would load no
  MathJax.

ruff, rumdl and typos are the programs of the lock's packages (uv.lock,
through the pip hub), found in the `bin/` folder rules_python puts beside each
package's `site-packages/`; gersemi runs as `python -m gersemi` on this
Python, its import path the test's. clang-format and buildifier are given.
Their caches (`RUFF_CACHE_DIR`, `RUMDL_CACHE_DIR`) and HOME are in the test's
own folder; the copy is read-only.

It fails, with a `Fix:` line: given no file ("nothing was checked"); a file
that is not in the copy, or that no tool of the kind takes; a settings file
not in the copy; a tool's settings missing (pyproject.toml for ruff, rumdl
and typos; `.gersemirc` for gersemi; a `.clang-format` at the file's folder
or above for clang-format; the warnings for buildifier's lint); a tool it
cannot start, or a program of the lock's packages its import path lacks
(never one of the same name from elsewhere). Exit 1 when any step failed,
every tool's output kept, and after each failed step its own `Fix:` line
(FIXES): `just fmt local all` for a formatter, buildifier's command on the
files for Bazel's, an edit at the lines named for the others.
"""

import argparse
import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
"""The system's folders, after the tools' own on PATH."""

UPWARD = (
    ".git",
    "pyproject.toml",
    "ty.toml",
    "mypy.ini",
    ".mypy.ini",
    "setup.cfg",
    "ruff.toml",
    ".ruff.toml",
    ".rumdl.toml",
    "rumdl.toml",
    "typos.toml",
    "_typos.toml",
    ".typos.toml",
    ".gersemirc",
    ".clang-format",
    "_clang-format",
    ".editorconfig",
)
"""The settings files a tool searches upward for. None may lie in a folder
above the root the checks run from."""

KINDS = (
    "format",
    "lint",
    "spelling",
    "docstrings",
    "typing",
    "devdata",
    "workflows",
    "docs",
)

PYPROJECT = "pyproject.toml"
ACTIONLINT_SETTINGS = ".github/actionlint.yaml"
DEVDATA = "devdata"
DEVDATA_FIX = (
    "src/ names devdata/, which never ships (ADR 0053): move what uses it out of src/."
)
"""Today's message (just/parts.just, _devdata)."""
GERSEMIRC = ".gersemirc"
CLANG_FORMAT = (".clang-format", "_clang-format")

FIX_MACRO = "Fix: declare it in sq_checks (engine/bazel/checks.bzl)"


def is_python(path: PurePosixPath) -> bool:
    """Whether ruff takes the file."""
    return path.suffix in {".py", ".pyi"}


def is_py(path: PurePosixPath) -> bool:
    """Whether the file is a Python module (the devdata check's, as grep's)."""
    return path.suffix == ".py"


def is_workflow(path: PurePosixPath) -> bool:
    """Whether actionlint takes the file: a workflow of .github/workflows."""
    return path.parent == PurePosixPath(".github/workflows") and path.suffix in {
        ".yml",
        ".yaml",
    }


def is_github(path: PurePosixPath) -> bool:
    """Whether zizmor reads the file: GitHub's own, under .github."""
    return path.parts[:1] == (".github",)


def is_markdown(path: PurePosixPath) -> bool:
    """Whether rumdl takes the file."""
    return path.suffix == ".md"


def is_cxx(path: PurePosixPath) -> bool:
    """Whether clang-format takes the file: our C++ is .cpp and .hpp alone."""
    return path.suffix in {".cpp", ".hpp"}


def is_cmake(path: PurePosixPath) -> bool:
    """Whether gersemi takes the file."""
    return path.name == "CMakeLists.txt" or path.suffix == ".cmake"


def is_bazel(path: PurePosixPath) -> bool:
    """Whether buildifier takes the file: Bazel's own files."""
    return path.suffix == ".bzl" or path.name in {
        "BUILD",
        "BUILD.bazel",
        "MODULE.bazel",
        "REPO.bazel",
        "WORKSPACE",
        "WORKSPACE.bazel",
    }


def is_docs(path: PurePosixPath) -> bool:
    """Whether the docs take the file: a page, or a module Sphinx imports."""
    return path.parts[:1] == ("docs",) or path.parts[:2] == ("src", "sqlearn")


def every(path: PurePosixPath) -> bool:
    """Every file: typos reads them all."""
    del path
    return True


@dataclass(frozen=True)
class Step:
    """One tool of a kind.

    Its name, which files it takes, and its settings, each a place in the copy.
    """

    name: str
    takes: Callable[[PurePosixPath], bool]
    settings: tuple[str, ...] = ()


STEPS = {
    "format": (
        Step("ruff format", is_python, (PYPROJECT,)),
        Step("rumdl fmt", is_markdown, (PYPROJECT,)),
        Step("clang-format", is_cxx),
        Step("gersemi", is_cmake, (GERSEMIRC,)),
        Step("buildifier", is_bazel),
    ),
    "lint": (
        Step("ruff check", is_python, (PYPROJECT,)),
        Step("rumdl check", is_markdown, (PYPROJECT,)),
        Step("buildifier lint", is_bazel),
    ),
    "spelling": (Step("typos", every, (PYPROJECT,)),),
    "docstrings": (
        Step("numpydoc lint", is_python, (PYPROJECT,)),
        Step("pydoclint", is_python, (PYPROJECT,)),
    ),
    "typing": (
        Step("ty", is_python, (PYPROJECT,)),
        Step("mypy", is_python, (PYPROJECT,)),
    ),
    "devdata": (Step("devdata", is_py),),
    "workflows": (
        Step("actionlint", is_workflow, (ACTIONLINT_SETTINGS,)),
        Step("zizmor", is_github),
    ),
    "docs": (
        Step("sphinx html", is_docs),
        Step("sphinx doctest", is_docs),
    ),
}
"""Each kind's steps, in the order they run."""


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="The main of every per-directory check (engine/bazel/checks.bzl)."
    )
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--root", required=True)
    # Each may be given more than once, each time with one place or more: a
    # settings label of several files expands to several.
    parser.add_argument("--file", action="extend", nargs="+", default=[])
    parser.add_argument("--settings", action="extend", nargs="+", default=[])
    parser.add_argument("--clang-format")
    parser.add_argument("--buildifier")
    parser.add_argument("--buildifier-warnings")
    parser.add_argument("--site")
    parser.add_argument("--actionlint")
    parser.add_argument("--zizmor")
    arguments = parser.parse_args(argv)
    # A place of the root package is given as ./<name> ($(rootpaths)).
    arguments.file = [os.path.normpath(p) for p in arguments.file]
    arguments.settings = [os.path.normpath(p) for p in arguments.settings]
    # The programs given are run from the copy: their paths are made whole
    # here, where they are the runfiles' own.
    for name in ("clang_format", "buildifier", "site", "actionlint", "zizmor"):
        if getattr(arguments, name):
            setattr(arguments, name, str(Path(getattr(arguments, name)).absolute()))
    return arguments


def _above(folder: Path) -> list[Path]:
    """Return each file of UPWARD in the folder or a folder above it."""
    return [
        ancestor / name
        for ancestor in [folder, *folder.parents]
        for name in UPWARD
        if os.path.lexists(ancestor / name)
    ]


def removed(folder: Path) -> None:
    """Remove a folder, read-only files too."""
    for path in [folder, *folder.rglob("*")]:
        if not path.is_symlink():
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(folder, ignore_errors=True)


def copy_root(copy: Path, scratch: Path) -> tuple[Path, Path | None]:
    """Return a read-only copy of `copy` with no settings file above it.

    And the temporary folder to remove after, if one was made.
    """
    base, made = scratch, None
    if _above(base):
        base = made = Path(tempfile.mkdtemp(prefix="sq-check-"))
        if found := _above(base):
            removed(made)
            sys.exit(
                f"Every folder for the copy has a settings file above it: {scratch} "
                f"and {base} ({', '.join(map(str, found))}).\n"
                "Fix: give the tests a temporary folder outside any checkout (TMPDIR)"
            )
    root = base / "root"
    shutil.copytree(copy, root, symlinks=False)
    for path in [*root.rglob("*"), root]:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return root, made


def _programs() -> dict[str, Path]:
    """Return the programs of the lock's packages on this Python's import path.

    rules_python puts a wheel's programs (ruff's, rumdl's, typos' binary) in
    `bin/` beside its `site-packages/`.
    """
    found: dict[str, Path] = {}
    for entry in sys.path:
        if not entry or Path(entry).name != "site-packages":
            continue
        programs = Path(entry).absolute().parent / "bin"
        for program in sorted(programs.iterdir()) if programs.is_dir() else []:
            found.setdefault(program.name, program)
    return found


def _warnings(path: Path) -> str:
    """Return buildifier's `--warnings` value: a warning a line, `#` a reason."""
    names = [
        line.split("#", 1)[0].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return ",".join(name for name in names if name)


def _clang_format_settings(root: Path, place: str) -> bool:
    """Whether a `.clang-format` lies at the file's folder or above, in the root."""
    folder = (root / place).parent
    while True:
        if any((folder / name).is_file() for name in CLANG_FORMAT):
            return True
        if folder == root:
            return False
        folder = folder.parent


# The steps that need an option given, and the option.
_OPTION_OF = {
    "ty": "site",
    "mypy": "site",
    "actionlint": "actionlint",
    "zizmor": "zizmor",
    "sphinx html": "site",
    "sphinx doctest": "site",
}


def problems(arguments: argparse.Namespace, root: Path) -> list[str]:
    """Return what keeps the checks from running as declared."""
    found = []
    if not arguments.file:
        found.append(
            f"nothing was checked: the {arguments.kind} check was given no file.\n"
            "Fix: give it the files of its directory (engine/bazel/checks.bzl)"
        )
    for place in arguments.file + arguments.settings:
        if not (root / place).is_file():
            found.append(f"{place} is not in the copy.\n{FIX_MACRO}")
    steps = STEPS[arguments.kind]
    for place in arguments.file:
        path = PurePosixPath(place)
        if not any(step.takes(path) for step in steps):
            found.append(
                f"{place} is no file a {arguments.kind} tool takes.\n"
                "Fix: give the check only the files of its kind "
                "(engine/bazel/checks.bzl)"
            )
    for step in steps:
        taken = [p for p in arguments.file if step.takes(PurePosixPath(p))]
        if not taken:
            continue
        for setting in step.settings:
            if setting not in arguments.settings:
                found.append(
                    f"{step.name} runs with no {setting} among the settings: it "
                    f"would check with its defaults.\n{FIX_MACRO}"
                )
        if step.name == "clang-format":
            found += [
                f"No .clang-format governs {p} in the copy: clang-format would "
                f"check it with its defaults.\n{FIX_MACRO}"
                for p in taken
                if not _clang_format_settings(root, p)
            ]
        if step.name == "buildifier lint" and not arguments.buildifier_warnings:
            found.append(
                "buildifier's lint runs with no list of warnings.\n"
                "Fix: give --buildifier-warnings (engine/bazel/checks.bzl)"
            )
        option = _OPTION_OF.get(step.name)
        if option and not getattr(arguments, option):
            found.append(
                f"{step.name} runs with no --{option}.\n"
                f"Fix: give --{option} (engine/bazel/checks.bzl)"
            )
    return found


# The steps that run a program of the lock's packages, and its name.
_PROGRAM_OF = {
    "ruff format": "ruff",
    "ruff check": "ruff",
    "rumdl fmt": "rumdl",
    "rumdl check": "rumdl",
    "typos": "typos",
    "ty": "ty",
}


_HOME = "//engine/bazel:check_tools"
"""Where the format, lint and spelling programs' packages are declared."""

_HOME_OF = {"ty": "//engine/bazel:typing_tools"}
"""A program whose package is declared elsewhere, and where."""


def missing_programs(arguments: argparse.Namespace) -> list[str]:
    """Return a refusal for each program a step needs that no package gives.

    Never a program of the same name found elsewhere on PATH.
    """
    programs = _programs()
    needed = {
        _PROGRAM_OF[step.name]
        for step in STEPS[arguments.kind]
        if step.name in _PROGRAM_OF
        and any(step.takes(PurePosixPath(p)) for p in arguments.file)
    }
    return [
        f"{name} is not among the lock's packages on the check's import path: "
        "it would be another install's.\n"
        f"Fix: add @sqlearn_pypi//{name} to {_HOME_OF.get(name, _HOME)}"
        for name in sorted(needed - set(programs))
    ]


def _takes(kind: str, name: str, place: str) -> bool:
    """Whether step `name` of `kind` takes the file at `place`."""
    step = next(s for s in STEPS[kind] if s.name == name)
    return step.takes(PurePosixPath(place))


def commands(arguments: argparse.Namespace, root: Path) -> list[tuple[str, list[str]]]:
    """Return each step's name and argv, for the steps that take a file."""
    programs = _programs()

    def program(name: str) -> str:
        return str(programs[name]) if name in programs else name

    python = [sys.executable, "-m"]
    level = ["--min-severity", "medium", "--min-confidence", "medium"]
    environment = _scratch() / "typing-environment"
    argv = {
        "ruff format": [program("ruff"), "format", "--check", "--force-exclude"],
        "rumdl fmt": [program("rumdl"), "fmt", "--check"],
        "clang-format": [str(arguments.clang_format), "--dry-run", "-Werror"],
        "gersemi": [*python, "gersemi", "--check"],
        "buildifier": [str(arguments.buildifier), "-mode=check"],
        "ruff check": [program("ruff"), "check", "--force-exclude"],
        "rumdl check": [program("rumdl"), "check"],
        "typos": [program("typos"), "--force-exclude"],
        "numpydoc lint": [*python, "numpydoc", "lint"],
        "pydoclint": [*python, "pydoclint.main"],
        "actionlint": [
            str(arguments.actionlint),
            "-no-color",
            "-shellcheck=",
            "-pyflakes=",
            "-config-file",
            ACTIONLINT_SETTINGS,
        ],
    }
    # Each with no file named: today's commands, which read their files from
    # pyproject.toml ([tool.ty.src], [tool.mypy] files) or a folder.
    whole = {
        "ty": [program("ty"), "check", "--python", str(environment)],
        "mypy": [
            str(environment / "bin" / "python"),
            "-m",
            "mypy",
            "--cache-dir",
            str(_scratch() / "mypy-cache"),
        ],
        "zizmor": [
            str(arguments.zizmor),
            "--offline",
            "--no-progress",
            *level,
            ".github",
        ],
        # The two builds, each into the test's own folder.
        **{
            f"sphinx {builder}": [
                *python,
                "sphinx",
                "-W",
                "--keep-going",
                "--fresh-env",
                "-b",
                builder,
                "docs",
                str(_scratch() / "docs" / builder),
            ]
            for builder in ("html", "doctest")
        },
    }
    if arguments.buildifier_warnings:
        warnings = _warnings(root / arguments.buildifier_warnings)
        argv["buildifier lint"] = [
            str(arguments.buildifier),
            "-lint=warn",
            "-mode=check",
            f"--warnings={warnings}",
        ]
    found = []
    for step in STEPS[arguments.kind]:
        taken = [p for p in arguments.file if step.takes(PurePosixPath(p))]
        if not taken:
            continue
        if step.name in whole:
            found.append((step.name, whole[step.name]))
        elif step.name in argv:
            found.append((step.name, [*argv[step.name], *taken]))
        else:
            # Run here, not as a program (devdata).
            found.append((step.name, taken))
    return found


_FORMAT = "Fix: just fmt local all"
FIXES = {
    "ruff format": _FORMAT,
    "rumdl fmt": _FORMAT,
    "clang-format": _FORMAT,
    "gersemi": _FORMAT,
    "buildifier": "Fix: tools/bin/buildifier {files}",
    "ruff check": "Fix: edit at each line ruff check named above",
    "rumdl check": "Fix: just fmt local all, then edit at each line still named",
    "buildifier lint": (
        "Fix: tools/bin/buildifier -lint=fix {files} "
        "(the warnings of engine/bazel/buildifier_warnings.txt), "
        "or edit at each line named above"
    ),
    "typos": (
        "Fix: correct each word typos named above, or allow it in "
        "pyproject.toml's [tool.typos]"
    ),
    "numpydoc lint": "Fix: edit each docstring named above",
    "pydoclint": "Fix: edit each docstring named above",
    "ty": "Fix: edit at each line ty named above",
    "mypy": "Fix: edit at each line mypy named above",
    "devdata": "Fix: move what names it out of src/ (ADR 0053)",
    "actionlint": "Fix: edit each workflow line actionlint named above",
    "zizmor": "Fix: edit each workflow line zizmor named above",
    "sphinx html": "Fix: edit each page at the warning named above",
    "sphinx doctest": "Fix: give each doctest named above its answer",
}
"""Each step's Fix: line after it failed; `{files}` the files it took."""


def fix_line(name: str, files: list[str]) -> str:
    """Return step `name`'s Fix: line, its files filled in."""
    return FIXES[name].format(files=" ".join(files))


def _scratch() -> Path:
    """Return the test's own folder."""
    return Path(os.environ["TEST_TMPDIR"]).absolute()


def _hub_folders() -> list[Path]:
    """Return each package's `site-packages/` on this Python's import path.

    Not the interpreter's own, nor the test's environment's: rules_python
    puts each package of the lock in a folder of its own.
    """
    own = {Path(sys.prefix).absolute(), Path(sys.base_prefix).absolute()}
    found = []
    for entry in sys.path:
        folder = Path(entry).absolute() if entry else None
        if folder is None or folder.name != "site-packages" or not folder.is_dir():
            continue
        if any(prefix in folder.parents for prefix in own) or folder in found:
            continue
        found.append(folder)
    return found


def _link_into(target: Path, entry: Path) -> None:
    """Link `entry` into the folder `target`, merging a folder two share.

    Two files of one name, from two packages, are refused, each named, unless
    their bytes are the same (the `__init__.py` each of the sphinxcontrib
    packages gives its shared folder): never one kept over another silently.
    """
    place = target / entry.name
    if not place.exists() and not place.is_symlink():
        place.symlink_to(entry)
        return
    if not (place.is_dir() and entry.is_dir()):
        if place.is_file() and entry.is_file() and filecmp.cmp(place, entry, False):
            return
        sys.exit(
            f"Two packages give {place.relative_to(target.parent)}: "
            f"{place.resolve()} and {entry}.\n"
            "Fix: the typing environment holds one of each file; find which "
            "packages of the lock share it (engine/bazel/check_main.py)"
        )
    if place.is_symlink():
        # A folder two packages share (a namespace): a real one of links.
        first = place.resolve()
        place.unlink()
        place.mkdir()
        for child in sorted(first.iterdir()):
            _link_into(place, child)
    for child in sorted(entry.iterdir()):
        _link_into(place, child)


def typing_environment(folder: Path, site: Path) -> Path:
    """Make an environment for ty and mypy: today's `.venv`, of links.

    Its `site-packages/` holds each package of this Python's import path and
    the module's site folder (duckdb, its stubs, the binary), less
    `sqlearn/`, which ty and mypy read from src/ as the editable install
    gives it today. Its Python is this one's base interpreter, a venv's.
    """
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    packages = folder / "lib" / version / "site-packages"
    packages.mkdir(parents=True)
    for source in [*_hub_folders(), site]:
        for entry in sorted(source.iterdir()):
            if entry.name == "sqlearn" or entry.name == "__pycache__":
                continue
            _link_into(packages, entry)
    base = Path(sys.base_prefix).absolute()
    (folder / "bin").mkdir()
    (folder / "bin" / "python").symlink_to(base / "bin" / version)
    (folder / "pyvenv.cfg").write_text(
        f"home = {base / 'bin'}\n"
        "include-system-site-packages = false\n"
        f"version = {'.'.join(map(str, sys.version_info[:3]))}\n",
        encoding="utf-8",
    )
    return folder


def docs_environment(environment: dict[str, str], root: Path, site: Path) -> None:
    """Make the docs' environment out of the tools' one, in place.

    The copy's `src/` first on the import path, then the module's site
    folder, then the test's; Jupyter's and IPython's folders in the test's
    own, with a kernelspec `python3` of this Python, the first Jupyter finds.
    """
    scratch = _scratch()
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(root / "src"), str(site), environment["PYTHONPATH"]]
    )
    jupyter = scratch / "jupyter"
    environment["JUPYTER_DATA_DIR"] = str(jupyter / "data")
    environment["JUPYTER_CONFIG_DIR"] = str(jupyter / "config")
    environment["JUPYTER_RUNTIME_DIR"] = str(jupyter / "runtime")
    environment["IPYTHONDIR"] = str(jupyter / "ipython")
    kernel = jupyter / "data" / "kernels" / "python3"
    kernel.mkdir(parents=True)
    (kernel / "kernel.json").write_text(
        json.dumps(
            {
                "argv": [
                    sys.executable,
                    "-m",
                    "ipykernel_launcher",
                    "-f",
                    "{connection_file}",
                ],
                "display_name": "Python 3 (ipykernel)",
                "language": "python",
            }
        ),
        encoding="utf-8",
    )


def pydoclint_findings(code: int, output: str) -> tuple[int, str]:
    """Return today's verdict of pydoclint's answer, and what to print.

    0 is clean and 1 findings; anything else is pydoclint failing. A line
    naming a DOC code other than DOC111 is a finding, printed under its
    file; a failure with no DOC line at all fails, its output whole.
    """
    if code > 1:
        return code, output
    bad, current = [], ""
    for line in output.splitlines():
        if line.startswith("src/"):
            current = line
        if re.search(r"DOC[0-9]+", line) and "DOC111" not in line:
            bad.append(f"{current}: {line}")
    if bad:
        return 1, "\n".join(bad) + "\n"
    if code == 1 and "DOC111" not in output:
        return 1, output
    return 0, ""


MATHJAX = "_static/mathjax/tex-chtml.js"
"""MathJax's script in the html build, where docs/conf.py's mathjax_path
(`mathjax/tex-chtml.js`, under `html_static_path`) puts it."""


def mathjax_missing(html: Path) -> str | None:
    """Return why the html build at `html` lacks MathJax, or None."""
    if (html / MATHJAX).is_file():
        return None
    return (
        f"{MATHJAX} is not in the html build: the pages would load no MathJax.\n"
        "Fix: place MathJax at docs/_static/mathjax (//:docs_test's placed "
        ":mathjax; by hand, just fetch local mathjax)"
    )


def devdata(root: Path, taken: list[str]) -> int:
    """Print each line of `taken` naming the development data; return grep's code.

    0 none, 1 found (today's message after the lines), 2 a file unread.
    """
    found = []
    for place in taken:
        try:
            text = (root / place).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"devdata: {place}: {error}", file=sys.stderr)  # noqa: T201
            return 2
        found += [
            f"{place}:{number}:{line}"
            for number, line in enumerate(text.splitlines(), start=1)
            if DEVDATA in line
        ]
    if found:
        print("\n".join(found))  # noqa: T201
        print(DEVDATA_FIX)  # noqa: T201
        return 1
    return 0


def tools_environment(scratch: Path, root: Path) -> dict[str, str]:
    """Return the tools' environment (site_main.py's too).

    Their caches and HOME in the test's folder, no git repository above the
    root, the test's import path.
    """
    imports = [str(Path(e).absolute()) for e in sys.path if e]
    return {
        "PATH": os.pathsep.join(SYSTEM_PATH),
        "HOME": str(scratch),
        "XDG_CONFIG_HOME": str(scratch / "config"),
        "XDG_CACHE_HOME": str(scratch / "cache"),
        "RUFF_CACHE_DIR": str(scratch / "ruff-cache"),
        "RUMDL_CACHE_DIR": str(scratch / "rumdl-cache"),
        "GIT_CEILING_DIRECTORIES": str(root.parent),
        "PYTHONPATH": os.pathsep.join(imports),
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }


def main(argv: list[str]) -> int:
    """Run the kind's tools on the files; return 0 when each passed."""
    arguments = _arguments(argv)
    if not os.environ.get("TEST_TMPDIR"):
        sys.exit(
            "TEST_TMPDIR is not set: the check has no folder of its own.\n"
            "Fix: run it through Bazel (tools/bin/bazel test <target>), which sets it"
        )
    scratch = Path(os.environ["TEST_TMPDIR"]).absolute()
    root, made = copy_root(Path(arguments.root), scratch)
    try:
        found = problems(arguments, root) + missing_programs(arguments)
        if found:
            for problem in found:
                print(problem, file=sys.stderr)  # noqa: T201
            return 1
        environment = tools_environment(scratch, root)
        if arguments.kind == "typing":
            typing_environment(scratch / "typing-environment", Path(arguments.site))
            # ty and mypy read the environment's packages alone, never the
            # test's import path.
            del environment["PYTHONPATH"]
        if arguments.kind == "docs":
            docs_environment(environment, root, Path(arguments.site))
        failed = []
        for name, command in commands(arguments, root):
            print(f"== {name}: {len(command)} arguments", flush=True)  # noqa: T201
            # A failure that printed its own Fix: line gets no other.
            fixed = False
            try:
                if name == "devdata":
                    code = devdata(root, command)
                elif name == "pydoclint":
                    done = subprocess.run(
                        command,
                        cwd=root,
                        env=environment,
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    code, text = pydoclint_findings(
                        done.returncode, done.stdout + done.stderr
                    )
                    print(text, end="")  # noqa: T201
                else:
                    code = subprocess.run(
                        command, cwd=root, env=environment, check=False
                    ).returncode
                if name == "sphinx html" and code == 0:
                    why = mathjax_missing(_scratch() / "docs" / "html")
                    if why is not None:
                        print(why, file=sys.stderr)  # noqa: T201
                        code = 1
                        fixed = True
            except OSError as error:
                print(  # noqa: T201
                    f"{name}: could not start {command[0]} ({error.strerror}).\n"
                    "Fix: bash tools/fetch.sh, then run the check again",
                    file=sys.stderr,
                )
                code = 127
                fixed = True
            if code != 0:
                failed.append(name)
            if code != 0 and not fixed:
                taken = [p for p in arguments.file if _takes(arguments.kind, name, p)]
                print(fix_line(name, taken), file=sys.stderr)  # noqa: T201
        if failed:
            # Each tool named the files it refused, above.
            print(  # noqa: T201
                f"{arguments.kind}: {', '.join(failed)} failed, of "
                f"{len(arguments.file)} files given",
                file=sys.stderr,
            )
            return 1
        print(f"{arguments.kind}: {len(arguments.file)} files passed")  # noqa: T201
        return 0
    finally:
        if made is not None:
            removed(made)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
