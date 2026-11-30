"""The workflows made of small pieces (docs/specs/github-actions.md): one piece
in one place, and the steps every job shares."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from validation import _places

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
ACTIONS = REPO / ".github" / "actions"


def load(name: str) -> dict[str, Any]:
    """A workflow by its name, or an action by `actions/<name>`."""
    if name.startswith("actions/"):
        return yaml.safe_load((REPO / ".github" / name / "action.yml").read_text())
    return yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text())


def on(workflow: dict[str, Any]) -> dict[str, Any]:
    """A workflow's triggers: YAML 1.1 reads the key `on` as True."""
    return workflow.get("on", workflow.get(True)) or {}


def job(name: str) -> dict[str, Any]:
    """The one job of a workflow."""
    (found,) = load(name)["jobs"].values()
    return found


def runs(steps: list[dict[str, Any]]) -> list[str]:
    """Each step's `run`, or the action it uses."""
    return [step.get("run") or step.get("uses", "") for step in steps]


def test_run_takes_the_words_as_its_inputs():
    """Started by hand or called by an assembly, with the same inputs."""
    triggers = on(load("run"))
    assert list(triggers) == ["workflow_dispatch", "workflow_call"]
    names = ["place", "task", "types", "depth", "options"]
    for trigger in triggers.values():
        assert list(trigger["inputs"]) == names
        assert {i["type"] for i in trigger["inputs"].values()} == {"string"}
        assert [i["required"] for i in trigger["inputs"].values()] == [
            *(True, True, True),
            *(False, False),
        ]


def test_run_is_one_job_named_as_its_command():
    """Its name is the command it runs (§3.1)."""
    assert job("run")["name"] == (
        "${{ inputs.place }}_${{ inputs.task }}_${{ inputs.types }}"
    )


@pytest.mark.parametrize("name", ["run"])
def test_a_place_runs_on_its_own_runner(name):
    """The workflow's map is the table's: GitHub reads no Python."""
    text = job(name)["runs-on"]
    found = re.fullmatch(r"\$\{\{ fromJSON\('(.*)'\)\[inputs\.place\] \}\}", text)
    assert found
    assert json.loads(found[1]) == {n: p.runner for n, p in _places.PLACES.items()}


def test_run_hands_the_words_over_as_data():
    """Never in a line's text, where an input would be code."""
    (step,) = [s for s in job("run")["steps"] if "just runner run" in s.get("run", "")]
    assert step["env"] == {
        "SQ_PLACE": "${{ inputs.place }}",
        "SQ_TASK": "${{ inputs.task }}",
        "SQ_TYPES": "${{ inputs.types }}",
        "SQ_DEPTH": "${{ inputs.depth || 'fast' }}",
        "SQ_OPTIONS": "${{ inputs.options }}",
    }
    assert step["run"] == (
        'just runner run "$RUNNER_TEMP/table/rows.json" 2>&1 '
        '| tee "$RUNNER_TEMP/run.log"'
    )


def test_no_line_holds_an_input():
    """In any workflow or action, but the runner's own facts."""
    held = []
    for path in [*WORKFLOWS.glob("*.yml"), *ACTIONS.glob("*/action.yml")]:
        for line in path.read_text().splitlines():
            if re.match(r"\s*(- )?run:", line):
                for found in re.findall(r"\$\{\{ ([^}]*) \}\}", line):
                    if found not in ("runner.os", "runner.arch"):
                        held.append((path.name, found))
    assert held == []


def test_the_rows_are_kept_however_the_run_ended():
    """A run's table is read from them (§4)."""
    (step,) = [
        s
        for s in job("run")["steps"]
        if s.get("with", {}).get("name", "").startswith("table-")
    ]
    assert step["if"] == "always()"
    assert step["with"]["path"] == "${{ runner.temp }}/table"
    assert step["with"]["name"] == (
        "table-${{ inputs.place }}-${{ inputs.task }}-${{ inputs.types }}"
    )


def test_the_skipped_tests_are_in_the_summary():
    """Whatever a test skips is said (the testing page)."""
    (step,) = [s for s in job("run")["steps"] if "^SKIPPED" in s.get("run", "")]
    assert step["if"] == "always()"
    assert '"$RUNNER_TEMP/run.log"' in step["run"]


def test_a_failed_windows_run_keeps_what_debugging_it_needs():
    """The crash dumps, the programs and their symbols."""
    (step,) = [
        s
        for s in job("run")["steps"]
        if s.get("with", {}).get("name", "").startswith("debug-")
    ]
    assert step["if"] == "failure() && runner.os == 'Windows'"
    for path in ("${{ runner.temp }}/dumps", "engine/build/*/*.pdb", "build/*/*.map"):
        assert path in step["with"]["path"].splitlines()


def test_the_machine_is_checked_before_any_tool():
    """Another processor under a runner's name stops the job first; then the
    place's environment, its tools, and MSVC's environment, which the cache's
    hash reads through the compiler stamp."""
    steps = load("actions/prepare")["runs"]["steps"]
    order = [
        "extractions/setup-just",
        'just runner check "${{ runner.os }}" "${{ runner.arch }}"',
        'just runner env "$PLACE"',
        'just runner tools "${{ runner.arch }}"',
        'just runner msvc "${{ runner.arch }}"',
        "git submodule update --init",
        "git -C engine/duckdb-python submodule update --init external/duckdb",
    ]
    found = runs(steps)
    at = [next(i for i, s in enumerate(found) if s.startswith(o)) for o in order]
    assert at == sorted(at)
    uses = [i for i, s in enumerate(found) if s.startswith("just runner")]
    assert uses[0] == at[1]


def test_the_place_is_handed_over_as_data():
    """`prepare`'s input is a step's environment."""
    steps = load("actions/prepare")["runs"]["steps"]
    (step,) = [s for s in steps if s.get("run", "").startswith("just runner env")]
    assert step["env"] == {"PLACE": "${{ inputs.place }}"}


def test_tools_are_left_out_where_a_container_builds():
    """The Linux wheels build in cibuildwheel's."""
    steps = load("actions/prepare")["runs"]["steps"]
    for step in steps:
        if re.match("just runner (tools|msvc)", step.get("run", "")):
            assert "inputs.tools == 'true'" in step["if"]


def ccache(tmp_path: Path, processor: str, content: bytes):
    """Run the script that gets Linux's ccache, `curl` giving `content`."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tmp_path / "served").write_bytes(content)
    (tools / "curl").write_text(
        "#!/bin/bash\n"
        f'printf "%s\\n" "$@" >> "{tmp_path}/asked"\n'
        'while [ "$1" != --output ]; do shift; done\n'
        f'cp "{tmp_path}/served" "$2"\n'
    )
    (tools / "uname").write_text(f"#!/bin/sh\necho {processor}\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    return subprocess.run(
        ["bash", str(REPO / "validation" / "linux_ccache.sh"), str(tmp_path / "to")],
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("processor", ["x86_64", "aarch64"])
def test_a_ccache_that_is_not_the_pinned_one_is_refused(tmp_path, processor):
    """Other bytes under its name are never unpacked."""
    done = ccache(tmp_path, processor, b"other bytes")
    assert done.returncode != 0
    assert "not the pinned ccache 4.14.3" in done.stdout + done.stderr
    assert not (tmp_path / "to" / "ccache").exists()
    asked = (tmp_path / "asked").read_text()
    assert f"v4.14.3/ccache-4.14.3-linux-{processor}-musl-static.tar.xz" in asked


def test_a_processor_with_no_ccache_is_refused(tmp_path):
    """Nothing is asked of the network."""
    done = ccache(tmp_path, "riscv64", b"")
    assert done.returncode != 0
    assert "Fix:" in done.stdout + done.stderr
    assert not (tmp_path / "asked").exists()


def test_linuxs_ccache_is_the_specs(tmp_path):
    """The two digests of §6.6, read from the release."""
    text = (REPO / "validation" / "linux_ccache.sh").read_text()
    assert re.findall(r"\b[0-9a-f]{64}\b", text) == [
        "d553fac006ed93a37342cee9228cf4e13dd66690fa1a8075c54c7bace9b72ae6",
        "f13e56bdb02f62b6f08f54ac527a0a7674dff22ea607167f33621fe2f2ded37b",
    ]


def test_the_pinned_ccache_is_unpacked(tmp_path):
    """The program alone, from the archive whose digest is the one named."""
    folder = tmp_path / "ccache-4.14.3-linux-x86_64-musl-static"
    folder.mkdir()
    (folder / "ccache").write_text("#!/bin/sh\necho ccache version 4.14.3\n")
    (folder / "ccache").chmod(0o755)
    archive = tmp_path / "made.tar.xz"
    subprocess.run(
        ["tar", "-cJf", str(archive), "-C", str(tmp_path), folder.name], check=True
    )
    content = archive.read_bytes()
    script = (REPO / "validation" / "linux_ccache.sh").read_text()
    digest = hashlib.sha256(content).hexdigest()
    tried = tmp_path / "script"
    tried.mkdir()
    changed = re.sub(r"\bd553[0-9a-f]{60}\b", digest, script)
    assert changed != script
    (tried / "linux_ccache.sh").write_text(changed)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "curl").write_text(
        '#!/bin/bash\nwhile [ "$1" != --output ]; do shift; done\n'
        f'cp "{archive}" "$2"\n'
    )
    (tools / "uname").write_text("#!/bin/sh\necho x86_64\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    done = subprocess.run(
        ["bash", str(tried / "linux_ccache.sh"), str(tmp_path / "to")],
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "ccache version 4.14.3" in done.stdout
    assert os.access(tmp_path / "to" / "ccache", os.X_OK)


def test_linuxs_runners_take_the_pinned_ccache():
    """One version everywhere: Ubuntu's own is older."""
    text = (REPO / "just" / "tools.just").read_text()
    assert "bash validation/linux_ccache.sh" in text
    (apt,) = re.findall(r"apt-get install .*", text)
    assert "ccache" not in apt.split()
