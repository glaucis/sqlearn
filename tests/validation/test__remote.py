"""Tests of starting a place's runs from here (``validation._remote``).

``gh`` is a stand-in that keeps its calls; the real one is never started. The
types are the repository's own.
"""

import itertools
import json
import re
import subprocess
from pathlib import Path

import pytest

from validation import _command, _remote, _words

REPO = Path(__file__).resolve().parents[2]


def starts(line, options=()):
    """Return the starts and the rows left out of the command `line`."""
    task, *words = line.split()
    kinds = {} if task == "verify" else _command.types(REPO, task)
    read = _words.read(task, words, None if task == "verify" else tuple(kinds))
    return _remote.starts(task, read, options, kinds)


def brief(found):
    """Return each start as its workflow and its inputs' values."""
    return [(s.workflow, *s.inputs.values()) for s in found]


def test_a_piece_of_one_place_is_one_run():
    """The words are the inputs, with nothing to translate (§4)."""
    (start,), left = starts("test linux x64 python")
    assert start.workflow == "run.yml"
    assert start.inputs == {
        "place": "linux-x64",
        "task": "test",
        "types": "python",
        "depth": "fast",
        "options": "",
    }
    assert left == []


def test_a_system_is_a_run_for_each_of_its_processors():
    """Places run side by side."""
    found, _ = starts("test linux engine python deep")
    assert brief(found) == [
        ("run.yml", "linux-x64", "test", "python engine", "deep", ""),
        ("run.yml", "linux-arm64", "test", "python engine", "deep", ""),
    ]


def test_the_wheel_has_a_run_of_its_own():
    """Its steps are its own, so the types beside it keep theirs."""
    found, _ = starts("build macos module package")
    assert [(s.workflow, dict(s.inputs)) for s in found] == [
        (
            "run.yml",
            {
                "place": "macos-arm64",
                "task": "build",
                "types": "module",
                "depth": "fast",
                "options": "",
            },
        ),
        ("wheels.yml", {"place": "macos-arm64"}),
    ]


def test_the_wheel_alone_starts_no_other_run():
    """Nothing is beside it."""
    found, _ = starts("build linux x64 package")
    assert brief(found) == [("wheels.yml", "linux-x64")]


def test_verify_everywhere_is_one_run_of_the_places_that_are_ready():
    """Windows is being brought up (#89), and is said to be left out."""
    found, left = starts("verify everywhere deep")
    assert [(s.workflow, dict(s.inputs)) for s in found] == [
        ("verify.yml", {"places": "macos-arm64 linux-x64 linux-arm64", "depth": "deep"})
    ]
    assert [(d.name, d.code) for d in left] == [
        ("windows-x64_verify", 0),
        ("windows-arm64_verify", 0),
    ]
    assert all("left out" in d.said for d in left)


def test_verify_of_a_staged_system_runs_it():
    """By its own name a staged place runs (§3.6)."""
    found, left = starts("verify windows")
    assert found[0].inputs["places"] == "windows-x64 windows-arm64"
    assert left == []


def test_an_option_reaches_the_run():
    """It stands before the task there too."""
    (start,), _ = starts("test linux x64 engine", ["preset=tsan"])
    assert start.inputs["options"] == "preset=tsan"


def test_a_piece_that_does_not_exist_there_is_refused():
    """The sentence of §9.2, and nothing starts."""
    with pytest.raises(_words.Refused) as refused:
        starts("test linux leaks")
    assert str(refused.value) == "test leaks does not run on Linux: it exists on macOS."


def test_a_piece_that_exists_in_one_place_alone_is_left_out_of_the_others():
    """As a local command does with a type that is not on its system."""
    found, left = starts("test everywhere python leaks")
    assert [s.inputs["types"] for s in found] == ["python leaks", "python", "python"]
    assert [d.name for d in left] == [
        "windows-x64_test",
        "windows-arm64_test",
        "linux-x64_test_leaks",
        "linux-arm64_test_leaks",
    ]


@pytest.mark.parametrize(
    "line", ["fmt linux all", "fetch macos all", "clean linux all"]
)
def test_a_task_that_changes_this_machine_is_local_alone(line):
    """A runner's files are thrown away."""
    with pytest.raises(_words.Refused, match=f"{line.split()[0]} is local alone"):
        starts(line)


def test_a_benchmark_never_starts_elsewhere():
    """No benchmark runs unasked (ADR 0072)."""
    kinds = {"buffer": _command.Type("bench", "buffer", "", (), ("linux",), False)}
    with pytest.raises(_words.Refused, match="bench is local alone"):
        _remote.starts(
            "bench", _words.Words(("linux-x64",), ("buffer",), "fast"), (), kinds
        )


def test_verify_takes_no_option_elsewhere():
    """Its machines' own commands have theirs."""
    with pytest.raises(_words.Refused, match="preset=tsan"):
        starts("verify linux", ["preset=tsan"])


def git(root, *args):
    """Run git in `root` with a name of its own, and return what it prints."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *who, *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A committed scratch repository, pushed to a bare one beside it."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.txt").write_text("a\n")
    git(root, "init", "-b", "work")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    git(tmp_path, "init", "--bare", "remote.git")
    git(root, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(root, "push", "-qu", "origin", "work")
    return root


class Gh:
    """A stand-in ``gh``: each run's commit, conclusion and rows, by its id."""

    def __init__(self, root):
        self.calls = []
        self.sha = git(root, "rev-parse", "HEAD")
        self.conclusion = {}
        self.rows = {}
        self.fails = {}
        self.ids = 0

    def __call__(self, args):
        """Answer as gh does."""
        self.calls.append(list(args))
        verb = args[0] if args[0] == "api" else " ".join(args[:2])
        if verb in self.fails:
            error = self.fails[verb]
            if isinstance(error, BaseException):
                raise error
            return subprocess.CompletedProcess(args, 1, "", error)
        out = ""
        if verb == "api":
            self.ids += 1
            # In this version GitHub answers nothing unless it is asked to.
            asked = list(itertools.pairwise(args))
            assert ("--header", "X-GitHub-Api-Version: 2022-11-28") in asked
            if ("--field", "return_run_details=true") in asked:
                out = json.dumps(
                    {
                        "workflow_run_id": self.ids,
                        "html_url": f"https://x/runs/{self.ids}",
                    }
                )
        elif verb == "run view":
            run = int(args[2])
            out = json.dumps(
                {
                    "headSha": self.sha,
                    "status": "completed",
                    "conclusion": self.conclusion.get(run, "success"),
                }
            )
        elif verb == "run download":
            run = int(args[2])
            if run not in self.rows:
                return subprocess.CompletedProcess(args, 1, "", "no artifact matches")
            folder = Path(args[args.index("--dir") + 1])
            for name, rows in self.rows[run].items():
                (folder / f"table-{name}").mkdir()
                path = folder / f"table-{name}" / f"{name}.json"
                path.write_text(json.dumps(rows))
        return subprocess.CompletedProcess(args, 0, out, "")

    def started(self):
        """Return the started runs' ref and inputs."""
        return [c for c in self.calls if c[0] == "api"]


def piece(name, said="passed", code=0):
    """Return one row of a run's table."""
    return {"name": name, "said": said, "code": code, "seconds": 1.5}


@pytest.fixture
def gh(repo):
    """A stand-in whose first run passes with one row."""
    made = Gh(repo)
    made.rows[1] = {"linux-x64-test-python": [piece("linux-x64_test_python")]}
    return made


WORDS = _words.Words(("linux-x64",), ("python",), "fast")


def run(repo, gh, words=WORDS, *, dry=False):
    """Run ``test`` at `words` with the stand-in."""
    kinds = _command.types(REPO, "test")
    return _remote.run("test", words, (), kinds, repo, dry=dry, gh=gh)


def test_a_run_is_started_on_the_branch_with_its_inputs(repo, gh):
    """By GitHub's own call, which answers with the run's id."""
    assert run(repo, gh) == 0
    (call,) = gh.started()
    assert "repos/{owner}/{repo}/actions/workflows/run.yml/dispatches" in call
    assert "ref=work" in call
    assert "inputs[place]=linux-x64" in call
    assert "inputs[types]=python" in call


def test_the_table_is_the_runs(repo, gh, capsys):
    """A command ends with the same table wherever it ran (§4)."""
    run(repo, gh)
    out = capsys.readouterr().out
    assert "linux-x64_test_python  passed  1.5 s" in out


def test_the_tables_title_is_the_command(repo, gh, capsys):
    """With its types and its depth, as a local one's is."""
    run(repo, gh)
    assert "\njust test linux-x64 python fast\n" in capsys.readouterr().out


def test_a_failed_row_is_the_commands_code(repo, gh, capsys):
    """The first failure's code, as here."""
    gh.conclusion[1] = "failure"
    gh.rows[1] = {
        "linux-x64-test-python": [
            piece("linux-x64_test_python"),
            piece("linux-x64_test_engine", "failed (exit 7)", 7),
        ]
    }
    assert run(repo, gh) == 7
    assert "failed (exit 7)" in capsys.readouterr().out


def test_every_address_is_printed_before_the_wait(repo, gh, capsys):
    """Control-C while waiting leaves the runs going, so they are said, and
    how each is cancelled."""
    gh.fails["run watch"] = KeyboardInterrupt()
    words = _words.Words(("linux-x64", "linux-arm64"), ("python",), "fast")
    assert run(repo, gh, words) == _command.STOPPED
    out = capsys.readouterr().out
    assert "https://x/runs/1" in out
    assert "https://x/runs/2" in out
    assert "gh run cancel 1" in out
    assert "gh run cancel 2" in out


def test_a_run_of_another_commit_fails_and_says_so(repo, gh, capsys):
    """The branch moved between the check and the start."""
    gh.sha = "0" * 40
    assert run(repo, gh) == 1
    assert "ran 0000000, not this checkout's" in capsys.readouterr().out


@pytest.mark.parametrize("conclusion", ["cancelled", "failure", "success", "timed_out"])
def test_a_run_with_no_table_never_passed(repo, gh, capsys, conclusion):
    """Cancelled, or its runner was lost: a failure, with its address."""
    del gh.rows[1]
    gh.conclusion[1] = conclusion
    assert run(repo, gh) == 1
    out = capsys.readouterr().out
    assert f"no table: the run ended as {conclusion}, https://x/runs/1" in out


def test_a_machine_that_was_lost_is_named(repo, gh, capsys):
    """Another's failure does not hide it: each table a run should write is
    there, or said not to be, with the address."""
    gh.conclusion[1] = "failure"
    gh.rows[1] = {
        "macos-arm64-verify-proof": [piece("macos-arm64_test_python", "failed", 7)],
        "macos-arm64-verify-slow": [piece("macos-arm64_test_fuzz")],
    }
    words = _words.Words(("macos-arm64", "linux-x64"), (), "fast")
    assert _remote.run("verify", words, (), {}, repo, gh=gh) == 7
    out = capsys.readouterr().out
    for name in (
        "linux-x64-verify-proof",
        "macos-arm64-build-package",
        "linux-x64-build-package",
    ):
        assert re.search(
            rf"{name} +no table: the run ended as failure, https://x/runs/1", out
        )
    assert "macos-arm64-verify-proof" not in out


def test_the_tables_of_several_types_are_one(repo, gh):
    """A run's table is named by its words, as the runner names it."""
    gh.rows[1] = {"linux-x64-test-engine+python": [piece("linux-x64_test_python")]}
    words = _words.Words(("linux-x64",), ("engine", "python"), "fast")
    assert run(repo, gh, words) == 0


def test_a_failed_run_whose_rows_passed_still_fails(repo, gh, capsys):
    """A step outside the pieces failed, a tool's install or the cache's."""
    gh.conclusion[1] = "failure"
    assert run(repo, gh) == 1
    assert "outside its pieces, https://x/runs/1" in capsys.readouterr().out


def test_a_table_that_cannot_be_read_never_passed(repo, gh, capsys):
    """Rows of another shape are no answer."""
    gh.rows[1] = {"linux-x64-test-python": [{"unknown": 1}]}
    assert run(repo, gh) == 1
    assert "no table" in capsys.readouterr().out


@pytest.mark.parametrize(
    "why", ["not logged into any GitHub hosts", "error connecting to api.github.com"]
)
def test_a_run_that_cannot_start_is_said(repo, gh, capsys, why):
    """One sentence with a Fix."""
    gh.fails["api"] = why
    assert run(repo, gh) == 2
    err = capsys.readouterr().err
    assert why in err
    assert "Fix: gh auth status" in err


def test_no_gh_is_said(repo, gh, capsys):
    """The program is not there at all."""
    gh.fails["api"] = FileNotFoundError("gh")
    assert run(repo, gh) == 2
    assert "Fix: brew install gh" in capsys.readouterr().err


def test_a_start_that_fails_after_another_names_the_one_going(repo, gh, capsys):
    """Nothing half started is left unsaid."""
    real = gh.__call__

    def second_fails(args):
        if args[0] == "api" and gh.ids == 1:
            return subprocess.CompletedProcess(args, 1, "", "boom")
        return real(args)

    words = _words.Words(("linux-x64", "linux-arm64"), ("python",), "fast")
    assert run(repo, second_fails, words) == 2
    said = capsys.readouterr()
    assert "gh run cancel 1" in said.out + said.err
    assert "boom" in said.err


def test_a_wait_the_network_ends_names_the_run(repo, gh, capsys):
    """The run goes on at GitHub; it is not known to have passed."""
    gh.fails["run view"] = "error connecting to api.github.com"
    assert run(repo, gh) == 1
    assert "not known: " in capsys.readouterr().out


def test_a_wait_that_ends_early_is_taken_up_again(repo, gh):
    """A run lasts an hour, and the network does not always."""
    real = gh.__call__
    looks = []

    def blinks(args):
        done = real(args)
        if args[:2] == ["run", "view"] and not looks:
            looks.append(args)
            running = {"headSha": gh.sha, "status": "in_progress", "conclusion": ""}
            done = subprocess.CompletedProcess(args, 0, json.dumps(running), "")
        return done

    assert run(repo, blinks) == 0
    assert len([c for c in gh.calls if c[:2] == ["run", "watch"]]) == 2


def test_dry_starts_nothing(repo, gh, capsys):
    """It says what it would start."""
    assert run(repo, gh, dry=True) == 0
    assert gh.calls == []
    assert "would start run.yml: linux-x64 test python fast" in capsys.readouterr().out


@pytest.mark.parametrize("state", ["untracked", "unpushed", "no upstream"])
def test_work_that_is_not_pushed_is_refused(repo, gh, capsys, state):
    """A runner runs what is pushed (the justfile spec, §5.7)."""
    if state == "no upstream":
        git(repo, "checkout", "-qb", "other")
    else:
        (repo / "b.txt").write_text("b\n")
    if state == "unpushed":
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "more")
    assert run(repo, gh) == 2
    assert "not pushed" in capsys.readouterr().err
    assert gh.calls == []


def test_a_detached_head_is_refused(repo, gh, capsys):
    """GitHub starts a run on a branch or a tag."""
    git(repo, "checkout", "-q", "--detach")
    assert run(repo, gh) == 2
    assert "Fix: git switch" in capsys.readouterr().err
    assert gh.calls == []


def test_the_branch_is_the_one_origin_has(repo, gh):
    """The local name may be another."""
    git(repo, "branch", "-m", "mine")
    assert run(repo, gh) == 0
    assert "ref=work" in gh.started()[0]
