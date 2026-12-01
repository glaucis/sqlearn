"""The workflows made of small pieces (docs/specs/archived/github-actions.md): one piece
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


@pytest.mark.parametrize("name", ["run", "wheels"])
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
        'just runner run "$RUNNER_TEMP/table" 2>&1 | tee "$RUNNER_TEMP/run.log"'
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


CACHE = "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
"""The commit `actions/cache` is pinned to: its restore and save halves."""

DUCKDB_PATH = "${{ runner.temp }}/ccache-duckdb"
OURS_PATH = "${{ runner.temp }}/ccache"
SLOT_KEY = "sqlearn-${{ inputs.place }}-${{ inputs.slot }}-"


def steps(name: str) -> list[dict[str, Any]]:
    """The steps of a composite action."""
    return load(f"actions/{name}")["runs"]["steps"]


def using(name: str, half: str) -> dict[str, dict[str, Any]]:
    """The `actions/cache/<half>` steps of an action, by the path each keeps."""
    found = [
        s for s in steps(name) if s.get("uses", "").startswith(f"actions/cache/{half}@")
    ]
    assert [s["uses"] for s in found] == [f"actions/cache/{half}@{CACHE}"] * 2
    return {s["with"]["path"]: s for s in found}


def test_duckdbs_layer_is_restored_by_its_own_key_alone():
    """Named after the compiler, DuckDB's commit and the place: another's would
    be of no use, so no key is tried by its beginning."""
    restore = using("cache-restore", "restore")[DUCKDB_PATH]
    assert restore["with"]["key"] == (
        "duckdb-${{ inputs.toolchain || inputs.place }}-${{ steps.hash.outputs.hash }}"
    )
    assert "restore-keys" not in restore["with"]


def test_sqlearns_layer_is_the_newest_of_its_slot():
    """GitHub gives the newest that begins so (§6.5)."""
    restore = using("cache-restore", "restore")[OURS_PATH]
    assert restore["with"]["restore-keys"].strip() == SLOT_KEY
    assert restore["with"]["key"] == (
        SLOT_KEY + "${{ github.run_id }}-${{ github.run_attempt }}"
    )


def test_the_layers_are_saved_under_what_they_are_restored_from():
    """`actions/cache` versions a cache by its paths."""
    restored = using("cache-restore", "restore")
    saved = using("cache-save", "save")
    assert set(saved) == set(restored) == {DUCKDB_PATH, OURS_PATH}
    assert saved[OURS_PATH]["with"]["key"] == restored[OURS_PATH]["with"]["key"]
    assert saved[DUCKDB_PATH]["with"]["key"] == "${{ inputs.duckdb-key }}"
    outputs = load("actions/cache-restore")["outputs"]
    assert outputs["duckdb-key"]["value"] == (
        "${{ steps.duckdb.outputs.cache-primary-key }}"
    )


def test_only_a_passed_run_on_main_saves():
    """A failed one leaves the good cache as it is (§6.5)."""
    good = "github.ref == 'refs/heads/main' && inputs.status == 'success'"
    saved = using("cache-save", "save")
    assert saved[OURS_PATH]["if"] == good
    assert saved[DUCKDB_PATH]["if"] == (
        f"{good} && inputs.fills == 'true' && inputs.duckdb-restored != 'true'"
    )


def test_the_copies_go_before_the_save():
    """Trimmed, and counted again, or the size it holds would not be true."""
    found = runs(steps("cache-save"))
    trim, count = (
        found.index("just runner stores trim"),
        found.index("ccache --cleanup"),
    )
    saves = [i for i, s in enumerate(found) if s.startswith("actions/cache/save@")]
    assert trim < count < min(saves)


def test_the_statistics_are_this_runs_own_in_the_layers():
    """The counters travel inside the restored store: zeroed once ccache knows
    its folder, printed before anything is dropped."""
    found = runs(steps("cache-restore"))
    last = max(i for i, s in enumerate(found) if s.startswith("actions/cache/restore@"))
    told = found.index("just runner stores env")
    assert last < told < found.index("ccache --zero-stats")
    saving = runs(steps("cache-save"))
    stats = 'ccache --show-stats --verbose | tee -a "$GITHUB_STEP_SUMMARY"'
    assert saving.index(stats) < saving.index("just runner stores trim")


@pytest.mark.parametrize(
    ("just", "code", "written"),
    [
        (f"echo {'a' * 40}", 0, f"hash={'a' * 40}\n"),
        ("exit 1", 1, ""),
        ("echo", 1, ""),
        ("echo abc", 1, ""),
    ],
)
def test_no_hash_is_no_key(tmp_path, just, code, written):
    """An empty or short one would find another hash's cache."""
    (step,) = [s for s in steps("cache-restore") if s.get("id") == "hash"]
    fake = tmp_path / "just"
    fake.write_text(f"#!/bin/sh\n{just}\n")
    fake.chmod(0o755)
    out = tmp_path / "out"
    out.touch()
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(out),
        },
        check=False,
    )
    assert bool(done.returncode) == bool(code)
    assert out.read_text() == written


def test_a_run_restores_its_machines_slot():
    """A piece alone reads the proof's, whose build it shares."""
    (step,) = [s for s in job("run")["steps"] if s.get("id") == "cache"]
    assert step["uses"] == "./.github/actions/cache-restore"
    assert step["with"] == {
        "place": "${{ inputs.place }}",
        "slot": "${{ inputs.task == 'verify' && inputs.types || 'proof' }}",
        "fills": "${{ inputs.task == 'verify' && inputs.types == 'proof' }}",
    }


def test_a_whole_machine_alone_saves_its_slot():
    """One piece's run would replace a good cache by a part of it; and the
    proof, which builds both of DuckDB's builds, alone fills its layer."""
    last = job("run")["steps"][-1]
    assert last["uses"] == "./.github/actions/cache-save"
    assert last["if"] == "always() && inputs.task == 'verify'"
    assert last["with"] == {
        "place": "${{ inputs.place }}",
        "slot": "${{ inputs.types }}",
        "fills": "${{ inputs.types == 'proof' }}",
        "duckdb-key": "${{ steps.cache.outputs.duckdb-key }}",
        "duckdb-restored": "${{ steps.cache.outputs.duckdb-restored }}",
        "status": "${{ job.status }}",
    }


def test_the_cleaning_is_one_recipe_by_hand_or_called():
    """The one workflow that may delete a cache; it needs uv and just alone."""
    workflow = load("clean")
    assert list(on(workflow)) == ["workflow_dispatch", "workflow_call"]
    assert workflow["permissions"] == {"contents": "read"}
    cleaning = job("clean")
    assert cleaning["permissions"] == {"contents": "read", "actions": "write"}
    assert cleaning["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert [s["run"] for s in cleaning["steps"] if "run" in s] == [
        "just clean local caches"
    ]
    (uv,) = [
        s
        for s in cleaning["steps"]
        if s.get("uses", "").startswith("astral-sh/setup-uv@")
    ]
    assert uv["with"] == {"enable-cache": False}


def wheel_steps() -> dict[str, dict[str, Any]]:
    """The wheels' steps by their run, or the action each uses."""
    return dict(zip(runs(job("wheels")["steps"]), job("wheels")["steps"], strict=True))


def test_a_wheel_is_one_places():
    """By hand or called; cold when it is a release's."""
    triggers = on(load("wheels"))
    assert list(triggers) == ["workflow_dispatch", "workflow_call"]
    for trigger in triggers.values():
        assert list(trigger["inputs"]) == ["place", "cold"]
        assert trigger["inputs"]["place"]["type"] == "string"
        assert trigger["inputs"]["cold"]["type"] == "boolean"
        assert trigger["inputs"]["cold"]["default"] is False
    assert job("wheels")["name"] == "${{ inputs.place }}_build_package"


def test_a_cold_wheel_is_compiled_from_source_alone():
    """What users install holds nothing an earlier run left (§6.6): ccache is
    off, in the container too, and no layer is restored or saved."""
    found = wheel_steps()
    off = [s for r, s in found.items() if "CCACHE_DISABLE=1" in r]
    assert [s["if"] for s in off] == [
        "inputs.cold",
        "inputs.cold && runner.os == 'Linux'",
    ]
    assert [s["run"] for s in off] == [
        'echo "CCACHE_DISABLE=1" >> "$GITHUB_ENV"',
        'echo "CIBW_ENVIRONMENT_LINUX=CCACHE_DISABLE=1" >> "$GITHUB_ENV"',
    ]
    cached = [
        "./.github/actions/cache-restore",
        "./.github/actions/cache-save",
        "just runner stores container",
    ]
    for name in cached:
        assert "!inputs.cold" in found[name]["if"], name


def test_the_linux_wheels_take_the_pinned_ccache():
    """The image's own, 3.7.7 from EPEL 8, fails with its GCC 14 (run
    46295206013); the pinned one is the runner's, which the container sees."""
    found = wheel_steps()
    get = 'bash validation/linux_ccache.sh "$RUNNER_TEMP/ccache-bin"'
    path = 'echo "$RUNNER_TEMP/ccache-bin" >> "$GITHUB_PATH"'
    order = list(found)
    assert (
        found[get]["if"] == found[path]["if"] == "!inputs.cold && runner.os == 'Linux'"
    )
    assert order.index(get) < order.index("./.github/actions/cache-restore")
    told = found["just runner stores container"]
    assert told["env"] == {
        "RESTORED": "${{ steps.cache.outputs.duckdb-restored }}",
        "FILLS": "true",
    }
    assert order.index("just runner stores container") < next(
        i for i, name in enumerate(order) if "pypa/cibuildwheel" in name
    )


def test_the_containers_compiler_is_in_the_key():
    """cibuildwheel's commit pins its image, so a new one starts a new layer."""
    (wheel,) = [s for r, s in wheel_steps().items() if "cibuildwheel@" in r]
    pin = wheel["uses"].partition("@")[2]
    said = f'echo "SQ_TOOLCHAIN=cibuildwheel {pin}" >> "$GITHUB_ENV"'
    assert wheel_steps()[said]["if"] == "runner.os == 'Linux'"
    order = list(wheel_steps())
    assert order.index(said) < order.index("./.github/actions/cache-restore")


def test_a_wheels_layers():
    """Linux's DuckDB is the container's, filled here; elsewhere the proof's."""
    found = wheel_steps()
    linux = (
        "${{ runner.os == 'Linux' && format('manylinux-{0}', "
        "runner.arch == 'X64' && 'x64' || 'arm64') || '' }}"
    )
    assert found["./.github/actions/cache-restore"]["with"] == {
        "place": "${{ inputs.place }}",
        "slot": "wheel",
        "toolchain": linux,
        "fills": "${{ runner.os == 'Linux' }}",
    }
    last = job("wheels")["steps"][-1]
    assert (
        last is found["./.github/actions/cache-save"]
        or last == found["./.github/actions/cache-save"]
    )
    assert last["if"] == "always() && !inputs.cold"
    assert last["with"]["slot"] == "wheel"
    assert last["with"]["fills"] == "${{ runner.os == 'Linux' }}"


def test_what_the_container_wrote_is_given_back():
    """It writes as root, and the runner must read it to save it."""
    back = 'sudo chown -R "$(id -u)" "$RUNNER_TEMP/ccache" "$RUNNER_TEMP/ccache-duckdb"'
    found = wheel_steps()
    assert found[back]["if"] == "always() && !inputs.cold && runner.os == 'Linux'"
    order = list(found)
    assert order.index(back) < order.index("./.github/actions/cache-save")


def test_the_linux_wheels_runner_gets_no_tools():
    """cibuildwheel builds in its container."""
    assert wheel_steps()["./.github/actions/prepare"]["with"] == {
        "place": "${{ inputs.place }}",
        "tools": "${{ runner.os != 'Linux' }}",
    }


def test_a_wheel_is_kept_with_its_map():
    """For the release: the wheel and the crash report's map, seven days."""
    found = wheel_steps()
    assert found["just build local package deep"]["if"] == "runner.os != 'Linux'"
    maps = "just release assets dist/*.whl build/*/_duckdb.map assets"
    assert found[maps]["if"] == "runner.os != 'Linux'"
    maps = "just release assets dist/*.whl dist/_duckdb.map assets"
    assert found[maps]["if"] == "runner.os == 'Linux'"
    (keep,) = [
        s
        for s in job("wheels")["steps"]
        if s.get("with", {}).get("name", "").startswith("release-")
    ]
    assert keep["with"] == {
        "name": "release-${{ inputs.place }}",
        "path": "assets/",
        "if-no-files-found": "error",
        "retention-days": 7,
    }


def test_a_wheels_row_is_written_however_it_ended():
    """The Mac reads it as any run's."""
    row = wheel_steps()['just runner row "$RUNNER_TEMP/table"']
    assert row["if"] == "always()"
    assert row["env"] == {
        "SQ_PLACE": "${{ inputs.place }}",
        "SQ_STATUS": "${{ job.status }}",
    }
    (table,) = [
        s
        for s in job("wheels")["steps"]
        if s.get("with", {}).get("name", "").startswith("table-")
    ]
    assert table["if"] == "always()"
    assert table["with"]["name"] == "table-${{ inputs.place }}-build-package"


PUSH = (
    "format lint spelling links lockfile secrets devdata docstrings "
    "commits attribution workflows leftovers files"
)
"""The checks on each push (§5.2): those that need no build."""


def test_the_checks_start_on_a_push_to_any_branch():
    """And in no other way; a new push ends the one before it."""
    workflow = load("checks")
    assert on(workflow) == {"push": {"branches": ["**"]}}
    assert workflow["concurrency"] == {
        "group": "checks-${{ github.ref }}",
        "cancel-in-progress": "${{ github.ref != 'refs/heads/main' }}",
    }


def test_a_push_is_checked_by_what_needs_no_build():
    """The floor: the proof is verify, started by hand (§5.2)."""
    (step,) = [
        s
        for s in job("checks")["steps"]
        if s.get("run", "").startswith("just check local")
    ]
    assert step["run"] == f"just check local {PUSH} deep"
    # On a branch, every commit main does not have: a push that followed at
    # once, or one that failed, would leave the earlier one's unread.
    assert step["env"] == {
        "SQ_BASE": (
            "${{ github.ref == 'refs/heads/main' && github.event.before || '' }}"
        )
    }


def test_a_push_builds_nothing():
    """The tools' groups alone are installed, and no `uv run` installs the
    project, which would build DuckDB; no cache is kept."""
    found = runs(job("checks")["steps"])
    sync = (
        "uv sync --locked --only-group lint --only-group docs "
        "--only-group test --only-group build"
    )
    quiet = 'echo "UV_NO_SYNC=1" >> "$GITHUB_ENV"'
    order = [sync, quiet, f"just check local {PUSH} deep"]
    assert [r for r in found if r in order] == order
    assert not [r for r in found if "cache" in r or "build local" in r]
    assert job("checks")["runs-on"] == _places.PLACES["macos-arm64"].runner
    (checkout,) = [s for s in job("checks")["steps"] if "checkout" in s.get("uses", "")]
    assert checkout["with"]["fetch-depth"] == 0


def test_the_vulnerabilities_are_looked_up_weekly():
    """What they are changes with the outside world, not with a commit."""
    workflow = load("weekly")
    assert list(on(workflow)) == ["schedule"]
    ((cron,),) = [entry.values() for entry in on(workflow)["schedule"]]
    assert re.fullmatch(r"\d+ \d+ \* \* 1", cron)
    assert runs(job("weekly")["steps"])[-1] == "just check local vulnerabilities"


def test_nothing_else_starts_by_itself():
    """The builds and `verify` start by a person alone (§5.1)."""
    alone = {"workflow_dispatch", "workflow_call"}
    started = {
        path.stem: set(on(load(path.stem))) - alone for path in WORKFLOWS.glob("*.yml")
    }
    assert {name: how for name, how in started.items() if how} == {
        "site": {"push"},
        "checks": {"push"},
        "weekly": {"schedule"},
    }
    assert on(load("site"))["push"] == {"branches": ["main"]}


def jobs(name: str) -> dict[str, Any]:
    """A workflow's jobs."""
    return load(name)["jobs"]


def test_the_scan_sees_each_compile():
    """CodeQL reads what the compiler compiles: a cached object is unseen, so
    the scan restores no layer, ccache is off, and it keeps no cache of its own
    (219 MB a scan)."""
    scan = job("scan")
    assert list(on(load("scan"))) == ["workflow_dispatch", "workflow_call"]
    assert scan["permissions"] == {"contents": "read", "security-events": "write"}
    assert scan["env"] == {"CCACHE_DISABLE": "1"}
    found = runs(scan["steps"])
    assert not [r for r in found if "cache-" in r]
    (init,) = [s for s in scan["steps"] if "codeql-action/init@" in s.get("uses", "")]
    assert init["with"]["trap-caching"] is False
    assert init["with"]["build-mode"] == "manual"
    order = ["init@", "just preset=release build local engine", "analyze@"]
    at = [next(i for i, r in enumerate(found) if o in r) for o in order]
    assert at == sorted(at)


def test_the_site_takes_the_two_layers():
    """Built as the Linux release is, its own layer saved; it never fills
    DuckDB's, which the proof does."""
    found = dict(
        zip(
            runs(jobs("site")["build"]["steps"]),
            jobs("site")["build"]["steps"],
            strict=True,
        )
    )
    assert found["./.github/actions/prepare"]["with"] == {"place": "linux-x64"}
    assert found["./.github/actions/cache-restore"]["with"] == {
        "place": "linux-x64",
        "slot": "site",
        "fills": "false",
    }
    save = jobs("site")["build"]["steps"][-1]
    assert save["uses"] == "./.github/actions/cache-save"
    assert save["if"] == "always()"
    assert (save["with"]["slot"], save["with"]["fills"]) == ("site", "false")


def test_the_site_is_built_then_deployed():
    """By a push to main or by hand."""
    assert on(load("site")) == {
        "push": {"branches": ["main"]},
        "workflow_dispatch": None,
    }
    assert jobs("site")["deploy"]["needs"] == "build"
    assert jobs("site")["deploy"]["permissions"] == {
        "pages": "write",
        "id-token": "write",
    }


@pytest.mark.parametrize(
    ("name", "needs"),
    [("verify", ["matrix", "machines", "wheels"]), ("site", ["build"])],
)
def test_what_saves_ends_with_the_cleaning(name, needs):
    """However it ended; it alone is given the right to delete."""
    cleaning = jobs(name)["clean"]
    assert cleaning["uses"] == "./.github/workflows/clean.yml"
    assert cleaning["needs"] == needs
    assert cleaning["if"] == (
        "always() && inputs.clean" if name == "verify" else "always()"
    )
    assert cleaning["permissions"] == {"contents": "read", "actions": "write"}


def test_a_right_is_given_to_the_one_job_that_needs_it():
    """A called workflow can be given no more than its caller's job has, so a
    call is named here with what it passes on."""
    wider = {
        (path.stem, name): given
        for path in WORKFLOWS.glob("*.yml")
        for name, one in jobs(path.stem).items()
        if (given := one.get("permissions")) is not None
    }
    clean = {"contents": "read", "actions": "write"}
    scan = {"contents": "read", "security-events": "write"}
    assert wider == {
        ("clean", "clean"): clean,
        ("verify", "clean"): clean,
        ("site", "clean"): clean,
        ("site", "deploy"): {"pages": "write", "id-token": "write"},
        ("scan", "scan"): scan,
        ("release", "verify"): clean,
        ("release", "scan"): scan,
        ("release", "release"): {"contents": "write"},
        ("release", "clean"): clean,
    }
    for path in WORKFLOWS.glob("*.yml"):
        assert load(path.stem)["permissions"] == {"contents": "read"}


def test_verify_takes_its_places():
    """By hand, or called by the release, which builds its wheels cold."""
    triggers = on(load("verify"))
    assert list(triggers) == ["workflow_dispatch", "workflow_call"]
    for trigger in triggers.values():
        assert list(trigger["inputs"]) == ["places", "depth", "cold", "clean"]
        assert trigger["inputs"]["cold"]["type"] == "boolean"
        assert trigger["inputs"]["cold"]["default"] is False
        assert trigger["inputs"]["clean"]["type"] == "boolean"
        assert trigger["inputs"]["clean"]["default"] is True


def test_verify_has_no_logic_of_its_own():
    """The table says what runs; one machine failing stops no other, and no
    wheel is built of what failed (§3.5)."""
    verify = jobs("verify")
    matrix = verify["matrix"]
    (step,) = [s for s in matrix["steps"] if s.get("id") == "matrix"]
    assert step["run"] == 'just runner matrix "$PLACES"'
    assert step["env"] == {"PLACES": "${{ inputs.places }}"}
    machines = verify["machines"]
    assert machines["uses"] == "./.github/workflows/run.yml"
    assert machines["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.matrix.outputs.machines) }}"},
    }
    assert machines["with"] == {
        "place": "${{ matrix.place }}",
        "task": "verify",
        "types": "${{ matrix.machine }}",
        "depth": "${{ inputs.depth || 'fast' }}",
    }
    wheels = verify["wheels"]
    assert wheels["uses"] == "./.github/workflows/wheels.yml"
    assert wheels["needs"] == ["matrix", "machines"]
    assert "if" not in wheels
    assert wheels["strategy"] == {
        "fail-fast": False,
        "matrix": {"place": "${{ fromJSON(needs.matrix.outputs.wheels) }}"},
    }
    assert wheels["with"] == {
        "place": "${{ matrix.place }}",
        "cold": "${{ inputs.cold }}",
    }


def test_what_the_mac_gives_a_run_is_what_the_run_takes():
    """Each input `_remote` starts a workflow with is one it has."""
    given = {
        "run": ["place", "task", "types", "depth", "options"],
        "verify": ["places", "depth"],
        "wheels": ["place"],
    }
    for name, inputs in given.items():
        takes = on(load(name))["workflow_dispatch"]["inputs"]
        assert set(inputs) <= set(takes)
        needed = {k for k, v in takes.items() if v["required"]}
        assert needed <= set(inputs)


def test_a_release_needs_everything():
    """A tag, checked first; everywhere at sweep with its wheels compiled from
    source alone; the scan; then the release."""
    triggers = on(load("release"))
    assert list(triggers) == ["workflow_dispatch"]
    tag = triggers["workflow_dispatch"]["inputs"]["tag"]
    assert (tag["required"], tag["type"]) == (True, "string")
    release = jobs("release")
    assert list(release) == ["tag", "verify", "scan", "release", "clean"]
    assert runs(release["tag"]["steps"])[-2:] == [
        'just release check-tag "$TAG"',
        'just release check-ref "$TAG" "$GITHUB_REF"',
    ]
    assert release["tag"]["env"] == {"TAG": "${{ inputs.tag }}"}
    assert release["verify"]["needs"] == release["scan"]["needs"] == "tag"
    assert release["verify"]["uses"] == "./.github/workflows/verify.yml"
    assert release["verify"]["with"] == {
        "places": "everywhere",
        "depth": "sweep",
        "cold": True,
        "clean": False,
    }
    # A cleaning that fails takes no release with it: it comes after.
    assert release["clean"]["needs"] == "release"
    assert release["clean"]["if"] == "always()"
    assert release["scan"]["uses"] == "./.github/workflows/scan.yml"
    assert release["release"]["needs"] == ["tag", "verify", "scan"]
    assert "if" not in release["release"]


def test_the_assets_are_checked_before_they_are_published():
    """The wheels are the tag's commit's and version's."""
    found = runs(jobs("release")["release"]["steps"])
    check = found.index('just release check-assets "$TAG" assets')
    publish = found.index(
        'gh release create "$TAG" --verify-tag --title "sqlearn $TAG" assets/*'
    )
    assert check < publish
    (take,) = [
        s
        for s in jobs("release")["release"]["steps"]
        if "download-artifact" in s.get("uses", "")
    ]
    assert take["with"]["pattern"] == "release-*"
    (checkout,) = [
        s
        for s in jobs("release")["release"]["steps"]
        if "actions/checkout@" in s.get("uses", "")
    ]
    assert checkout["with"]["fetch-depth"] == 0


def test_every_checkout_keeps_no_token():
    """zizmor's medium finding (§9.4)."""
    for path in WORKFLOWS.glob("*.yml"):
        for one in jobs(path.stem).values():
            for step in one.get("steps", []):
                if "actions/checkout@" in step.get("uses", ""):
                    assert step["with"]["persist-credentials"] is False, path.stem


def test_every_just_has_its_version_named():
    """A runner takes the newest otherwise (§9.4)."""
    found = [
        step
        for path in [*WORKFLOWS.glob("*.yml"), *ACTIONS.glob("*/action.yml")]
        for document in [yaml.safe_load(path.read_text())]
        for step in (
            document["runs"]["steps"]
            if "runs" in document
            else [s for j in document["jobs"].values() for s in j.get("steps", [])]
        )
        if "setup-just@" in step.get("uses", "")
    ]
    assert found
    assert {s["with"]["just-version"] for s in found} == {"1.59.0"}


def test_the_files_are_those_of_the_plan():
    """Few files for many names (§3.3)."""
    assert {p.stem for p in WORKFLOWS.glob("*.yml")} == {
        *("run", "verify", "wheels", "scan", "release", "clean"),
        *("site", "checks", "weekly"),
    }
    assert {p.parent.name for p in ACTIONS.glob("*/action.yml")} == {
        "prepare",
        "cache-restore",
        "cache-save",
    }


@pytest.mark.parametrize("name", ["run", "wheels", "verify"])
def test_no_start_is_cancelled_by_another(name):
    """GitHub keeps one waiting run of a group and cancels the one before it:
    these are not grouped, so each started runs."""
    assert "concurrency" not in load(name)
    assert all("concurrency" not in j for j in jobs(name).values())


def test_the_trim_knows_what_was_restored():
    """Nothing is dropped from a run that restored no layer."""
    (step,) = [s for s in steps("cache-save") if "stores trim" in s.get("run", "")]
    assert step["env"] == {"RESTORED": "${{ inputs.duckdb-restored }}"}
    (step,) = [s for s in steps("cache-restore") if "stores env" in s.get("run", "")]
    assert step["env"] == {
        "RESTORED": "${{ steps.duckdb.outputs.cache-hit }}",
        "FILLS": "${{ inputs.fills }}",
    }


@pytest.mark.parametrize(
    ("ref", "code"),
    [("refs/tags/v1.0.0", 0), ("refs/heads/main", 1), ("refs/tags/v1.1.0", 1)],
)
def test_a_release_started_on_another_ref_stops_at_once(ref, code):
    """Not after the hours it takes to come to its assets."""
    done = subprocess.run(
        ["just", "release", "check-ref", "v1.0.0", ref],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bool(done.returncode) == bool(code)
    assert ("Use workflow from: v1.0.0" in done.stdout) == bool(code)


def test_a_runner_uses_uvs_own_python_alone():
    """`uv run` puts its Python's scripts folder first on the PATH, and Ubuntu's
    own Python's is /usr/local/bin, whose CMake is older than the installed one
    (run 46472431496). Said before anything runs uv."""
    found = runs(steps("prepare"))
    told = 'echo "UV_PYTHON_PREFERENCE=only-managed" >> "$GITHUB_ENV"'
    assert told in found
    assert found.index(told) < found.index(
        'just runner check "${{ runner.os }}" "${{ runner.arch }}"'
    )


def test_what_a_run_did_not_use_goes_before_the_save():
    """After the statistics, before ccache counts what is left."""
    found = runs(steps("cache-save"))
    at = found.index("just runner stores evict")
    assert found.index("just runner stores trim") < at
    assert at < found.index("ccache --cleanup")
