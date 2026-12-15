"""The GitHub workflows: each step a `just` recipe, each action pinned to a
commit, the release's checks, the machine's check, and bazel.yml's steps."""

import json
import os
import platform
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests import _justfile
from validation import _places

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
ACTIONS = REPO / ".github" / "actions"


def _load(path: Path) -> dict[str, Any]:
    """The YAML file at `path`."""
    return yaml.safe_load(path.read_text())


def _on(workflow: dict[str, Any]) -> dict[str, Any]:
    """A workflow's triggers: YAML 1.1 reads the key `on` as True."""
    return workflow.get("on", workflow.get(True)) or {}


def _steps(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Every step of a workflow's jobs, or of a composite action."""
    if "runs" in document:
        return document["runs"]["steps"]
    return [step for job in document["jobs"].values() for step in job.get("steps", [])]


def _documents() -> list[tuple[Path, dict[str, Any]]]:
    """Each workflow and each composite action."""
    paths = [*sorted(WORKFLOWS.glob("*.yml")), *sorted(ACTIONS.glob("*/action.yml"))]
    return [(path, _load(path)) for path in paths]


def test_every_action_is_read_by_the_checks(tmp_path, monkeypatch):
    """A new action's `uses:` and `run:` lines are checked as the others':
    the checks read every `.github/actions/*/action.yml`, none named by hand."""
    third = tmp_path / "actions" / "third" / "action.yml"
    third.parent.mkdir(parents=True)
    third.write_text("runs:\n  using: composite\n  steps: []\n")
    monkeypatch.setattr(sys.modules[__name__], "ACTIONS", tmp_path / "actions")
    assert third in [path for path, _ in _documents()]


def test_every_action_is_pinned_to_a_commit():
    """A tag can be moved; a commit cannot. Each `uses:` names a full SHA."""
    unpinned = [
        (path.name, step["uses"])
        for path, document in _documents()
        for step in _steps(document)
        if "uses" in step
        and not step["uses"].startswith("./")
        and not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", step["uses"])
    ]
    assert unpinned == []


def test_every_run_step_is_one_line():
    """A step longer than one line is a `just` recipe, which runs here too."""
    long = [
        (path.name, step.get("name", step["run"][:40]))
        for path, document in _documents()
        for step in _steps(document)
        if "run" in step and "\n" in step["run"].strip()
    ]
    assert long == []


def _release_tag(tag: str) -> subprocess.CompletedProcess[str]:
    """`just release check-tag <tag>`."""
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "release", "check-tag", tag],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("tag", ["v1.0.0", "v1.2.0", "v10.11.0"])
def test_a_major_or_minor_tag_is_a_release(tag):
    """A release is a major or minor version tag (spec §3.4)."""
    assert _release_tag(tag).returncode == 0


@pytest.mark.parametrize("tag", ["v1.0.1", "1.0.0", "v1.0.0-rc1", "v1.0", ""])
def test_any_other_tag_is_refused(tag):
    """A patch, a missing v, a suffix: no release tier runs for it."""
    done = _release_tag(tag)
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr


def _release_version(tmp_path: Path, prints: str) -> subprocess.CompletedProcess[str]:
    """`just release version` with a `uv` that records its arguments and
    prints `prints`, as setuptools-scm would."""
    tools = tmp_path / "bin"
    tools.mkdir()
    uv = tools / "uv"
    uv.write_text(
        f"#!/bin/sh\necho \"$@\" > \"{tmp_path}/args\"\nprintf '%s\\n' '{prints}'\n"
    )
    uv.chmod(0o755)
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "release", "version"],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPO,
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
    )


@pytest.mark.parametrize(
    "version", ["1.2.0", "0.1.dev1592+g0a9ea3a45", "0.0.0.dev0", "2.0.0rc1"]
)
def test_the_release_version_is_setuptools_scms_of_the_build_group(tmp_path, version):
    """What .venv's build group's setuptools-scm prints, a version by PEP
    440, is printed alone: bazel.yml stamps the wheel with it."""
    done = _release_version(tmp_path, version)
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{version}\n"
    args = (tmp_path / "args").read_text().split()
    assert args == [
        "run",
        "--locked",
        "--only-group",
        "build",
        "python",
        "-m",
        "setuptools_scm",
    ]


@pytest.mark.parametrize(
    "prints", ["", "1.2.0 --//x", "v1.2.0", "warning: no tag", "1.2.0\ncommon --x"]
)
def test_a_release_version_that_is_no_version_is_refused(tmp_path, prints):
    """A stray line never reaches Bazel's flag."""
    done = _release_version(tmp_path, prints)
    assert done.returncode != 0
    assert "not a version by PEP 440" in done.stdout
    assert "Fix:" in done.stdout


def test_every_pytest_run_reports_its_skips():
    """A test skipped for want of a platform's reference build is listed in the
    run's summary beside the failures, never a silent green (spec §3.5)."""
    pytest_options = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"][
        "pytest"
    ]["ini_options"]
    assert "-rfEs" in pytest_options["addopts"]


def test_no_job_keeps_uvs_download_cache():
    """Restoring uv's cache took about what the downloads take (run 11), so
    every `setup-uv` step, in a workflow or an action, turns it off."""
    found = 0
    for path, document in _documents():
        for step in _steps(document):
            if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                found += 1
                assert step.get("with", {}).get("enable-cache") is False, path
    assert found >= 2


def test_a_tag_cannot_run_its_own_code():
    """The tag reaches the recipe's shell as an argument, never as its text."""
    # Run as code, it would print 42 marked; as text it reads $((6*7)).
    done = _release_tag("v1.0.0' ]] || echo $((6*7))-RAN; [[ 'v1.0.0")
    assert done.returncode != 0
    assert "42-RAN" not in done.stdout + done.stderr


def _git(repo: Path, *args: str) -> str:
    """Run git in `repo`; its output, stripped."""
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _tagged_repo(tmp_path: Path) -> Path:
    """A repository whose one commit is tagged v1.0.0."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "c",
    )
    _git(repo, "tag", "v1.0.0")
    return repo


def _release_assets(
    repo: Path, tag: str, assets: Path
) -> subprocess.CompletedProcess[str]:
    """`just release check-assets <tag> <assets>`, run in `repo`."""
    return subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "--working-directory",
            str(repo),
            "release",
            "check-assets",
            tag,
            str(assets),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _assets(tmp_path: Path, *names: str) -> Path:
    """A folder holding an empty file of each name."""
    folder = tmp_path / "assets"
    folder.mkdir()
    for name in names:
        (folder / name).write_text("")
    return folder


WHEEL_100 = "sqlearn-1.0.0-cp312-abi3-macosx_27_0_arm64.whl"


def test_a_release_attaches_the_wheels_of_its_tags_commit(tmp_path):
    """Run on the tag's own commit, with wheels of the tag's version: passes."""
    repo = _tagged_repo(tmp_path)
    assert _release_assets(repo, "v1.0.0", _assets(tmp_path, WHEEL_100)).returncode == 0


def test_a_release_run_on_another_commit_is_refused(tmp_path):
    """The workflow built some branch, not the tag: its wheels are not the
    release's."""
    repo = _tagged_repo(tmp_path)
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "d",
    )
    done = _release_assets(repo, "v1.0.0", _assets(tmp_path, WHEEL_100))
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr


@pytest.mark.parametrize(
    "names",
    [
        ("sqlearn-1.0.1.dev3+gabc-cp312-abi3-macosx_27_0_arm64.whl",),
        (WHEEL_100, "sqlearn-1.0.0.dev1-cp312-abi3-manylinux_2_28_x86_64.whl"),
        (),
    ],
)
def test_a_release_without_its_versions_wheels_is_refused(tmp_path, names):
    """Every wheel is the tag's version, and there is at least one."""
    repo = _tagged_repo(tmp_path)
    done = _release_assets(repo, "v1.0.0", _assets(tmp_path, *names))
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr


RUNNERS = {
    ("Darwin", "arm64"): ("macOS", "ARM64"),
    ("Linux", "x86_64"): ("Linux", "X64"),
    ("Linux", "aarch64"): ("Linux", "ARM64"),
}
"""GitHub's names (`runner.os`, `runner.arch`) for the machines the release
tier runs on, by what `uname` says on each."""


def _check_platform(
    os_name: str,
    arch: str,
    tools: Path | None = None,
    windows: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """`just runner check <os> <arch>`, with `tools` first on PATH and
    `windows`' processor variables set (the rest of Windows' removed)."""
    env = dict(os.environ)
    for name in ("PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432"):
        env.pop(name, None)
    env.update(windows or {})
    if tools is not None:
        env["PATH"] = f"{tools}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "runner",
            "check",
            os_name,
            arch,
        ],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def _machine(tmp_path: Path, system: str, processor: str, translated: str) -> Path:
    """A directory whose `uname` and `sysctl` describe another machine: the
    system, the processor, and `sysctl.proc_translated`'s answer."""
    tools = tmp_path / "bin"
    tools.mkdir()
    uname = tools / "uname"
    uname.write_text(
        f'#!/bin/sh\ncase "$1" in -s) echo {system};; -m) echo {processor};; esac\n'
    )
    sysctl = tools / "sysctl"
    sysctl.write_text(f"#!/bin/sh\necho {translated}\n")
    for tool in (uname, sysctl):
        tool.chmod(0o755)
    return tools


def test_this_machine_is_the_runner_its_names_say():
    """On a machine the workflows run on, the check passes for its own
    names."""
    names = RUNNERS.get((platform.system(), platform.machine()))
    if names is None:
        pytest.skip("not a machine the workflows run on")
    done = _check_platform(*names)
    assert done.returncode == 0, done.stdout + done.stderr


def test_another_processor_under_a_runners_name_is_refused(tmp_path):
    """A job asked for macOS on arm64 and got another machine: it stops
    before anything builds, naming both."""
    done = _check_platform("macOS", "ARM64", _machine(tmp_path, "Linux", "x86_64", "0"))
    assert done.returncode != 0
    text = " ".join((done.stdout + done.stderr).split())
    assert "This machine is Linux x86_64" in text
    assert "the macOS ARM64 runner is Darwin arm64" in text
    assert "Fix:" in text


def test_linux_on_arm64_is_named_aarch64(tmp_path):
    """GitHub's ARM64 is `arm64` on macOS and `aarch64` on Linux."""
    linux = _machine(tmp_path, "Linux", "aarch64", "0")
    assert _check_platform("Linux", "ARM64", linux).returncode == 0
    assert _check_platform("Linux", "X64", linux).returncode != 0


def test_a_translated_process_is_refused(tmp_path):
    """Rosetta runs an x86_64 process on Apple silicon: the names match and
    the build would still not be the processor's own."""
    done = _check_platform("macOS", "X64", _machine(tmp_path, "Darwin", "x86_64", "1"))
    assert done.returncode != 0
    text = " ".join((done.stdout + done.stderr).split())
    assert "translated" in text
    assert "Fix:" in text


def test_an_untranslated_process_of_the_same_names_passes(tmp_path):
    """The same names with no translation pass: the refusal above is the
    translation's."""
    native = _machine(tmp_path, "Darwin", "x86_64", "0")
    assert _check_platform("macOS", "X64", native).returncode == 0


def _windows(tmp_path: Path, machine: str) -> Path:
    """A Windows runner whose bash is Git's x64 build (`uname` says MINGW64
    and x86_64 on either processor) and whose registry names the machine's
    processor `machine`, as `reg query` prints it."""
    tools = _machine(tmp_path, "MINGW64_NT-10.0-26100", "x86_64", "0")
    reg = tools / "reg"
    reg.write_text(
        "#!/bin/sh\n"
        "printf '\\r\\nHKEY_LOCAL_MACHINE\\\\SYSTEM\\r\\n'\n"
        f"printf '    PROCESSOR_ARCHITECTURE    REG_SZ    {machine}\\r\\n\\r\\n'\n"
    )
    reg.chmod(0o755)
    return tools


def test_windows_x64_is_read_from_the_registry(tmp_path):
    """Git's bash on Windows says MINGW64 to `uname -s`; the machine's
    processor is the registry's PROCESSOR_ARCHITECTURE, AMD64 for GitHub's
    X64."""
    done = _check_platform(
        "Windows",
        "X64",
        _windows(tmp_path, "AMD64"),
        {"PROCESSOR_ARCHITECTURE": "AMD64"},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "runner check: Windows AMD64, the Windows X64 runner" in done.stdout


def test_windows_arm64_is_the_machines_not_its_emulated_bash(tmp_path):
    """On GitHub's arm64 runner Git's bash is an x64 program Windows
    emulates: it sees AMD64 in its own environment, and the registry says
    the machine is ARM64. The check passes for ARM64, says the shell is
    emulated, and refuses X64."""
    tools = _windows(tmp_path, "ARM64")
    emulated = {"PROCESSOR_ARCHITECTURE": "AMD64"}
    done = _check_platform("Windows", "ARM64", tools, emulated)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "the shell runs emulated, as AMD64" in done.stdout
    assert _check_platform("Windows", "X64", tools, emulated).returncode != 0


def test_a_windows_machine_of_another_processor_is_refused(tmp_path):
    """The registry names an x64 machine under GitHub's ARM64 runner: the job
    stops before it builds, naming both."""
    done = _check_platform(
        "Windows",
        "ARM64",
        _windows(tmp_path, "AMD64"),
        {"PROCESSOR_ARCHITECTURE": "AMD64"},
    )
    assert done.returncode != 0
    text = " ".join((done.stdout + done.stderr).split())
    assert "This machine is Windows AMD64" in text
    assert "the Windows ARM64 runner is Windows ARM64" in text
    assert "Fix:" in text


def test_a_runner_the_check_does_not_know_is_refused():
    """A system with no row here is refused, not passed unchecked."""
    done = _check_platform("Plan9", "X64")
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr


def test_a_runs_artifacts_are_kept_seven_days():
    """A release's wheels live on the GitHub Release; a run's own are read
    within days or never (spec §4.2)."""
    uploads = [
        step
        for path, document in _documents()
        for step in _steps(document)
        if step.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert uploads
    assert [step["with"].get("retention-days") for step in uploads] == [7] * len(
        uploads
    )


def _bazel() -> dict[str, Any]:
    """bazel.yml, the one workflow that builds and tests."""
    return _load(WORKFLOWS / "bazel.yml")


def test_bazel_cleans_unless_told_not_to():
    """Its input `clean`, true unless a caller says otherwise, in both
    triggers, decides whether its last job cleans the caches: `just <task>
    <where>` cleans as before, and a caller of every place cleans once."""
    bazel = _bazel()
    for trigger in ("workflow_dispatch", "workflow_call"):
        clean = _on(bazel)[trigger]["inputs"]["clean"]
        assert clean["type"] == "boolean", trigger
        assert clean["default"] is True, trigger
        assert clean["required"] is False, trigger
    job = bazel["jobs"]["clean"]
    assert job["uses"] == "./.github/workflows/clean.yml"
    assert job["if"] == "always() && inputs.clean"


def _needed(jobs: dict[str, Any], name: str) -> set[str]:
    """Every job the job `name` waits on, itself or through another."""
    needs = jobs[name].get("needs", [])
    direct: set[str] = {needs} if isinstance(needs, str) else {str(n) for n in needs}
    found = set(direct)
    for job in direct:
        found |= _needed(jobs, job)
    return found


def test_a_caller_cleans_once_after_every_place():
    """A workflow that calls bazel.yml (once a place) tells every call not to
    clean, and cleans once itself after all of them, however they ended: five
    cleanings never race over one list of caches."""
    callers = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        jobs = _load(path)["jobs"]
        calls = [
            name
            for name, job in jobs.items()
            if job.get("uses") == "./.github/workflows/bazel.yml"
        ]
        if not calls:
            continue
        callers += 1
        for name in calls:
            assert jobs[name]["with"].get("clean") is False, f"{path.name}: {name}"
        cleans = [
            name
            for name, job in jobs.items()
            if job.get("uses") == "./.github/workflows/clean.yml"
        ]
        assert len(cleans) == 1, path.name
        assert set(calls) <= _needed(jobs, cleans[0]), path.name
        assert jobs[cleans[0]]["if"] == "always()", path.name
    assert callers >= 1


def _push() -> dict[str, Any]:
    """push.yml, which runs bazel.yml on every place at each push."""
    return _load(WORKFLOWS / "push.yml")


def test_push_runs_on_branches_alone():
    """Every branch's push starts it, never a tag's, and nothing else does:
    a tag is a release's, started by hand."""
    assert _on(_push()) == {"push": {"branches": ["**"]}}


def test_push_runs_every_place_by_change():
    """bazel.yml once a place of validation/_places.py's BAZEL, all at once,
    one place's failure stopping none of the others: the by-change tier of
    `//...`, no wheel, and no cleaning of its own (push.yml cleans once)."""
    jobs = _push()["jobs"]
    called = jobs["bazel"]
    assert called["uses"] == "./.github/workflows/bazel.yml"
    assert called["strategy"] == {
        "fail-fast": False,
        "matrix": {"place": list(_places.BAZEL)},
    }
    assert called["with"] == {
        "place": "${{ matrix.place }}",
        "tier": "change",
        "types": "//...",
        "wheel": False,
        "clean": False,
    }
    assert "continue-on-error" not in called
    assert list(jobs) == ["bazel", "clean"]


def test_a_newer_push_cancels_a_branch_run_not_main():
    """One run a ref: a newer push to a branch cancels its older run; on
    `main` each push is run to its end, as checks.yml does."""
    assert _push()["concurrency"] == {
        "group": "push-${{ github.ref }}",
        "cancel-in-progress": "${{ github.ref != 'refs/heads/main' }}",
    }


def test_push_asks_only_what_its_calls_need():
    """Read the repository by default; the calls of bazel.yml and the
    cleaning are granted what they declare, `actions: write` among it
    (GitHub reads a called workflow's permissions before it runs, a
    skipped cleaning's too), and nothing more."""
    push = _push()
    assert push["permissions"] == {"contents": "read"}
    rights = {"contents": "read", "actions": "write"}
    assert push["jobs"]["bazel"]["permissions"] == rights
    assert push["jobs"]["clean"]["permissions"] == rights
    assert push["jobs"]["clean"]["needs"] == "bazel"


def _weekly() -> dict[str, Any]:
    """weekly.yml, the vulnerabilities and the full tier each Monday."""
    return _load(WORKFLOWS / "weekly.yml")


def test_weekly_runs_the_full_tier_on_every_place_warm():
    """bazel.yml once a place of validation/_places.py's BAZEL, all at once,
    one place's failure stopping none of the others: the full tier, warm
    (restored and saved as a by-change run is), with no cleaning of its own;
    the vulnerabilities job stays beside it."""
    jobs = _weekly()["jobs"]
    called = jobs["bazel"]
    assert called["uses"] == "./.github/workflows/bazel.yml"
    assert called["strategy"] == {
        "fail-fast": False,
        "matrix": {"place": list(_places.BAZEL)},
    }
    assert called["with"]["place"] == "${{ matrix.place }}"
    assert called["with"]["tier"] == "full"
    assert called["with"].get("cold", False) is False
    assert called["with"]["clean"] is False
    assert "continue-on-error" not in called
    assert list(jobs) == ["vulnerabilities", "bazel", "clean"]


def test_weekly_builds_and_tries_the_wheel():
    """macOS and Linux build the wheel, copy it out, show it to auditwheel
    and try it in the manylinux image in tier full (bazel.yml reads `wheel`
    as false on Windows): none of those steps excludes the full tier."""
    assert _weekly()["jobs"]["bazel"]["with"]["wheel"] is True
    steps = {step.get("name"): step for step in _bazel()["jobs"]["bazel"]["steps"]}
    for name in (
        "The wheel and the module's map, copied out",
        "The wheel shown by auditwheel and tried in the manylinux image",
    ):
        condition = steps[name]["if"]
        assert "env.WHEEL == 'true'" in condition, name
        assert "tier" not in condition, name
    assert "WHEEL" in _bazel()["jobs"]["bazel"]["env"]


def test_weekly_cleans_once():
    """One cleaning after every place, however each ended; the calls and the
    cleaning are granted what they declare, `actions: write` among it, and
    the workflow reads the repository by default."""
    weekly = _weekly()
    assert weekly["permissions"] == {"contents": "read"}
    rights = {"contents": "read", "actions": "write"}
    jobs = weekly["jobs"]
    assert jobs["bazel"]["permissions"] == rights
    assert jobs["clean"] == {
        "needs": "bazel",
        "if": "always()",
        "permissions": rights,
        "uses": "./.github/workflows/clean.yml",
    }


def test_bazel_runs_on_the_places_tables_runners():
    """Its job takes the runners validation/_places.py names."""
    text = _bazel()["jobs"]["bazel"]["runs-on"]
    found = re.fullmatch(
        r"\$\{\{ fromJSON\('(.*)'\)\[inputs\.place\] \|\| 'ubuntu-24.04' \}\}",
        text,
    )
    assert found
    assert yaml.safe_load(found[1]) == {
        place: _places.PLACES[place].runner for place in _places.BAZEL
    }
    assert _places.BAZEL == (
        "macos-arm64",
        "linux-x64",
        "linux-arm64",
        "windows-x64",
        "windows-arm64",
    )


LINUX_ALONE = ("sysctl", "find /tmp", "-printf", "_manylinux")
"""What only a Linux runner has: AppArmor's setting, GNU find's -printf over
/tmp, auditwheel and the manylinux image."""


def test_bazels_linux_steps_are_linuxs_alone():
    """On a Windows runner (part 8) no step reaches for what Linux alone has."""
    steps = _bazel()["jobs"]["bazel"]["steps"]
    linux = [s for s in steps if any(w in s.get("run", "") for w in LINUX_ALONE)]
    assert len(linux) == 3
    for step in linux:
        assert "runner.os == 'Linux'" in step.get("if", ""), step.get("name")


def test_bazel_on_windows_has_gits_bash_its_home_bazelrc_and_bazel():
    """Before Bazel first starts there: BAZEL_SH is Git for Windows' bash,
    the runner's home .bazelrc the repository's file, Bazel is fetched, and
    the workspace's .bazelrc.cache is written, as the wrapper Windows lacks
    writes it elsewhere, after the cache root is named (so Windows keeps its
    disk and repository caches); then its own answers are given to the
    probe."""
    steps = _bazel()["jobs"]["bazel"]["steps"]
    names = [step.get("name") for step in steps]
    setup = _bazel_step("Bazel on Windows, its shell and its output root")
    assert setup["if"] == "runner.os == 'Windows'"
    assert "BAZEL_SH=C:\\Program Files\\Git\\bin\\bash.exe" in setup["run"]
    assert "cat engine/bazel/windows_runner.bazelrc >" in setup["run"]
    assert 'bash tools/fetch.sh && bash tools/bazel_cache_rc.sh "$PWD"' in setup["run"]
    assert setup["run"].endswith('bash tools/bazel_cache_rc.sh "$PWD"')
    where = _bazel_step("Where Bazel keeps its files on Windows")
    assert where["if"] == "runner.os == 'Windows'"
    for name in ("SQ_OUTPUT_BASE", "SQ_REPOSITORY_CACHE"):
        assert f"{name}=" in where["run"]
    first = min(
        i for i, step in enumerate(steps) if "tools/bin/bazel" in step.get("run", "")
    )
    assert names.index("Bazel on Windows, its shell and its output root") < first
    assert names.index(CACHE_ROOT) < names.index(
        "Bazel on Windows, its shell and its output root"
    )
    startup = (REPO / "engine/bazel/windows_runner.bazelrc").read_text()
    assert "startup --output_user_root=C:/sqb\n" in startup
    assert "startup --windows_enable_symlinks\n" in startup
    assert "build:windows --enable_runfiles\n" in (REPO / ".bazelrc").read_text()


def test_bazel_on_windows_analyses_everything_first_and_fails_on_an_error():
    """The analysis of //... with --keep_going names every package with no
    Windows answer, before the tests' build, and fails the run: every target
    of //... has its Windows answer, so a select left with none is seen,
    even one no test reaches (a --build_tests_only build passes it over)."""
    steps = _bazel()["jobs"]["bazel"]["steps"]
    names = [step.get("name") for step in steps]
    analysis = _bazel_step("What Bazel cannot analyse on Windows")
    assert analysis["if"] == "runner.os == 'Windows'"
    assert (
        "tools/bin/bazel build --nobuild --keep_going --config=ci "
        '--config="$FLAVOR" //...'
    ) in analysis["run"]
    assert analysis["run"].rstrip().endswith('exit "$s"')
    assert names.index("What Bazel cannot analyse on Windows") < names.index(
        "The tests' targets, built"
    )
    for name in (
        "What Bazel cannot analyse on Windows",
        "The tests' targets, built",
        "The tests",
    ):
        assert "continue-on-error" not in _bazel_step(name)


def test_bazel_builds_and_tests_the_chosen_targets_alone():
    """The tests' build and the tests read the one file of targets the step
    before wrote, //... or the named types' labels; an explicit label this
    place cannot build is skipped, as //... skips it, not an error."""
    for name in ("The tests' targets, built", "The tests"):
        run = _bazel_step(name)["run"]
        assert run.count('--target_pattern_file="$RUNNER_TEMP/targets.txt"') == 1
        assert "--skip_incompatible_explicit_targets" in run, name
        assert "patterns" not in run, name
    names = [step.get("name") for step in _bazel()["jobs"]["bazel"]["steps"]]
    assert names.index("The tests' targets, chosen") < names.index(
        "The tests' targets, built"
    )


def test_bazels_every_test_is_one_pattern(tmp_path):
    """//..., verify's, is written as it is: nothing is asked of the
    query."""
    _fake_just(tmp_path / "bin", "", 1)
    found, _ = _run_bazel_step("The tests' targets, chosen", tmp_path, TYPES="//...")
    assert found == 0
    assert (tmp_path / "targets.txt").read_text() == "//...\n"
    assert not (tmp_path / "bin" / "args").exists()


@pytest.mark.parametrize("code", [0, 1])
def test_bazels_named_types_are_resolved_on_the_runner(tmp_path, code):
    """The type names reach `just runner bazel select` one word each, read
    from the step's own environment, never through $GITHUB_ENV, where a
    newline in the input could set another variable; its failure (a type
    that names no test) is the step's."""
    step = _bazel_step("The tests' targets, chosen")
    assert step["env"]["TYPES"] == "${{ inputs.types }}"
    assert step["if"] == "inputs.tier != 'full'"
    _fake_just(tmp_path / "bin", "", code)
    found, _ = _run_bazel_step(
        "The tests' targets, chosen", tmp_path, TYPES="test:python check:format"
    )
    assert found == code
    assert (tmp_path / "bin" / "args").read_text() == (
        f"runner bazel select {tmp_path}/targets.txt test:python check:format\n"
    )


def test_bazel_is_started_by_hand_alone():
    """By hand or by `just`, or called by a workflow started so: no bot or
    schedule moves what it reads (ADR 0086)."""
    assert list(_on(_bazel())) == ["workflow_dispatch", "workflow_call"]


def _bazel_step(name: str) -> dict[str, Any]:
    """The step of bazel.yml's job `bazel` that `name` names or uses."""
    (found,) = [
        step
        for step in _bazel()["jobs"]["bazel"]["steps"]
        if step.get("name") == name or step.get("uses", "").startswith(name)
    ]
    return found


def test_bazels_caches_are_saved_as_they_are_restored():
    """The same paths and key, so the next run's prefix finds the entry."""
    restore = _bazel_step("actions/cache/restore@")["with"]
    save = _bazel_step("actions/cache/save@")["with"]
    assert restore["path"] == save["path"]
    assert restore["path"].splitlines() == _stores_under_the_root()
    key = "bazel-${{ inputs.place }}-${{ github.run_id }}-${{ github.run_attempt }}"
    assert restore["key"] == save["key"] == key
    assert restore["restore-keys"].strip() == "bazel-${{ inputs.place }}-"


CACHE_ROOT = "The cache root, SQ_CACHE"
"""The step that names the cache root for every later step of its job."""

STORES = ("bazel-disk", "bazel-repo/content_addressable")
"""The Actions cache entry's two stores in the cache root: Bazel's disk
cache and its downloads (never the unpacked ``contents/``)."""


def _stores_under_the_root() -> list[str]:
    """The Actions cache's paths, each under the job's ``SQ_CACHE``."""
    return [f"${{{{ env.SQ_CACHE }}}}/{store}" for store in STORES]


def _starts_bazel(step: dict[str, Any]) -> bool:
    """Whether `step` may start Bazel or `just`, or reads a store: the
    prepare action runs `just`, which reads ``SQ_CACHE``."""
    run = str(step.get("run", ""))
    uses = str(step.get("uses", ""))
    return (
        "tools/bin/bazel" in run
        or run.startswith("just ")
        or "bazel_cache_rc.sh" in run
        or uses == "./.github/actions/prepare"
        or uses.startswith("actions/cache")
    )


def _bazel_jobs() -> list[tuple[str, list[dict[str, Any]]]]:
    """Each job of bazel.yml and site.yml that starts Bazel, by name, with
    its steps."""
    return [
        (f"{name}:{job_name}", job["steps"])
        for name in ("bazel.yml", "site.yml")
        for job_name, job in _load(WORKFLOWS / name)["jobs"].items()
        if any(_starts_bazel(step) for step in job.get("steps", []))
    ]


def test_every_bazel_job_names_the_cache_root():
    """Each job that runs Bazel names the cache root first, by one step
    alike, and its Actions cache's paths lie under it: the runner's stores
    are where Bazel puts them."""
    jobs = _bazel_jobs()
    assert [name for name, _ in jobs] == ["bazel.yml:bazel", "site.yml:build"]
    named = _bazel_step(CACHE_ROOT)
    for name, steps in jobs:
        names = [step.get("name") for step in steps]
        assert CACHE_ROOT in names, name
        (own,) = [step for step in steps if step.get("name") == CACHE_ROOT]
        assert own == named, name
        first = min(i for i, step in enumerate(steps) if _starts_bazel(step))
        assert names.index(CACHE_ROOT) < first, name
        caches = [s for s in steps if s.get("uses", "").startswith("actions/cache")]
        assert caches, name
        for cache in caches:
            assert cache["with"]["path"].splitlines() == _stores_under_the_root(), name


@pytest.mark.parametrize(
    ("system", "expected"),
    [
        ("Linux", "{home}/.cache/sqlearn"),
        ("macOS", "{home}/.cache/sqlearn"),
        ("Windows", "C:/Users/runneradmin/.cache/sqlearn"),
    ],
)
def test_the_cache_root_is_the_homes_cache_folder(tmp_path, system, expected):
    """The home's ``.cache/sqlearn``, whole: on Windows in Windows' spelling
    of the user's profile (``cygpath -m``), which Bazel and actions/cache
    read, never Git's ``/c/Users/...``."""
    home = tmp_path / "home"
    (tmp_path / "env").touch()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    cygpath = bin_ / "cygpath"
    cygpath.write_text(
        "#!/bin/sh\n[ \"$1\" = -m ] || exit 2\nprintf '%s\\n' \"$2\" | tr '\\\\' /\n"
    )
    cygpath.chmod(0o755)
    code, _ = _run_bazel_step(
        CACHE_ROOT,
        tmp_path,
        HOME=str(home),
        USERPROFILE="C:\\Users\\runneradmin",
        RUNNER_OS=system,
        GITHUB_ENV=str(tmp_path / "env"),
    )
    assert code == 0
    root = expected.format(home=home)
    assert (tmp_path / "env").read_text() == f"SQ_CACHE={root}\n"


TRIM = "Bazel's disk cache, trimmed to its bound"
"""bazel.yml's step that brings the disk cache under DISK_BOUND_GB."""


def test_bazels_caches_are_saved_whenever_they_gained_a_file():
    """However the run ended but cancelled, listed after and trimmed; a cold
    run saves nothing."""
    gained = "!cancelled() && !inputs.cold && steps.changed.outputs.changed == 'true'"
    assert _bazel_step("actions/cache/save@")["if"] == gained
    assert _bazel_step("The saved entry is there")["if"] == gained
    steps = _bazel()["jobs"]["bazel"]["steps"]
    order = [
        "What the caches held",
        "The tests",
        TRIM,
        "Whether the caches gained a file",
        "Bazel's caches, saved",
        "The saved entry is there",
    ]
    names = [step.get("name") for step in steps]
    assert [names.index(name) for name in order] == sorted(
        names.index(name) for name in order
    )
    assert _bazel()["jobs"]["clean"]["needs"] == "bazel"


@pytest.mark.parametrize("tier", ["change", "full"])
def test_every_tier_trims_before_saving(tmp_path, tier):
    """Whatever the tier, the types, the flavour or the outcome (cancelled
    alone aside), the disk cache is trimmed to its bound before the save, so
    no saved entry grows past it and neither tier drops the other's files
    below it."""
    trim = _bazel_step(TRIM)
    assert trim["if"] == "!cancelled() && !inputs.cold"
    names = [step.get("name") for step in _bazel()["jobs"]["bazel"]["steps"]]
    assert names.index(TRIM) < names.index("Bazel's caches, saved")
    _fake_just_appending(tmp_path / "bin")
    found, _ = _run_bazel_step(TRIM, tmp_path, TIER=tier)
    assert found == 0
    assert (tmp_path / "bin" / "args").read_text() == "runner bazel trim\n"


def test_bazels_server_stops_before_the_trim_and_the_save():
    """Bazel cleans its disk cache by itself once idle: a file it deletes
    while tar reads the folder fails the save, so its server is stopped
    first, whenever the trim runs (weekly run 49536640724)."""
    stop = _bazel_step("Bazel's server, stopped")
    assert stop["if"] == _bazel_step(TRIM)["if"]
    assert stop["run"] == "tools/bin/bazel shutdown"
    names = [step.get("name") for step in _bazel()["jobs"]["bazel"]["steps"]]
    assert names.index("The tests") < names.index("Bazel's server, stopped")
    assert names.index("Bazel's server, stopped") < names.index(TRIM)


def test_a_cancelled_run_saves_no_entry():
    """A run cancelled by a newer push leaves its outputs half made: it
    neither trims, counts, saves nor checks a save, so no later run restores
    it."""
    for name in (
        TRIM,
        "Whether the caches gained a file",
        "Bazel's caches, saved",
        "The saved entry is there",
    ):
        condition = _bazel_step(name)["if"]
        assert condition.startswith("!cancelled() && "), name
        assert "always()" not in condition, name


def test_bazel_on_windows_reads_wheel_as_false_and_says_so():
    """Windows builds no wheel (stage 3 of #89, ruling 20): every wheel step
    reads env.WHEEL, false there whatever was asked, and a Windows run
    started with the default says so."""
    env = _bazel()["jobs"]["bazel"]["env"]
    builds = "!startsWith(inputs.place, 'windows-')"
    assert env["WHEEL"] == f"${{{{ inputs.wheel && {builds} }}}}"
    said = _bazel_step("The wheel, not built on Windows")
    assert said["if"] == "runner.os == 'Windows' && inputs.wheel"
    assert "stage 3 of #89" in said["run"]
    for step in _bazel()["jobs"]["bazel"]["steps"]:
        if step.get("name") != "The wheel, not built on Windows":
            assert "inputs.wheel" not in step.get("if", ""), step.get("name")


def test_bazel_on_windows_filters_the_checks_and_reads_its_own_skip_list():
    """No check runs on Windows (part 8a's ruling 9): its by-change build and
    tests filter the tag `check` out beside `full`, every other place's
    `full` alone; and the skip check reads the list of the place's system,
    which validation/_bazel_runs.py chooses by the place (--place), never
    the workflow (every system's file exists)."""
    env = _bazel()["jobs"]["bazel"]["env"]
    windows = "startsWith(inputs.place, 'windows-')"
    assert env["TAG_FILTERS"] == f"${{{{ {windows} && '-full,-check' || '-full' }}}}"
    assert "SKIPS" not in env
    for system in ("macos", "linux", "windows"):
        assert (REPO / "engine" / "bazel" / f"skipped_on_{system}.txt").is_file()
    for name in ("The tests' targets, built", "The tests"):
        run = _bazel_step(name)["run"]
        assert '--test_tag_filters="$TAG_FILTERS"' in run, name
        assert "--test_tag_filters=-full " not in run, name


def _fake_just(folder: Path, lines: str, code: int) -> Path:
    """A `just` that records its arguments, prints `lines` and exits `code`."""
    folder.mkdir(parents=True, exist_ok=True)
    just = folder / "just"
    just.write_text(
        '#!/bin/sh\necho "$@" > "$(dirname "$0")/args"\n'
        f"printf '%s' '{lines}'\nexit {code}\n"
    )
    just.chmod(0o755)
    return folder


def _run_bazel_step(name: str, tmp_path: Path, **env: str) -> tuple[int, str]:
    """Run bazel.yml's step `name` with a fake `just`; return its exit code
    and the step summary it wrote."""
    summary = tmp_path / "summary"
    summary.touch()
    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _bazel_step(name)["run"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_STEP_SUMMARY": str(summary),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    return done.returncode, summary.read_text()


SKIP_CHECK = "What was skipped as incompatible, beside the list"


def test_bazels_skip_check_reads_the_list_after_the_tests():
    """However the tests ended, from their build events, with the
    by-change row of the one list."""
    step = _bazel_step(SKIP_CHECK)
    assert step["if"] == "always()"
    assert (
        'just runner bazel skipped "$RUNNER_TEMP/bep.json" '
        '--place "$PLACE" --row change'
    ) in step["run"]
    names = [step.get("name") for step in _bazel()["jobs"]["bazel"]["steps"]]
    assert names.index("The tests") < names.index(SKIP_CHECK)


@pytest.mark.parametrize("code", [0, 1])
def test_bazels_skip_check_fails_the_run_as_the_check_does(tmp_path, code):
    """Its answer is the step's, and the summary shows what it said."""
    _fake_just(tmp_path / "bin", "skipped, not listed: //a:b_test\n", code)
    found, summary = _run_bazel_step(
        SKIP_CHECK,
        tmp_path,
        TYPES="//...",
        FLAVOR="dev",
        PLACE="windows-x64",
    )
    assert found == code
    assert "skipped, not listed: //a:b_test" in summary
    args = (tmp_path / "bin" / "args").read_text()
    assert args.startswith("runner bazel skipped")
    assert "--place windows-x64 --row change" in args


def test_bazels_skip_check_says_it_did_not_run_on_named_types(tmp_path):
    """Fewer tests named are fewer skipped: no check, said in the summary."""
    _fake_just(tmp_path / "bin", "", 1)
    found, summary = _run_bazel_step(SKIP_CHECK, tmp_path, TYPES="test:python")
    assert found == 0
    assert "The skip check did not run" in summary
    assert not (tmp_path / "bin" / "args").exists()


@pytest.mark.parametrize("flavor", ["debug", "release", "profile"])
def test_bazels_skip_check_says_it_did_not_run_in_another_flavour(tmp_path, flavor):
    """The list's [change] row is dev's: in another flavour other tests are
    skipped (the canaries), so no check, said in the summary."""
    _fake_just(tmp_path / "bin", "", 1)
    found, summary = _run_bazel_step(SKIP_CHECK, tmp_path, TYPES="//...", FLAVOR=flavor)
    assert found == 0
    assert f"this run's flavour is {flavor}" in summary
    assert not (tmp_path / "bin" / "args").exists()


def test_bazels_flavour_is_dev_by_default_or_one_msvc_builds():
    """One input names the by-change commands' flavour, dev by default, or
    one of the four MSVC builds too (part 8a's ruling 8), so a Windows run
    can test debug's leak check or the release's flags."""
    flavor = _on(_bazel())["workflow_dispatch"]["inputs"]["flavor"]
    assert flavor["type"] == "choice"
    assert flavor["options"] == ["dev", "debug", "release", "profile"]
    assert flavor["default"] == "dev"
    assert _bazel()["env"]["FLAVOR"] == "${{ inputs.flavor }}"


def test_bazels_flavour_reaches_every_by_change_command():
    """Every Bazel command of the by-change tier builds in the flavour: the
    analysis, the tests' build, the tests, the wheel's tests and the query
    of what they built; the full tier's rows name their own."""
    for name in (
        "What Bazel cannot analyse on Windows",
        "The tests' targets, built",
        "The tests",
        "The wheel's tests",
        "The wheel and the module's map, copied out",
    ):
        run = _bazel_step(name)["run"]
        commands = re.findall(r"tools/bin/bazel (?:build|test|cquery) [^;]*", run)
        assert commands, name
        for command in commands:
            assert '--config=ci --config="$FLAVOR"' in command, (name, command)
    full = _bazel_step("The tests")["run"].split("; else")[0]
    assert "$FLAVOR" not in full


def test_bazels_changed_gives_its_answer_alone_to_the_outputs(tmp_path):
    """The files it names are for the log: a line without `=` in
    GITHUB_OUTPUT fails the step."""
    _fake_just(
        tmp_path / "bin",
        "1 files added or resized:\n  disk/ac/aa/x: added, 3 bytes\nchanged=true\n",
        0,
    )
    output = tmp_path / "output"
    found, _ = _run_bazel_step(
        "Whether the caches gained a file", tmp_path, GITHUB_OUTPUT=str(output)
    )
    assert found == 0
    assert output.read_text() == "changed=true\n"


def test_bazel_names_no_test_of_the_skip_list():
    """engine/bazel/skipped_on_linux.txt and skipped_on_macos.txt are each
    their system's one list: no step of the workflow names one of their
    tests (Windows' list names the wheel's tests, which its run never
    asks for)."""
    listed = [
        line.split()[0]
        for system in ("linux", "macos")
        for line in (REPO / f"engine/bazel/skipped_on_{system}.txt")
        .read_text()
        .splitlines()
        if line.startswith("//")
    ]
    assert listed
    text = "\n".join(
        json.dumps(step)
        for job in _bazel()["jobs"].values()
        for step in job.get("steps", [])
    )
    assert [label for label in listed if label.split(":")[1] in text] == []


@pytest.mark.parametrize(
    ("place", "tier", "code"),
    [
        ("linux-x64", "change", 0),
        ("linux-arm64", "full", 0),
        ("windows-x64", "change", 0),
        ("windows-arm64", "change", 0),
        ("windows-x64", "full", 0),
        ("macos-arm64", "change", 0),
        ("macos-arm64", "full", 0),
        ("macos-x64", "change", 1),
        ("windows-x86", "change", 1),
        ("linux-x64", "full-debug", 1),
        ("linux-x64", "change-release", 0),
        ("windows-arm64", "change-profile", 0),
    ],
)
def test_bazel_refuses_a_place_it_does_not_build(place, tier, code):
    """Before anything is fetched, with what to do: macOS's, Linux's and
    Windows' places alone, and a flavour other than dev's in a full run,
    whose rows name their own."""
    tier, _, flavor = tier.partition("-")
    (step,) = [
        step
        for step in _bazel()["jobs"]["bazel"]["steps"]
        if step.get("name") == "The place is one Bazel builds on GitHub"
    ]
    done = subprocess.run(
        ["bash", "-c", step["run"]],
        env={**os.environ, "PLACE": place, "TIER": tier, "FLAVOR": flavor or "dev"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == code
    assert ("Fix:" in done.stdout) == bool(code)


def test_bazels_tier_is_change_by_default_or_full():
    """One input chooses the by-change tier or the full tier's rows."""
    tier = _on(_bazel())["workflow_dispatch"]["inputs"]["tier"]
    assert tier["type"] == "choice"
    assert tier["options"] == ["change", "full"]
    assert tier["default"] == "change"
    assert _bazel()["env"]["TIER"] == "${{ inputs.tier }}"


def test_bazels_full_tier_runs_the_rows_of_the_places_system():
    """In place of the by-change tests, every row of the one command for
    the place's system (linux or windows, PLACE's first word), each row's
    build events kept; the targets' early build is the change tier's
    alone."""
    run = _bazel_step("The tests")["run"]
    assert (
        'if [ "$TIER" = full ]; then bash engine/bazel/full.sh --place '
        '"${PLACE%%-*}" --events "$RUNNER_TEMP/full" -- --config=ci; else'
    ) in run
    assert _bazel_step("The tests' targets, built")["if"] == "inputs.tier != 'full'"
    (uploaded,) = [
        step["with"]
        for step in _bazel()["jobs"]["bazel"]["steps"]
        if step.get("with", {}).get("name")
        == "bazel-${{ inputs.place }}-${{ github.run_id }}"
    ]
    assert "${{ runner.temp }}/full" in uploaded["path"].splitlines()


def _fake_just_appending(folder: Path) -> Path:
    """A `just` that appends its arguments, one call a line, and passes."""
    folder.mkdir(parents=True, exist_ok=True)
    just = folder / "just"
    just.write_text('#!/bin/sh\necho "$@" >> "$(dirname "$0")/args"\n')
    just.chmod(0o755)
    return folder


ROWS = {
    "macos-arm64": [
        "dev",
        "release",
        "llvm-dev",
        "tsan",
        "lsan",
        "tysan",
        "sanitized-sql",
        "fuzzing",
        "mutate",
        "coverage",
        "python-coverage",
    ],
    "linux-x64": ["dev", "release", "tsan", "lsan"],
    "windows-arm64": ["dev", "debug", "release"],
}


@pytest.mark.parametrize("place", sorted(ROWS))
def test_bazels_full_tier_shows_each_rows_tests(tmp_path, place):
    """Each row's build events are read, by full.sh's own names for the
    place's system."""
    _fake_just_appending(tmp_path / "bin")
    (tmp_path / "engine" / "bazel").mkdir(parents=True)
    (tmp_path / "engine" / "bazel" / "full.sh").symlink_to(
        REPO / "engine" / "bazel" / "full.sh"
    )
    found, summary = _run_bazel_step(
        "What was tested, and what came from a cache",
        tmp_path,
        TIER="full",
        PLACE=place,
    )
    assert found == 0
    rows = ROWS[place]
    assert (tmp_path / "bin" / "args").read_text().splitlines() == [
        f"runner bazel tested {tmp_path}/full/{row}.json" for row in rows
    ]
    assert [line for line in summary.splitlines() if line.startswith("the row")] == [
        f"the row {row}:" for row in rows
    ]


@pytest.mark.parametrize("place", sorted(ROWS))
def test_bazels_full_tier_checks_each_rows_skips(tmp_path, place):
    """Each row's build events beside that row's section of the one list of
    the place's system, every row even when one fails, and the step fails
    with it."""
    folder = tmp_path / "bin"
    folder.mkdir()
    just = folder / "just"
    just.write_text(
        '#!/bin/sh\necho "$@" >> "$(dirname "$0")/args"\n'
        'case "$*" in *"--row release"*) '
        'echo "skipped, not listed: //a:b"; exit 1 ;; esac\n'
    )
    just.chmod(0o755)
    (tmp_path / "engine" / "bazel").mkdir(parents=True)
    (tmp_path / "engine" / "bazel" / "full.sh").symlink_to(
        REPO / "engine" / "bazel" / "full.sh"
    )
    found, summary = _run_bazel_step(SKIP_CHECK, tmp_path, TIER="full", PLACE=place)
    assert found == 1
    rows = ROWS[place]
    assert (folder / "args").read_text().splitlines() == [
        f"runner bazel skipped {tmp_path}/full/{row}.json --place {place} --row {row}"
        for row in rows
    ]
    assert "skipped, not listed: //a:b" in summary
    assert [line for line in summary.splitlines() if line.startswith("the row")] == [
        f"the row {row}:" for row in rows
    ]


def test_bazels_full_run_skips_the_wheels_cached_tests():
    """A full run's dev row ran the wheel's tests afresh: the separate step,
    which would answer from the cache, and its summary are the change
    tier's alone; the wheel's checks in the image still run."""
    alone = "inputs.tier != 'full'"
    wheel = "env.WHEEL == 'true'"
    assert _bazel_step("The wheel's tests")["if"] == f"{wheel} && {alone}"
    assert _bazel_step("What the wheel's tests were")["if"] == (
        f"always() && {wheel} && {alone}"
    )
    tried = _bazel_step(
        "The wheel shown by auditwheel and tried in the manylinux image"
    )
    assert tried["if"] == f"runner.os == 'Linux' && {wheel}"


PUSH_CHECKS = [
    "format",
    "lint",
    "spelling",
    "links",
    "lockfile",
    "secrets",
    "devdata",
    "docstrings",
    "commits",
    "attribution",
    "workflows",
    "leftovers",
    "files",
]
"""The types checked on each push: those that need no build of ours."""


def test_the_pushs_checks_run_on_linux_by_change():
    """checks.yml runs on ubuntu-24.04, where Bazel's checks are proven
    (parts 4 and 6), not on the Mac (part 7a's ruling 17): its one check
    step names today's types, each a type of `just check`, by change from
    a cold Bazel, nothing restored or saved."""
    (job,) = _load(WORKFLOWS / "checks.yml")["jobs"].values()
    assert job["runs-on"] == _places.PLACES["linux-x64"].runner == "ubuntu-24.04"
    (prepare,) = [s for s in job["steps"] if "actions/prepare" in s.get("uses", "")]
    assert prepare["with"] == {"place": "linux-x64"}
    (step,) = [s for s in job["steps"] if s.get("run", "").startswith("just check")]
    assert step["run"].split() == ["just", "check", "local", *PUSH_CHECKS]
    recipes = _justfile.dump()["recipes"]
    assert [t for t in PUSH_CHECKS if f"_check-{t}" not in recipes] == []
    assert [s for s in job["steps"] if "actions/cache" in s.get("uses", "")] == []


def test_bazels_test_logs_are_copied_out_with_bsd_tools_too(tmp_path):
    """The test logs keep their folders and are files, not links, with the
    tools of every runner: macOS's cp has no --parents (run 47964469628
    copied none), so neither GNU's options nor a link reaches the
    artifact."""
    out = tmp_path / "output"
    logs = out / "darwin_arm64-fastbuild-dev" / "testlogs" / "tests" / "a_test"
    logs.mkdir(parents=True)
    (tmp_path / "real.log").write_text("the log\n")
    (logs / "test.log").symlink_to(tmp_path / "real.log")
    (logs / "test.xml").write_text("<x/>\n")
    (logs / "other.txt").write_text("not a log\n")
    bazel = tmp_path / "tools" / "bin" / "bazel"
    bazel.parent.mkdir(parents=True)
    bazel.write_text(f'#!/bin/sh\necho "{out}"\n')
    bazel.chmod(0o755)
    found, _ = _run_bazel_step("The test logs, copied out", tmp_path)
    assert found == 0
    copied = tmp_path / "testlogs" / "darwin_arm64-fastbuild-dev" / "testlogs"
    copied = copied / "tests" / "a_test"
    assert (copied / "test.log").read_text() == "the log\n"
    assert not (copied / "test.log").is_symlink()
    assert (copied / "test.xml").is_file()
    assert not (copied / "other.txt").exists()


def test_bazels_test_logs_name_no_path_to_tar():
    """Windows' tar reads a drive letter's colon (D:\\a\\_temp) as a host
    (runs 48014975927, 48014980667): each tar is given `-` alone, and the
    folders by cd."""
    run = _bazel_step("The test logs, copied out")["run"]
    tars = re.findall(r"\btar\b[^|)]*", run)
    assert len(tars) == 2
    for one in tars:
        assert "-C" not in one.split()
        assert "$RUNNER_TEMP" not in one
    assert '(cd "$RUNNER_TEMP/testlogs" && tar -x -f -)' in run


def test_no_step_of_bazel_needs_a_newer_bash_than_macoss():
    """xcode-27's /bin/bash is 3.2, which has no mapfile or readarray (run
    47971239996 copied no wheel): every step runs there."""
    for job in _bazel()["jobs"].values():
        for step in job.get("steps", []):
            for word in ("mapfile", "readarray", "declare -A", "${var,,}"):
                assert word not in step.get("run", ""), (step.get("name"), word)


@pytest.mark.skipif(not Path("/bin/bash").exists(), reason="no /bin/bash here")
def test_bazels_wheel_is_copied_out_by_macoss_bash(tmp_path):
    """The step run by /bin/bash, as xcode-27 runs it: each target's one
    file copied into its folder."""
    built = tmp_path / "built"
    built.mkdir()
    (built / "sqlearn.whl").write_text("wheel\n")
    (built / "_duckdb.map").write_text("map\n")
    bazel = tmp_path / "tools" / "bin" / "bazel"
    bazel.parent.mkdir(parents=True)
    bazel.write_text(
        "#!/bin/sh\n"
        'case "$*" in *wheel:wheel*) echo "' + str(built / "sqlearn.whl") + '" ;;\n'
        '*) echo "' + str(built / "_duckdb.map") + '" ;; esac\n'
    )
    bazel.chmod(0o755)
    done = subprocess.run(
        [
            "/bin/bash",
            "-eo",
            "pipefail",
            "-c",
            _bazel_step("The wheel and the module's map, copied out")["run"],
        ],
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "FLAVOR": "dev"},
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "wheel" / "sqlearn.whl").read_text() == "wheel\n"
    assert (tmp_path / "map" / "_duckdb.map").read_text() == "map\n"


ON_BAZEL = ("site", "scan", "weekly")
"""The workflows part 7b's task 12 put on Bazel's commands."""


def _just_recipes(words: list[str]) -> list[str]:
    """The recipes a `just` line runs: `just runner <what>` and `just release
    <what>` their own, `just [name=value] <task> local <type ...>` one a
    type."""
    words = [w for w in words[1:] if "=" not in w]
    if words[0] in ("runner", "release"):
        return [f"_{words[0]}-{words[1]}"]
    task, where, *types = words
    assert where == "local", words
    assert types, words
    return [f"_{task}-{one}" for one in types]


def test_the_site_scan_and_weekly_run_just_commands_that_exist():
    """Each `just` line of the three names recipes the justfile has, the
    site its docs, links and site, the weekly check its vulnerabilities."""
    recipes = _justfile.dump()["recipes"]
    lines: dict[str, list[list[str]]] = {}
    for name in ON_BAZEL:
        for step in _steps(_load(WORKFLOWS / f"{name}.yml")):
            words = step.get("run", "").split()
            if words and words[0] == "just":
                lines.setdefault(name, []).append(words)
                missing = [r for r in _just_recipes(words) if r not in recipes]
                assert missing == [], (name, words)
    assert lines["site"] == [
        ["just", "build", "local", "docs"],
        ["just", "check", "local", "links"],
        ["just", "build", "local", "site"],
    ]
    assert lines["weekly"] == [["just", "check", "local", "vulnerabilities"]]
    assert "scan" not in lines


GONE = ("run.yml", "verify.yml", "wheels.yml")
"""The old workflows part 7b's task 13 deleted with their replacements proven."""


def test_no_workflow_calls_the_old_workflows_or_their_runner_commands():
    """No workflow or action calls a workflow that is gone, uses the old
    cache actions, or names a `just runner` command that went with them
    (rulings 19 and 20): bazel.yml builds and tests, and its cache entry
    is its own."""
    gone = re.compile(r"\bjust runner (?:run|matrix|row|cache-hash|stores|msvc)\b")
    for path, document in _documents():
        for step in _steps(document):
            action = step.get("uses", "")
            assert not action.endswith(GONE), (path.name, action)
            assert not action.startswith(("./.github/actions/cache-",)), path.name
            assert not gone.search(step.get("run", "")), (path.name, step["run"])
        for job in document.get("jobs", {}).values():
            assert not job.get("uses", "").endswith(GONE), (path.name, job["uses"])
    assert not any((WORKFLOWS / name).exists() for name in GONE)
    assert sorted(p.name for p in ACTIONS.iterdir()) == ["prepare"]


def test_bazel_has_one_job_that_builds_and_one_uv():
    """`today`'s job went with the old workflows, and its uv pin with it:
    one pin, the prepare action's input."""
    jobs = _bazel()["jobs"]
    assert list(jobs) == ["bazel", "clean"]
    pins = [
        step["with"]["uv-version"]
        for step in _steps(_bazel())
        if step.get("uses") == "./.github/actions/prepare"
    ]
    assert pins == ["0.13.13"]
    assert "just runner bazel today" not in (WORKFLOWS / "bazel.yml").read_text()


def test_the_scan_traces_a_bazel_build_that_runs_every_compile():
    """Between CodeQL's init and analyze: Bazel's server stopped, then one
    build in batch mode, so the compiles run in the traced process tree,
    locally and from no cache (part 7a's ruling 18)."""
    (job,) = _load(WORKFLOWS / "scan.yml")["jobs"].values()
    steps = job["steps"]
    uses = [s.get("uses", "").split("@")[0] for s in steps]
    init = uses.index("github/codeql-action/init")
    analyze = uses.index("github/codeql-action/analyze")
    between = [s["run"] for s in steps[init + 1 : analyze]]
    assert between[:2] == [
        "tools/bin/bazel shutdown",
        "tools/bin/bazel --batch build --config=release --spawn_strategy=local"
        " --noremote_accept_cached --disk_cache= --nouse_action_cache"
        " //engine/src/...",
    ]
    assert len(between) == 3
    assert not [s for s in steps if "actions/cache" in s.get("uses", "")]


def test_the_scan_fails_unless_codeql_read_our_sources(tmp_path):
    """Our code has no alert, so a scan that read none of it would pass: after
    the build and before analyze, a step fails, with a `Fix:` line, unless
    CodeQL's source archive holds a .cpp file of engine/src, and says how
    many it holds."""
    (job,) = _load(WORKFLOWS / "scan.yml")["jobs"].values()
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    gate = names.index("CodeQL read our sources")
    uses = [s.get("uses", "").split("@")[0] for s in steps]
    assert steps[gate - 1]["run"].startswith("tools/bin/bazel --batch build")
    assert uses[gate + 1] == "github/codeql-action/analyze"
    run = steps[gate]["run"]
    archive = tmp_path / "src"
    other = archive / "home" / "x" / "engine" / "third_party" / "a.cpp"
    other.parent.mkdir(parents=True)
    other.write_text("")
    env = {**os.environ, "CODEQL_EXTRACTOR_CPP_SOURCE_ARCHIVE_DIR": str(archive)}
    done = subprocess.run(["bash", "-c", run], env=env, capture_output=True, text=True)
    assert done.returncode == 1
    assert "Fix:" in done.stdout
    ours = archive / "home" / "x" / "engine" / "src" / "core" / "a.cpp"
    ours.parent.mkdir(parents=True)
    ours.write_text("")
    done = subprocess.run(["bash", "-c", run], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    assert "holds 1 " in done.stdout


def test_the_site_is_deployed_from_main_alone():
    """A dispatch on a branch builds the site and stops there: the Pages
    environment takes main alone, and the job is skipped elsewhere."""
    jobs = _load(WORKFLOWS / "site.yml")["jobs"]
    assert jobs["deploy"]["if"] == "github.ref == 'refs/heads/main'"


def test_the_site_allows_linuxs_sandbox_and_saves_no_cache():
    """The site's Bazel runs in Linux's sandbox, allowed before its first
    `just`; it reads bazel.yml's newest Linux x64 entry, the same paths,
    and saves none."""
    steps = _load(WORKFLOWS / "site.yml")["jobs"]["build"]["steps"]
    runs = [s.get("run", "") for s in steps]
    allowed = runs.index(
        "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
    )
    assert allowed < min(i for i, r in enumerate(runs) if r.startswith("just "))
    (restore,) = [s for s in steps if "actions/cache/restore@" in s.get("uses", "")]
    bazel = _load(WORKFLOWS / "bazel.yml")["jobs"]["bazel"]["steps"]
    (theirs,) = [s for s in bazel if "actions/cache/restore@" in s.get("uses", "")]
    assert restore["uses"] == theirs["uses"]
    assert restore["with"]["path"] == theirs["with"]["path"]
    assert restore["with"]["restore-keys"].split() == ["bazel-linux-x64-"]
    assert not [s for s in steps if "actions/cache/save@" in s.get("uses", "")]


COLD = "A cold run, or a stamped one, in Bazel's settings of the home"


def _cold_step(tmp_path: Path, cold: str, version: str) -> tuple[int, str, Path]:
    """Run bazel.yml's cold step with HOME and the cache root in `tmp_path`;
    its code, its summary and the home."""
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / "env").touch()
    code, summary = _run_bazel_step(
        COLD,
        tmp_path,
        HOME=str(home),
        SQ_CACHE=str(tmp_path / "root"),
        COLD=cold,
        VERSION=version,
        RUNNER_OS="Linux",
        GITHUB_ENV=str(tmp_path / "env"),
    )
    return code, summary, home


def test_a_cold_run_turns_off_bazels_disk_cache(tmp_path):
    """Read after the workspace's .bazelrc, the home's turns the disk cache
    off; no store of the cache root is made, and no later step's
    environment changes (no ccache is left since part 5 of the build loop)."""
    code, summary, home = _cold_step(tmp_path, "true", "")
    assert code == 0
    assert (home / ".bazelrc").read_text() == "common --disk_cache=\n"
    assert not (tmp_path / "root").exists()
    assert (tmp_path / "env").read_text() == ""
    assert "cold" in summary


def test_a_stamped_run_gives_bazel_the_version(tmp_path):
    """Every build, test and cquery of the run reads the version."""
    code, summary, home = _cold_step(tmp_path, "false", "0.0.0.dev0")
    assert code == 0
    assert (home / ".bazelrc").read_text() == "build --//engine:version=0.0.0.dev0\n"
    assert not (tmp_path / "root").exists()
    assert (tmp_path / "env").read_text() == ""
    assert "0.0.0.dev0" in summary


@pytest.mark.parametrize(
    "version", ["v1.0.0", "1.0.0 --config=x", "1.0.0\ncommon --x", "0+unknown$(id)"]
)
def test_a_version_that_is_no_version_writes_nothing(tmp_path, version):
    """An input reaches a settings file: a line of its own is refused."""
    code, _, home = _cold_step(tmp_path, "true", version)
    assert code != 0
    assert not (home / ".bazelrc").exists()
    assert (tmp_path / "env").read_text() == ""


READ_BACK = "The stamped wheel's name and METADATA, read back"


def _stamped_wheel(folder: Path, name: str, version: str) -> None:
    """A wheel named `name` whose METADATA says `version`."""
    import zipfile

    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / name, "w") as wheel:
        wheel.writestr(
            "sqlearn-x.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: sqlearn\nVersion: {version}\n",
        )


@pytest.mark.parametrize(
    ("name", "said", "code"),
    [
        ("sqlearn-0.0.0.dev0-cp312-abi3-manylinux_2_28_x86_64.whl", "0.0.0.dev0", 0),
        ("sqlearn-0+unknown-cp312-abi3-manylinux_2_28_x86_64.whl", "0.0.0.dev0", 1),
        ("sqlearn-0.0.0.dev0-cp312-abi3-manylinux_2_28_x86_64.whl", "0+unknown", 1),
    ],
)
def test_a_stamped_wheel_says_its_version_in_its_name_and_metadata(
    tmp_path, name, said, code
):
    """An unstamped wheel, or one stamped by another commit, fails the run."""
    _stamped_wheel(tmp_path / "wheel", name, said)
    done, summary = _run_bazel_step(READ_BACK, tmp_path, VERSION="0.0.0.dev0")
    assert done == code
    if code == 0:
        assert f"{name}: Version: 0.0.0.dev0" in summary
