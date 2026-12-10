"""The cover test's body (engine/bazel/checks_cover.py), on scratch git trees.

Each case makes a git repository in the test's own folder, with a
.gitignore, and runs the body as a child with the files the checks take
and leave out by name: a file git lists that no check takes fails, named; a
file a check takes that git ignores fails, named; a file excluded with a
reason passes, as does a folder left out of Bazel's sight with one; a
submodule's path is another project's.

The body's path comes from the target's environment: SQ_COVER.
"""

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

GIT = (
    "git",
    "-c",
    "user.name=t",
    "-c",
    "user.email=t@t",
    "-c",
    "init.defaultBranch=main",
)


def _tree(root: Path, files: dict[str, str], ignore: str = "") -> Path:
    """Make a git repository holding `files`, every one of them committed."""
    root.mkdir(parents=True)
    subprocess.run([*GIT, "init", "-q", str(root)], check=True)
    (root / "pyproject.toml").write_text("")
    if ignore:
        (root / ".gitignore").write_text(ignore)
    for place, text in files.items():
        path = root / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run([*GIT, "-C", str(root), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-qm", "x"], check=True)
    return root


def _run(
    root: Path,
    taken: list[str],
    excluded: Sequence[str] = (),
    left_out: Sequence[str] = (),
    clang_format: Sequence[str] = (),
    typed: Sequence[str] | None = None,
    extra: Sequence[str] = (),
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        str(Path(os.environ["SQ_COVER"]).absolute()),
        "--checkout-of",
        str(root / "pyproject.toml"),
        "--taken",
        *taken,
    ]
    if excluded:
        command += ["--excluded", *excluded]
    for entry in left_out:
        command += ["--left-out", entry]
    if clang_format:
        command += ["--clang-format-settings", *clang_format]
    if typed is not None:
        command += ["--typed", *typed]
    command += extra
    return subprocess.run(
        command,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(root.parent)},
        capture_output=True,
        text=True,
        check=False,
    )


def _all(root: Path) -> list[str]:
    """Every file of the tree but git's own."""
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    )


def test_every_file_taken_passes(tmp_path: Path) -> None:
    """The case the others break: each file listed is taken."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "src/b.py": "b\n"})
    done = _run(root, _all(root))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_hook_without_its_executable_bit_fails(tmp_path: Path) -> None:
    """A hook committed at 100644 is skipped by git without a word."""
    root = _tree(tmp_path / "t", {".githooks/pre-commit": "#!/bin/sh\n"})
    done = _run(root, _all(root))
    assert done.returncode == 1
    assert ".githooks/pre-commit" in done.stderr, done.stderr
    assert "Fix: git update-index --chmod=+x .githooks/pre-commit" in done.stderr
    subprocess.run(
        [*GIT, "-C", str(root), "update-index", "--chmod=+x", ".githooks/pre-commit"],
        check=True,
    )
    done = _run(root, _all(root))
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_untaken_file_fails_naming_it(tmp_path: Path) -> None:
    """A file git lists that no check takes: a package with no sq_checks()."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "new/c.py": "c\n"})
    done = _run(root, [p for p in _all(root) if p != "new/c.py"])
    assert done.returncode == 1
    assert "new/c.py" in done.stderr and "Fix:" in done.stderr, done.stderr


def test_an_untracked_file_git_does_not_ignore_counts(tmp_path: Path) -> None:
    """A new file not yet added is git's to list too: no check takes it."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n"})
    (root / "docs" / "new.md").write_text("new\n")
    done = _run(root, [p for p in _all(root) if p != "docs/new.md"])
    assert done.returncode == 1 and "docs/new.md" in done.stderr, done.stderr


def test_a_taken_ignored_file_fails_naming_it(tmp_path: Path) -> None:
    """A file a glob takes and git ignores: a tool's cache, a build's output."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n"}, ignore="*.log\n")
    (root / "docs" / "run.log").write_text("log\n")
    done = _run(root, _all(root))
    assert done.returncode == 1
    assert "docs/run.log" in done.stderr and "Fix:" in done.stderr, done.stderr


def test_a_file_excluded_with_a_reason_passes(tmp_path: Path) -> None:
    """Excluded by sq_checks' exclude, listed by git or ignored by it."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "docs/b.bin": "b\n"}, "*.log\n")
    (root / "docs" / "run.log").write_text("log\n")
    taken = ["docs/a.md", "pyproject.toml", ".gitignore"]
    done = _run(root, taken, excluded=["docs/b.bin", "docs/run.log"])
    assert done.returncode == 0, done.stdout + done.stderr


def test_files_excluded_from_a_list_pass_and_an_empty_list_is_none(
    tmp_path: Path,
) -> None:
    """The excluded files given as a list in a file, one path a line.

    Bazel's $(rootpaths) refuses a filegroup with no file, and a fresh
    checkout (the runner's) has nothing to exclude: the list may be empty.
    """
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "docs/b.bin": "b\n"}, "*.log\n")
    (root / "docs" / "run.log").write_text("log\n")
    taken = ["docs/a.md", "pyproject.toml", ".gitignore"]
    listing = tmp_path / "excluded.txt"
    listing.write_text("docs/b.bin\ndocs/run.log\n")
    done = _run(root, taken, extra=["--excluded-from", str(listing)])
    assert done.returncode == 0, done.stdout + done.stderr
    clean = _tree(tmp_path / "c", {"docs/a.md": "a\n"})
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    done = _run(clean, _all(clean), extra=["--excluded-from", str(empty)])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "0 excluded by name" in done.stdout, done.stdout


def test_a_folder_left_out_with_a_reason_passes(tmp_path: Path) -> None:
    """A folder kept out of Bazel's sight (.bazelignore) is named with a reason."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "old/x.py": "x\n"})
    taken = ["docs/a.md", "pyproject.toml"]
    done = _run(root, taken, left_out=["old=the frozen library"])
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_left_out_folder_with_no_reason_is_refused(tmp_path: Path) -> None:
    """A folder left out says why."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n", "old/x.py": "x\n"})
    done = _run(root, ["docs/a.md", "pyproject.toml"], left_out=["old="])
    assert done.returncode == 1 and "old" in done.stderr, done.stderr


def test_a_left_out_folder_git_no_longer_lists_is_refused(tmp_path: Path) -> None:
    """The list never outlives its folders."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n"})
    done = _run(root, _all(root), left_out=["gone=a reason"])
    assert done.returncode == 1 and "gone" in done.stderr, done.stderr


def test_a_submodule_is_another_projects(tmp_path: Path) -> None:
    """A gitlink is no file of ours: no check takes it, and none need."""
    inner = _tree(tmp_path / "inner", {"x.c": "x\n"})
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n"})
    subprocess.run(
        [
            *GIT,
            "-c",
            "protocol.file.allow=always",
            "-C",
            str(root),
            "submodule",
            "add",
            "-q",
            str(inner),
            "third/inner",
        ],
        check=True,
        capture_output=True,
    )
    taken = [p for p in _all(root) if not p.startswith("third/")]
    done = _run(root, taken)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_clang_format_the_format_checks_do_not_copy_fails(tmp_path: Path) -> None:
    """A .clang-format of ours is among the C++ format checks' settings.

    One in a folder below engine/ that the checks were not given would go
    unread by them, clang-format checking that folder with the one above.
    """
    files = {"engine/.clang-format": "x\n", "engine/src/core/.clang-format": "y\n"}
    root = _tree(tmp_path / "t", files)
    done = _run(root, _all(root), clang_format=["engine/.clang-format"])
    assert done.returncode == 1, done.stdout + done.stderr
    assert "engine/src/core/.clang-format" in done.stderr, done.stderr
    assert "Fix:" in done.stderr, done.stderr
    done = _run(root, _all(root), clang_format=sorted(files))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_python_file_the_typing_test_does_not_declare_fails(
    tmp_path: Path,
) -> None:
    """A Python file of src, tests, docs or validation left out fails, named.

    //:typing_test declares each (validation/ because they import it); a
    Python file elsewhere is not the typing test's.
    """
    files = {
        "src/pkg/a.py": "",
        "src/pkg/a.pyi": "",
        "tests/t.py": "",
        "docs/conf.py": "",
        "validation/v.py": "",
        "engine/bazel/x.py": "",
    }
    root = _tree(tmp_path / "t", files)
    typed = sorted(p for p in files if not p.startswith("engine/"))
    done = _run(root, _all(root), typed=typed)
    assert done.returncode == 0, done.stdout + done.stderr
    for left in ("tests/t.py", "src/pkg/a.pyi", "validation/v.py"):
        done = _run(root, _all(root), typed=[p for p in typed if p != left])
        assert done.returncode == 1, done.stdout + done.stderr
        assert left in done.stderr and "Fix:" in done.stderr, done.stderr


def test_a_run_given_nothing_taken_fails(tmp_path: Path) -> None:
    """A cover test that compared nothing never passes."""
    root = _tree(tmp_path / "t", {"docs/a.md": "a\n"})
    done = _run(root, [])
    assert done.returncode == 1 and "Fix:" in done.stderr, done.stderr


# Our C++ sources as clang-tidy's tests take them, _tidy.SOURCES' form.
TIDY = ["engine/src/*.cpp", ":(exclude)engine/src/cases"]


def _tidy(tidied: Sequence[str], *not_tidied: str) -> list[str]:
    """Return the cover test's arguments for the C++ units."""
    extra = ["--tidy-sources", *TIDY, "--tidied", *tidied]
    for entry in not_tidied:
        extra += ["--not-tidied", entry]
    return extra


def test_a_cxx_source_with_no_tidy_test_fails(tmp_path: Path) -> None:
    """Each of our C++ sources has its clang-tidy test, or fails, named.

    A source the pathspecs leave out (a case meant to fail) needs none.
    """
    files = {
        "engine/src/a/x.cpp": "",
        "engine/src/a/y.cpp": "",
        "engine/src/a/y.hpp": "",
        "engine/src/cases/c.cpp": "",
    }
    root = _tree(tmp_path / "t", files)
    done = _run(root, _all(root), extra=_tidy(["engine/src/a/x.cpp"]))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "engine/src/a/y.cpp" in done.stderr and "Fix:" in done.stderr, done.stderr
    assert "y.hpp" not in done.stderr and "c.cpp" not in done.stderr, done.stderr
    tidied = ["engine/src/a/x.cpp", "engine/src/a/y.cpp"]
    done = _run(root, _all(root), extra=_tidy(tidied))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_source_of_another_platform_is_named_with_its_reason(
    tmp_path: Path,
) -> None:
    """A source no build here compiles is named, with why; never unseen."""
    files = {"engine/src/a/x.cpp": "", "engine/src/a/x_windows.cpp": ""}
    root = _tree(tmp_path / "t", files)
    tidied = ["engine/src/a/x.cpp"]
    named = "engine/src/a/x_windows.cpp=Windows' alone"
    done = _run(root, _all(root), extra=_tidy(tidied, named))
    assert done.returncode == 0, done.stdout + done.stderr
    done = _run(root, _all(root), extra=_tidy(tidied, "engine/src/a/x_windows.cpp="))
    assert done.returncode == 1 and "no reason" in done.stderr, done.stderr
    gone = "engine/src/a/gone_windows.cpp=Windows' alone"
    done = _run(root, _all(root), extra=_tidy(tidied, named, gone))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "gone_windows.cpp" in done.stderr and "Fix:" in done.stderr, done.stderr


def test_a_tidy_test_of_a_submodules_file_fails(tmp_path: Path) -> None:
    """No clang-tidy test names a file of a submodule, nor of another repository."""
    inner = _tree(tmp_path / "inner", {"x.cpp": ""})
    root = _tree(tmp_path / "t", {"engine/src/a/x.cpp": ""})
    subprocess.run(
        [
            *GIT,
            "-c",
            "protocol.file.allow=always",
            "-C",
            str(root),
            "submodule",
            "add",
            "-q",
            str(inner),
            "engine/src/inner",
        ],
        check=True,
        capture_output=True,
    )
    taken = [p for p in _all(root) if not p.startswith("engine/src/inner")]
    ours = ["engine/src/a/x.cpp"]
    done = _run(root, taken, extra=_tidy(ours))
    assert done.returncode == 0, done.stdout + done.stderr
    for theirs in ("engine/src/inner/x.cpp", "../+duckdb+duckdb/src/x.cpp"):
        done = _run(root, taken, extra=_tidy([*ours, theirs]))
        assert done.returncode == 1, done.stdout + done.stderr
        assert theirs in done.stderr and "Fix:" in done.stderr, done.stderr


def test_a_tidy_test_of_a_fault_kept_on_purpose_fails(tmp_path: Path) -> None:
    """No clang-tidy test names a file of a folder --never-tidied names.

    A must-not-compile case, a canary or the tysan flavour's own holds a
    fault on purpose, or is compiled by no build clang-tidy reads.
    """
    files = {"engine/src/a/x.cpp": "", "engine/src/cases/c.cpp": ""}
    root = _tree(tmp_path / "t", files)
    never = ["--never-tidied", "engine/src/cases"]
    ours = ["engine/src/a/x.cpp"]
    done = _run(root, _all(root), extra=[*_tidy(ours), *never])
    assert done.returncode == 0, done.stdout + done.stderr
    tidied = [*ours, "engine/src/cases/c.cpp"]
    done = _run(root, _all(root), extra=[*_tidy(tidied), *never])
    assert done.returncode == 1, done.stdout + done.stderr
    assert "engine/src/cases/c.cpp" in done.stderr and "Fix:" in done.stderr, (
        done.stderr
    )


def test_a_unit_with_a_tidy_test_and_no_include_test_fails(tmp_path: Path) -> None:
    """Each source with a clang-tidy test has its include-what-you-use test.

    The test is macOS's alone, but named on every place; a source without
    one fails, named. A case kept to fail clang-tidy, outside the
    pathspecs, needs none.
    """
    files = {
        "engine/src/a/x.cpp": "",
        "engine/src/a/y.cpp": "",
        "engine/src/cases/c.cpp": "",
    }
    root = _tree(tmp_path / "t", files)
    tidied = ["engine/src/a/x.cpp", "engine/src/a/y.cpp", "engine/src/cases/c.cpp"]
    included = ["--included", "engine/src/a/x.cpp"]
    done = _run(root, _all(root), extra=[*_tidy(tidied), *included])
    assert done.returncode == 1, done.stdout + done.stderr
    assert "engine/src/a/y.cpp" in done.stderr and "Fix:" in done.stderr, done.stderr
    assert "include-what-you-use" in done.stderr, done.stderr
    assert "c.cpp" not in done.stderr, done.stderr
    included = ["--included", "engine/src/a/x.cpp", "engine/src/a/y.cpp"]
    done = _run(root, _all(root), extra=[*_tidy(tidied), *included])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 with an include-what-you-use test" in done.stdout, done.stdout


if __name__ == "__main__":
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    sys.exit(
        pytest.main(
            [__file__, "-p", "no:cacheprovider", "-q", "--basetemp", str(basetemp)]
        )
    )
