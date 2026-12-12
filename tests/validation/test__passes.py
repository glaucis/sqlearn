"""The record of passes: which content passed the loop, on which platforms.

On scratch repositories under ``tmp_path``, with a git configuration of the
test's alone.
"""

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Generator
from pathlib import Path

import pytest

from validation import _passes

DAY = 24 * 3600


@pytest.fixture
def gitenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """git reads a configuration of the test's alone, never the user's."""
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = t\n\temail = t@t\n"
        "[init]\n\tdefaultBranch = main\n"
        "[commit]\n\tgpgsign = false\n"
        # The submodules' upstreams are local paths.
        '[protocol "file"]\n\tallow = always\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


def git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Run git in `cwd` and return its output, failing the test on an error."""
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **env} if env else None,
    )
    return done.stdout.strip()


def checkout(tmp_path: Path, name: str = "root") -> Path:
    """A checkout with two files committed, and a .gitignore."""
    root = tmp_path / name
    root.mkdir()
    git(root, "init", "-q")
    (root / "kept.txt").write_text("one\n")
    (root / "changed.txt").write_text("one\n")
    (root / ".gitignore").write_text("*.log\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    return root


def passes_dir(root: Path) -> Path:
    """The records' folder in git's common directory."""
    return (
        Path(git(root, "rev-parse", "--absolute-git-dir")) / "sqlearn-checks" / "passes"
    )


def test_the_working_tree_holds_untracked_and_unstaged_files(
    tmp_path: Path, gitenv: None
) -> None:
    """The working tree's key holds unstaged and untracked files, never
    ignored ones, and leaves the real index as it was."""
    root = checkout(tmp_path)
    (root / "changed.txt").write_text("two\n")
    (root / "new.txt").write_text("new\n")
    (root / "noise.log").write_text("ignored\n")
    index = Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
    before = index.read_bytes()

    tree = _passes.working_tree(root)

    assert git(root, "show", f"{tree}:changed.txt") == "two"
    assert git(root, "show", f"{tree}:new.txt") == "new"
    assert sorted(git(root, "ls-tree", "--name-only", tree).splitlines()) == [
        ".gitignore",
        "changed.txt",
        "kept.txt",
        "new.txt",
    ]
    assert index.read_bytes() == before
    assert _passes.working_tree(root) == tree


def test_an_edit_in_the_second_of_the_index_write_is_in_the_working_tree(
    tmp_path: Path, gitenv: None
) -> None:
    """git compares a file's times to the second: an edit of the same size
    in the second the index was written matches its entry, and only the
    index's own time tells git to read the file again. The copy of the
    index keeps that time, so the edit is in the key, as git status sees
    it."""
    root = checkout(tmp_path)
    git(root, "config", "core.trustctime", "false")
    then = time.time_ns() - 100 * 10**9
    os.utime(root / "changed.txt", ns=(then, then))
    git(root, "add", "changed.txt")
    head = _passes.commit_tree(root, "HEAD")
    index = Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
    os.utime(index, ns=(then, then))
    (root / "changed.txt").write_text("two\n")
    os.utime(root / "changed.txt", ns=(then, then))
    tree = _passes.working_tree(root)
    assert tree != head
    assert git(root, "show", f"{tree}:changed.txt") == "two"
    assert _passes.working_tree(root) == tree


def test_the_index_tree_follows_git_index_file(
    tmp_path: Path, gitenv: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The index's key is the staged content alone; under ``GIT_INDEX_FILE``
    (a hook's partial commit) it is that index's."""
    root = checkout(tmp_path)
    head_tree = git(root, "rev-parse", "HEAD^{tree}")
    (root / "changed.txt").write_text("two\n")
    assert _passes.index_tree(root) == head_tree

    other = tmp_path / "other-index"
    env = {"GIT_INDEX_FILE": str(other)}
    git(root, "read-tree", "HEAD", env=env)
    git(root, "add", "changed.txt", env=env)
    monkeypatch.setenv("GIT_INDEX_FILE", str(other))

    tree = _passes.index_tree(root)

    assert tree != head_tree
    assert git(root, "show", f"{tree}:changed.txt") == "two"
    assert _passes.commit_tree(root, "HEAD") == head_tree


def test_a_recorded_platform_is_found_by_tree(tmp_path: Path, gitenv: None) -> None:
    """Each platform recorded for a tree is found by that tree, and by no
    other; an unknown platform or a malformed tree is refused with a Fix:."""
    root = checkout(tmp_path)
    tree = git(root, "rev-parse", "HEAD^{tree}")
    other = "0" * 40
    assert _passes.passed(root, tree) == frozenset()

    _passes.record(root, tree, "macos")
    _passes.record(root, tree, "linux-arm64")
    _passes.record(root, tree, "macos")

    assert _passes.passed(root, tree) == frozenset({"macos", "linux-arm64"})
    assert _passes.passed(root, other) == frozenset()
    assert sorted(p.name for p in passes_dir(root).iterdir()) == [
        ".lock",
        f"{tree}.json",
    ]
    with pytest.raises(_passes.PassesError, match="Fix:"):
        _passes.record(root, tree, "freebsd")
    with pytest.raises(_passes.PassesError, match="Fix:"):
        _passes.record(root, "../escape", "macos")
    assert _passes.passed(root, "../escape") == frozenset()


def test_an_unreadable_record_is_no_pass(tmp_path: Path, gitenv: None) -> None:
    """A record that is not the record's JSON counts as no pass, never a
    crash; a later record replaces it."""
    root = checkout(tmp_path)
    tree = git(root, "rev-parse", "HEAD^{tree}")
    folder = passes_dir(root)
    folder.mkdir(parents=True)
    (folder / f"{tree}.json").write_text("{half")
    assert _passes.passed(root, tree) == frozenset()
    _passes.record(root, tree, "windows-arm64")
    assert _passes.passed(root, tree) == frozenset({"windows-arm64"})


def test_two_writers_leave_one_whole_record(tmp_path: Path, gitenv: None) -> None:
    """Two writers recording platforms of one tree at once (two worktrees'
    loops) leave one whole record holding both, and no temporary file."""
    root = checkout(tmp_path)
    tree = git(root, "rev-parse", "HEAD^{tree}")
    start = threading.Barrier(2)
    errors: list[BaseException] = []

    def writer(platform: str) -> None:
        start.wait()
        try:
            for _ in range(40):
                _passes.record(root, tree, platform)
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [
        threading.Thread(target=writer, args=(p,)) for p in ("macos", "linux-arm64")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert _passes.passed(root, tree) == frozenset({"macos", "linux-arm64"})
    names = sorted(p.name for p in passes_dir(root).iterdir() if p.name != ".lock")
    assert names == [f"{tree}.json"]
    json.loads((passes_dir(root) / f"{tree}.json").read_text())


def test_racing_writers_of_different_platforms_lose_none(
    tmp_path: Path, gitenv: None
) -> None:
    """Three writers, one platform each, started together on a fresh tree:
    each platform is in the record at the end."""
    root = checkout(tmp_path)
    errors: list[BaseException] = []
    for round_ in range(15):
        tree = f"{round_:040x}"
        start = threading.Barrier(3)

        def writer(platform: str, tree: str = tree, start=start) -> None:
            start.wait()
            try:
                _passes.record(root, tree, platform)
            except BaseException as error:  # noqa: BLE001
                errors.append(error)

        threads = [
            threading.Thread(target=writer, args=(p,)) for p in _passes.PLATFORMS
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert _passes.passed(root, tree) == frozenset(_passes.PLATFORMS)
    assert errors == []


def submodule_checkout(tmp_path: Path) -> Path:
    """A checkout with one submodule, ``third_party/up``."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    (upstream / "a.txt").write_text("a\n")
    git(upstream, "add", "a.txt")
    git(upstream, "commit", "-q", "-m", "first")
    root = checkout(tmp_path)
    git(root, "submodule", "add", "-q", str(upstream), "third_party/up")
    git(root, "commit", "-q", "-m", "the submodule")
    return root


def test_a_dirty_submodule_is_named(tmp_path: Path, gitenv: None) -> None:
    """A submodule with an edit or an untracked file is named; one clean,
    or only moved to another commit (the tree records its HEAD), is not."""
    root = submodule_checkout(tmp_path)
    sub = root / "third_party" / "up"
    assert _passes.dirty_submodules(root) == []

    git(sub, "commit", "-q", "--allow-empty", "-m", "moved")
    assert _passes.dirty_submodules(root) == []

    (sub / "a.txt").write_text("edited\n")
    assert _passes.dirty_submodules(root) == ["third_party/up"]

    git(sub, "checkout", "-q", "--", "a.txt")
    (sub / "stray.txt").write_text("untracked\n")
    assert _passes.dirty_submodules(root) == ["third_party/up"]


def test_a_dirty_submodule_is_named_whatever_gitmodules_ignores(
    tmp_path: Path, gitenv: None
) -> None:
    """``ignore = dirty`` in .gitmodules hides nothing from the record."""
    root = submodule_checkout(tmp_path)
    git(root, "config", "-f", ".gitmodules", "submodule.third_party/up.ignore", "dirty")
    (root / "third_party" / "up" / "a.txt").write_text("edited\n")
    assert _passes.dirty_submodules(root) == ["third_party/up"]


def test_the_trim_keeps_the_newest(tmp_path: Path, gitenv: None) -> None:
    """Past `keep` records the oldest go, and any older than `days`; the
    lock and a record being written stay."""
    root = checkout(tmp_path)
    now = time.time()
    trees = [f"{i:040x}" for i in range(5)]
    for age, tree in enumerate(trees):
        _passes.record(root, tree, "macos")
        path = passes_dir(root) / f"{tree}.json"
        os.utime(path, (now - age * 10, now - age * 10))
    old = f"{99:040x}"
    _passes.record(root, old, "macos")
    os.utime(passes_dir(root) / f"{old}.json", (now - 91 * DAY, now - 91 * DAY))
    writing = passes_dir(root) / "tmpab12.tmp"
    writing.write_text("{")
    os.utime(writing, (now - 200 * DAY, now - 200 * DAY))

    removed = _passes.trim(root, keep=3, days=90)

    assert sorted(removed) == sorted(
        passes_dir(root) / f"{t}.json" for t in (trees[3], trees[4], old)
    )
    left = sorted(p.name for p in passes_dir(root).iterdir() if p.suffix == ".json")
    assert left == sorted(f"{t}.json" for t in trees[:3])
    assert writing.exists()
    assert _passes.trim(root, keep=3, days=90) == []


def test_the_trim_keeps_a_record_rewritten_while_it_waited(
    tmp_path: Path, gitenv: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer that re-records an old tree just before the trim gets the
    lock is not undone: the trim takes the writers' lock and judges each
    record by its time under it, so the record written again is kept."""
    root = checkout(tmp_path)
    old = f"{7:040x}"
    _passes.record(root, old, "macos")
    path = passes_dir(root) / f"{old}.json"
    then = time.time() - 91 * DAY
    os.utime(path, (then, then))
    locked = _passes._locked
    taken = []

    @contextlib.contextmanager
    def rewritten_first(folder: Path) -> Generator[None]:
        # The writer that held the lock just before: its record is new.
        taken.append(folder)
        os.utime(path, None)
        with locked(folder):
            yield

    monkeypatch.setattr(_passes, "_locked", rewritten_first)
    assert _passes.trim(root, days=90) == []
    assert taken == [passes_dir(root).resolve()]
    assert _passes.passed(root, old) == {"macos"}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_an_unreadable_records_folder_says_how_to_fix(
    tmp_path: Path, gitenv: None
) -> None:
    """A passes' folder that cannot be listed gives a PassesError ending
    with a Fix: line, never a bare OSError."""
    root = checkout(tmp_path)
    _passes.record(root, f"{1:040x}", "macos")
    folder = passes_dir(root)
    folder.chmod(0)
    try:
        with pytest.raises(_passes.PassesError) as failed:
            _passes.newest_passed_ancestor(root, "macos")
    finally:
        folder.chmod(0o755)
    assert str(failed.value).splitlines()[-1].startswith("Fix: ")


def test_the_trim_of_no_record_removes_nothing(tmp_path: Path, gitenv: None) -> None:
    """No records' folder yet is nothing to trim."""
    root = checkout(tmp_path)
    assert _passes.trim(root) == []


def test_the_newest_passed_ancestor_is_found_on_the_first_parents(
    tmp_path: Path, gitenv: None
) -> None:
    """The newest of HEAD's first-parent commits whose tree passed on the
    platform; None when none did."""
    root = checkout(tmp_path)
    first = git(root, "rev-parse", "HEAD")
    assert _passes.newest_passed_ancestor(root, "macos") is None
    _passes.record(root, git(root, "rev-parse", "HEAD^{tree}"), "macos")
    (root / "changed.txt").write_text("two\n")
    git(root, "commit", "-q", "-am", "second")
    second = git(root, "rev-parse", "HEAD")
    (root / "changed.txt").write_text("three\n")
    git(root, "commit", "-q", "-am", "third")

    assert _passes.newest_passed_ancestor(root, "macos") == first
    assert _passes.newest_passed_ancestor(root, "linux-arm64") is None
    _passes.record(root, _passes.commit_tree(root, second), "macos")
    assert _passes.newest_passed_ancestor(root, "macos") == second


def test_a_failed_git_says_how_to_fix(tmp_path: Path, gitenv: None) -> None:
    """A folder that is no checkout gives a PassesError with a Fix: line."""
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    for call in (
        lambda: _passes.working_tree(nowhere),
        lambda: _passes.index_tree(nowhere),
        lambda: _passes.commit_tree(nowhere, "HEAD"),
        lambda: _passes.dirty_submodules(nowhere),
    ):
        with pytest.raises(_passes.PassesError) as failed:
            call()
        assert str(failed.value).splitlines()[-1].startswith("Fix: ")


SCRIPT = Path(_passes.__file__)
"""The module as the hooks run it: a script, in isolated mode."""


def check_index(root: Path) -> subprocess.CompletedProcess[str]:
    """Run ``check-index`` in `root` as the pre-commit hook does."""
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "check-index"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )


def test_check_index_passes_a_tree_recorded_on_macos(
    tmp_path: Path, gitenv: None
) -> None:
    """``check-index`` exits 0 and prints the staged tree when macOS passed
    it, 1 when only another platform did or none."""
    root = checkout(tmp_path)
    (root / "changed.txt").write_text("two\n")
    git(root, "add", "changed.txt")
    tree = _passes.index_tree(root)

    done = check_index(root)
    assert (done.returncode, done.stdout.strip()) == (1, tree)
    _passes.record(root, tree, "linux-arm64")
    assert check_index(root).returncode == 1
    _passes.record(root, tree, "macos")
    done = check_index(root)
    assert (done.returncode, done.stdout.strip()) == (0, tree), done.stderr


def test_check_index_outside_a_checkout_exits_2_with_a_fix_line(
    tmp_path: Path, gitenv: None
) -> None:
    """``check-index`` where git cannot write the tree exits 2, its last
    line a ``Fix:``, never a traceback."""
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    done = check_index(nowhere)
    assert done.returncode == 2
    assert done.stderr.strip().splitlines()[-1].startswith("Fix: ")
    assert "Traceback" not in done.stderr


def test_an_unknown_command_exits_2_with_a_fix_line(
    tmp_path: Path, gitenv: None
) -> None:
    """A command the module does not know exits 2 with a ``Fix:`` line."""
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "nonsense"],
        cwd=checkout(tmp_path),
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 2
    assert done.stderr.strip().splitlines()[-1].startswith("Fix: ")


def test_an_unexpected_error_exits_2_with_a_fix_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Any error a command did not foresee exits 2, its last line a
    ``Fix:``, never a traceback (ADR 0065): the pre-push hook refuses, the
    pre-commit hook runs the checks."""

    def broken(root: Path) -> int:
        raise RuntimeError("something unforeseen")

    monkeypatch.setitem(_passes.COMMANDS, "check-index", broken)
    assert _passes.main(["check-index"]) == 2
    err = capsys.readouterr().err
    assert "something unforeseen" in err
    assert err.strip().splitlines()[-1].startswith("Fix: ")
    assert "Traceback" not in err


ZERO = "0" * 40
"""The object name git gives a deleted ref on the pre-push hook's stdin."""


def check_push(root: Path, lines: str) -> subprocess.CompletedProcess[str]:
    """Run ``check-push`` in `root` as the pre-push hook does, `lines` on
    its stdin."""
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "check-push"],
        cwd=root,
        input=lines,
        check=False,
        capture_output=True,
        text=True,
    )


def test_check_push_of_nothing_exits_0(tmp_path: Path, gitenv: None) -> None:
    """With no line on stdin, nothing is pushed and nothing is needed."""
    done = check_push(checkout(tmp_path), "")
    assert (done.returncode, done.stderr) == (0, "")


def test_check_push_of_an_object_that_is_no_commit_needs_nothing(
    tmp_path: Path, gitenv: None
) -> None:
    """A tag of a tree holds no commit to have passed: it needs nothing."""
    root = checkout(tmp_path)
    git(root, "tag", "-a", "-m", "t", "of-tree", "HEAD^{tree}")
    tag = git(root, "rev-parse", "of-tree")
    done = check_push(root, f"refs/tags/of-tree {tag} refs/tags/of-tree {ZERO}\n")
    assert done.returncode == 0, done.stderr


def test_check_push_of_a_line_git_never_writes_exits_2_with_a_fix_line(
    tmp_path: Path, gitenv: None
) -> None:
    """A stdin line that is not git's four fields, or names an object the
    checkout lacks, exits 2, its last line a ``Fix:``, never a traceback."""
    root = checkout(tmp_path)
    missing = "1" * 40
    for line in ("nonsense\n", f"refs/heads/main {missing} refs/heads/main {ZERO}\n"):
        done = check_push(root, line)
        assert done.returncode == 2, line
        assert done.stderr.strip().splitlines()[-1].startswith("Fix: ")
        assert "Traceback" not in done.stderr
