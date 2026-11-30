"""Tests of when a whole sweep last passed (``validation._sweep``)."""

import datetime
import json
import subprocess

import pytest

from validation import _checks, _sweep

TODAY = datetime.date(2026, 11, 28)
FIX = "Fix: run just verify local sweep"


@pytest.fixture
def repo(tmp_path):
    """A committed scratch repository."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"]):
        subprocess.run(["git", *who, *args], cwd=tmp_path, check=True)
    return tmp_path


def _remember(root, day):
    """Save a sweep of `day`, as one that passed then would have."""
    directory = _checks.record_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    saved = {"tree": "t", "date": day.isoformat()}
    (directory / _sweep.SWEEP).write_text(json.dumps(saved))


def test_no_sweep_warns(repo):
    """A clone that never swept."""
    assert FIX in (_sweep.stale(repo, TODAY) or "")


@pytest.mark.parametrize(("over", "warns"), [(1, True), (0, False), (-1, False)])
def test_a_sweep_older_than_the_cadence_warns(repo, over, warns):
    """The cadence itself is still recent."""
    age = datetime.timedelta(days=_sweep.CADENCE_DAYS + over)
    _remember(repo, TODAY - age)
    said = _sweep.stale(repo, TODAY)
    assert (said is not None) == warns
    assert not warns or FIX in (said or "")


def test_an_unreadable_sweep_warns(repo):
    """A file that does not parse counts as no sweep."""
    directory = _checks.record_dir(repo)
    directory.mkdir(parents=True)
    (directory / _sweep.SWEEP).write_text("{not json")
    assert FIX in (_sweep.stale(repo, TODAY) or "")


@pytest.mark.parametrize("tree", ["1" * 40, None])
def test_a_passed_sweep_is_remembered_with_its_tree_and_date(repo, tree):
    """An uncommitted tree is remembered as HEAD's."""
    _sweep.save(repo, tree)
    path = _checks.record_dir(repo) / _sweep.SWEEP
    saved = json.loads(path.read_text())
    assert saved["date"] == datetime.date.today().isoformat()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD^{tree}"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert saved["tree"] == (tree or head)
    assert _sweep.stale(repo, datetime.date.today()) is None


def test_a_failed_save_leaves_the_earlier_one(repo, monkeypatch):
    """Never half a file, and no temporary one."""
    _remember(repo, TODAY)

    def broken(source, target):
        raise OSError

    monkeypatch.setattr(_sweep.os, "replace", broken)
    with pytest.raises(OSError):  # noqa: PT011
        _sweep.save(repo, None)
    directory = _checks.record_dir(repo)
    assert [p.name for p in directory.iterdir()] == [_sweep.SWEEP]
    assert json.loads((directory / _sweep.SWEEP).read_text())["tree"] == "t"
