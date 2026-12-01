"""Tests of the tree that passed, remembered by its place (``validation._tree``)."""

import subprocess

import pytest

from validation import _checks, _tree


def git(root, *args):
    """Run git in `root` and return what it prints."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *who, *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A committed scratch repository."""
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / ".gitignore").write_text("ignored\n")
    (tmp_path / "validation").mkdir()
    (tmp_path / "validation" / "x.results.json").write_text("{}\n")
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "start")
    return tmp_path


def test_a_committed_tree_is_the_checkable_one(repo):
    """Nothing differs from the commit."""
    assert _tree.checkable(repo) == git(repo, "rev-parse", "HEAD^{tree}")


@pytest.mark.parametrize("name", ["a.py", "b.py", "notes.md"])
def test_an_edit_or_a_new_file_makes_the_tree_uncheckable(repo, name):
    """What the checks read is then no commit's, Markdown included."""
    (repo / name).write_text("b = 2\n")
    assert _tree.checkable(repo) is None


@pytest.mark.parametrize("name", ["ignored", "validation/x.results.json"])
def test_an_output_of_the_checks_keeps_the_tree_checkable(repo, name):
    """Neither is an input of any check."""
    (repo / name).write_text("new\n")
    assert _tree.checkable(repo) == git(repo, "rev-parse", "HEAD^{tree}")


def test_a_passed_tree_is_remembered_by_its_place(repo, monkeypatch):
    """Another Python, platform or machine is another place."""
    tree = _tree.checkable(repo)
    assert not _tree.passed(tree, repo)
    said = _tree.remember(tree, _checks.place(), repo)
    assert "remembered" in said
    assert _tree.passed(tree, repo)
    monkeypatch.setattr(_checks, "place", lambda: "elsewhere")
    assert not _tree.passed(tree, repo)


def test_no_tree_is_never_passed_or_remembered(repo):
    """An uncheckable tree has no name to remember it by."""
    assert not _tree.passed(None, repo)
    assert "Not remembered" in _tree.remember(None, _checks.place(), repo)


def test_a_commit_during_the_checks_is_not_remembered(repo):
    """What was checked is not what is there now."""
    tree = _tree.checkable(repo)
    (repo / "a.py").write_text("a = 2\n")
    git(repo, "commit", "-qam", "more")
    assert "Not remembered" in _tree.remember(tree, _checks.place(), repo)
    assert not _tree.passed(tree, repo)


def test_a_place_changed_while_the_checks_ran_is_not_remembered(repo):
    """The pass belongs to neither place."""
    tree = _tree.checkable(repo)
    assert "place" in _tree.remember(tree, "another", repo)
    assert not _tree.passed(tree, repo)


def test_the_fifty_newest_are_kept_each_once(repo):
    """The file does not grow for ever."""
    for number in range(60):
        _tree._write(f"{number:040x}", "here", repo)
    _tree._write(f"{59:040x}", "here", repo)
    lines = _tree._file(repo).read_text().splitlines()
    assert len(lines) == 50
    assert lines[-1] == f"{59:040x} here"
    assert len(set(lines)) == 50


def test_a_linked_worktree_shares_what_passed(repo, tmp_path):
    """The records are git's common directory's."""
    tree = _tree.checkable(repo)
    _tree.remember(tree, _checks.place(), repo)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(other), "-b", "other")
    assert _tree.passed(_tree.checkable(other), other)


def test_a_forgotten_tree_is_passed_in_no_place(repo, monkeypatch):
    """What failed in one place is run again in every one."""
    tree = _tree.checkable(repo)
    _tree.remember(tree, _checks.place(), repo)
    assert tree is not None
    _tree._write(tree, "elsewhere", repo)
    _tree._write("another", _checks.place(), repo)
    _tree.forget(tree, repo)
    assert not _tree.passed(tree, repo)
    assert _tree._lines(repo) == [f"another {_checks.place()}"]
    _tree.forget(None, repo)


def test_a_tree_that_passed_with_other_tools_is_not_remembered(repo, monkeypatch):
    """Another's, or one replaced while the checks ran."""
    monkeypatch.setattr(_checks._tools, "trusted", lambda: False)
    tree = _tree.checkable(repo)
    said = _tree.remember(tree, _checks.place(), repo)
    assert "Not remembered" in said
    assert "tools" in said
    assert not _tree.passed(tree, repo)
