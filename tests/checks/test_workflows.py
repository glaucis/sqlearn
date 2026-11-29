"""The GitHub workflows: the release tier, started by hand, and the site's
deploy; each step a `just` recipe, each action pinned to a commit."""

import os
import platform
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
RELEASE_TIER = WORKFLOWS / "release-tier.yml"
SETUP = REPO / ".github" / "actions" / "setup" / "action.yml"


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
    """Each workflow and the composite action."""
    paths = [*sorted(WORKFLOWS.glob("*.yml")), SETUP]
    return [(path, _load(path)) for path in paths]


def test_the_release_tier_starts_only_by_hand():
    """No CI runs by itself before 1.0.0 (spec §3.5): workflow_dispatch only,
    with an optional tag to release."""
    on = _on(_load(RELEASE_TIER))
    assert list(on) == ["workflow_dispatch"]
    tag = on["workflow_dispatch"]["inputs"]["tag"]
    assert tag["required"] is False
    assert tag["type"] == "string"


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


def test_every_job_names_its_permissions():
    """The workflows read the repository and nothing more, but where a job
    says what else it needs: CodeQL's findings, the release, the Pages
    deploy."""
    wider = {"codeql", "release", "deploy", "clean-caches"}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _load(path)
        assert workflow["permissions"] == {"contents": "read"}, path.name
        for name, job in workflow["jobs"].items():
            if name not in wider:
                assert "permissions" not in job, (path.name, name)


def test_every_run_step_is_one_line():
    """A step longer than one line is a `just` recipe, which runs here too."""
    long = [
        (path.name, step.get("name", step["run"][:40]))
        for path, document in _documents()
        for step in _steps(document)
        if "run" in step and "\n" in step["run"].strip()
    ]
    assert long == []


def test_the_release_job_waits_for_every_other_job():
    """A release attaches nothing until every platform and check passed, and
    runs only when a tag was given and every job was chosen."""
    jobs = _load(RELEASE_TIER)["jobs"]
    assert set(jobs) == {
        "macos-checks",
        "macos-engine",
        "macos-mutate",
        "linux",
        "codeql",
        "wheels",
        "release",
        "clean-caches",
    }
    assert set(jobs["release"]["needs"]) == set(jobs) - {"release", "clean-caches"}
    assert jobs["release"]["if"] == "inputs.tag != '' && inputs.jobs == 'all'"


def test_a_run_takes_every_job_or_one():
    """A fix to one job is tried on that job alone, in minutes, not behind
    the whole tier: the run is started with `all`, the default, or with one
    job's name."""
    workflow = _load(RELEASE_TIER)
    choice = _on(workflow)["workflow_dispatch"]["inputs"].get("jobs", {})
    assert choice.get("type") == "choice"
    assert choice["default"] == "all"
    assert choice["required"] is False
    others = [
        name for name in workflow["jobs"] if name not in {"release", "clean-caches"}
    ]
    assert choice["options"] == ["all", *others]


def test_each_job_runs_when_every_job_or_itself_is_chosen():
    """`all` runs every job; a job's own name runs it and skips the rest. The
    cleaning job runs whichever was chosen."""
    jobs = _load(RELEASE_TIER)["jobs"]
    assert jobs["clean-caches"]["if"] == "always()"
    for name, job in jobs.items():
        if name not in {"release", "clean-caches"}:
            assert job.get("if") == f"inputs.jobs == 'all' || inputs.jobs == '{name}'"


def test_a_run_of_one_job_does_not_wait_for_a_whole_run():
    """Runs of the same choice on one branch go one at a time; a run of one
    job starts beside a whole run still going."""
    concurrency = _load(RELEASE_TIER)["concurrency"]
    assert concurrency["group"] == "release-tier-${{ github.ref }}-${{ inputs.jobs }}"
    assert concurrency["cancel-in-progress"] is False


def _release_tag(tag: str) -> subprocess.CompletedProcess[str]:
    """`just check-release-tag <tag>`."""
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "check-release-tag", tag],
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


def test_every_pytest_run_reports_its_skips():
    """A test skipped for want of a platform's reference build is listed in the
    run's summary beside the failures, never a silent green (spec §3.5)."""
    pytest_options = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"][
        "pytest"
    ]["ini_options"]
    assert "-rfEs" in pytest_options["addopts"]


def test_codeql_builds_without_the_build_cache():
    """CodeQL reads what the compiler compiles: a restored engine/build makes
    the build a no-op and CodeQL sees nothing, so its job restores no build
    folders and ccache is off."""
    job = _load(RELEASE_TIER)["jobs"]["codeql"]
    setup = next(s for s in job["steps"] if s.get("uses") == "./.github/actions/setup")
    assert setup["with"]["cache"] == "false"
    assert job["env"]["CCACHE_DISABLE"] == "1"
    cache = next(
        s
        for s in _load(SETUP)["runs"]["steps"]
        if s.get("uses", "").startswith("actions/cache@")
    )
    assert cache["if"] == "inputs.cache == 'true'"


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
    """`just check-release-assets <tag> <assets>`, run in `repo`."""
    return subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "--working-directory",
            str(repo),
            "check-release-assets",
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


def test_the_release_job_checks_its_assets_before_it_publishes():
    """The release job checks the tag's commit and the wheels' versions, then
    creates the release; it checks out the history, where the tag is."""
    steps = _load(RELEASE_TIER)["jobs"]["release"]["steps"]
    runs = [s["run"] for s in steps if "run" in s]
    assert runs == [
        'just check-release-assets "$TAG" assets',
        'gh release create "$TAG" --verify-tag --title "sqlearn $TAG" assets/*',
    ]
    assert steps[0]["with"]["fetch-depth"] == 0


RUNNERS = {
    ("Darwin", "arm64"): ("macOS", "ARM64"),
    ("Linux", "x86_64"): ("Linux", "X64"),
    ("Linux", "aarch64"): ("Linux", "ARM64"),
}
"""GitHub's names (`runner.os`, `runner.arch`) for the machines the release
tier runs on, by what `uname` says on each."""


def _check_platform(
    os_name: str, arch: str, tools: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """`just check-platform <os> <arch>`, with `tools` first on PATH."""
    env = dict(os.environ)
    if tools is not None:
        env["PATH"] = f"{tools}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "check-platform", os_name, arch],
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
    """On a machine the release tier runs on, the check passes for its own
    names."""
    names = RUNNERS.get((platform.system(), platform.machine()))
    if names is None:
        pytest.skip("not a machine the release tier runs on")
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


def test_a_runner_the_check_does_not_know_is_refused():
    """A system with no row here (Windows, until #89) is refused, not passed
    unchecked."""
    done = _check_platform("Windows", "X64")
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr


def test_every_job_checks_its_machine_before_it_builds():
    """The shared setup, which every job runs, checks the machine against the
    runner's own names right after `just` is there, before any tool or build."""
    steps = _steps(_load(SETUP))
    runs = [step.get("run", "") for step in steps]
    check = 'just check-platform "${{ runner.os }}" "${{ runner.arch }}"'
    assert check in runs
    uses = [step.get("uses", "") for step in steps]
    just = next(i for i, name in enumerate(uses) if "setup-just" in name)
    assert runs.index(check) == just + 1
    jobs = _load(RELEASE_TIER)["jobs"]
    for name, job in jobs.items():
        if name not in {"release", "clean-caches"}:
            assert "./.github/actions/setup" in [
                step.get("uses") for step in job["steps"]
            ], name
    # The cleaning job builds nothing: no setup action, one recipe.
    cleaning = jobs["clean-caches"]["steps"]
    assert "./.github/actions/setup" not in [step.get("uses") for step in cleaning]
    assert [step["run"] for step in cleaning if "run" in step] == [
        "just clean-github-caches"
    ]


def test_codeql_keeps_no_cache_of_its_own():
    """Each scan would leave 219 MB in the Actions cache; the job builds
    sqlearn's own C++ alone, in minutes (spec §4.2)."""
    steps = _load(RELEASE_TIER)["jobs"]["codeql"]["steps"]
    init = next(
        s for s in steps if s.get("uses", "").startswith("github/codeql-action/init@")
    )
    assert init["with"]["trap-caching"] is False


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


def test_only_the_cleaning_job_may_delete_caches():
    """`actions: write` is the cleaning job's alone; it waits for every job
    but the release, runs however they ended, and runs the one recipe."""
    jobs = _load(RELEASE_TIER)["jobs"]
    writers = [
        (path.name, name)
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for name, job in _load(path)["jobs"].items()
        if job.get("permissions", {}).get("actions") == "write"
    ]
    assert writers == [("release-tier.yml", "clean-caches")]
    cleaning = jobs["clean-caches"]
    assert cleaning["permissions"] == {"contents": "read", "actions": "write"}
    assert cleaning["runs-on"] == "ubuntu-24.04"
    uv = next(
        s
        for s in cleaning["steps"]
        if s.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    assert uv["with"]["enable-cache"] is False
    assert set(cleaning["needs"]) == set(jobs) - {"release", "clean-caches"}
    assert cleaning["if"] == "always()"
    assert [s["run"] for s in cleaning["steps"] if "run" in s] == [
        "just clean-github-caches"
    ]
    assert "clean-caches" not in jobs["release"]["needs"]
