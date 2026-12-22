"""The Linux machine's definition (``validation._linux_vm``): the arguments
``container`` is given, built here and never run, and the image's pins."""

import fcntl
import itertools
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest

from validation import _linux_vm, _loop, _places, _stores

REPO = Path(__file__).resolve().parents[2]

OVERLAID = ("tools/.pixi", "tools/.pixi-bin", ".venv", "build")


def _git(*words: str) -> None:
    """Run git quietly, with no setting of this machine's in the way."""
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *words,
        ],
        check=True,
        capture_output=True,
    )


def _checkout(tmp_path: Path) -> Path:
    """Return a main checkout under `tmp_path`, with one commit."""
    root = (tmp_path / "work" / "sqlearn").resolve()
    root.mkdir(parents=True)
    _git("init", "-q", str(root))
    _git("-C", str(root), "commit", "-q", "--allow-empty", "-m", "first")
    return root


@pytest.fixture
def spec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _linux_vm.MachineSpec:
    """The machine of a plain checkout, with no ``SQ_CACHE``."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    return _linux_vm.machine_spec(_checkout(tmp_path))


def _binds(spec: _linux_vm.MachineSpec) -> list[_linux_vm.Mount]:
    return [m for m in spec.mounts if m.kind == "bind"]


def _volumes(spec: _linux_vm.MachineSpec) -> list[_linux_vm.Mount]:
    return [m for m in spec.mounts if m.kind == "volume"]


def test_the_machine_mounts_the_checkout_at_its_own_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The checkout is shared at the path it has on the Mac; a worktree's
    machine shares the main checkout's folder too, which holds the ``.git``
    the worktree names."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    main = _checkout(tmp_path)
    plain = _linux_vm.machine_spec(main)
    assert [(m.source, m.target) for m in _binds(plain)] == [(str(main), str(main))]

    tree = tmp_path / "work" / "tree"
    _git("-C", str(main), "worktree", "add", "-q", str(tree))
    worktree = _linux_vm.machine_spec(tree)
    assert {(m.source, m.target) for m in _binds(worktree)} == {
        (str(tree.resolve()), str(tree.resolve())),
        (str(main), str(main)),
    }


def test_a_worktree_inside_the_main_checkout_is_shared_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worktree under the main checkout (``.claude/worktrees/``) is in its
    share already: no second share of the same files."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    main = _checkout(tmp_path)
    tree = main / ".claude" / "worktrees" / "x"
    _git("-C", str(main), "worktree", "add", "-q", str(tree))
    assert [m.target for m in _binds(_linux_vm.machine_spec(tree))] == [str(main)]


def test_the_platform_folders_lie_on_volumes(spec: _linux_vm.MachineSpec) -> None:
    """The four folders a Linux build writes in the checkout are the machine's
    own disks, never the Mac's; ``tools/bin`` is shared (the same links and
    wrapper on both, and ``tools/fetch.sh`` renames the folder, which a
    volume refuses)."""
    root = Path(_binds(spec)[0].target)
    overlays = {m.target for m in _volumes(spec)} - {_cache(spec).target}
    assert overlays == {str(root / folder) for folder in OVERLAID}
    assert str(root / "tools" / "bin") not in overlays


def test_the_volumes_belong_to_their_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two checkouts' overlays are different volumes (a ``.venv`` names its
    own folder); the cache volume is the one root's, the same for both."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    main = _checkout(tmp_path)
    tree = tmp_path / "work" / "tree"
    _git("-C", str(main), "worktree", "add", "-q", str(tree))
    first, second = _linux_vm.machine_spec(main), _linux_vm.machine_spec(tree)
    assert {m.source for m in _volumes(first)} & {
        m.source for m in _volumes(second)
    } == {_cache(first).source}


def _cache(spec: _linux_vm.MachineSpec) -> _linux_vm.Mount:
    (found,) = [m for m in _volumes(spec) if m.source == _linux_vm.CACHE_VOLUME]
    return found


def test_the_cache_volume_sits_at_the_macs_root_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The machine's caches are its own disk, mounted where the Mac's cache
    root is, so the Bazel wrapper finds the same root and writes nothing."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    main = _checkout(tmp_path)
    beside = _cache(_linux_vm.machine_spec(main))
    assert beside.target == str(main.parent / "sqlearn_cache")
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "elsewhere"))
    named = _cache(_linux_vm.machine_spec(main))
    assert named.target == str(tmp_path / "elsewhere")


def test_the_machine_has_8g_and_6_cores(spec: _linux_vm.MachineSpec) -> None:
    """Eight gigabytes and six cores, under one name: one machine at a time."""
    assert (spec.name, spec.cpus, spec.memory) == ("sqlearn-linux", 6, "8g")
    args = _linux_vm.create_args(spec)
    assert args[:4] == ["container", "run", "-d", "--init"]
    for flag, value in (
        ("--name", "sqlearn-linux"),
        ("--cpus", "6"),
        ("--memory", "8g"),
    ):
        assert args[args.index(flag) + 1] == value


def test_the_sandbox_can_mount_proc(spec: _linux_vm.MachineSpec) -> None:
    """``container`` masks parts of ``/proc`` by default, and Bazel's
    linux-sandbox cannot then mount its own: both lists are emptied."""
    args = _linux_vm.create_args(spec)
    pairs = list(itertools.pairwise(args))
    assert ("--masked-path", "NONE") in pairs
    assert ("--read-only-path", "NONE") in pairs


def test_the_machine_mounts_what_its_spec_names(spec: _linux_vm.MachineSpec) -> None:
    """Every mount is one ``-v``, and the image comes last, kept running."""
    args = _linux_vm.create_args(spec)
    shares = [args[i + 1] for i, word in enumerate(args) if word == "-v"]
    assert shares == [f"{m.source}:{m.target}" for m in spec.mounts]
    assert args[-3:] == [_linux_vm.image_name(), "sleep", "infinity"]


def test_each_volume_is_created_with_its_bound(spec: _linux_vm.MachineSpec) -> None:
    """A volume is a sparse disk image, 512 GB unless bounded: each gets its
    bound, the cache volume the cache root's."""
    made = _linux_vm.volume_args(spec)
    assert [words[-1] for words in made] == [m.source for m in _volumes(spec)]
    for words in made:
        assert words[:4] == ["container", "volume", "create", "-s"]
    sizes = {words[-1]: words[4] for words in made}
    assert sizes[_linux_vm.CACHE_VOLUME] == "60g"
    root = Path(_binds(spec)[0].target)
    by_target = {m.target: sizes[m.source] for m in _volumes(spec)}
    assert by_target[str(root / "tools/.pixi")] == "8g"
    assert by_target[str(root / "tools/.pixi-bin")] == "2g"
    assert by_target[str(root / ".venv")] == "4g"
    assert by_target[str(root / "build")] == "4g"


def test_a_volumes_bound_is_its_mounts() -> None:
    """The bound is the one its mount carries, whatever the volume's name;
    a volume with none is refused, with a Fix: line."""
    mounts = (
        _linux_vm.Mount("volume", "a-pixi", "/x", size="3g"),
        _linux_vm.Mount("volume", "b-build-pixi-bin", "/y", size="5g"),
    )
    spec = _linux_vm.MachineSpec("m", 1, "1g", mounts)
    assert [w[4] for w in _linux_vm.volume_args(spec)] == ["3g", "5g"]
    unbounded = _linux_vm.MachineSpec(
        "m", 1, "1g", (_linux_vm.Mount("volume", "c", "/z"),)
    )
    with pytest.raises(ValueError, match="Fix:"):
        _linux_vm.volume_args(unbounded)


def test_the_first_start_step_touches_the_volumes_alone(
    spec: _linux_vm.MachineSpec,
) -> None:
    """Root once, before the machine is made, in a machine of its own that
    mounts the volumes alone: each given to uid 501 and its ``lost+found``
    removed. No share and no path of the checkout, since a root lookup there
    flips the owners git sees for a moment."""
    args = _linux_vm.first_start_args(spec)
    assert args[:6] == ["container", "run", "--rm", "--user", "0", "--name"]
    assert args[6] != spec.name
    shares = [args[i + 1] for i, word in enumerate(args) if word == "-v"]
    volumes = _volumes(spec)
    assert shares == [f"{m.source}:/v/{m.source}" for m in volumes]
    script_at = args.index("-c") + 1
    script, named = args[script_at], args[script_at + 2 :]
    assert args[script_at - 3 : script_at - 1] == [_linux_vm.image_name(), "sh"]
    assert "chown 501:501" in script
    assert "lost+found" in script
    assert named == [f"/v/{m.source}" for m in volumes]
    checkout = [m.target for m in _binds(spec)]
    for word in args:
        for folder in checkout:
            assert not word.startswith(folder), word


def _workflow_value(path: str, key: str) -> str:
    """Return the one quoted value of `key` in the file at `path`."""
    found = re.findall(rf'{key}: "([^"]+)"', (REPO / path).read_text())
    (value,) = {str(v) for v in found}
    return value


def test_the_image_is_pinned_by_digest() -> None:
    """``image.txt`` pins the base by digest and Ubuntu's packages by a
    snapshot's date, and names GitHub's Ubuntu runner the machine stands for."""
    image = _linux_vm.read_image(_linux_vm.IMAGE_FILE)
    assert re.fullmatch(r"docker\.io/library/ubuntu@sha256:[0-9a-f]{64}", image.base)
    assert re.fullmatch(r"\d{8}T\d{6}Z", image.snapshot)
    assert image.runner == _places.PLACES["linux-arm64"].runner
    bazel = (REPO / ".github/workflows/bazel.yml").read_text()
    assert f'"linux-arm64":"{image.runner}"' in bazel


def test_the_image_takes_uv_and_just_at_githubs_versions() -> None:
    """uv and just in the machine are the versions GitHub's places set up,
    each with its release's SHA-256."""
    image = _linux_vm.read_image(_linux_vm.IMAGE_FILE)
    assert image.uv == _workflow_value(".github/workflows/bazel.yml", "uv-version")
    assert image.just == _workflow_value(
        ".github/actions/prepare/action.yml", "just-version"
    )
    assert re.fullmatch(r"[0-9a-f]{64}", image.uv_sha256)
    assert re.fullmatch(r"[0-9a-f]{64}", image.just_sha256)


def test_the_image_is_built_from_its_pins() -> None:
    """The Containerfile takes every pin of ``image.txt`` as an argument, and
    names no checkout: the image is the same for every one."""
    image = _linux_vm.read_image(_linux_vm.IMAGE_FILE)
    args = _linux_vm.build_args()
    given = [args[i + 1] for i, word in enumerate(args) if word == "--build-arg"]
    assert f"BASE={image.base}" in given
    assert f"SNAPSHOT={image.snapshot}" in given
    assert f"UV_SHA256={image.uv_sha256}" in given
    assert f"JUST_SHA256={image.just_sha256}" in given
    assert "UID=501" in given
    assert not [g for g in given if g.startswith("CHECKOUT=")]
    assert args[args.index("--tag") + 1] == _linux_vm.image_name()
    text = _linux_vm.CONTAINERFILE.read_text()
    for name in ("BASE", "SNAPSHOT", "UV", "UV_SHA256", "JUST", "JUST_SHA256", "UID"):
        assert re.search(rf"^ARG {name}$", text, re.MULTILINE), name
    assert "CHECKOUT" not in text
    assert re.fullmatch(r"sqlearn-linux:[0-9a-f]{12}", _linux_vm.image_name())


def test_the_image_trusts_every_checkout() -> None:
    """git in the machine trusts every folder: a worktree's top folder must
    match an entry exactly in git 2.43, and the machine has one user, whose
    owners flip only as virtiofs shows them."""
    text = _linux_vm.CONTAINERFILE.read_text()
    assert "git config --system --add safe.directory '*'" in text


def test_the_image_has_unzip_and_a_c_compiler_as_githubs_runner() -> None:
    """GitHub's ``ubuntu-24.04-arm`` has ``unzip`` (a step of ``bazel.yml``
    calls it) and ``cc`` (the test extension is built with it): the image
    installs both over checked TLS, never in the unverified first fetch."""
    lines = _linux_vm.CONTAINERFILE.read_text().splitlines()
    code = "\n".join(line for line in lines if not line.lstrip().startswith("#"))
    steps = code.split("\nRUN ")
    installs = [step for step in steps if "install -y" in step]
    unverified = [step for step in installs if "Verify-Peer=false" in step]
    assert len(unverified) == 1
    verified = " ".join(step for step in installs if step not in unverified)
    words = re.findall(r"[\w.+-]+", verified)
    assert "unzip" in words
    assert "build-essential" in words
    assert "unzip" not in unverified[0]
    assert "build-essential" not in unverified[0]


def test_the_images_tag_changes_with_its_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tag hashes every build argument, not only the two files: another
    uid builds another image."""
    before = _linux_vm.image_name()
    monkeypatch.setattr(_linux_vm, "UID", 502)
    assert _linux_vm.image_name() != before


def test_an_image_file_missing_a_pin_is_refused(tmp_path: Path) -> None:
    """A pin left out is named, with a Fix: line."""
    broken = tmp_path / "image.txt"
    broken.write_text("# no pins\nbase docker.io/library/ubuntu@sha256:00\n")
    with pytest.raises(ValueError, match=r"snapshot(.|\n)*Fix:"):
        _linux_vm.read_image(broken)


# A stand-in for Apple's ``container``: it records each call, a line of its
# words split by tabs, and answers from the files of its state folder: a
# volume or the machine exists when its file does, the machine's state is
# ``machine-state``'s, and ``exec`` gives the exit codes the test wrote. With
# ``forbid`` there, every call fails; with ``dies``, the machine stops as it
# starts; with ``dies-in-just``, it stops under the command; with
# ``signal-at-stop``, ``stop`` sends that signal to its caller first; with
# ``stop-hangs``, it hangs for 30 s.
STAND_IN = r"""#!/bin/bash
state="$CONTAINER_STATE"
(IFS=$'\t'; echo "$*") >> "$state/calls"
[ -e "$state/forbid" ] && exit 99
up() {
    if [ -e "$state/dies" ]; then echo stopped; else echo running; fi \
        > "$state/machine-state"
}
case "$1" in
system)
    [ -e "$state/hang" ] && sleep 30
    exit "$(cat "$state/status" 2>/dev/null || echo 0)" ;;
image)
    case "$2" in
    list) cat "$state/image-list" 2>/dev/null || echo '[]'; exit 0 ;;
    delete) exit "$(cat "$state/delete-fails" 2>/dev/null || echo 0)" ;;
    esac
    [ -e "$state/image" ]; exit ;;
list)
    [ -e "$state/list-fails" ] && exit 1
    if [ -e "$state/machine-state" ]; then
        echo '[{"configuration":{"id":"sqlearn-linux"}}]'
    else
        echo '[]'
    fi
    exit 0 ;;
inspect)
    [ -e "$state/inspect-hangs" ] && sleep 30
    [ -e "$state/inspect-fails" ] && exit 1
    if [ -e "$state/inspect-says" ]; then cat "$state/inspect-says"; exit 0; fi
    [ -e "$state/machine-state" ] || exit 1
    if [ -e "$state/machine" ]; then
        sed "s/@STATE@/$(cat "$state/machine-state")/" "$state/machine"
    else
        printf '[{"status":{"state":"%s"},"configuration":%s}]\n' \
            "$(cat "$state/machine-state")" \
            '{"image":{"reference":"other"},"mounts":[]}'
    fi
    exit 0 ;;
run)
    [ "$2" = "-d" ] && up
    case "$*" in *" fstrim "*)
        cat "$state/machine-state" > "$state/trim-saw"
        exit "$(cat "$state/trim" 2>/dev/null || echo 0)" ;;
    esac ;;
start) up ;;
stop)
    [ -e "$state/stop-hangs" ] && sleep 30
    if [ -e "$state/signal-at-stop" ]; then
        kill "-$(cat "$state/signal-at-stop")" "$PPID"
        sleep 0.3
    fi
    echo stopped > "$state/machine-state"
    echo stopped >> "$state/stops-finished"
    exit "$(cat "$state/stop-fails" 2>/dev/null || echo 0)" ;;
rm) rm -f "$state/machine" "$state/machine-state" ;;
volume)
    case "$2" in
    inspect) [ -e "$state/volume-$3" ]; exit ;;
    create) touch "$state/volume-${@: -1}" ;;
    list) cat "$state/volume-list" 2>/dev/null || echo '[]'; exit 0 ;;
    delete) exit "$(cat "$state/delete-fails" 2>/dev/null || echo 0)" ;;
    esac ;;
exec)
    case "$*" in
    *" tools/fetch.sh"*)
        exit "$(cat "$state/fetch" 2>/dev/null || echo 0)" ;;
    *" --empty-disk-cache"*)
        exit "$(cat "$state/empty" 2>/dev/null || echo 0)" ;;
    *" just "*)
        echo "the machine's table"
        [ -e "$state/dies-in-just" ] && echo stopped > "$state/machine-state"
        exit "$(cat "$state/just" 2>/dev/null || echo 0)" ;;
    esac ;;
esac
exit 0
"""


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in ``container`` first on the PATH, its state folder
    returned: the image built, the machine made and stopped, its volumes
    there."""
    folder = tmp_path / "stand-in"
    folder.mkdir()
    script = folder / "container"
    script.write_text(STAND_IN)
    script.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("CONTAINER_STATE", str(state))
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (state / "image").touch()
    return state


def _made(state: Path, root: Path) -> None:
    """Write the machine of the checkout at `root` into `state`, stopped,
    with its volumes."""
    spec = _linux_vm.machine_spec(root)
    for mount in _volumes(spec):
        (state / f"volume-{mount.source}").touch()
    (state / "machine").write_text(_inspected(spec, "@STATE@"))
    (state / "machine-state").write_text("stopped\n")


def _inspected(spec: _linux_vm.MachineSpec, status: str) -> str:
    """Return what ``container inspect`` says of a machine made from `spec`:
    the image under the registry's full name, as ``container`` 1.7.1 gives
    it."""
    mounts = [{"destination": m.target, "source": m.source} for m in spec.mounts]
    configuration = {
        "id": spec.name,
        "image": {"reference": f"docker.io/library/{_linux_vm.image_name()}"},
        "mounts": mounts,
    }
    return json.dumps(
        [{"id": spec.name, "status": {"state": status}, "configuration": configuration}]
    )


def _calls(state: Path) -> list[list[str]]:
    """Return each call of the stand-in, its words."""
    path = state / "calls"
    lines = path.read_text().splitlines() if path.exists() else []
    return [line.split("\t") for line in lines]


def _execs(state: Path) -> list[list[str]]:
    return [words for words in _calls(state) if words[0] == "exec"]


def test_linux_vm_runs_the_same_command_inside(tmp_path: Path, machine: Path) -> None:
    """The machine runs ``just <task> local <types> <depth>``, the options
    first, in the checkout at its own path; the cache root is passed when the
    Mac's environment names one."""
    root = _checkout(tmp_path)
    _made(machine, root)
    code = _linux_vm.run(
        root, "test", ["engine", "sql"], "deep", options=["flavor=tsan"]
    )
    assert code == 0
    (just,) = [w for w in _execs(machine) if "just" in w]
    assert just[just.index("--workdir") + 1] == str(root)
    assert just[just.index("sqlearn-linux") :] == [
        "sqlearn-linux",
        "just",
        "flavor=tsan",
        "test",
        "local",
        "engine",
        "sql",
        "deep",
    ]
    assert ("-e", f"SQ_CACHE={tmp_path / 'cache'}") in list(itertools.pairwise(just))


def test_the_linux_machine_runs_the_loops_platform_stages(
    tmp_path: Path, machine: Path
) -> None:
    """The loop's words run in the machine as they are given, the options
    first: ``just loop --platform linux-arm64``, its code the run's."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "just").write_text("3")
    words = _loop.machine_words("linux-arm64")
    assert _linux_vm.run_words(root, words, options=["flavor=dev"]) == 3
    (just,) = [w for w in _execs(machine) if "just" in w]
    assert just[just.index("--workdir") + 1] == str(root)
    assert just[just.index("sqlearn-linux") :] == [
        "sqlearn-linux",
        *("just", "flavor=dev", "loop", "--platform", "linux-arm64"),
    ]


def test_the_old_task_form_still_runs(tmp_path: Path, machine: Path) -> None:
    """``run(task, types, depth)`` runs the words ``<task> local <types>
    <depth>``: the same command as ``run_words`` given them."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast", options=["a=b"]) == 0
    assert (
        _linux_vm.run_words(root, ["test", "local", "engine", "fast"], options=["a=b"])
        == 0
    )
    first, second = [w for w in _execs(machine) if "just" in w]
    assert first == second
    assert first[-6:] == ["just", "a=b", "test", "local", "engine", "fast"]


def test_the_cache_root_is_passed_only_when_named(
    tmp_path: Path, machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no ``SQ_CACHE`` on the Mac, the machine finds the same root
    beside the checkout by itself: none is passed."""
    root = _checkout(tmp_path)
    monkeypatch.delenv("SQ_CACHE")
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    (just,) = [w for w in _execs(machine) if "just" in w]
    assert not [w for w in just if w.startswith("SQ_CACHE=")]


def test_every_command_in_the_machine_runs_as_501(
    tmp_path: Path, machine: Path
) -> None:
    """Each ``exec`` of a run, the fetch and the command, runs as uid 501:
    a root lookup in the shared folder flips the owners git sees."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    execs = _execs(machine)
    assert len(execs) == 2
    assert any("tools/fetch.sh" in w for w in execs)
    for words in execs:
        assert words[1:3] == ["--user", "501"], words


def test_the_tools_are_fetched_before_every_command(
    tmp_path: Path, machine: Path
) -> None:
    """``tools/fetch.sh`` runs before each command, not only when the
    machine has no tools: after a change of ``pixi.lock`` or
    ``checksums.txt`` it brings the machine's tools to the lock (a second
    when nothing changed), where ``just`` inside would refuse them and
    nothing else fetches there."""
    root = _checkout(tmp_path)
    _made(machine, root)
    for _ in range(2):
        assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    words = [w[w.index("sqlearn-linux") + 1 :] for w in _execs(machine)]
    fetch = ["bash", "tools/fetch.sh"]
    assert [w[:2] for w in words] == [fetch, ["just", "test"]] * 2


def test_a_failed_fetch_runs_no_command(tmp_path: Path, machine: Path) -> None:
    """A fetch that fails gives its code, said by ``fetch.sh`` with its own
    Fix: line; the command does not run on tools that are not the lock's,
    and the machine is stopped."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "fetch").write_text("1")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 1
    assert not [w for w in _execs(machine) if "just" in w]
    assert (machine / "machine-state").read_text().strip() == "stopped"


def test_a_stopped_machine_is_started(tmp_path: Path, machine: Path) -> None:
    """The machine made before is started, not made again."""
    root = _checkout(tmp_path)
    _made(machine, root)
    _linux_vm.run(root, "test", ["engine"], "fast")
    firsts = [w[:2] for w in _calls(machine)]
    assert ["start", "sqlearn-linux"] in firsts
    assert ["run", "-d"] not in firsts
    assert not [w for w in _calls(machine) if w[:2] == ["volume", "create"]]


def test_the_machine_is_stopped_after(tmp_path: Path, machine: Path) -> None:
    """The last call of a run stops the machine."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    assert _calls(machine)[-1] == ["stop", "sqlearn-linux"]


def test_a_failure_in_the_machine_stops_it_and_fails(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command's exit code is the run's, its output reaches the Mac, and
    the machine is stopped all the same."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "just").write_text("3")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 3
    assert "the machine's table" in capfd.readouterr().out
    assert _calls(machine)[-1] == ["stop", "sqlearn-linux"]


def test_the_first_start_runs_in_order(tmp_path: Path, machine: Path) -> None:
    """With no machine: each volume is created, then the one-off step gives
    them to uid 501, then the machine is made, in that order; then the
    command, then the stop."""
    root = _checkout(tmp_path)
    spec = _linux_vm.machine_spec(root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    calls = [w for w in _calls(machine) if w[0] in ("volume", "run", "exec", "stop")]
    order = [w for w in calls if w[1] != "inspect"]
    made = len(_linux_vm.volume_args(spec))
    assert [["container", *w] for w in order[:made]] == _linux_vm.volume_args(spec)
    assert ["container", *order[made]] == _linux_vm.first_start_args(spec)
    assert ["container", *order[made + 1]] == _linux_vm.create_args(spec)
    assert order[made + 2][0] == "exec"
    assert order[-1] == ["stop", "sqlearn-linux"]


def test_an_interrupted_first_start_is_repaired(tmp_path: Path, machine: Path) -> None:
    """Volumes left by a first start that stopped before the machine was
    made are given to uid 501 again: the one-off step runs whenever the
    machine is made."""
    root = _checkout(tmp_path)
    spec = _linux_vm.machine_spec(root)
    for mount in _volumes(spec):
        (machine / f"volume-{mount.source}").touch()
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    words = [["container", *w] for w in _calls(machine)]
    assert not [w for w in words if w[1:3] == ["volume", "create"]]
    assert words.index(_linux_vm.first_start_args(spec)) < words.index(
        _linux_vm.create_args(spec)
    )


def test_a_dry_run_calls_no_container(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry=yes makes, starts and runs nothing: it says what the machine would
    run, and container is never called."""
    root = _checkout(tmp_path)
    (machine / "forbid").touch()
    code = _linux_vm.run(
        root, "test", ["engine"], "deep", options=["flavor=tsan"], dry=True
    )
    assert code == 0
    assert _calls(machine) == []
    out = capfd.readouterr().out
    assert "just flavor=tsan test local engine deep" in out
    assert "--user 501" in out


def test_control_c_stops_the_machine_and_gives_130(
    tmp_path: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C during the command stops the machine and gives 130, with no
    traceback."""
    root = _checkout(tmp_path)
    _made(machine, root)
    real = _linux_vm._step

    def interrupted(args: list[str]) -> int:
        if "just" in args:
            raise KeyboardInterrupt
        return real(args)

    monkeypatch.setattr(_linux_vm, "_step", interrupted)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 130
    assert _calls(machine)[-1] == ["stop", "sqlearn-linux"]
    assert "Traceback" not in capfd.readouterr().err


def test_a_command_killed_by_a_signal_gives_128_and_its_number(
    tmp_path: Path, machine: Path
) -> None:
    """A step ended by SIGINT gives 130, as the shell says it, not -2."""
    assert _linux_vm._step(["bash", "-c", "kill -INT $$"]) == 130


def test_sigterm_stops_the_machine(
    tmp_path: Path, machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SIGTERM during the command runs the stop as Ctrl-C does, and the
    handler it found is put back after."""
    root = _checkout(tmp_path)
    _made(machine, root)
    real = _linux_vm._step

    def terminated(args: list[str]) -> int:
        if "just" in args:
            os.kill(os.getpid(), signal.SIGTERM)
        return real(args)

    monkeypatch.setattr(_linux_vm, "_step", terminated)
    before = signal.getsignal(signal.SIGTERM)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 128 + signal.SIGTERM
    assert _calls(machine)[-1] == ["stop", "sqlearn-linux"]
    assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_during_the_stop_lets_it_finish(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str], number: int
) -> None:
    """A signal while the machine is being stopped after the command is
    ignored: the stop finishes, and the command's own code stands."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "just").write_text("4")
    (machine / "signal-at-stop").write_text(str(int(number)))
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 4
    assert (machine / "stops-finished").read_text() == "stopped\n"
    assert "Traceback" not in capfd.readouterr().err


def test_a_second_signal_during_the_stop_lets_it_finish(
    tmp_path: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C during the command, then again while the machine is being
    stopped: the stop finishes, the run says the machine is stopped, which
    is true, and gives 130."""
    root = _checkout(tmp_path)
    _made(machine, root)
    real = _linux_vm._step

    def interrupted(args: list[str]) -> int:
        if "just" in args:
            raise KeyboardInterrupt
        return real(args)

    monkeypatch.setattr(_linux_vm, "_step", interrupted)
    (machine / "signal-at-stop").write_text(str(int(signal.SIGINT)))
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 130
    assert (machine / "stops-finished").read_text() == "stopped\n"
    assert "the machine sqlearn-linux is stopped" in capfd.readouterr().err


def test_a_stop_that_fails_after_a_signal_says_it_may_run(
    tmp_path: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """After Ctrl-C, a stop that fails is said with its Fix: line, never
    called stopped."""
    root = _checkout(tmp_path)
    _made(machine, root)
    real = _linux_vm._step

    def interrupted(args: list[str]) -> int:
        if "just" in args:
            raise KeyboardInterrupt
        return real(args)

    monkeypatch.setattr(_linux_vm, "_step", interrupted)
    (machine / "stop-fails").write_text("1")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 130
    err = capfd.readouterr().err
    assert "Fix: container stop sqlearn-linux" in err
    assert "is stopped" not in err


def test_a_stuck_stop_gives_up(
    tmp_path: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A stop that hangs, deaf to signals, is given up after its bound: the
    run ends with the command's code and says the machine may still run,
    with its Fix: line."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "stop-hangs").touch()
    monkeypatch.setattr(_linux_vm, "STOP_SECONDS", 0.5)
    started = time.monotonic()
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    assert time.monotonic() - started < 20
    err = capfd.readouterr().err
    assert "may still run" in err
    assert "Fix: container stop sqlearn-linux" in err


def test_ctrl_c_while_waiting_for_the_lock_touches_no_machine(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C while another run holds the lock: 130, no call to the
    machine, and nothing said of it but that this run never started it."""
    root = _checkout(tmp_path)
    _made(machine, root)
    lock = _linux_vm.lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        timer = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGINT))
        timer.start()
        code = _linux_vm.run(root, "test", ["engine"], "fast")
        timer.join()
    assert code == 130
    assert not [w for w in _calls(machine) if w[0] in ("start", "stop", "exec")]
    err = capfd.readouterr().err
    assert "never started" in err
    assert "is stopped" not in err


def test_a_machine_that_dies_at_its_start_is_named(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine that is not running after its start is said to be down,
    with its Fix: line and its own exit code; no fetch and no command run."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "dies").touch()
    assert _linux_vm.run(root, "test", ["engine"], "fast") == _linux_vm.MACHINE_DOWN
    assert _execs(machine) == []
    err = capfd.readouterr().err
    assert "Fix: container logs sqlearn-linux" in err
    assert "fetching" not in err


def test_a_machine_that_dies_under_the_command_is_named(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A failing command whose machine stopped under it is the machine's
    failure, not the command's: said, with its own exit code."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "dies-in-just").touch()
    (machine / "just").write_text("1")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == _linux_vm.MACHINE_DOWN
    assert "Fix: container logs sqlearn-linux" in capfd.readouterr().err
    assert _linux_vm.MACHINE_DOWN not in (0, 1, 2, 130)


def test_a_stop_that_fails_is_said(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The machine left running is said, with its Fix: line; the command's
    result stands."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "stop-fails").write_text("1")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    assert "Fix: container stop sqlearn-linux" in capfd.readouterr().err


@pytest.mark.parametrize(
    "says", ["[]", "[{}]", '[{"status": {}}, {"status": {}}]', "not json"]
)
def test_an_inspect_of_another_shape_is_refused(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str], says: str
) -> None:
    """What container inspect says in a shape not 1.7.1's is refused with a
    Fix: line, no traceback, and the machine stopped."""
    root = _checkout(tmp_path)
    (machine / "inspect-says").write_text(says)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 2
    err = capfd.readouterr().err
    assert "Fix:" in err and "1.7.1" in err
    assert "Traceback" not in err
    assert _calls(machine)[-1] == ["stop", "sqlearn-linux"]


def test_a_missing_image_is_built_first(tmp_path: Path, machine: Path) -> None:
    """The image the machine is made from is built when it is not there."""
    root = _checkout(tmp_path)
    (machine / "image").unlink()
    _linux_vm.run(root, "test", ["engine"], "fast")
    words = [["container", *w] for w in _calls(machine)]
    built = words.index(_linux_vm.build_args())
    assert built < words.index(_linux_vm.create_args(_linux_vm.machine_spec(root)))


@pytest.mark.parametrize("why", ["missing", "stopped service"])
def test_linux_vm_without_container_refuses(
    tmp_path: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    why: str,
) -> None:
    """No ``container``, or its service down: refused with a Fix: line naming
    the step, nothing else run."""
    root = _checkout(tmp_path)
    if why == "missing":
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        fix = "Fix: install Apple's container"
    else:
        (machine / "status").write_text("1")
        fix = "Fix: container system start"
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 2
    err = capfd.readouterr().err
    assert fix in err
    assert "Traceback" not in err
    assert [w[:2] for w in _calls(machine)] in ([], [["system", "status"]])


def test_a_second_run_waits(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """While another run holds the machine's lock, a run says once that it
    waits, starts nothing, and goes on when the lock is let go."""
    root = _checkout(tmp_path)
    _made(machine, root)
    lock = _linux_vm.lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    done: list[int] = []
    second = threading.Thread(
        target=lambda: done.append(_linux_vm.run(root, "test", ["engine"], "fast"))
    )
    said = ""
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        second.start()
        deadline = time.monotonic() + 30
        while "this one waits" not in said and time.monotonic() < deadline:
            said += capfd.readouterr().err
            time.sleep(0.05)
        waiting = list(done), _calls(machine)
        fcntl.flock(held, fcntl.LOCK_UN)
    second.join(30)
    assert "this one waits" in said
    assert waiting[0] == []
    assert not [w for w in waiting[1] if w[0] in ("start", "run", "exec")]
    assert done == [0]
    assert (said + capfd.readouterr().err).count("this one waits") == 1


def test_the_lock_is_the_machines_for_every_checkout(
    tmp_path: Path, machine: Path
) -> None:
    """One machine for every checkout and cache root, so one lock: in the
    user's own caches, never in a checkout or a cache root."""
    lock = _linux_vm.lock_path()
    assert lock == tmp_path / "home" / "Library" / "Caches" / "sqlearn-linux.lock"


def test_a_worktree_is_mounted_with_its_git(tmp_path: Path, machine: Path) -> None:
    """From a worktree, the machine shares the worktree and the main
    checkout that holds the git it names, and the command runs in the
    worktree; a machine made for another checkout is made again, its volumes
    kept."""
    main = _checkout(tmp_path)
    _made(machine, main)
    tree = tmp_path / "work" / "tree"
    _git("-C", str(main), "worktree", "add", "-q", str(tree))
    tree = tree.resolve()
    assert _linux_vm.run(tree, "test", ["engine"], "fast") == 0
    (made,) = [w for w in _calls(machine) if w[:2] == ["run", "-d"]]
    shares = [made[i + 1] for i, word in enumerate(made) if word == "-v"]
    assert f"{tree}:{tree}" in shares
    assert f"{main}:{main}" in shares
    assert ["rm", "sqlearn-linux"] in _calls(machine)
    (just,) = [w for w in _execs(machine) if "just" in w]
    assert just[just.index("--workdir") + 1] == str(tree)


def test_a_machine_of_an_old_image_is_made_again_and_said_so(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine made from an image the pins no longer name is made again,
    its volumes kept, and the reason said is the image, not a checkout."""
    root = _checkout(tmp_path)
    _made(machine, root)
    old = "docker.io/library/sqlearn-linux:000000000000"
    made = (machine / "machine").read_text()
    reference = f"docker.io/library/{_linux_vm.image_name()}"
    (machine / "machine").write_text(made.replace(reference, old))
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    assert ["rm", "sqlearn-linux"] in _calls(machine)
    assert not [w for w in _calls(machine) if w[:2] == ["volume", "create"]]
    err = capfd.readouterr().err
    assert f"made from another image ({old})" in err
    assert "another checkout" not in err


def test_a_machine_of_another_checkout_is_said_so(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine of the same image whose mounts are another checkout's is
    said to be made for another checkout."""
    main = _checkout(tmp_path)
    _made(machine, main)
    tree = tmp_path / "work" / "tree"
    _git("-C", str(main), "worktree", "add", "-q", str(tree))
    assert _linux_vm.run(tree.resolve(), "test", ["engine"], "fast") == 0
    err = capfd.readouterr().err
    assert "made for another checkout" in err
    assert "another image" not in err


def test_each_volume_is_bounded(spec: _linux_vm.MachineSpec) -> None:
    """No volume is the 512 GB ``container`` makes by default: the cache's is
    the spec's 60 GB, each overlay's the probe's size with room (the
    environment is 1.8 GB), and each is on the stores page with its bound."""
    sizes = {m.source: m.size for m in _volumes(spec)}
    assert all(sizes.values())
    assert sizes[_linux_vm.CACHE_VOLUME] == "60g"
    page = (REPO / "docs" / "architecture" / "stores.md").read_text()
    for suffix, _, bound in _linux_vm.OVERLAYS:
        (volume,) = [n for n in sizes if n.endswith(f"-{suffix}")]
        assert sizes[volume] == bound
        assert int(bound.rstrip("g")) <= 8
        row = [r for r in page.splitlines() if f"`sqlearn-linux-<hash>-{suffix}`" in r]
        assert row, suffix
        assert f"{bound.rstrip('g')} GB" in row[0], suffix
    assert "`sqlearn-linux-cache`" in page


def test_the_command_in_the_machine_finds_the_cache_volume_as_its_root(
    tmp_path: Path, machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The daily clean is part of every ``just`` command (``_command``), in
    the machine as on the Mac, against the root the command finds: the exec
    carries the cache volume's mount as that root, or none is passed and the
    command finds the same path beside the checkout."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    (just,) = [w for w in _execs(machine) if "just" in w]
    cache = _cache(_linux_vm.machine_spec(root)).target
    assert ("-e", f"SQ_CACHE={cache}") in list(itertools.pairwise(just))
    monkeypatch.delenv("SQ_CACHE")
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    (_, unnamed) = [w for w in _execs(machine) if "just" in w]
    assert not [w for w in unnamed if w.startswith("SQ_CACHE=")]
    assert (
        str(_stores.cache_root_of(root)) == _cache(_linux_vm.machine_spec(root)).target
    )


def test_uvs_python_lies_on_the_cache_volume(tmp_path: Path, machine: Path) -> None:
    """uv's Python is 90 MB and would sit on the machine's root file system,
    which no bound reaches: every command names a folder under the cache
    root, the volume's."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.run(root, "test", ["engine"], "fast") == 0
    cache = _cache(_linux_vm.machine_spec(root)).target
    for words in _execs(machine):
        assert ("-e", f"UV_PYTHON_INSTALL_DIR={cache}/uv-python") in list(
            itertools.pairwise(words)
        ), words


def test_an_overlay_volume_is_labelled_with_its_checkout(
    spec: _linux_vm.MachineSpec,
) -> None:
    """The label is how a volume of a removed checkout is known: the
    overlays carry the checkout's path, the cache volume (shared) none."""
    root = _binds(spec)[0].target
    for words in _linux_vm.volume_args(spec):
        labels = [words[i + 1] for i, w in enumerate(words) if w == "--label"]
        if words[-1] == _linux_vm.CACHE_VOLUME:
            assert labels == []
        else:
            assert labels == [f"checkout={root}"]


def _volume_listing(*volumes: tuple[str, dict[str, str]]) -> str:
    """Return ``container volume list --format json``'s answer."""
    return json.dumps(
        [{"configuration": {"name": n, "labels": labels}} for n, labels in volumes]
    )


def test_a_volume_of_a_removed_checkout_is_cleaned(
    tmp_path: Path, machine: Path
) -> None:
    """The clean removes the overlay volumes whose checkout is gone, and
    leaves the cache volume, a live checkout's, an unlabelled volume, and
    what is not ours."""
    live = tmp_path / "live"
    live.mkdir()
    (machine / "volume-list").write_text(
        _volume_listing(
            ("sqlearn-linux-aaaa0001-venv", {"checkout": str(tmp_path / "gone")}),
            ("sqlearn-linux-aaaa0001-build", {"checkout": str(tmp_path / "gone")}),
            ("sqlearn-linux-bbbb0002-venv", {"checkout": str(live)}),
            ("sqlearn-linux-cccc0003-venv", {}),
            ("sqlearn-linux-cache", {}),
            ("other-venv", {"checkout": str(tmp_path / "gone")}),
        )
    )
    assert _linux_vm.clean(say=lambda _text: None) == [
        "sqlearn-linux-aaaa0001-venv",
        "sqlearn-linux-aaaa0001-build",
    ]
    deleted = [w[-1] for w in _calls(machine) if w[:2] == ["volume", "delete"]]
    assert deleted == ["sqlearn-linux-aaaa0001-venv", "sqlearn-linux-aaaa0001-build"]


def test_an_old_image_is_cleaned(machine: Path) -> None:
    """Each tag of ``sqlearn-linux`` but the current one goes, under the
    registry's name or without it; Ubuntu's base and other images stay."""
    ours = _linux_vm.image_name()
    registry = "docker.io/library"
    (machine / "image-list").write_text(
        json.dumps(
            [
                {"configuration": {"name": f"{registry}/{ours}"}},
                {"configuration": {"name": f"{registry}/sqlearn-linux:0123456789ab"}},
                {"configuration": {"name": "sqlearn-linux:ba9876543210"}},
                {"configuration": {"name": f"{registry}/ubuntu:latest"}},
            ]
        )
    )
    old = [f"{registry}/sqlearn-linux:0123456789ab", "sqlearn-linux:ba9876543210"]
    assert _linux_vm.clean(say=lambda _text: None) == old
    deleted = [w for w in _calls(machine) if w[:2] == ["image", "delete"]]
    assert deleted == [["image", "delete", name] for name in old]


def test_the_image_the_machine_was_made_from_is_kept(machine: Path) -> None:
    """``current`` is this checkout's tag; the machine may have been made
    from another checkout's image, which ``container`` would delete without
    refusing: it stays."""
    registry = "docker.io/library"
    theirs = f"{registry}/sqlearn-linux:0123456789ab"
    (machine / "machine-state").write_text("stopped\n")
    (machine / "machine").write_text(
        json.dumps(
            [
                {
                    "status": {"state": "@STATE@"},
                    "configuration": {"image": {"reference": theirs}, "mounts": []},
                }
            ]
        )
    )
    (machine / "image-list").write_text(
        json.dumps(
            [
                {"configuration": {"name": theirs}},
                {"configuration": {"name": f"{registry}/sqlearn-linux:ba9876543210"}},
            ]
        )
    )
    assert _linux_vm.clean(say=lambda _text: None) == [
        f"{registry}/sqlearn-linux:ba9876543210"
    ]


def test_the_clean_waits_for_no_run(machine: Path) -> None:
    """A run holds the machine's lock (a build of the image may be under
    way): the clean does nothing, and does not wait."""
    (machine / "volume-list").write_text(
        _volume_listing(("sqlearn-linux-aaaa0001-venv", {"checkout": "/gone"}))
    )
    path = _linux_vm.lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _linux_vm.clean(say=lambda _text: None) == []
    assert not [w for w in _calls(machine) if w[0] in ("volume", "image")]


def test_a_hung_service_does_not_hang_the_clean(
    machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each call is time-bounded: a service that never answers leaves
    everything for the next day, quickly."""
    (machine / "hang").touch()
    monkeypatch.setattr(_linux_vm, "CLEAN_SECONDS", 0.3)
    started = time.monotonic()
    assert _linux_vm.clean(say=lambda _text: None) == []
    assert time.monotonic() - started < 5


def test_a_checkout_on_a_disk_that_is_away_keeps_its_volumes() -> None:
    """A path under ``/Volumes`` whose disk is not mounted is away, not gone;
    one elsewhere that does not exist is gone."""
    away = _volume_listing(
        ("sqlearn-linux-aaaa0001-venv", {"checkout": "/Volumes/NoDisk9/sqlearn"}),
        ("sqlearn-linux-aaaa0002-venv", {"checkout": "/NoSuchFolder9/sqlearn"}),
    )
    assert _linux_vm.stale_volumes(json.loads(away)) == ["sqlearn-linux-aaaa0002-venv"]


def test_the_cache_volume_is_kept_by_name() -> None:
    """Whatever label it carries, the shared cache volume is never stale."""
    listing = json.loads(
        _volume_listing((_linux_vm.CACHE_VOLUME, {"checkout": "/gone/for/good"}))
    )
    assert _linux_vm.stale_volumes(listing) == []


def test_a_listing_of_another_shape_raises_nothing(machine: Path) -> None:
    """A future ``container`` with a list for labels or a number for a name
    is a clean that does nothing, not a traceback."""
    (machine / "volume-list").write_text(
        json.dumps([{"configuration": {"name": "sqlearn-linux-a-venv", "labels": []}}])
    )
    (machine / "image-list").write_text(json.dumps([{"configuration": {"name": 5}}]))
    assert _linux_vm.clean(say=lambda _text: None) == []


def test_the_clean_is_quiet_without_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the machine itself, and on a Mac without ``container``, it does
    nothing and says nothing."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert _linux_vm.clean(say=lambda _text: pytest.fail("said")) == []


def test_a_volume_that_cannot_be_removed_is_left(tmp_path: Path, machine: Path) -> None:
    """A volume in use is left for the next day: no error, not listed."""
    (machine / "volume-list").write_text(
        _volume_listing(("sqlearn-linux-aaaa0001-venv", {"checkout": "/gone"}))
    )
    (machine / "delete-fails").write_text("1\n")
    assert _linux_vm.clean(say=lambda _text: None) == []


def _two_images(state: Path) -> list[str]:
    """List this checkout's image, and an old one of another tag; return the
    old one's name."""
    registry = "docker.io/library"
    old = f"{registry}/sqlearn-linux:0123456789ab"
    (state / "image-list").write_text(
        json.dumps(
            [
                {"configuration": {"name": f"{registry}/{_linux_vm.image_name()}"}},
                {"configuration": {"name": old}},
            ]
        )
    )
    return [old]


def _image_deletes(state: Path) -> list[list[str]]:
    return [w for w in _calls(state) if w[:2] == ["image", "delete"]]


def test_a_machine_that_cannot_be_inspected_keeps_every_image(
    machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The machine exists but ``inspect`` hangs: its image is not known, so
    no image is deleted (``container`` would delete it without refusing)."""
    _two_images(machine)
    (machine / "machine-state").write_text("stopped\n")
    (machine / "inspect-hangs").touch()
    monkeypatch.setattr(_linux_vm, "CLEAN_SECONDS", 0.3)
    assert _linux_vm.clean(say=lambda _text: None) == []
    assert _image_deletes(machine) == []


def test_a_machine_whose_inspect_fails_keeps_every_image(machine: Path) -> None:
    """The machine exists but ``inspect`` errors: no image is deleted."""
    _two_images(machine)
    (machine / "machine-state").write_text("stopped\n")
    (machine / "inspect-fails").touch()
    assert _linux_vm.clean(say=lambda _text: None) == []
    assert _image_deletes(machine) == []


def test_a_list_of_machines_that_fails_keeps_every_image(machine: Path) -> None:
    """Whether the machine exists is not known: no image is deleted, but a
    volume of a removed checkout still is."""
    _two_images(machine)
    (machine / "list-fails").touch()
    (machine / "volume-list").write_text(
        _volume_listing(("sqlearn-linux-aaaa0001-venv", {"checkout": "/gone"}))
    )
    assert _linux_vm.clean(say=lambda _text: None) == ["sqlearn-linux-aaaa0001-venv"]
    assert _image_deletes(machine) == []


def test_with_no_machine_the_old_images_go(machine: Path) -> None:
    """The list answers and names no machine: nothing needs an old image."""
    old = _two_images(machine)
    assert _linux_vm.clean(say=lambda _text: None) == old
    assert _image_deletes(machine) == [["image", "delete", *old]]


def _empty_and_trim(state: Path) -> list[list[str]]:
    """Return the clean's own calls: the empty in the machine, the stop,
    and the trim, in the order they ran."""
    return [
        w
        for w in _calls(state)
        if w[0] == "stop"
        or (w[0] == "exec" and "--empty-disk-cache" in w)
        or (w[0] == "run" and "fstrim" in w)
    ]


def test_empty_inside_runs_the_empty_then_the_give_back(
    tmp_path: Path, machine: Path
) -> None:
    """The disk cache is emptied in the machine as uid 501, the machine
    stopped, then its cache volume trimmed by a one-off root container with
    ``CAP_SYS_ADMIN`` over it alone, the machine stopped meanwhile."""
    root = _checkout(tmp_path)
    _made(machine, root)
    assert _linux_vm.empty_inside(root) == 0
    empty, stop, trim = _empty_and_trim(machine)
    assert empty[1:3] == ["--user", "501"]
    assert empty[empty.index("sqlearn-linux") + 1 :] == [
        *("uv", "run", "--locked", "python", "-m", "validation._stores"),
        "--empty-disk-cache",
    ]
    assert stop == ["stop", "sqlearn-linux"]
    assert ["container", *trim] == _linux_vm.trim_args()
    assert _linux_vm.trim_args() == [
        *("container", "run", "--rm", "--user", "0"),
        *("--cap-add", "CAP_SYS_ADMIN", "--name", "sqlearn-linux-trim"),
        *("-v", "sqlearn-linux-cache:/v", _linux_vm.image_name()),
        *("fstrim", "-v", "/v"),
    ]
    assert (machine / "trim-saw").read_text().strip() == "stopped"


def test_empty_inside_stops_the_machine_when_the_empty_fails(
    tmp_path: Path, machine: Path
) -> None:
    """A refused empty (another checkout's server running) is the clean's
    code: the machine is stopped, and the volume is not trimmed."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "empty").write_text("2")
    assert _linux_vm.empty_inside(root) == 2
    assert [w[0] for w in _empty_and_trim(machine)] == ["exec", "stop"]


def test_empty_inside_gives_a_failed_trims_code(tmp_path: Path, machine: Path) -> None:
    """A trim that fails is the clean's code, after the empty and the stop."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "trim").write_text("32")
    assert _linux_vm.empty_inside(root) == 32


def test_empty_inside_reports_a_machine_down(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine that dies as it starts is ``MACHINE_DOWN``: nothing is
    emptied or trimmed."""
    root = _checkout(tmp_path)
    _made(machine, root)
    (machine / "dies").touch()
    assert _linux_vm.empty_inside(root) == _linux_vm.MACHINE_DOWN
    assert [w[0] for w in _empty_and_trim(machine)] == ["stop"]
    assert "Fix: " in capfd.readouterr().err


def test_empty_inside_dry_calls_no_container(
    tmp_path: Path, machine: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry=yes says the empty and the trim, and calls no ``container``."""
    root = _checkout(tmp_path)
    (machine / "forbid").touch()
    assert _linux_vm.empty_inside(root, dry=True) == 0
    assert _calls(machine) == []
    out = capfd.readouterr().out
    assert "--empty-disk-cache" in out
    assert "fstrim -v /v" in out
