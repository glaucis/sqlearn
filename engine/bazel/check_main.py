"""The main of every per-directory check (engine/bazel/checks.bzl).

Run as:

    check_main.py --kind <format | lint | spelling> --root <copy>
        --file <place> ... [--settings <place> ...]
        [--clang-format <program>] [--buildifier <program>]
        [--buildifier-warnings <place>]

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
- spelling: `typos --force-exclude`, every file.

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
every tool's output kept.
"""

import argparse
import os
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

KINDS = ("format", "lint", "spelling")

PYPROJECT = "pyproject.toml"
GERSEMIRC = ".gersemirc"
CLANG_FORMAT = (".clang-format", "_clang-format")

FIX_MACRO = "Fix: declare it in sq_checks (engine/bazel/checks.bzl)"


def is_python(path: PurePosixPath) -> bool:
    """Whether ruff takes the file."""
    return path.suffix in {".py", ".pyi"}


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
    arguments = parser.parse_args(argv)
    # A place of the root package is given as ./<name> ($(rootpaths)).
    arguments.file = [os.path.normpath(p) for p in arguments.file]
    arguments.settings = [os.path.normpath(p) for p in arguments.settings]
    # The programs given are run from the copy: their paths are made whole
    # here, where they are the runfiles' own.
    for name in ("clang_format", "buildifier"):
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


def _removed(folder: Path) -> None:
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
            _removed(made)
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
    return found


# The steps that run a program of the lock's packages, and its name.
_PROGRAM_OF = {
    "ruff format": "ruff",
    "ruff check": "ruff",
    "rumdl fmt": "rumdl",
    "rumdl check": "rumdl",
    "typos": "typos",
}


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
        "Fix: add @sqlearn_pypi//" + name + " to //engine/bazel:check_tools"
        for name in sorted(needed - set(programs))
    ]


def commands(arguments: argparse.Namespace, root: Path) -> list[tuple[str, list[str]]]:
    """Return each step's name and argv, for the steps that take a file."""
    programs = _programs()

    def program(name: str) -> str:
        return str(programs[name]) if name in programs else name

    python = [sys.executable, "-m"]
    argv = {
        "ruff format": [program("ruff"), "format", "--check", "--force-exclude"],
        "rumdl fmt": [program("rumdl"), "fmt", "--check"],
        "clang-format": [str(arguments.clang_format), "--dry-run", "-Werror"],
        "gersemi": [*python, "gersemi", "--check"],
        "buildifier": [str(arguments.buildifier), "-mode=check"],
        "ruff check": [program("ruff"), "check", "--force-exclude"],
        "rumdl check": [program("rumdl"), "check"],
        "typos": [program("typos"), "--force-exclude"],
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
        if taken:
            found.append((step.name, [*argv[step.name], *taken]))
    return found


def _environment(scratch: Path, root: Path) -> dict[str, str]:
    """Return the tools' environment.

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
        environment = _environment(scratch, root)
        failed = []
        for name, command in commands(arguments, root):
            print(f"== {name}: {len(command)} arguments", flush=True)  # noqa: T201
            try:
                code = subprocess.run(
                    command, cwd=root, env=environment, check=False
                ).returncode
            except OSError as error:
                print(  # noqa: T201
                    f"{name}: could not start {command[0]} ({error.strerror}).\n"
                    "Fix: bash tools/fetch.sh, then run the check again",
                    file=sys.stderr,
                )
                code = 127
            if code != 0:
                failed.append(name)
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
            _removed(made)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
