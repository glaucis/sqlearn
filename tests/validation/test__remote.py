"""Tests of starting a place's runs from here (``validation._remote``).

``gh`` is a stand-in that keeps its calls; the real one is never started. The
types are the repository's own. Every run is one of ``bazel.yml`` a place,
given type names its runner resolves (part 7b's ruling 15), never labels.
"""

import itertools
import json
import re
import subprocess
from pathlib import Path

import pytest

from validation import _command, _places, _remote, _words

REPO = Path(__file__).resolve().parents[2]


def starts(line, options=()):
    """Return the starts and the rows left out of the command `line`."""
    task, *words = line.split()
    kinds = {} if task == "verify" else _command.types(REPO, task)
    read = _words.read(task, words, None if task == "verify" else tuple(kinds))
    return _remote.starts(task, read, options, kinds)


def brief(found):
    """Return each start as its place, tier and types."""
    assert {s.workflow for s in found} <= {"bazel.yml"}
    return [(s.inputs["place"], s.inputs["tier"], s.inputs["types"]) for s in found]


def test_a_type_of_one_place_is_one_run_of_bazel_by_its_name():
    """The runner resolves the name on its own checkout: no label is sent."""
    (start,), left = starts("test linux x64 python")
    assert start.workflow == "bazel.yml"
    assert start.inputs == {
        "place": "linux-x64",
        "tier": "change",
        "types": "test:python",
        "flavor": "dev",
        "wheel": "false",
    }
    assert not any("//" in value for value in start.inputs.values())
    assert left == []


def test_a_system_is_a_run_for_each_of_its_processors():
    """Places run side by side, the types in the task's order."""
    found, _ = starts("test linux engine python")
    assert brief(found) == [
        ("linux-x64", "change", "test:python test:engine"),
        ("linux-arm64", "change", "test:python test:engine"),
    ]


def test_verify_by_change_sends_every_test_and_the_wheel():
    """`//...`, the by-change tier whole, as `verify local` runs it."""
    found, left = starts("verify linux")
    assert brief(found) == [
        ("linux-x64", "change", "//..."),
        ("linux-arm64", "change", "//..."),
    ]
    assert {s.inputs["wheel"] for s in found} == {"true"}
    assert left == []


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_verify_deep_or_sweep_is_the_full_tier(depth):
    """The place's full tier, every row afresh."""
    found, _ = starts(f"verify linux {depth}")
    assert brief(found) == [
        ("linux-x64", "full", "//..."),
        ("linux-arm64", "full", "//..."),
    ]


def test_a_type_at_deep_is_the_places_full_tier():
    """ASSUMPTION (part 7b's ruling 15, read as task 10 built it): a deep
    type runs the place's full tier whole, whose dev row runs every test
    afresh, its own among them."""
    found, _ = starts("test linux x64 python deep")
    assert brief(found) == [("linux-x64", "full", "//...")]


def test_a_row_type_is_the_full_tier():
    """test sanitize is rows of full.sh: the full tier runs them."""
    found, _ = starts("test linux x64 sanitize")
    assert brief(found) == [("linux-x64", "full", "//...")]


def test_everywhere_is_each_place_bazel_has_that_is_not_staged():
    """macOS and Linux's two places (task 11); Windows is staged, outside
    everywhere (ruling 27): each left out, and said."""
    found, left = starts("verify everywhere")
    assert brief(found) == [
        ("macos-arm64", "change", "//..."),
        ("linux-x64", "change", "//..."),
        ("linux-arm64", "change", "//..."),
    ]
    assert [(d.name, d.code) for d in left] == [
        ("windows-x64_verify", 0),
        ("windows-arm64_verify", 0),
    ]
    assert all("left out" in d.said for d in left)


def test_verify_of_a_staged_system_runs_it():
    """By its own name a staged place runs (ruling 27)."""
    found, left = starts("verify windows")
    assert brief(found) == [
        ("windows-x64", "change", "//..."),
        ("windows-arm64", "change", "//..."),
    ]
    assert {s.inputs["wheel"] for s in found} == {"false"}
    assert left == []


def test_a_place_bazel_has_not_is_refused(monkeypatch: pytest.MonkeyPatch):
    """Nothing starts where bazel.yml has no runner."""
    monkeypatch.setattr(_places, "BAZEL", ("linux-x64", "linux-arm64"))
    with pytest.raises(_words.Refused, match=r"bazel\.yml has no place macos-arm64"):
        starts("test macos python")


def test_macos_is_one_of_bazels_places():
    """By its own name (task 11); verify tests its wheel, as Linux's."""
    found, left = starts("test macos python")
    assert brief(found) == [("macos-arm64", "change", "test:python")]
    assert left == []
    (verify,), _ = starts("verify macos")
    assert verify.inputs["wheel"] == "true"


def test_flavor_reaches_the_run():
    """It stands before the task there too, as bazel.yml's input."""
    (start,), _ = starts("test linux x64 engine", ["flavor=debug"])
    assert start.inputs["flavor"] == "debug"


def test_a_flavor_bazel_has_not_is_refused_before_github():
    """GitHub would refuse it at the dispatch (a 422): refused here, with
    bazel.yml's flavours and a Fix."""
    with pytest.raises(_words.Refused) as refused:
        starts("test linux x64 engine", ["flavor=asan"])
    said = str(refused.value)
    assert "flavor=asan" in said
    assert "dev, debug, release, profile" in said
    assert "Fix:" in said


def test_an_option_bazel_takes_not_is_refused():
    """bazel.yml has flavor alone: python= would be lost on the way."""
    with pytest.raises(_words.Refused, match=r"python=3\.13"):
        starts("test linux x64 python", ["python=3.13"])


def test_a_flavor_beside_the_full_tier_is_refused():
    """A full run's rows name their own flavours, as bazel.yml refuses."""
    with pytest.raises(_words.Refused, match="flavor=debug"):
        starts("test linux x64 engine deep", ["flavor=debug"])


def test_a_plain_type_is_left_out_and_said():
    """A recipe that is no Bazel selection has no name the runner resolves."""
    found, left = starts("check linux x64 format lockfile")
    assert brief(found) == [("linux-x64", "change", "check:format")]
    assert [(d.name, d.code) for d in left] == [("linux-x64_check_lockfile", 0)]
    assert "just check local lockfile" in left[0].said


def test_plain_types_alone_are_refused():
    """Nothing would run."""
    with pytest.raises(_words.Refused, match="check lockfile"):
        starts("check linux x64 lockfile")


def test_no_check_runs_on_windows():
    """Part 8a's ruling 9: bazel.yml filters the checks out there."""
    with pytest.raises(_words.Refused, match="no check runs on Windows"):
        starts("check windows x64 format")


def test_a_piece_that_does_not_exist_there_is_refused():
    """The sentence of §9.2, and nothing starts."""
    with pytest.raises(_words.Refused) as refused:
        starts("test linux leaks")
    assert str(refused.value) == "test leaks does not run on Linux: it exists on macOS."


def test_a_piece_that_exists_in_one_place_alone_is_left_out_of_the_others():
    """As a local command does with a type that is not on its system."""
    found, left = starts("test windows python sql")
    assert [s.inputs["types"] for s in found] == ["test:python", "test:python"]
    assert [d.name for d in left] == ["windows-x64_test_sql", "windows-arm64_test_sql"]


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
    """Its tiers name their own flavours."""
    with pytest.raises(_words.Refused, match="flavor=tsan"):
        starts("verify linux", ["flavor=tsan"])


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
            # As gh writes a pattern's artifacts: a folder each.
            for name, rows in self.rows[run].items():
                (folder / name).mkdir()
                path = folder / name / f"{name}.json"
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
    made.rows[1] = {"bazel-linux-x64-tested": [piece("linux-x64 test python")]}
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
    assert "repos/{owner}/{repo}/actions/workflows/bazel.yml/dispatches" in call
    assert "ref=work" in call
    assert "inputs[place]=linux-x64" in call
    assert "inputs[tier]=change" in call
    assert "inputs[types]=test:python" in call
    assert not [word for word in call if "//" in word]


def test_the_table_is_the_runs(repo, gh, capsys):
    """A command ends with the same table wherever it ran (§4)."""
    run(repo, gh)
    out = capsys.readouterr().out
    assert "linux-x64 test python  passed  1.5 s" in out
    (download,) = [c for c in gh.calls if c[:2] == ["run", "download"]]
    assert download[download.index("--pattern") + 1] == "bazel-*-tested"


def test_the_tables_title_is_the_command(repo, gh, capsys):
    """With its types and its depth, as a local one's is."""
    run(repo, gh)
    assert "\njust test linux-x64 python fast\n" in capsys.readouterr().out


def test_a_failed_row_is_the_commands_code(repo, gh, capsys):
    """The first failure's code, as here."""
    gh.conclusion[1] = "failure"
    gh.rows[1] = {
        "bazel-linux-x64-tested": [
            piece("linux-x64 test python"),
            piece("linux-x64 test engine", "failed (exit 7)", 7),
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


def test_a_place_that_was_lost_is_named(repo, gh, capsys):
    """Another's failure does not hide it: each place's table is there, or
    said not to be, with its run's address."""
    gh.conclusion[1] = "failure"
    gh.rows[1] = {"bazel-linux-x64-tested": [piece("linux-x64 by change", "f", 7)]}
    gh.conclusion[2] = "failure"
    words = _words.Words(("linux-x64", "linux-arm64"), (), "fast")
    assert _remote.run("verify", words, (), {}, repo, gh=gh) == 7
    out = capsys.readouterr().out
    assert re.search(
        r"bazel-linux-arm64-tested +no table: the run ended as failure, "
        r"https://x/runs/2",
        out,
    )
    assert "bazel-linux-x64-tested" not in out


def test_each_type_is_a_row_of_the_one_table(repo, gh, capsys):
    """A run's table is its place's, a row a type, as the runner writes it."""
    gh.rows[1] = {
        "bazel-linux-x64-tested": [
            piece("linux-x64 test python"),
            piece("linux-x64 test engine"),
        ]
    }
    words = _words.Words(("linux-x64",), ("engine", "python"), "fast")
    assert run(repo, gh, words) == 0
    out = capsys.readouterr().out
    assert "linux-x64 test python" in out
    assert "linux-x64 test engine" in out


def test_a_failed_run_whose_rows_passed_still_fails(repo, gh, capsys):
    """A step outside the pieces failed, a tool's install or the cache's."""
    gh.conclusion[1] = "failure"
    assert run(repo, gh) == 1
    assert "outside its pieces, https://x/runs/1" in capsys.readouterr().out


def test_a_table_that_cannot_be_read_never_passed(repo, gh, capsys):
    """Rows of another shape are no answer."""
    gh.rows[1] = {"bazel-linux-x64-tested": [{"unknown": 1}]}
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
    said = capsys.readouterr().out
    assert "would start bazel.yml: linux-x64 change test:python dev false" in said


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
