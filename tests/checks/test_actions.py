"""The workflow that builds and tests, ``bazel.yml``: its jobs, its inputs,
its places, its cache entry, its table, and what starts any workflow (part 7b
of docs/plans/2026-12-03-bazel.md), and the release that calls it."""

import json
import re
from pathlib import Path
from typing import Any

import yaml

from validation import _bazel_runs, _command, _places, _remote, _words

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"


def load(name: str) -> dict[str, Any]:
    """A workflow by its name."""
    return yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text())


def on(workflow: dict[str, Any]) -> dict[str, Any]:
    """A workflow's triggers: YAML 1.1 reads the key `on` as True."""
    return workflow.get("on", workflow.get(True)) or {}


def bazel() -> dict[str, Any]:
    """bazel.yml."""
    return load("bazel")


def step(name: str) -> dict[str, Any]:
    """The step of the job `bazel` that `name` names."""
    (found,) = [s for s in bazel()["jobs"]["bazel"]["steps"] if s.get("name") == name]
    return found


def uses(prefix: str) -> list[dict[str, Any]]:
    """The steps of the job `bazel` that use an action starting `prefix`."""
    steps = bazel()["jobs"]["bazel"]["steps"]
    return [s for s in steps if s.get("uses", "").startswith(prefix)]


def test_bazel_is_its_job_and_the_cleaning():
    """Two jobs: the build and tests, and the caches' cleaning."""
    assert list(bazel()["jobs"]) == ["bazel", "clean"]


def test_bazel_takes_the_same_inputs_dispatched_or_called():
    """Called by another workflow, it takes what `just` dispatches, with the
    same defaults: a call cannot narrow a run unseen."""
    triggers = on(bazel())
    dispatched = triggers["workflow_dispatch"]["inputs"]
    called = triggers["workflow_call"]["inputs"]
    names = [
        "place",
        "tier",
        "types",
        "flavor",
        "wheel",
        "cold",
        "version",
        "lock",
        "clean",
    ]
    assert list(dispatched) == list(called) == names
    for name in names:
        assert called[name].get("default") == dispatched[name].get("default"), name
        assert called[name]["required"] == dispatched[name]["required"], name
    assert dispatched["types"]["default"] == "//..."
    assert dispatched["tier"]["default"] == "change"
    assert dispatched["cold"]["default"] is False
    assert dispatched["version"]["default"] == ""
    assert {i["type"] for i in called.values()} == {"string", "boolean"}


def test_what_just_sends_is_what_bazel_takes():
    """Every input `just` sends is one of bazel.yml's, each tier one of its
    choices."""
    dispatched = on(bazel())["workflow_dispatch"]["inputs"]
    read = _words.read("verify", ["linux", "deep"], None)
    found, _ = _remote.starts("verify", read, (), {})
    kinds = _command.types(REPO, "test")
    read = _words.read("test", ["linux", "python"], tuple(kinds))
    more, _ = _remote.starts("test", read, (), kinds)
    for start in [*found, *more]:
        assert start.workflow == "bazel.yml"
        assert set(start.inputs) <= set(dispatched)
        assert start.inputs["tier"] in dispatched["tier"]["options"]
        assert start.inputs["flavor"] in dispatched["flavor"]["options"]


def test_the_flavours_just_sends_are_bazels_choices():
    """_remote refuses a flavour before GitHub does: its list is the
    workflow's, in order."""
    dispatched = on(bazel())["workflow_dispatch"]["inputs"]
    assert list(_remote.FLAVORS) == dispatched["flavor"]["options"]


def test_bazels_runners_are_the_places_tables():
    """GitHub reads no Python: the job's map of runners is _places's, for
    the places bazel.yml has, and its first step refuses any other."""
    wanted = {name: _places.PLACES[name].runner for name in _places.BAZEL}
    text = bazel()["jobs"]["bazel"]["runs-on"]
    found = re.fullmatch(
        r"\$\{\{ fromJSON\('(.*)'\)\[inputs\.place\] \|\| 'ubuntu-24.04' \}\}",
        text,
    )
    assert found
    assert json.loads(found[1]) == wanted
    first = bazel()["jobs"]["bazel"]["steps"][0]["run"]
    assert f'case "$PLACE" in {"|".join(_places.BAZEL)}) ;;' in first


def test_bazels_cache_entry_is_its_two_stores():
    """Restored and saved by one key and the two paths _bazel_runs keeps
    in the cache root: the disk cache and the downloads."""
    (restore,) = uses("actions/cache/restore@")
    (save,) = uses("actions/cache/save@")
    paths = [f"${{{{ env.SQ_CACHE }}}}/{path}" for path in _bazel_runs.STORES.values()]
    assert (
        restore["with"]["path"].splitlines()
        == save["with"]["path"].splitlines()
        == paths
    )
    assert restore["with"]["key"] == save["with"]["key"]


def test_bazel_ends_with_the_cleaning_alone_allowed_to_delete():
    """However the run ended, unless its caller cleans once itself; the
    cleaning's job alone may write the Actions caches."""
    clean = bazel()["jobs"]["clean"]
    assert clean["uses"] == "./.github/workflows/clean.yml"
    assert clean["needs"] == "bazel"
    assert clean["if"] == "always() && inputs.clean"
    assert clean["permissions"]["actions"] == "write"
    rights = bazel()["jobs"]["bazel"].get("permissions", {})
    assert rights.get("actions") != "write"


def test_bazels_table_is_the_one_just_reads():
    """Its name is the place's, as validation/_remote.py downloads it, and
    it is written and kept however the run ended."""
    (table,) = [
        s
        for s in uses("actions/upload-artifact@")
        if s["with"]["name"] == "bazel-${{ inputs.place }}-tested"
    ]
    assert table["if"] == "always()"
    assert table["with"]["if-no-files-found"] == "error"
    start = _remote.Start("bazel.yml", {"place": "linux-x64"})
    assert start.tables() == ["bazel-linux-x64-tested"]
    written = step("The table of what was tested")
    assert written["if"] == "always()"
    assert 'out="$RUNNER_TEMP/tested/bazel-$PLACE-tested.json"' in written["run"]
    assert table["with"]["path"] == "${{ runner.temp }}/tested"


def test_an_upload_kept_however_the_run_ended_overwrites_its_name():
    """upload-artifact refuses a name already in the run unless told to
    overwrite: a "Re-run failed jobs" attempt uploads the first attempt's
    names again."""
    kept = [
        s for s in uses("actions/upload-artifact@") if "always()" in s.get("if", "")
    ]
    assert len(kept) == 4
    for one in kept:
        assert one["with"].get("overwrite") is True, one["with"]["name"]


def test_every_action_bazel_uses_is_pinned_to_a_commit():
    """A tag can be moved; a commit cannot."""
    for job in bazel()["jobs"].values():
        for one in job.get("steps", []):
            action = one.get("uses", "")
            if action and not action.startswith("./"):
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action


def test_nothing_else_starts_by_itself():
    """A schedule is weekly.yml's alone, a push checks.yml's and site.yml's;
    every other workflow starts by hand or is called."""
    for path in sorted(WORKFLOWS.glob("*.yml")):
        triggers = set(on(yaml.safe_load(path.read_text())))
        if path.name == "weekly.yml":
            # And by hand, so a change to it can be tried.
            assert triggers == {"schedule", "workflow_dispatch"}
        elif path.name == "checks.yml":
            assert triggers == {"push"}
        elif path.name == "site.yml":
            assert triggers == {"push", "workflow_dispatch"}
        else:
            assert triggers <= {"workflow_dispatch", "workflow_call"}, path.name


def test_the_checks_allow_linuxs_sandbox_before_bazel():
    """checks.yml runs Bazel's checks on Ubuntu 24.04, whose AppArmor
    refuses the sandbox's user namespaces unless allowed first (task 2)."""
    (job,) = load("checks")["jobs"].values()
    runs = [s.get("run", "") for s in job["steps"]]
    allowed = runs.index(
        "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
    )
    first = min(i for i, run in enumerate(runs) if run.startswith("just check"))
    assert allowed < first
    assert job["runs-on"].startswith("ubuntu-")


def test_macos_is_one_of_bazels_places_on_xcode_27():
    """macos-arm64 runs on GitHub's xcode-27, in `everywhere` beside Linux's
    two places, Windows' staged (part 7b's rulings 16 and 27)."""
    assert "macos-arm64" in _places.BAZEL
    assert _places.PLACES["macos-arm64"].runner == "xcode-27"
    assert not _places.PLACES["macos-arm64"].staged
    read = _words.read("verify", ["everywhere"], None)
    found, _ = _remote.starts("verify", read, (), {})
    assert [s.inputs["place"] for s in found] == [
        "macos-arm64",
        "linux-x64",
        "linux-arm64",
    ]
    (macos,) = [s for s in found if s.inputs["place"] == "macos-arm64"]
    assert macos.inputs["wheel"] == "true"


def test_bazel_on_macos_takes_the_proved_xcode_before_bazel_starts():
    """The prepare action's `just runner tools` gives every later step the
    Xcode tools/expected.toml names for the runner as DEVELOPER_DIR
    (ruling 9): it runs before any step that starts Bazel, and no step
    sets DEVELOPER_DIR otherwise."""
    steps = bazel()["jobs"]["bazel"]["steps"]
    prepare = next(
        i for i, s in enumerate(steps) if s.get("uses") == "./.github/actions/prepare"
    )
    first = min(
        i
        for i, s in enumerate(steps)
        if "tools/bin/bazel" in s.get("run", "")
        or "just runner bazel" in s.get("run", "")
    )
    assert prepare < first
    action = (REPO / ".github/actions/prepare/action.yml").read_text()
    assert 'run: just runner tools "${{ runner.arch }}"' in action
    tools = (REPO / "just/tools.just").read_text()
    assert 'echo "DEVELOPER_DIR=$developer" >> "$GITHUB_ENV"' in tools
    for job in bazel()["jobs"].values():
        assert "DEVELOPER_DIR" not in json.dumps(job.get("env", {}))
        for one in job.get("steps", []):
            assert "DEVELOPER_DIR" not in json.dumps(one.get("env", {}))


def test_bazel_on_macos_builds_its_wheel_and_sets_no_sandbox():
    """macOS builds and tests the wheel, as Linux does, and copies it out;
    AppArmor's setting and the manylinux image are Linux's alone."""
    env = bazel()["jobs"]["bazel"]["env"]
    builds = "!startsWith(inputs.place, 'windows-')"
    assert env["BUILDS_WHEEL"] == f"${{{{ {builds} }}}}"
    assert env["WHEEL"] == f"${{{{ inputs.wheel && {builds} }}}}"
    assert step("The wheel and the module's map, copied out")["if"] == (
        "env.WHEEL == 'true'"
    )
    for name in (
        "Linux's sandbox allowed its user namespaces",
        "The wheel shown by auditwheel and tried in the manylinux image",
    ):
        assert "runner.os == 'Linux'" in step(name)["if"], name


def test_bazels_full_tier_on_macos_has_the_time_of_its_rows():
    """macOS's full tier is eleven rows on a smaller machine than the Mac
    (17 to 20 minutes here, and a sanitized DuckDB besides): its job has
    longer than Linux's 150 minutes, and no more than GitHub's 360."""
    minutes = bazel()["jobs"]["bazel"]["timeout-minutes"]
    assert minutes == "${{ startsWith(inputs.place, 'macos-') && 300 || 150 }}"


COLD = "A cold run, or a stamped one, in Bazel's settings of the home"
"""bazel.yml's step that turns the caches off, or gives Bazel the version."""


def test_a_cold_run_restores_saves_and_prunes_nothing():
    """`cold` (the release's): no entry restored, the disk cache not pruned,
    nothing saved, the save's check not run; the settings that turn the
    caches off come before any step that starts Bazel."""
    steps = bazel()["jobs"]["bazel"]["steps"]
    (restore,) = uses("actions/cache/restore@")
    assert restore["if"] == "!inputs.cold"
    assert (
        "!inputs.cold"
        in step("The disk cache, pruned of what this run did not use")["if"]
    )
    assert step("Whether the caches gained a file")["if"] == (
        "always() && !inputs.cold"
    )
    gained = "always() && !inputs.cold && steps.changed.outputs.changed == 'true'"
    (save,) = uses("actions/cache/save@")
    assert save["if"] == gained
    assert step("The saved entry is there")["if"] == gained
    names = [s.get("name") for s in steps]
    first = min(
        i
        for i, s in enumerate(steps)
        if "tools/bin/bazel" in s.get("run", "")
        or "just runner bazel" in s.get("run", "")
    )
    assert names.index(COLD) < first
    assert step(COLD)["if"] == "inputs.cold || inputs.version != ''"


def test_a_stamped_wheel_is_read_back_and_its_map_named_for_the_release():
    """With a version, after the wheel is copied out: its name and METADATA
    read back, then the map and build line the release attaches written
    beside it, kept in the place's wheel artifact."""
    steps = bazel()["jobs"]["bazel"]["steps"]
    names = [s.get("name") for s in steps]
    order = [
        "The wheel and the module's map, copied out",
        "The stamped wheel's name and METADATA, read back",
        "The release's map and its build line",
    ]
    assert [names.index(n) for n in order] == sorted(names.index(n) for n in order)
    for name in order[1:]:
        assert step(name)["if"] == "env.WHEEL == 'true' && inputs.version != ''"
    assert step(order[2])["run"] == (
        'just release assets "$RUNNER_TEMP"/wheel/*.whl '
        '"$RUNNER_TEMP/map/_duckdb.map" "$RUNNER_TEMP/assets"'
    )
    (kept,) = [
        s
        for s in uses("actions/upload-artifact@")
        if s["with"]["name"] == "wheel-${{ inputs.place }}-${{ github.run_id }}"
        and s.get("if") == "always() && env.WHEEL == 'true'"
    ]
    assert "${{ runner.temp }}/assets" in kept["with"]["path"].splitlines()


def release() -> dict[str, Any]:
    """release.yml."""
    return load("release")


def test_the_release_is_bazels_full_tier_cold_and_stamped_on_three_places():
    """Ruling 19: the tag checked and its version read first, then
    bazel.yml once a place (its artifacts' names are the place's), full,
    cold, stamped with `just release version`'s, on macOS and Linux's two
    places; Windows not among them (ruling 27)."""
    jobs = release()["jobs"]
    assert list(jobs) == ["tag", "bazel", "scan", "release", "clean"]
    tag = jobs["tag"]
    assert tag["outputs"]["version"] == "${{ steps.version.outputs.version }}"
    (version,) = [s for s in tag["steps"] if s.get("id") == "version"]
    assert "$(just release version)" in version["run"]
    called = jobs["bazel"]
    assert called["uses"] == "./.github/workflows/bazel.yml"
    assert called["needs"] == "tag"
    assert called["strategy"]["matrix"]["place"] == [
        "macos-arm64",
        "linux-x64",
        "linux-arm64",
    ]
    assert called["strategy"]["fail-fast"] is False
    assert called["with"] == {
        "place": "${{ matrix.place }}",
        "tier": "full",
        "cold": True,
        "version": "${{ needs.tag.outputs.version }}",
        "clean": False,
    }
    assert called["permissions"] == {"contents": "read", "actions": "write"}
    assert not any(
        p.startswith("windows-") for p in called["strategy"]["matrix"]["place"]
    )
    assert jobs["release"]["needs"] == ["tag", "bazel", "scan"]


def test_the_release_attaches_the_wheels_and_maps_bazel_kept():
    """The assets are the wheel-<place>-<run> artifacts' wheels and the
    maps and build lines written beside them, checked against the tag."""
    steps = release()["jobs"]["release"]["steps"]
    (download,) = [
        s for s in steps if s.get("uses", "").startswith("actions/download-artifact@")
    ]
    assert download["with"]["pattern"] == "wheel-*"
    assert "merge-multiple" not in download["with"]
    runs = [s.get("run", "") for s in steps]
    gathered = next(i for i, r in enumerate(runs) if '"$d"/assets/*' in r)
    checked = runs.index('just release check-assets "$TAG" assets')
    created = next(i for i, r in enumerate(runs) if r.startswith("gh release create"))
    assert gathered < checked < created
    assert '"$d"/wheel/*.whl' in runs[gathered]
