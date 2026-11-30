"""The GitHub workflows: the release tier, started by hand, and the site's
deploy; each step a `just` recipe, each action pinned to a commit."""

import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests import _justfile
from validation import _github_caches

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
RELEASE_TIER = WORKFLOWS / "release-tier.yml"
ACTIONS = REPO / ".github" / "actions"
SETUP = REPO / ".github" / "actions" / "setup" / "action.yml"
SAVE_CACHE = REPO / ".github" / "actions" / "save-cache" / "action.yml"

STAGED = {"windows-engine", "windows", "windows-wheels"}
"""Jobs still being brought up (docs/specs/windows.md §4.2): started by their
own name alone, outside `all` and outside what a release waits for, until
their stage is green. Emptied at the Windows port's stage 4."""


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


def test_the_release_tier_starts_only_by_hand():
    """No CI runs by itself before 1.0.0 (spec §3.5): workflow_dispatch only,
    with an optional tag to release."""
    on = _on(_load(RELEASE_TIER))
    assert list(on) == ["workflow_dispatch"]
    tag = on["workflow_dispatch"]["inputs"]["tag"]
    assert tag["required"] is False
    assert tag["type"] == "string"


@pytest.mark.parametrize("name", ["verify", "wheels", "scan", "release", "clean"])
def test_a_new_workflow_starts_by_hand_alone(name):
    """The builds, `verify` and what is made of them start by a person alone
    (docs/specs/github-actions.md §5.1)."""
    path = WORKFLOWS / f"{name}.yml"
    started = list(_on(_load(path))) if path.exists() else None
    assert started == ["workflow_dispatch"]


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
        "windows-engine",
        "windows",
        "windows-wheels",
        "release",
        "clean-caches",
    }
    assert set(jobs["release"]["needs"]) == set(jobs) - {
        "release",
        "clean-caches",
        *STAGED,
    }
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
        if name not in {"release", "clean-caches", *STAGED}:
            assert job.get("if") == f"inputs.jobs == 'all' || inputs.jobs == '{name}'"


def test_a_staged_job_runs_only_by_its_own_name():
    """A job being brought up runs when it alone is chosen: `all` leaves it
    out, so a whole run is not red for it, and a release does not wait for
    it."""
    jobs = _load(RELEASE_TIER)["jobs"]
    for name in STAGED:
        assert jobs[name]["if"] == f"inputs.jobs == '{name}'"
        assert name not in jobs["release"]["needs"]


def test_a_run_of_one_job_does_not_wait_for_a_whole_run():
    """Runs of the same choice on one branch go one at a time; a run of one
    job starts beside a whole run still going."""
    concurrency = _load(RELEASE_TIER)["concurrency"]
    assert concurrency["group"] == "release-tier-${{ github.ref }}-${{ inputs.jobs }}"
    assert concurrency["cancel-in-progress"] is False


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


def test_codeql_builds_without_the_build_cache():
    """CodeQL reads what the compiler compiles: a restored engine/build makes
    the build a no-op and CodeQL sees nothing, so its job restores no build
    folders and ccache is off."""
    job = _load(RELEASE_TIER)["jobs"]["codeql"]
    setup = next(s for s in job["steps"] if s.get("uses") == "./.github/actions/setup")
    assert setup["with"]["cache"] == "false"
    assert job["env"]["CCACHE_DISABLE"] == "1"
    restore = next(
        s
        for s in _load(SETUP)["runs"]["steps"]
        if s.get("uses", "").startswith("actions/cache/restore@")
    )
    assert restore["if"] == "inputs.cache == 'true'"
    # The key comes from the skipped restore, so it is empty and the save
    # action saves nothing.
    outputs = _load(SETUP)["outputs"]
    assert outputs["cache-key"]["value"] == (
        "${{ steps.restore.outputs.cache-primary-key }}"
    )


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


def test_the_release_job_checks_its_assets_before_it_publishes():
    """The release job checks the tag's commit and the wheels' versions, then
    creates the release; it checks out the history, where the tag is."""
    steps = _load(RELEASE_TIER)["jobs"]["release"]["steps"]
    runs = [s["run"] for s in steps if "run" in s]
    assert runs == [
        'just release check-assets "$TAG" assets',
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


def test_every_job_checks_its_machine_before_it_builds():
    """The shared setup, which every job runs, checks the machine against the
    runner's own names right after `just` is there, before any tool or build."""
    steps = _steps(_load(SETUP))
    runs = [step.get("run", "") for step in steps]
    check = 'just runner check "${{ runner.os }}" "${{ runner.arch }}"'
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
        "just clean local caches"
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
        "just clean local caches"
    ]
    assert "clean-caches" not in jobs["release"]["needs"]


ACTIONS_CACHE = "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
"""The commit `actions/cache` is pinned to: its restore and save halves."""

CACHE_KEY = (
    "build-${{ runner.os }}-${{ runner.arch }}-${{ github.job }}-"
    "${{ steps.hash.outputs.hash }}"
)
"""The build cache's key, as the setup action restores it."""

CACHE_PATHS = ["${{ runner.temp }}/ccache", "build", "engine/build"]
"""What the build cache holds: ccache's directory and the build folders."""


def _uses(document: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
    """The steps of `document` whose `uses:` starts with `prefix`."""
    return [s for s in _steps(document) if s.get("uses", "").startswith(prefix)]


def _restore() -> dict[str, Any]:
    """The setup action's restore of the build cache."""
    [restore] = _uses(_load(SETUP), "actions/cache/restore@")
    return restore


def _saves() -> dict[str, dict[str, Any]]:
    """The save-cache action's two saves, by the key each saves under."""
    return {
        step["with"]["key"]: step
        for step in _uses(_load(SAVE_CACHE), "actions/cache/save@")
    }


def _scratch_repo(tmp_path: Path) -> Path:
    """A repository with this justfile, a .gitmodules, a pyproject.toml with
    build settings, and one submodule, a local repository of one commit."""
    sub = tmp_path / "sub"
    sub.mkdir()
    _git(sub, "init", "-q")
    for message in ("one", "two"):
        _git(
            sub,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            message,
        )
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _justfile.copy(repo)
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "1"\n\n'
        '[tool.scikit-build]\nbuild-dir = "build"\n\n'
        '[tool.scikit-build.cmake.define]\nBUILD_EXTENSIONS = "json"\n\n'
        "[[tool.scikit-build.overrides]]\n"
        'if.platform-system = "^darwin$"\n'
        'cmake.define.CMAKE_OSX_DEPLOYMENT_TARGET = "27.0"\n\n'
        "[tool.ruff]\nline-length = 88\n"
    )
    (repo / "engine").mkdir()
    (repo / "engine" / "CMakePresets.json").write_text(
        '{"configurePresets": [{"name": "sqllogic", "cacheVariables": '
        '{"CMAKE_BUILD_TYPE": "Release"}}]}\n'
    )
    _git(
        repo,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(sub),
        "engine/sub",
    )
    return repo


def _compiler(tools: Path, name: str, version: str) -> Path:
    """A fake compiler at `tools/name` whose --version prints `version`."""
    tools.mkdir(parents=True, exist_ok=True)
    compiler = tools / name
    compiler.write_text(f"#!/bin/sh\necho '{version}'\n")
    compiler.chmod(0o755)
    return compiler


def _run_cache_hash(
    repo: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """`just runner cache-hash` in `repo`, under `env`."""
    return subprocess.run(
        [
            "just",
            "--justfile",
            str(repo / "justfile"),
            "--working-directory",
            str(repo),
            "runner",
            "cache-hash",
        ],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def _cache_hash(repo: Path, cxx: Path, llvm: Path, generator: str | None = None) -> str:
    """`just runner cache-hash` in `repo`, with `cxx` as the compiler, `llvm` as
    LLVM's prefix and CMAKE_GENERATOR `generator` (unset when None); its
    output, which must be one line."""
    env = {**os.environ, "CXX": str(cxx), "SQ_LLVM_ROOT": str(llvm)}
    env.pop("CMAKE_GENERATOR", None)
    if generator is not None:
        env["CMAKE_GENERATOR"] = generator
    done = _run_cache_hash(repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def test_a_generator_in_the_environment_changes_the_cache_hash(tmp_path):
    """A build folder of one CMake generator cannot be built by another (a
    Visual Studio folder has no build.ninja), so CMAKE_GENERATOR, when set,
    is in the hash; unset, the hash is what it was without it, so the jobs
    that set none keep their caches."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "msvc 19.52")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    unset = _cache_hash(repo, cxx, llvm)
    ninja = _cache_hash(repo, cxx, llvm, "Ninja")
    assert ninja != unset
    assert _cache_hash(repo, cxx, llvm, "Visual Studio 18 2026") not in {unset, ninja}
    assert _cache_hash(repo, cxx, llvm, "") == unset


def test_a_toolchain_the_machine_cannot_see_is_in_the_cache_hash(tmp_path, monkeypatch):
    """The Linux wheels' compiler is in a container: what pins it is given as
    SQ_TOOLCHAIN, and a layer is not kept past a change of it."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    found = [_cache_hash(repo, cxx, llvm)]
    for pin in ("one", "two"):
        monkeypatch.setenv("SQ_TOOLCHAIN", pin)
        found.append(_cache_hash(repo, cxx, llvm))
    assert len(set(found)) == 3


def test_an_llvm_that_is_not_there_gives_one_hash(tmp_path):
    """The Linux wheels' runner names LLVM's folder and installs none of it: the
    shell's message, which holds a scratch folder's name, is not in the hash,
    or every run would have a hash of its own and find no cache."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14")
    found = {_cache_hash(repo, cxx, tmp_path / "llvm") for _ in range(2)}
    assert len(found) == 1


def _bare_path(tmp_path: Path) -> str:
    """A PATH with `just` and `git` and the system's directories alone: no
    Homebrew, so no `brew`."""
    tools = tmp_path / "bare"
    tools.mkdir()
    for name in ("just", "git"):
        found = shutil.which(name)
        assert found, name
        (tools / name).symlink_to(found)
    return os.pathsep.join([str(tools), "/usr/bin", "/bin"])


def _brew(tools: Path, prefix: Path) -> None:
    """A fake `brew` in `tools` whose `--prefix llvm` is `prefix`."""
    tools.mkdir(parents=True, exist_ok=True)
    brew = tools / "brew"
    brew.write_text(
        "#!/bin/sh\n"
        f'[ "$*" = "--prefix llvm" ] && echo \'{prefix}\' && exit 0\n'
        "exit 1\n"
    )
    brew.chmod(0o755)


def test_the_cache_hash_changes_with_the_compiler_and_the_pins(tmp_path):
    """The hash holds what the build tools cannot see change: the compiler,
    LLVM, .gitmodules and the submodules' commits (spec §4.3). It is 40 hex,
    the same twice, and an edit of pyproject.toml outside its build settings
    leaves it as it was."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    first = _cache_hash(repo, cxx, llvm)
    assert re.fullmatch(r"[0-9a-f]{40}", first)
    assert _cache_hash(repo, cxx, llvm) == first

    pyproject = repo / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("88", "100"))
    assert _cache_hash(repo, cxx, llvm) == first

    _compiler(tmp_path / "bin", "cxx", "gcc 14.3")
    second = _cache_hash(repo, cxx, llvm)
    assert second != first

    _compiler(llvm / "bin", "clang++", "clang 23.2")
    third = _cache_hash(repo, cxx, llvm)
    assert third != second

    _git(repo / "engine" / "sub", "checkout", "-q", "HEAD~1")
    fourth = _cache_hash(repo, cxx, llvm)
    assert fourth != third

    gitmodules = repo / ".gitmodules"
    gitmodules.write_text(gitmodules.read_text() + "\tbranch = main\n")
    assert _cache_hash(repo, cxx, llvm) != fourth


def test_the_cache_hash_changes_with_the_build_settings(tmp_path):
    """A define removed from [tool.scikit-build] stays in CMakeCache.txt, so
    CMake never sees it go: the build settings' text is in the hash, their
    comments not (docs/architecture/stores.md)."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    first = _cache_hash(repo, cxx, llvm)
    pyproject = repo / "pyproject.toml"
    text = pyproject.read_text()
    pyproject.write_text(
        text.replace("[tool.scikit-build]\n", "[tool.scikit-build]\n# A note.\n")
    )
    assert _cache_hash(repo, cxx, llvm) == first
    pyproject.write_text(text.replace('BUILD_EXTENSIONS = "json"\n', ""))
    assert _cache_hash(repo, cxx, llvm) != first


def test_an_edit_of_a_build_settings_override_changes_the_cache_hash(tmp_path):
    """The [[tool.scikit-build.overrides]] tables are build settings too: the
    macOS deployment target is one."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    first = _cache_hash(repo, cxx, llvm)
    pyproject = repo / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace('"27.0"', '"27.1"'))
    assert _cache_hash(repo, cxx, llvm) != first


def test_an_edit_of_the_presets_changes_the_cache_hash(tmp_path):
    """A full cache is saved once for its key and never refreshed: a preset's
    new cache variable rebuilds its folder, so the presets are in the key and
    the rebuilt folder is saved under a new one (run 46295199223 rebuilt
    DuckDB's test program from a full cache and saved nothing)."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    first = _cache_hash(repo, cxx, llvm)
    presets = repo / "engine" / "CMakePresets.json"
    presets.write_text(
        presets.read_text().replace(
            '"Release"', '"Release", "CMAKE_OSX_DEPLOYMENT_TARGET": "27.0"'
        )
    )
    assert _cache_hash(repo, cxx, llvm) != first


def test_a_tag_in_a_submodule_leaves_the_cache_hash(tmp_path):
    """git names a submodule's commit by `describe`, which upstream's tags and
    branches change at clone time: the hash takes the state, the commit and
    the path alone, so only another commit changes it."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    llvm = tmp_path / "llvm"
    _compiler(llvm / "bin", "clang++", "clang 23.1")
    first = _cache_hash(repo, cxx, llvm)
    _git(repo / "engine" / "sub", "tag", "v9.9.9")
    assert _cache_hash(repo, cxx, llvm) == first
    _git(repo / "engine" / "sub", "checkout", "-q", "HEAD~1")
    assert _cache_hash(repo, cxx, llvm) != first


def test_homebrews_llvm_is_in_the_cache_hash_without_its_variable(tmp_path):
    """With SQ_LLVM_ROOT unset, LLVM is Homebrew's: its clang++'s version is in
    the hash."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    prefix = tmp_path / "brew-llvm"
    _brew(tmp_path / "brew", prefix)
    env = {
        **{k: v for k, v in os.environ.items() if k != "SQ_LLVM_ROOT"},
        "CXX": str(cxx),
        "PATH": os.pathsep.join([str(tmp_path / "brew"), _bare_path(tmp_path)]),
    }
    hashes = []
    for version in ("clang 22.1", "clang 23.1"):
        _compiler(prefix / "bin", "clang++", version)
        done = _run_cache_hash(repo, env)
        assert done.returncode == 0, done.stdout + done.stderr
        hashes.append(done.stdout.strip())
    assert re.fullmatch(r"[0-9a-f]{40}", hashes[0])
    assert hashes[0] != hashes[1]


def test_no_llvm_is_a_hash_too(tmp_path):
    """Neither SQ_LLVM_ROOT nor Homebrew: the hash takes the words `no llvm`
    and the recipe passes."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    env = {
        **{k: v for k, v in os.environ.items() if k != "SQ_LLVM_ROOT"},
        "CXX": str(cxx),
        "PATH": _bare_path(tmp_path),
    }
    done = _run_cache_hash(repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert re.fullmatch(r"[0-9a-f]{40}", done.stdout.strip())


@pytest.mark.parametrize(
    "missing", [".gitmodules", "pyproject.toml", "engine/CMakePresets.json"]
)
def test_a_part_of_the_cache_hash_that_fails_prints_no_hash(tmp_path, missing):
    """A hash of part of its input would key a cache on less than it says:
    when a part fails, the recipe fails and prints nothing."""
    repo = _scratch_repo(tmp_path)
    cxx = _compiler(tmp_path / "bin", "cxx", "gcc 14.2")
    (repo / missing).unlink()
    env = {**os.environ, "CXX": str(cxx), "SQ_LLVM_ROOT": str(tmp_path / "llvm")}
    done = _run_cache_hash(repo, env)
    assert done.returncode != 0
    assert done.stdout == ""


def _hash_step(tmp_path: Path, just: str) -> tuple[int, str]:
    """The setup action's hash step, run with a fake `just` whose body is
    `just`; its exit status and what it wrote to GITHUB_OUTPUT."""
    [step] = [s for s in _steps(_load(SETUP)) if s.get("id") == "hash"]
    tools = tmp_path / "fake-just"
    tools.mkdir()
    fake = tools / "just"
    fake.write_text(f"#!/bin/sh\n{just}\n")
    fake.chmod(0o755)
    output = tmp_path / "output"
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env={
            "PATH": os.pathsep.join([str(tools), "/usr/bin", "/bin"]),
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, output.read_text() if output.exists() else ""


@pytest.mark.parametrize(
    "just",
    ["exit 1", "echo 'error: no recipe'", "echo " + "a" * 40 + "; exit 1"],
)
def test_the_hash_step_fails_when_the_hash_does(tmp_path, just):
    """An empty key would prefix-match every hash's cache of the job: the
    step fails, writing nothing, when `just runner cache-hash` fails or prints
    anything but 40 hex."""
    status, written = _hash_step(tmp_path, just)
    assert status != 0
    assert written == ""


def test_the_hash_step_writes_the_hash(tmp_path):
    """The same step passes on a hash of 40 hex, and writes it."""
    status, written = _hash_step(tmp_path, "echo " + "a" * 40)
    assert status == 0
    assert written == "hash=" + "a" * 40 + "\n"


def test_the_build_cache_is_restored_by_its_hash_alone():
    """A job restores its own hash's full cache, else its partial one, and
    nothing of another hash: the one restore key is the key with -partial
    (spec §4.3). Nothing uses actions/cache, which saves only after a pass."""
    restore = _restore()
    assert restore["uses"] == f"actions/cache/restore@{ACTIONS_CACHE}"
    assert restore["id"] == "restore"
    assert restore["with"]["key"] == CACHE_KEY
    assert restore["with"]["restore-keys"].strip() == f"{CACHE_KEY}-partial"
    assert [
        (path.name, step["uses"])
        for path, document in _documents()
        for step in _uses(document, "actions/cache@")
    ] == []


def test_the_cache_key_has_the_form_the_cleaning_knows():
    """The cleaning job reads a key's slot, hash and -partial by
    `_github_caches.KEY`: the key the setup action writes is of that form."""
    key = (
        CACHE_KEY.replace("${{ runner.os }}", "macOS")
        .replace("${{ runner.arch }}", "ARM64")
        .replace("${{ github.job }}", "macos-checks")
        .replace("${{ steps.hash.outputs.hash }}", "a" * 40)
    )
    assert "${{" not in key
    full = _github_caches.KEY.match(key)
    assert full
    assert (full["slot"], full["hash"], full["partial"]) == (
        "macOS-ARM64-macos-checks",
        "a" * 40,
        None,
    )
    partial = _github_caches.KEY.match(f"{key}-partial")
    assert partial
    assert partial["partial"] == "-partial"
    assert set(_saves()) == {"${{ inputs.key }}", "${{ inputs.key }}-partial"}


@pytest.mark.parametrize(
    ("matched", "restored"),
    [("KEY", "full"), ("KEY-partial", "partial"), ("", "none"), ("OTHER", "none")],
)
def test_the_restored_cache_is_named_by_its_matched_key(tmp_path, matched, restored):
    """The setup action says what it restored: the full cache, the partial
    one, or none, by the key actions/cache/restore matched."""
    [step] = [s for s in _steps(_load(SETUP)) if s.get("id") == "restored"]
    assert step["env"] == {
        "KEY": "${{ steps.restore.outputs.cache-primary-key }}",
        "MATCHED": "${{ steps.restore.outputs.cache-matched-key }}",
    }
    assert step["if"] == "inputs.cache == 'true'"
    output = tmp_path / "output"
    key = "build-macOS-ARM64-macos-checks-" + "a" * 40
    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        env={
            "PATH": os.environ["PATH"],
            "KEY": key,
            "MATCHED": matched.replace("KEY", key).replace("OTHER", "b" * 40),
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert output.read_text() == f"restored={restored}\n"
    outputs = _load(SETUP)["outputs"]
    assert outputs["cache-restored"]["value"] == (
        "${{ steps.restored.outputs.restored }}"
    )


SAVING_JOBS = {
    ("release-tier.yml", "macos-checks"),
    ("release-tier.yml", "macos-engine"),
    ("release-tier.yml", "macos-mutate"),
    ("release-tier.yml", "linux"),
    ("release-tier.yml", "wheels"),
    ("release-tier.yml", "windows-engine"),
    ("release-tier.yml", "windows"),
    ("release-tier.yml", "windows-wheels"),
    ("site.yml", "build"),
}
"""The jobs that restore the build cache, so save it."""


def test_every_job_that_restores_the_cache_saves_it_last():
    """Each job whose setup restores the cache saves it in its last step,
    however the job ended, with the setup's key and what it restored; a job
    that restores nothing saves nothing."""
    saving = set()
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in _load(path)["jobs"].items():
            steps = job.get("steps", [])
            setups = [s for s in steps if s.get("uses") == "./.github/actions/setup"]
            saves = [
                s for s in steps if s.get("uses") == "./.github/actions/save-cache"
            ]
            if not setups or setups[0].get("with", {}).get("cache") == "false":
                assert saves == [], (path.name, name)
                continue
            saving.add((path.name, name))
            assert setups[0].get("id") == "setup", (path.name, name)
            assert saves == [steps[-1]], (path.name, name)
            assert steps[-1]["if"] == "always()"
            assert steps[-1]["with"] == {
                "key": "${{ steps.setup.outputs.cache-key }}",
                "restored": "${{ steps.setup.outputs.cache-restored }}",
                "status": "${{ job.status }}",
            }
    assert saving == SAVING_JOBS


def test_the_save_action_takes_the_key_what_was_restored_and_the_status():
    """Its three inputs are required, and it first puts ccache's statistics
    in the job's summary, where the hit rate is read (spec §4.6), without
    failing a job that has no ccache."""
    action = _load(SAVE_CACHE)
    assert action["runs"]["using"] == "composite"
    assert {name: spec["required"] for name, spec in action["inputs"].items()} == {
        "key": True,
        "restored": True,
        "status": True,
    }
    assert action["runs"]["steps"][0]["run"] == (
        'ccache --show-stats | tee -a "$GITHUB_STEP_SUMMARY" || true'
    )
    for step in _saves().values():
        assert step["uses"] == f"actions/cache/save@{ACTIONS_CACHE}"


def _statistics_step(tmp_path: Path, ccache: str | None) -> tuple[int, str, str]:
    """The save action's first step under the runner's shell, with a fake
    `ccache` printing `ccache`, or none; its status, log and summary.

    Its PATH is one directory holding `tee` and the fake alone: a system
    directory may hold a real ccache (apt puts one in /usr/bin)."""
    tools = tmp_path / "stats-bin"
    tools.mkdir()
    tee = shutil.which("tee")
    bash = shutil.which("bash")
    assert tee and bash
    (tools / "tee").symlink_to(tee)
    if ccache is not None:
        fake = tools / "ccache"
        fake.write_text(f"#!/bin/sh\necho '{ccache}'\n")
        fake.chmod(0o755)
    summary = tmp_path / "summary"
    summary.write_text("before\n")
    done = subprocess.run(
        [
            bash,
            "--noprofile",
            "--norc",
            "-eo",
            "pipefail",
            "-c",
            _load(SAVE_CACHE)["runs"]["steps"][0]["run"],
        ],
        env={"PATH": str(tools), "GITHUB_STEP_SUMMARY": str(summary)},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout, summary.read_text()


def test_ccaches_statistics_reach_the_log_and_the_summary(tmp_path):
    """`gh` reads a job's log, not its summary: the statistics go to both,
    the summary appended to."""
    status, log, summary = _statistics_step(tmp_path, "Hits: 99")
    assert status == 0
    assert log == "Hits: 99\n"
    assert summary == "before\nHits: 99\n"


def test_a_job_without_ccache_passes_the_statistics_step(tmp_path):
    """A runner with no ccache passes the step, its summary as it was."""
    status, log, summary = _statistics_step(tmp_path, None)
    assert status == 0
    assert log == ""
    assert summary == "before\n"


def test_a_job_without_a_cache_prints_no_statistics():
    """A job that keeps no cache (the Linux wheels) has nothing to report:
    the step is skipped, so the runner's unused ccache prints no zeros."""
    assert _load(SAVE_CACHE)["runs"]["steps"][0]["if"] == "inputs.key != ''"


ZERO_STATS = "ccache --zero-stats || true"
"""The setup action's step that starts this run's ccache statistics."""


def test_the_statistics_are_this_runs_own():
    """ccache's counters travel in the restored cache: the setup zeroes them
    right after the restore, where the cache is on, before anything builds."""
    steps = _steps(_load(SETUP))
    restore = steps.index(_restore())
    [zero] = [s for s in steps if s.get("run") == ZERO_STATS]
    sync = next(s for s in steps if s.get("run") == "uv sync --locked")
    assert steps.index(zero) == restore + 1
    assert steps.index(zero) < steps.index(sync)
    assert zero["if"] == "inputs.cache == 'true'"
    assert zero["shell"] == "bash"


@pytest.mark.parametrize("present", [True, False])
def test_the_zeroing_step_passes_with_or_without_ccache(tmp_path, present):
    """Under the runner's shell, with a ccache it zeroes, and with none on
    PATH (no system directory: apt puts one in /usr/bin) the step passes."""
    tools = tmp_path / "zero-bin"
    tools.mkdir()
    called = tmp_path / "called"
    if present:
        fake = tools / "ccache"
        fake.write_text(f"#!/bin/sh\necho \"$@\" > '{called}'\n")
        fake.chmod(0o755)
    bash = shutil.which("bash")
    assert bash
    [zero] = [
        s["run"] for s in _steps(_load(SETUP)) if "--zero-stats" in s.get("run", "")
    ]
    done = subprocess.run(
        [bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", zero],
        env={"PATH": str(tools)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    if present:
        assert called.read_text() == "--zero-stats\n"
    else:
        assert not called.exists()


def test_only_a_run_on_main_saves():
    """A tag's or a branch's run reads main's caches and saves none (spec
    §4.3), and a job whose setup restored nothing has no key to save."""
    saves = _saves()
    assert len(saves) == 2
    for step in saves.values():
        assert "github.ref == 'refs/heads/main'" in step["if"]
        assert "inputs.key != ''" in step["if"]


def test_a_passed_job_saves_the_full_cache_and_a_failed_one_the_partial():
    """A passed job saves the full cache unless it restored it; a failed one
    saves the partial only when it restored nothing, so a failing round is
    not cold again and a partial never replaces a full one (spec §4.3)."""
    saves = _saves()
    on_main = "inputs.key != '' && github.ref == 'refs/heads/main'"
    assert saves["${{ inputs.key }}"]["if"] == (
        f"{on_main} && inputs.status == 'success' && inputs.restored != 'full'"
    )
    assert saves["${{ inputs.key }}-partial"]["if"] == (
        f"{on_main} && inputs.status != 'success' && inputs.restored == 'none'"
    )


def test_the_cache_is_saved_under_the_paths_it_is_restored_from():
    """actions/cache versions a cache by its path list: a save under another
    list, or the same in another order, is never found by the restore."""
    assert _restore()["with"]["path"].splitlines() == CACHE_PATHS
    for step in _saves().values():
        assert step["with"]["path"] == _restore()["with"]["path"]


def test_ccache_works_in_the_directory_the_cache_holds(tmp_path):
    """The directory the setup action gives ccache (`CCACHE_DIR`) is the
    first path the restore and both saves name: else the cache would hold
    an empty directory and ccache would start cold each run."""
    [step] = [s for s in _steps(_load(SETUP)) if "CCACHE_DIR=" in s.get("run", "")]
    env_file = tmp_path / "env"
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env={"RUNNER_TEMP": "/runner/temp", "GITHUB_ENV": str(env_file)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    exported = env_file.read_text().strip().removeprefix("CCACHE_DIR=")
    for paths in [
        _restore()["with"]["path"],
        *(s["with"]["path"] for s in _saves().values()),
    ]:
        first = paths.splitlines()[0].replace("${{ runner.temp }}", "/runner/temp")
        assert first == exported


def _wheels_steps() -> list[dict[str, Any]]:
    """The steps of the release tier's `wheels` job."""
    return _load(RELEASE_TIER)["jobs"]["wheels"]["steps"]


def test_the_linux_wheels_install_no_tools_they_do_not_use():
    """cibuildwheel builds in its container: the runner needs none of the C++
    tools, so the setup skips them there; macOS builds on the runner."""
    setup = next(s for s in _wheels_steps() if s.get("id") == "setup")
    assert setup["with"]["tools"] == "${{ runner.os == 'macOS' }}"
    steps = {step["run"]: step for step in _steps(_load(SETUP)) if "run" in step}
    tools = [run for run in steps if run.startswith("just runner tools")]
    assert tools == ['just runner tools "${{ runner.arch }}"']
    assert steps[tools[0]]["if"] == "inputs.tools == 'true'"
    assert _load(SETUP)["inputs"]["tools"]["default"] == "true"


def test_the_linux_wheels_are_built_cold():
    """The manylinux_2_28 image's ccache, 3.7.7 from EPEL 8, fails with its
    GCC 14 (`cc1plus: error: to generate dependencies you must specify
    either '-M' or '-MM'`, run 46295206013), and spec §4.5 drops the piece
    that does not pay: cibuildwheel gets no ccache, and the Linux legs
    neither restore nor save a cache, which would hold nothing."""
    step = next(s for s in _wheels_steps() if "cibuildwheel" in s.get("uses", ""))
    env = step.get("env", {})
    for name in (
        "CIBW_ENVIRONMENT_LINUX",
        "CIBW_BEFORE_ALL_LINUX",
        "CIBW_BEFORE_TEST_LINUX",
    ):
        assert name not in env
    assert not any(s.get("run", "").startswith("mkdir -p") for s in _wheels_steps())
    setup = next(s for s in _wheels_steps() if s.get("id") == "setup")
    assert setup["with"]["cache"] == "${{ runner.os == 'macOS' }}"
