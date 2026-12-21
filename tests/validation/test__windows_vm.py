"""The Windows machine's definition (``validation._windows_vm``): the
arguments ``prlctl`` and ``ssh`` are given, built here and never run, and
``prlctl list -i``'s output read from captured text."""

import dataclasses
import fcntl
import os
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from validation import _linux_vm, _loop, _windows_vm

REPO = Path(__file__).resolve().parents[2]

SUSPENDED = """\
ID: {1b4f6c3e-0000-4c5d-9a1e-7d2b8f3c4a55}
Name: Windows 11
Description:
State: suspended
OS: win-11
Uptime: 0 (since 2026-12-11 09:12:44)
Home: /Users/tomas/Parallels/Windows 11.pvm/
CPU: 4 CPUs
Memory: 6144 MB
Hardware:
  hdd0 (+) sata:0 image='/Users/tomas/Parallels/Windows 11.pvm/disk.hdd' 262144Mb
  net0 (+) type=shared mac=001C42AABBCC card=e1000
Host Shared Folders: (disabled)
Network:
  Type: shared
  IP Addresses: 10.211.55.5,fdb2:2c26:f4e4:0:5d2a:1:2:3,fe80::21c:42ff:feaa:bbcc
"""

RUNNING = SUSPENDED.replace("State: suspended", "State: running")
STOPPED = SUSPENDED.replace("State: suspended", "State: stopped").replace(
    "IP Addresses: 10.211.55.5,fdb2:2c26:f4e4:0:5d2a:1:2:3,fe80::21c:42ff:feaa:bbcc",
    "IP Addresses: -",
)


@pytest.fixture
def spec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _windows_vm.VmSpec:
    """The machine, with HOME somewhere a test controls."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return _windows_vm.vm_spec("10.211.55.5")


def test_the_clone_and_caches_lie_on_the_dev_drive(spec: _windows_vm.VmSpec) -> None:
    """The clone and the cache root are on D:, the Dev Drive."""
    assert spec.name == "Windows 11"
    assert spec.clone == "D:\\src\\sqlearn"
    assert spec.cache_root == "D:\\sqlearn_cache"
    assert spec.clone.startswith("D:\\")
    assert spec.cache_root.startswith("D:\\")


def test_every_command_runs_as_the_user(
    spec: _windows_vm.VmSpec, tmp_path: Path
) -> None:
    """An ssh login as the user, key only, no prlctl exec."""
    args = _windows_vm.exec_args(spec, ["just", "test", "local", "engine"])
    assert args[0] == "ssh"
    assert "prlctl" not in args
    # Key-only, no prompt, only the key given, its own known hosts.
    assert args[args.index("-i") + 1] == str(
        tmp_path / ".config/sqlearn/windows_vm_key"
    )
    assert "IdentitiesOnly=yes" in args
    assert "BatchMode=yes" in args
    assert "StrictHostKeyChecking=accept-new" in args
    assert f"UserKnownHostsFile={tmp_path / '.config/sqlearn/known_hosts'}" in args
    # The login is the user, never SYSTEM; the command follows the host.
    target = args.index("tomas@10.211.55.5")
    assert args[target + 1 :] == ["just", "test", "local", "engine"]
    assert not any("SYSTEM" in word for word in args)


def test_the_host_key_is_checked_by_the_machines_name(
    spec: _windows_vm.VmSpec,
) -> None:
    """The machine's host key is kept and checked under one name, not under
    the address Parallels' DHCP gives it, so a new address is no new host
    and another machine at the old address is no longer trusted; the push
    goes by the same name."""
    alias = "HostKeyAlias=sqlearn-windows-vm"
    moved = dataclasses.replace(spec, ssh_host="10.211.55.9")
    for each in (spec, moved):
        args = _windows_vm.exec_args(each, ["exit 0"])
        assert args[args.index(alias) - 1] == "-o"
    push = _windows_vm.push_args(spec, "abc123")
    assert alias in push[push.index("-c") + 1]


def test_the_state_is_read_from_prlctl() -> None:
    """The state and the address come from prlctl list -i's text."""
    assert _windows_vm.parse_state(SUSPENDED) == "suspended"
    assert _windows_vm.parse_state(RUNNING) == "running"
    assert _windows_vm.parse_state(STOPPED) == "stopped"
    with pytest.raises(ValueError, match="Fix:"):
        _windows_vm.parse_state("Name: Windows 11\n")
    assert _windows_vm.parse_address(SUSPENDED) == "10.211.55.5"
    with pytest.raises(ValueError, match="Fix:"):
        _windows_vm.parse_address(STOPPED)
    base = _windows_vm.vm_spec("10.211.55.5")
    assert _windows_vm.list_args(base) == ["prlctl", "list", "-i", "Windows 11"]
    assert _windows_vm.resume_args(base) == ["prlctl", "resume", "Windows 11"]
    assert _windows_vm.suspend_args(base) == ["prlctl", "suspend", "Windows 11"]


# The snapshot and the carry, on scratch repositories: the "Mac" is a
# checkout under tmp_path, the "machine's clone" another, and the commands the
# machine would run over ssh run here, in that clone.


@pytest.fixture
def gitenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """git reads a configuration of the test's alone, never the user's."""
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = t\n\temail = t@t\n"
        "[init]\n\tdefaultBranch = main\n"
        "[commit]\n\tgpgsign = false\n"
        # The submodules' upstreams are local paths.
        '[protocol "file"]\n\tallow = always\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # The test's own git status never refreshes the index it watches.
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


def git(cwd: Path, *args: str) -> str:
    """Run git in `cwd` and return its output, failing the test on an error."""
    done = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def mac(tmp_path: Path) -> Path:
    """The Mac's checkout: two files committed, and a .gitignore."""
    root = tmp_path / "mac"
    root.mkdir()
    git(root, "init", "-q")
    (root / "staged.txt").write_text("one\n")
    (root / "unstaged.txt").write_text("one\n")
    (root / "deleted.txt").write_text("one\n")
    (root / ".gitignore").write_text("*.log\n/bazel-*\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    return root


def clone_of(tmp_path: Path, root: Path) -> _windows_vm.VmSpec:
    """The machine's clone of `root`, and a spec whose clone it is."""
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(root), str(clone))
    git(clone, "submodule", "update", "--init", "--recursive")
    return dataclasses.replace(_windows_vm.vm_spec("10.211.55.5"), clone=str(clone))


def carry_here(spec: _windows_vm.VmSpec, root: Path, commit: str) -> None:
    """Carry `commit` from `root` into the spec's clone, a local path, with
    the machine's commands run here instead of over ssh."""
    _windows_vm.carry(
        spec, commit, root=root, url=spec.clone, remote=lambda command: command
    )


def files(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every working file under `root` but .git's: its bytes and mtime."""
    return {
        str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def test_the_snapshot_holds_staged_unstaged_and_untracked_files(
    tmp_path: Path, gitenv: None
) -> None:
    """Staged, unstaged and untracked files cross, ignored ones do not, a
    deleted file is gone; a file carried before and gone now leaves the
    clone, and what the clone ignores (Bazel's links) stays."""
    root = mac(tmp_path)
    spec = clone_of(tmp_path, root)
    (root / "staged.txt").write_text("two\n")
    git(root, "add", "staged.txt")
    (root / "unstaged.txt").write_text("two\n")
    (root / "untracked.txt").write_text("new\n")
    (root / "noise.log").write_text("ignored\n")
    (root / "deleted.txt").unlink()

    commit = _windows_vm.snapshot(root)

    assert git(root, "rev-parse", f"{commit}^") == git(root, "rev-parse", "HEAD")
    assert git(root, "show", f"{commit}:staged.txt") == "two"
    assert git(root, "show", f"{commit}:unstaged.txt") == "two"
    assert git(root, "show", f"{commit}:untracked.txt") == "new"
    names = git(root, "ls-tree", "--name-only", commit).splitlines()
    assert "noise.log" not in names
    assert "deleted.txt" not in names

    clone = Path(spec.clone)
    (clone / "bazel-out").write_text("Bazel's link\n")
    carry_here(spec, root, commit)
    assert git(clone, "rev-parse", "HEAD") == commit
    assert (clone / "untracked.txt").read_text() == "new\n"
    assert not (clone / "deleted.txt").exists()

    (root / "untracked.txt").unlink()
    (clone / "stray.txt").write_text("left by hand\n")
    carry_here(spec, root, _windows_vm.snapshot(root))
    assert not (clone / "untracked.txt").exists()
    assert not (clone / "stray.txt").exists()
    assert (clone / "bazel-out").read_text() == "Bazel's link\n"


def test_the_snapshot_is_unchanged(
    tmp_path: Path, gitenv: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The snapshot's tree is the record of passes' key of the working files
    (``_passes.working_tree``), so what crosses is what a pass names."""
    from validation import _passes

    root = mac(tmp_path)
    (root / "untracked.txt").write_text("new\n")
    keys: list[str] = []
    real = _passes.working_tree
    monkeypatch.setattr(
        _passes, "working_tree", lambda r: keys.append(real(r)) or keys[-1]
    )

    commit = _windows_vm.snapshot(root)

    assert keys == [git(root, "rev-parse", f"{commit}^{{tree}}")]


def test_the_snapshot_leaves_the_mac_alone(tmp_path: Path, gitenv: None) -> None:
    """The Mac's index, stash, refs and working files are as they were."""
    root = mac(tmp_path)
    (root / "staged.txt").write_text("two\n")
    git(root, "add", "staged.txt")
    (root / "unstaged.txt").write_text("two\n")
    (root / "untracked.txt").write_text("new\n")
    index = Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
    before = (
        index.read_bytes(),
        git(root, "stash", "list"),
        git(root, "for-each-ref"),
        git(root, "status", "--porcelain=v2", "--branch"),
        files(root),
    )

    _windows_vm.snapshot(root)

    after = (
        index.read_bytes(),
        git(root, "stash", "list"),
        git(root, "for-each-ref"),
        git(root, "status", "--porcelain=v2", "--branch"),
        files(root),
    )
    assert after == before
    leftovers = list(Path(git(root, "rev-parse", "--absolute-git-dir")).glob("*index*"))
    assert leftovers == [index]


def test_a_clean_tree_crosses_as_head(tmp_path: Path, gitenv: None) -> None:
    """With nothing changed the snapshot is HEAD, and the clone checks it out
    detached."""
    root = mac(tmp_path)
    spec = clone_of(tmp_path, root)
    (root / "noise.log").write_text("ignored\n")
    head = git(root, "rev-parse", "HEAD")

    assert _windows_vm.snapshot(root) == head

    clone = Path(spec.clone)
    git(clone, "checkout", "-q", "-b", "elsewhere")
    carry_here(spec, root, head)
    assert git(clone, "rev-parse", "HEAD") == head
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert git(clone, "rev-parse", "refs/sqlearn/run") == head


def test_a_moved_submodule_crosses(tmp_path: Path, gitenv: None) -> None:
    """A submodule moved in the Mac's checkout, not yet committed, crosses as
    its pin, and the clone fetches it from the submodule's upstream."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    git(upstream, "commit", "-q", "--allow-empty", "-m", "first")
    first = git(upstream, "rev-parse", "HEAD")
    root = mac(tmp_path)
    git(root, "submodule", "add", "-q", str(upstream), "third_party/up")
    git(root, "commit", "-q", "-m", "the submodule")
    spec = clone_of(tmp_path, root)
    clone = Path(spec.clone)
    assert git(clone / "third_party/up", "rev-parse", "HEAD") == first

    git(upstream, "commit", "-q", "--allow-empty", "-m", "second")
    second = git(upstream, "rev-parse", "HEAD")
    git(root / "third_party/up", "fetch", "-q", "origin")
    git(root / "third_party/up", "checkout", "-q", second)

    commit = _windows_vm.snapshot(root)
    assert git(root, "rev-parse", f"{commit}:third_party/up") == second
    assert git(root, "rev-parse", "HEAD:third_party/up") == first

    carry_here(spec, root, commit)
    assert git(clone / "third_party/up", "rev-parse", "HEAD") == second


def test_a_submodule_at_a_commit_of_the_macs_alone_is_named(
    tmp_path: Path, gitenv: None
) -> None:
    """A submodule whose HEAD is a commit made on the Mac and missing from
    its upstream cannot be fetched by the clone: the carry fails at the
    submodules' update, and its Fix: line names that case and its cure."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    git(upstream, "commit", "-q", "--allow-empty", "-m", "first")
    root = mac(tmp_path)
    git(root, "submodule", "add", "-q", str(upstream), "third_party/up")
    git(root, "commit", "-q", "-m", "the submodule")
    spec = clone_of(tmp_path, root)
    git(root / "third_party/up", "commit", "-q", "--allow-empty", "-m", "local")

    with pytest.raises(_windows_vm.CarryError) as failed:
        carry_here(spec, root, _windows_vm.snapshot(root))
    message = str(failed.value)
    assert message.startswith("the clone's submodules' update ")
    fix = message.splitlines()[-1]
    assert fix.startswith("Fix: ")
    assert "missing from its upstream" in fix
    assert "push" in fix


def test_a_failed_carry_says_how_to_fix(tmp_path: Path, gitenv: None) -> None:
    """A refused push, or a folder that is no repository, gives a message
    with a Fix: line, never a traceback of git's."""
    root = mac(tmp_path)
    spec = dataclasses.replace(
        _windows_vm.vm_spec("10.211.55.5"), clone=str(tmp_path / "nowhere")
    )
    with pytest.raises(_windows_vm.CarryError, match="Fix:"):
        carry_here(spec, root, git(root, "rev-parse", "HEAD"))
    with pytest.raises(_windows_vm.CarryError, match="Fix:"):
        _windows_vm.snapshot(tmp_path / "nowhere")


def test_the_push_goes_over_the_machines_ssh(spec: _windows_vm.VmSpec) -> None:
    """The push uses exec_args's ssh options, into one ref of the clone's
    own, forced, never a branch."""
    args = _windows_vm.push_args(spec, "abc123")
    ssh = args[args.index("-c") + 1].removeprefix("core.sshCommand=")
    assert shlex.split(ssh) == _windows_vm.exec_args(spec, [])[:-1]
    assert args[-2] == "tomas@10.211.55.5:D:/src/sqlearn"
    assert args[-1] == "+abc123:refs/sqlearn/run"


def test_the_push_survives_cmds_quotes(
    spec: _windows_vm.VmSpec, tmp_path: Path
) -> None:
    """git names the clone to the machine as ``'D:/src/sqlearn'``, and
    cmd.exe, Windows' OpenSSH's shell, keeps the single quotes: the push's
    receive-pack runs in Git for Windows' bash, which takes them off. A push
    to a path of this Mac's (a test's) runs git's own."""
    args = _windows_vm.push_args(spec, "abc123")
    option = next(a for a in args if a.startswith("--receive-pack="))
    words = shlex.split(option.removeprefix("--receive-pack="))
    assert words[0] == "C:/Program Files/Git/bin/bash.exe"
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text('#!/bin/sh\nprintf "%s|" "$@"\n', encoding="utf-8")
    (fake / "git").chmod(0o755)
    done = subprocess.run(
        ["bash", *words[1:], "'D:/src/sqlearn'"],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"},
    )
    assert done.stdout == "receive-pack|D:/src/sqlearn|"
    local = _windows_vm.push_args(spec, "abc123", str(tmp_path / "clone"))
    assert not any(a.startswith("--receive-pack") for a in local)


def test_git_for_windows_is_named_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bazel's shell, the PATH's Git folders and the push's receive-pack all
    come from one folder of Git for Windows: moving it moves all three."""
    monkeypatch.setattr(_windows_vm, "GIT_ROOT", "E:\\Git")
    assert _windows_vm.git_paths() == (
        "E:\\Git\\bin\\bash.exe",
        "E:\\Git\\bin;E:\\Git\\usr\\bin",
        '"E:/Git/bin/bash.exe" -c "eval git receive-pack $0"',
    )
    assert (
        _windows_vm.BAZEL_SH,
        _windows_vm.GIT_BIN,
        _windows_vm.RECEIVE_PACK,
    ) == (
        "C:\\Program Files\\Git\\bin\\bash.exe",
        "C:\\Program Files\\Git\\bin;C:\\Program Files\\Git\\usr\\bin",
        '"C:/Program Files/Git/bin/bash.exe" -c "eval git receive-pack $0"',
    )


@pytest.mark.parametrize("clone", ["D:\\my src\\sqlearn", "D:\\src\\it's"])
def test_a_clone_path_the_push_cannot_name_is_refused(
    spec: _windows_vm.VmSpec, clone: str
) -> None:
    """The receive-pack's eval is seen to work for a plain path alone: a
    clone path with a space or a quote is refused with a Fix: line."""
    odd = dataclasses.replace(spec, clone=clone)
    with pytest.raises(ValueError, match="Fix:"):
        _windows_vm.clone_url(odd)
    assert _windows_vm.clone_url(spec) == "tomas@10.211.55.5:D:/src/sqlearn"


# A run in the machine (``run``), with stand-ins for ``prlctl``, ``ssh`` and
# ``container`` first on the PATH: each writes its words, tab-separated, into
# one ``calls`` file, so their order shows. ``prlctl`` keeps the machine's
# state in ``vm-state``; ``ssh`` answers the probe with ``probe``'s code (0
# when absent), ``tools/fetch.sh`` with ``fetch``'s and ``just`` with
# ``just``'s; ``container`` says the Linux machine is in ``linux-state``. With
# ``forbid`` there, every call fails. The snapshot and the carry stand in too:
# they are task 4's, tested above on real repositories.
PRLCTL = r"""#!/bin/bash
state="$VM_STATE"
(IFS=$'\t'; echo "prlctl	$*") >> "$state/calls"
[ -e "$state/forbid" ] && exit 99
case "$1" in
list)
    now="$(cat "$state/vm-state")"
    echo "Name: Windows 11"
    echo "State: $now"
    if [ "$now" = running ]; then ip=10.211.55.5; else ip=-; fi
    pvm="/Users/t/Parallels/Windows 11.pvm"
    echo "Boot order: hdd0 cdrom0 usb hdd1 "
    echo "Hardware:"
    hdd0="  hdd0 (+) sata:0 image='$pvm/harddisk.hdd' type='expanded' 262144Mb"
    hdd1="  hdd1 (+) sata:2 image='$pvm/harddisk1.hdd' type='expanded' 131072Mb"
    [ -e "$state/no-disks" ] || echo "$hdd0"
    echo "  cdrom0 (+) sata:1 real='Default CD/DVD-ROM'"
    [ -e "$state/no-disks" ] || echo "$hdd1"
    echo "Network:"
    echo "  IP Addresses: $ip" ;;
resume|start) echo running > "$state/vm-state" ;;
reset)
    after="$state/probe-after-reset"
    [ -e "$after" ] && cp "$after" "$state/probe" ;;
suspend) echo suspended > "$state/vm-state" ;;
stop) echo stopped > "$state/vm-state" ;;
esac
exit 0
"""

PRL_DISK_TOOL = r"""#!/bin/bash
state="$VM_STATE"
(IFS=$'\t'; echo "prl_disk_tool	$*") >> "$state/calls"
exit "$(cat "$state/compact" 2>/dev/null || echo 0)"
"""

SSH = r"""#!/bin/bash
state="$VM_STATE"
(IFS=$'\t'; echo "ssh	$*") >> "$state/calls"
[ -e "$state/forbid" ] && exit 99
case "${@: -1}" in
*"--trim-root"*) exit "$(cat "$state/trim" 2>/dev/null || echo 0)" ;;
*"--empty-disk-cache"*) exit "$(cat "$state/empty" 2>/dev/null || echo 0)" ;;
*"-EncodedCommand "*) exit "$(cat "$state/retrim" 2>/dev/null || echo 0)" ;;
*"taskkill "*)
    code="$(cat "$state/kill" 2>/dev/null || echo 128)"
    case "$code" in
    0) echo 'SUCCESS: The process "just.exe" with PID 7 has been terminated.' ;;
    128) echo 'ERROR: The process "just.exe" not found.' >&2 ;;
    *) echo "ERROR: taskkill failed ($code)." >&2 ;;
    esac
    exit "$code" ;;
*'type "%USERPROFILE%\.bazelrc"') cat "$state/home-bazelrc" 2>/dev/null ;;
*'.bazelrc.new"'*) cat > "$state/home-bazelrc"; echo x >> "$state/home-writes" ;;
*"tools/fetch.sh"*) exit "$(cat "$state/fetch" 2>/dev/null || echo 0)" ;;
*" just "*)
    echo "the machine's table"
    exit "$(cat "$state/just" 2>/dev/null || echo 0)" ;;
esac
exit "$(cat "$state/probe" 2>/dev/null || echo 0)"
"""

# ``ps`` lists what ``ps`` holds: a ``prl_disk_tool compact`` there is one
# still compacting.
PS = r"""#!/bin/bash
cat "$VM_STATE/ps" 2>/dev/null
exit 0
"""

CONTAINER = r"""#!/bin/bash
state="$VM_STATE"
(IFS=$'\t'; echo "container	$*") >> "$state/calls"
[ -e "$state/forbid" ] && exit 99
case "$1" in
inspect)
    [ -e "$state/linux-state" ] || exit 1
    printf '[{"status":{"state":"%s"},"configuration":%s}]\n' \
        "$(cat "$state/linux-state")" \
        '{"image":{"reference":"other"},"mounts":[]}' ;;
stop) echo stopped > "$state/linux-state" ;;
esac
exit 0
"""


@pytest.fixture
def vm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-ins first on the PATH, the machine suspended, no Linux
    machine; the state folder returned."""
    folder = tmp_path / "stand-in"
    folder.mkdir()
    for name, text in (
        ("prlctl", PRLCTL),
        ("ssh", SSH),
        ("container", CONTAINER),
        ("prl_disk_tool", PRL_DISK_TOOL),
        ("ps", PS),
    ):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    (state / "vm-state").write_text("suspended\n")
    monkeypatch.setenv("VM_STATE", str(state))
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "cache"))
    rc = tmp_path / "engine" / "bazel" / "windows_runner.bazelrc"
    rc.parent.mkdir(parents=True)
    rc.write_text((REPO / "engine/bazel/windows_runner.bazelrc").read_text())

    def snapshot(root: Path) -> str:
        (state / "snapshot-root").write_text(str(root))
        return "abc123"

    def carry(spec: _windows_vm.VmSpec, commit: str, **given: object) -> None:
        with (state / "calls").open("a") as calls:
            calls.write(f"carry\t{commit}\t{spec.ssh_host}\t{given.get('root')}\n")

    monkeypatch.setattr(_windows_vm, "snapshot", snapshot)
    monkeypatch.setattr(_windows_vm, "carry", carry)
    return state


def calls(state: Path) -> list[list[str]]:
    """Each stand-in's call, its words, the program first."""
    path = state / "calls"
    lines = path.read_text().splitlines() if path.exists() else []
    return [line.split("\t") for line in lines]


def remote(state: Path) -> list[str]:
    """The command line each ssh call ran in the machine, probes left out."""
    return [
        words[-1]
        for words in calls(state)
        if words[0] == "ssh" and ("just " in words[-1] or "fetch.sh" in words[-1])
    ]


def test_windows_vm_runs_the_same_command_inside(tmp_path: Path, vm: Path) -> None:
    """The machine runs ``just <options> <task> local <types> <depth>`` in
    its clone, the cache root its own, after the working files crossed and
    the tools were fetched; over ssh as the user, never prlctl exec."""
    root = tmp_path
    code = _windows_vm.run(
        root, "test", ["engine", "sql"], "deep", options=["flavor=tsan"]
    )
    assert code == 0
    assert (vm / "snapshot-root").read_text() == str(root.resolve())
    fetch, just = remote(vm)
    spec = _windows_vm.vm_spec("10.211.55.5")
    assert fetch == _windows_vm.remote_command(
        spec, ["bash", "tools/fetch.sh"], ["bash", "tools/bazel_cache_rc.sh", "."]
    )
    assert fetch.endswith(" && bash tools/fetch.sh && bash tools/bazel_cache_rc.sh .")
    # just runs under the script that gives it Bazel's own answers, as
    # bazel.yml's step "Where Bazel keeps its files on Windows" does: the
    # probe's shell_test reads them.
    assert just == _windows_vm.remote_command(
        spec,
        [
            "bash",
            "tools/bazel_info_env.sh",
            *["just", "flavor=tsan", "test", "local", "engine", "sql", "deep"],
        ],
    )
    assert just.startswith("cd /d D:\\src\\sqlearn && ")
    # Forward slashes, as bazel.yml's cygpath -m: Bazel's rc files read a
    # backslash as an escape.
    assert 'set "SQ_CACHE=D:/sqlearn_cache"' in just
    assert 'set "BAZEL_SH=C:\\Program Files\\Git\\bin\\bash.exe"' in just
    assert just.endswith(
        " && bash tools/bazel_info_env.sh just flavor=tsan test local engine sql deep"
    )
    programs = [words[0] for words in calls(vm)]
    order = [w[0] if w[0] != "ssh" else w[-1] for w in calls(vm)]
    assert order.index("carry") < order.index(fetch) < order.index(just)
    (carried,) = [w for w in calls(vm) if w[0] == "carry"]
    assert carried == ["carry", "abc123", "10.211.55.5", str(root.resolve())]
    assert "exec" not in [w[1] for w in calls(vm) if w[0] == "prlctl"]
    assert programs[-1] == "prlctl"


def test_windows_runs_the_loops_platform_stages(tmp_path: Path, vm: Path) -> None:
    """The loop's words run in the clone as they are given, under the script
    that gives just Bazel's answers: ``just loop --platform windows-arm64``,
    its code the run's."""
    (vm / "just").write_text("3")
    words = _loop.machine_words("windows-arm64")
    assert _windows_vm.run_words(tmp_path, words, options=["flavor=dev"]) == 3
    _, just = remote(vm)
    spec = _windows_vm.vm_spec("10.211.55.5")
    assert just == _windows_vm.remote_command(
        spec,
        [
            "bash",
            "tools/bazel_info_env.sh",
            *("just", "flavor=dev", "loop", "--platform", "windows-arm64"),
        ],
    )


def test_windows_carries_the_loops_snapshot(tmp_path: Path, vm: Path) -> None:
    """A snapshot given is the commit carried, and no new one is taken: the
    machine tests exactly the content the Mac keyed."""
    words = _loop.machine_words("windows-arm64")
    assert _windows_vm.run_words(tmp_path, words, snapshot="def456") == 0
    assert not (vm / "snapshot-root").exists()
    (carried,) = [w for w in calls(vm) if w[0] == "carry"]
    assert carried[:2] == ["carry", "def456"]


def test_a_dry_run_names_the_snapshot_given(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry=yes with a snapshot says it would carry that commit."""
    (vm / "forbid").touch()
    words = _loop.machine_words("windows-arm64")
    assert _windows_vm.run_words(tmp_path, words, snapshot="def456", dry=True) == 0
    assert calls(vm) == []
    out = capfd.readouterr().out
    assert "carry the commit def456" in out
    assert "bazel_info_env.sh just loop --platform windows-arm64" in out


def test_the_old_task_form_still_runs(tmp_path: Path, vm: Path) -> None:
    """``run(task, types, depth)`` runs the words ``<task> local <types>
    <depth>`` and takes its own snapshot: the same as ``run_words`` given
    them."""
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast", options=["a=b"]) == 0
    first = remote(vm)
    (vm / "calls").unlink()
    words = ["test", "local", "engine", "fast"]
    assert _windows_vm.run_words(tmp_path, words, options=["a=b"]) == 0
    assert remote(vm) == first
    assert first[-1].endswith(" just a=b test local engine fast")
    assert (vm / "snapshot-root").exists()


def test_windows_stops_the_linux_machine_first(tmp_path: Path, vm: Path) -> None:
    """A Linux machine that runs is stopped before Windows is resumed: one
    machine at a time."""
    (vm / "linux-state").write_text("running\n")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    order = [w[:2] for w in calls(vm)]
    assert order.index(["container", "stop"]) < order.index(["prlctl", "resume"])
    assert (vm / "linux-state").read_text() == "stopped\n"


def test_the_vm_is_suspended_after(tmp_path: Path, vm: Path) -> None:
    """The run ends with the machine suspended, once."""
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"].count("suspend") == 1
    assert (vm / "vm-state").read_text() == "suspended\n"


@pytest.mark.parametrize("step", ["fetch", "just"])
def test_a_failure_suspends_and_fails(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str], step: str
) -> None:
    """A failing step's code is the run's, and the machine is suspended; a
    failed fetch runs no command."""
    (vm / step).write_text("3")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 3
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    assert len(remote(vm)) == (1 if step == "fetch" else 2)
    assert "Traceback" not in capfd.readouterr().err


def test_a_lost_connection_names_the_machine(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """ssh's own failure (255) under the command is the machine's: the run
    gives 125 with a Fix: line, and suspends it."""
    (vm / "just").write_text("255")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 125
    assert "Fix:" in capfd.readouterr().err
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]


def test_a_vm_that_never_answers_is_suspended_and_named(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A machine whose ssh does not answer within the bound, even after the
    one reset: nothing is carried, it is suspended, and the run gives 125
    with a Fix: line."""
    monkeypatch.setattr(_windows_vm, "READY_SECONDS", 0)
    monkeypatch.setattr(_windows_vm, "RESET_SECONDS", 0)
    (vm / "probe").write_text("255")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 125
    err = capfd.readouterr().err
    assert "did not answer over ssh" in err
    assert "Fix:" in err
    assert calls(vm).count(["prlctl", "reset", "Windows 11"]) == 1
    assert "carry" not in [w[0] for w in calls(vm)]
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]


def test_a_vm_woken_without_its_network_is_reset_and_runs(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Windows sometimes resumes with its network stuck (no address, ssh
    refused; 2026-12-16): a machine the run woke that does not answer is
    reset once, and the run goes on when it answers after the reset."""
    monkeypatch.setattr(_windows_vm, "READY_SECONDS", 0)
    monkeypatch.setattr(_windows_vm, "RESET_SECONDS", 0)
    (vm / "probe").write_text("255")
    (vm / "probe-after-reset").write_text("0")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    assert ["prlctl", "reset", "Windows 11"] in calls(vm)
    assert len(remote(vm)) == 2
    assert "reset" in capfd.readouterr().err


def test_a_vm_already_running_is_never_reset(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A machine that was running before the run may hold the user's own
    work: when it does not answer it is named (125), never reset."""
    monkeypatch.setattr(_windows_vm, "READY_SECONDS", 0)
    monkeypatch.setattr(_windows_vm, "RESET_SECONDS", 0)
    (vm / "vm-state").write_text("running\n")
    (vm / "probe").write_text("255")
    (vm / "probe-after-reset").write_text("0")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 125
    assert ["prlctl", "reset", "Windows 11"] not in calls(vm)
    assert "Fix:" in capfd.readouterr().err


def test_a_failed_carry_suspends_and_says_its_fix(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A carry that fails runs nothing in the machine: its message and Fix:
    line are said, never a traceback, and the machine is suspended."""

    def refused(*_: object, **__: object) -> None:
        raise _windows_vm.CarryError("the push failed\nFix: check the clone")

    monkeypatch.setattr(_windows_vm, "carry", refused)
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 1
    err = capfd.readouterr().err
    assert "Fix: check the clone" in err
    assert "Traceback" not in err
    assert remote(vm) == []
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]


def test_a_stopped_vm_is_started(tmp_path: Path, vm: Path) -> None:
    """A machine shut down, not suspended, is started instead of resumed."""
    (vm / "vm-state").write_text("stopped\n")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    assert ["prlctl", "start", "Windows 11"] in calls(vm)
    assert ["prlctl", "resume", "Windows 11"] not in calls(vm)


def test_control_c_suspends_and_gives_130(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C during the command suspends the machine and gives 130, with
    no traceback; SIGTERM gives 128 and its number, its handler put back."""
    real = _windows_vm._step

    def interrupted(args: list[str]) -> int:
        if "just " in args[-1]:
            raise KeyboardInterrupt
        return real(args)

    monkeypatch.setattr(_windows_vm, "_step", interrupted)
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 130
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    err = capfd.readouterr().err
    assert "Traceback" not in err
    assert "is suspended" in err

    def terminated(args: list[str]) -> int:
        if "just " in args[-1]:
            os.kill(os.getpid(), signal.SIGTERM)
        return real(args)

    monkeypatch.setattr(_windows_vm, "_step", terminated)
    before = signal.getsignal(signal.SIGTERM)
    code = _windows_vm.run(tmp_path, "test", ["engine"], "fast")
    assert code == 128 + signal.SIGTERM
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    assert signal.getsignal(signal.SIGTERM) == before


def test_windows_vm_without_parallels_refuses(
    tmp_path: Path,
    vm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No prlctl: refused with a Fix: line, the Linux machine's code, and
    nothing run, a running Linux machine left running."""
    alone = tmp_path / "container-alone"
    alone.mkdir()
    (alone / "container").symlink_to(tmp_path / "stand-in" / "container")
    (vm / "linux-state").write_text("running\n")
    monkeypatch.setenv("PATH", f"{alone}:/usr/bin:/bin")
    code = _windows_vm.run(tmp_path, "test", ["engine"], "fast")
    assert code == _windows_vm.REFUSED == _linux_vm.REFUSED
    err = capfd.readouterr().err
    assert "Fix: install Parallels Desktop" in err
    assert "Traceback" not in err
    assert calls(vm) == []


def test_a_prlctl_that_cannot_describe_the_vm_refuses(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """prlctl that fails to list the machine: refused with a Fix: line,
    nothing resumed, no traceback."""
    (vm / "forbid").touch()
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 2
    err = capfd.readouterr().err
    assert "Fix:" in err
    assert "Traceback" not in err
    assert ["prlctl", "resume", "Windows 11"] not in calls(vm)


def test_a_dry_run_calls_no_prlctl(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry=yes resumes, carries and runs nothing: it says what would run,
    and neither prlctl nor ssh is called."""
    (vm / "forbid").touch()
    code = _windows_vm.run(
        tmp_path, "test", ["engine"], "deep", options=["flavor=tsan"], dry=True
    )
    assert code == 0
    assert calls(vm) == []
    out = capfd.readouterr().out
    assert "cd /d D:\\src\\sqlearn" in out
    assert (
        "&& bash tools/bazel_info_env.sh just flavor=tsan test local engine deep" in out
    )
    assert "&& bash tools/fetch.sh" in out


def test_one_vm_at_a_time(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """While a run holds the machines' one lock (the Linux machine's), a
    Windows run says once that it waits, wakes nothing, and goes on when the
    lock is let go."""
    lock = _linux_vm.lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    done: list[int] = []
    second = threading.Thread(
        target=lambda: done.append(
            _windows_vm.run(tmp_path, "test", ["engine"], "fast")
        )
    )
    said = ""
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        second.start()
        deadline = time.monotonic() + 30
        while "this one waits" not in said and time.monotonic() < deadline:
            said += capfd.readouterr().err
            time.sleep(0.05)
        waiting = list(done), calls(vm)
        fcntl.flock(held, fcntl.LOCK_UN)
    second.join(30)
    assert "this one waits" in said
    assert waiting[0] == []
    assert not [w for w in waiting[1] if w[0] in ("prlctl", "ssh", "carry")]
    assert done == [0]


def test_a_word_cmd_cannot_pass_is_refused(spec: _windows_vm.VmSpec) -> None:
    """A word with a space is quoted for cmd.exe; one with ", % or ! is
    refused with a Fix: line."""
    line = _windows_vm.remote_command(spec, ["just", "out=my site"])
    assert line.endswith('&& just "out=my site"')
    for word in ('a"b', "%PATH%", "a!b"):
        with pytest.raises(ValueError, match="Fix:"):
            _windows_vm.remote_command(spec, ["just", word])


@pytest.mark.parametrize(
    ("failing", "named"),
    [
        ("push", "the push into the machine's clone"),
        ("checkout", "the clone's checkout"),
        ("update", "the clone's submodules' update"),
        ("clean", "the clone's clean"),
    ],
)
def test_a_failed_carry_names_its_step(
    tmp_path: Path, gitenv: None, failing: str, named: str
) -> None:
    """Which step of the carry failed is in its message."""
    root = mac(tmp_path)
    spec = clone_of(tmp_path, root)
    url = str(tmp_path / "nowhere") if failing == "push" else spec.clone

    def remote(command: list[str]) -> list[str]:
        return ["false"] if failing in command else command

    with pytest.raises(_windows_vm.CarryError, match=f"^{named} "):
        _windows_vm.carry(
            spec, git(root, "rev-parse", "HEAD"), root=root, url=url, remote=remote
        )


def test_bazels_output_root_lies_on_the_dev_drive(tmp_path: Path, vm: Path) -> None:
    """The machine's home .bazelrc is the runner's file with the output root
    on D:, written before the fetch, and only when it differs."""
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    home = (vm / "home-bazelrc").read_text()
    runner = (REPO / "engine/bazel/windows_runner.bazelrc").read_text()
    assert home == runner.replace(
        "--output_user_root=C:/sqb", "--output_user_root=D:/sqb"
    )
    assert "C:/sqb" not in home
    assert "startup --windows_enable_symlinks" in home
    order = [w[-1] for w in calls(vm) if w[0] == "ssh"]
    write = next(i for i, line in enumerate(order) if ".bazelrc.new" in line)
    fetch = next(i for i, line in enumerate(order) if "fetch.sh" in line)
    assert write < fetch
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    assert (vm / "home-writes").read_text() == "x\n"


def test_a_runner_file_without_the_output_root_refuses(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A windows_runner.bazelrc that names no output root cannot be moved
    to D:: refused with a Fix: line, nothing run in the machine."""
    rc = tmp_path / "engine" / "bazel" / "windows_runner.bazelrc"
    rc.write_text("startup --windows_enable_symlinks\n")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 2
    err = capfd.readouterr().err
    assert "Fix:" in err
    assert "Traceback" not in err
    assert remote(vm) == []


@pytest.mark.parametrize(("code", "ran"), [(0, True), (128, True), (5, False)])
def test_a_leftover_command_is_ended_before_the_carry(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str], code: int, ran: bool
) -> None:
    """A just left running by an earlier run's Ctrl-C is ended, its tree with
    it, before the carry; none found (128) is no failure, and Bazel's server
    is left alone. Another failure stops the run with a Fix: line."""
    (vm / "kill").write_text(str(code))
    result = _windows_vm.run(tmp_path, "test", ["engine"], "fast")
    order = [w[0] if w[0] != "ssh" else w[-1] for w in calls(vm)]
    (kill,) = [line for line in order if "taskkill " in line]
    assert kill.endswith(" && taskkill /F /T /IM just.exe")
    assert "bazel" not in kill.split(" && ")[-1]
    output = capfd.readouterr()
    if ran:
        assert result == 0
        assert order.index(kill) < order.index("carry")
    else:
        assert result == 5
        assert "carry" not in order
        assert "Fix:" in output.err
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    # None found is the usual case: taskkill's own complaint is not shown.
    # An ended leftover and a failure are.
    shown = output.out + output.err
    assert ('"just.exe" not found' in shown) is False
    assert ("has been terminated" in shown) is (code == 0)
    assert ("taskkill failed (5)" in shown) is (code == 5)


def test_a_vm_already_running_is_left_running(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine this run did not wake is not suspended after it, and the
    run says so."""
    (vm / "vm-state").write_text("running\n")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0
    prlctl = [w[1] for w in calls(vm) if w[0] == "prlctl"]
    assert "suspend" not in prlctl
    assert "resume" not in prlctl
    assert "left running" in capfd.readouterr().err


def test_an_unreadable_state_suspends_nothing(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """When prlctl cannot say the state, nothing was woken: no suspend."""
    (vm / "forbid").touch()
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 2
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"] == ["list"]
    assert "could not be suspended" not in capfd.readouterr().err


def test_a_quoted_word_ending_in_a_backslash_is_refused(
    spec: _windows_vm.VmSpec,
) -> None:
    """A quoted word ending in a backslash would escape its closing quote:
    refused with a Fix: line; a backslash inside is quoted."""
    line = _windows_vm.remote_command(spec, ["just", "out=a b\\c"])
    assert line.endswith('&& just "out=a b\\c"')
    for word in ("out=a b\\", "out=a\\"):
        with pytest.raises(ValueError, match="Fix:"):
            _windows_vm.remote_command(spec, ["just", word])


# The machine's stores: its clean inside (on demand, ``clean``) and the
# compaction of its disks on the Mac (``compact``, the daily clean's).
DAY = 24 * 3600
NOW = 1_800_000_000.0
DISKS = [
    "/Users/t/Parallels/Windows 11.pvm/harddisk.hdd",
    "/Users/t/Parallels/Windows 11.pvm/harddisk1.hdd",
]


def compacted(state: Path) -> list[str]:
    """The disks ``prl_disk_tool compact --hdd`` was given, in order."""
    return [
        words[3]
        for words in calls(state)
        if words[:3] == ["prl_disk_tool", "compact", "--hdd"]
    ]


def test_the_disks_are_compacted_when_due(tmp_path: Path, vm: Path) -> None:
    """The daily clean compacts every disk of a stopped machine, with
    Parallels' own tool and never its --force, then not again for a week."""
    (vm / "vm-state").write_text("stopped\n")
    cache = tmp_path / "cache"
    cache.mkdir()
    assert _windows_vm.compact(cache, NOW) == DISKS
    assert compacted(vm) == DISKS
    assert all("--force" not in w for w in calls(vm) if w[0] == "prl_disk_tool")
    assert _windows_vm.compact(cache, NOW + 6 * DAY) == []
    assert compacted(vm) == DISKS
    assert _windows_vm.compact(cache, NOW + 7 * DAY) == DISKS
    assert compacted(vm) == DISKS + DISKS
    assert (vm / "vm-state").read_text() == "stopped\n"


@pytest.mark.parametrize("now", ["suspended", "running"])
def test_a_machine_not_stopped_is_never_compacted(
    tmp_path: Path, vm: Path, now: str
) -> None:
    """A suspended or running machine is left as it is, its disks not
    compacted, and the clean says why with a Fix: line; it says so once a
    week, not every day."""
    (vm / "vm-state").write_text(f"{now}\n")
    said: list[str] = []
    assert _windows_vm.compact(tmp_path, NOW, say=said.append) == []
    assert compacted(vm) == []
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"] == ["list"]
    assert len(said) == 1
    assert now in said[0]
    assert "Fix: " in said[0]
    assert _windows_vm.compact(tmp_path, NOW + DAY, say=said.append) == []
    assert len(said) == 1
    assert (vm / "vm-state").read_text() == f"{now}\n"


def test_the_daily_compaction_waits_for_a_run(tmp_path: Path, vm: Path) -> None:
    """While a run holds the machines' lock, nothing is asked of Parallels
    and nothing is stamped: the next day tries again."""
    (vm / "vm-state").write_text("stopped\n")
    lock = _linux_vm.lock_path()
    lock.parent.mkdir(parents=True)
    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _windows_vm.compact(tmp_path, NOW) == []
    assert calls(vm) == []
    assert _windows_vm.compact(tmp_path, NOW) == DISKS


def test_no_parallels_no_compaction(
    tmp_path: Path, vm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where Parallels is not installed the daily clean does nothing."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert _windows_vm.compact(tmp_path, NOW) == []
    assert calls(vm) == []


def trims(state: Path) -> list[str]:
    """The command lines ssh ran in the machine that trim its root."""
    return [w[-1] for w in calls(state) if w[0] == "ssh" and "--trim-root" in w[-1]]


def test_the_vm_cleans_its_own_root(tmp_path: Path, vm: Path) -> None:
    """On demand the machine trims its cache root on D: and Bazel's output
    root ``D:/sqb`` now, in its clone, over ssh as the user; nothing is
    carried. A suspended machine is suspended again after, its disks not
    compacted (only a stopped machine's are), and says so."""
    code = _windows_vm.clean(tmp_path)
    assert code == 0
    spec = _windows_vm.vm_spec("10.211.55.5")
    (line,) = trims(vm)
    assert line == _windows_vm.remote_command(
        spec,
        ["uv", "run", "--locked", "python", "-m", "validation._stores", "--trim-root"],
    )
    assert line.startswith("cd /d D:\\src\\sqlearn && ")
    assert 'set "SQ_CACHE=D:/sqlearn_cache"' in line
    assert 'set "SQ_BAZEL_OUTPUT_ROOT=D:/sqb"' in line
    assert not [w for w in calls(vm) if w[0] == "carry"]
    assert compacted(vm) == []
    assert calls(vm)[-1] == ["prlctl", "suspend", "Windows 11"]
    assert (vm / "vm-state").read_text() == "suspended\n"


@pytest.mark.parametrize(("code", "trimmed"), [(0, True), (128, True), (5, False)])
def test_a_leftover_command_is_ended_before_the_trim(
    tmp_path: Path,
    vm: Path,
    capfd: pytest.CaptureFixture[str],
    code: int,
    trimmed: bool,
) -> None:
    """A just left running by an earlier run's Ctrl-C is ended before the
    clean trims, as before a run's carry, so the trim never removes what it
    still uses; none found (128) is no failure, another stops the clean
    with a Fix: line, the machine suspended again."""
    (vm / "kill").write_text(str(code))
    result = _windows_vm.clean(tmp_path)
    order = [w[-1] for w in calls(vm) if w[0] == "ssh"]
    kills = [line for line in order if "taskkill " in line]
    assert len(kills) == 1
    assert kills[0].endswith(" && taskkill /F /T /IM just.exe")
    if trimmed:
        assert result == 0
        assert order.index(kills[0]) < order.index(trims(vm)[0])
    else:
        assert result == 5
        assert trims(vm) == []
        assert "Fix:" in capfd.readouterr().err
    assert (vm / "vm-state").read_text() == "suspended\n"


def test_a_stopped_vm_is_cleaned_then_stopped_and_compacted(
    tmp_path: Path, vm: Path
) -> None:
    """A stopped machine is started, trimmed inside, shut down (never
    killed) and its disks compacted: left stopped, as it was found."""
    (vm / "vm-state").write_text("stopped\n")
    assert _windows_vm.clean(tmp_path) == 0
    order = [w[:2] for w in calls(vm) if w[0] != "ssh" or "--trim-root" in w[-1]]
    trim = next(i for i, w in enumerate(order) if w[0] == "ssh")
    assert order.index(["prlctl", "start"]) < trim < order.index(["prlctl", "stop"])
    assert ["prlctl", "stop", "Windows 11"] in calls(vm)
    assert not [w for w in calls(vm) if "--kill" in w]
    assert compacted(vm) == DISKS
    assert order.index(["prlctl", "stop"]) < order.index(["prl_disk_tool", "compact"])
    assert (vm / "vm-state").read_text() == "stopped\n"


def test_a_running_vm_is_cleaned_and_left_running(tmp_path: Path, vm: Path) -> None:
    """A machine found running is trimmed and left running, uncompacted."""
    (vm / "vm-state").write_text("running\n")
    assert _windows_vm.clean(tmp_path) == 0
    assert len(trims(vm)) == 1
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"] == ["list"] * len(
        [w for w in calls(vm) if w[0] == "prlctl"]
    )
    assert compacted(vm) == []
    assert (vm / "vm-state").read_text() == "running\n"


def test_a_failed_trim_is_the_cleans_code(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The trim's failure is the clean's exit code, the machine suspended
    again, with a Fix: line naming a run that carries the code."""
    (vm / "trim").write_text("3\n")
    assert _windows_vm.clean(tmp_path) == 3
    assert (vm / "vm-state").read_text() == "suspended\n"
    assert "Fix: " in capfd.readouterr().err


def test_a_dry_clean_calls_no_prlctl(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry says what the clean would do and asks nothing of the machine."""
    assert _windows_vm.clean(tmp_path, dry=True) == 0
    assert calls(vm) == []
    out = capfd.readouterr().out
    assert "--trim-root" in out
    assert "prl_disk_tool compact" in out


def test_every_command_in_the_vm_names_bazels_output_root(
    spec: _windows_vm.VmSpec,
) -> None:
    """Every command in the machine names Bazel's output root, so the daily
    clean that ends a just command there judges ``D:/sqb`` too."""
    line = _windows_vm.remote_command(spec, ["just", "test", "local", "engine"])
    assert 'set "SQ_BAZEL_OUTPUT_ROOT=D:/sqb"' in line
    assert _windows_vm.OUTPUT_ROOT == "startup --output_user_root=D:/sqb"


def test_uvs_cache_in_the_vm_lies_in_its_cache_root(
    spec: _windows_vm.VmSpec,
) -> None:
    """The trim runs uv outside just, whose UV_CACHE_DIR would not reach it:
    every command in the machine names uv's cache in the cache root on D:,
    as just does, never uv's own place on C:."""
    line = _windows_vm.remote_command(spec, _windows_vm.TRIM)
    words = line.split(" && ")
    assert 'set "UV_CACHE_DIR=D:/sqlearn_cache/uv"' in words
    assert words.index('set "UV_CACHE_DIR=D:/sqlearn_cache/uv"') < words.index(
        " ".join(_windows_vm.TRIM)
    )


_POPEN = subprocess.Popen


class _Compaction:
    """Stand in for ``subprocess.Popen`` of ``prl_disk_tool``: each child's
    ``communicate`` raises what `raises` gives, in order, else succeeds.
    Every other program is the real ``Popen``'s."""

    started: list[list[str]]

    def __init__(self, raises: list[BaseException | None]) -> None:
        self.raises = raises
        self.started = []

    def __call__(self, args: list[str], **more: Any) -> object:
        if args[0] != "prl_disk_tool":
            return _POPEN(args, **more)
        self.started.append(args)
        return self

    returncode = 0

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        error = self.raises.pop(0) if self.raises else None
        if error is not None:
            raise error
        return "", ""


def test_a_control_c_leaves_the_compaction_to_finish_quietly(
    tmp_path: Path, vm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The daily compaction says it starts and that it takes minutes; a
    Ctrl-C during it ends the clean with a line, the disk left compacting
    and the next not started, and reaches the command, which gives 130."""
    (vm / "vm-state").write_text("stopped\n")
    child = _Compaction([KeyboardInterrupt()])
    monkeypatch.setattr(_windows_vm.subprocess, "Popen", child)
    said: list[str] = []
    with pytest.raises(KeyboardInterrupt):
        _windows_vm.compact(tmp_path, NOW, say=said.append)
    assert child.started == [_windows_vm.compact_args(DISKS[0])]
    assert said[0].startswith("compacting the Windows machine's disks")
    assert "minutes" in said[0]
    assert "Ctrl-C" in said[0]
    assert "finishes compacting by itself" in said[-1]


def test_a_control_c_as_the_compaction_starts_says_it_may_run(
    tmp_path: Path, vm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Ctrl-C while prl_disk_tool is being started may come before or
    after it runs: the line says it may be compacting, not that it is."""
    (vm / "vm-state").write_text("stopped\n")

    def starting(args: list[str], **more: Any) -> object:
        if args[0] == "prl_disk_tool":
            raise KeyboardInterrupt
        return _POPEN(args, **more)

    monkeypatch.setattr(_windows_vm.subprocess, "Popen", starting)
    said: list[str] = []
    with pytest.raises(KeyboardInterrupt):
        _windows_vm.compact(tmp_path, NOW, say=said.append)
    assert "finishes compacting by itself" not in said[-1]
    assert "may be compacting" in said[-1]
    assert DISKS[0] in said[-1]


def test_a_compaction_past_its_time_starts_no_other(
    tmp_path: Path, vm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A disk still compacting after ``COMPACT_SECONDS`` is left to finish,
    and the next disk is not started beside it."""
    (vm / "vm-state").write_text("stopped\n")
    child = _Compaction([subprocess.TimeoutExpired("prl_disk_tool", 1)])
    monkeypatch.setattr(_windows_vm.subprocess, "Popen", child)
    said: list[str] = []
    assert _windows_vm.compact(tmp_path, NOW, say=said.append) == []
    assert child.started == [_windows_vm.compact_args(DISKS[0])]
    assert "left to finish" in said[-1]


def test_a_stopped_machine_with_no_disk_found_says_so(tmp_path: Path, vm: Path) -> None:
    """When prlctl names no disk image, the clean says so with a Fix: line
    rather than stamping in silence."""
    (vm / "vm-state").write_text("stopped\n")
    (vm / "no-disks").touch()
    said: list[str] = []
    assert _windows_vm.compact(tmp_path, NOW, say=said.append) == []
    assert compacted(vm) == []
    assert len(said) == 1
    assert "no disk" in said[0]
    assert "Fix: prlctl list -i" in said[0]


def test_a_failed_trim_points_at_the_machines_setup(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A trim that fails, as it does when the clone is missing, names the
    set-up page that makes it, beside the run that carries the code."""
    (vm / "trim").write_text("1\n")
    assert _windows_vm.clean(tmp_path) == 1
    err = capfd.readouterr().err
    assert "just test windows-vm python" in err
    assert 'docs/architecture/setup.md, "The Windows machine"' in err


# tools/bazel_info_env.sh, which just runs under in the machine, here with a
# stand-in Bazel at tools/bin/bazel of a scratch clone.
FAKE_BAZEL = r"""#!/bin/bash
[ "$1 $2" = "info output_base" ] && printf '%s\r\n' "${FAKE_BASE-D:/sqb/abc}"
[ "$1 $2" = "info repository_cache" ] && printf '%s\n' "${FAKE_REPO-D:/c/bazel-repo}"
exit "${FAKE_CODE:-0}"
"""


def info_env(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the script in a scratch clone whose Bazel is ``FAKE_BAZEL``, the
    command it runs printing the two variables."""
    bin_folder = tmp_path / "tools" / "bin"
    bin_folder.mkdir(parents=True)
    (bin_folder / "bazel").write_text(FAKE_BAZEL)
    (bin_folder / "bazel").chmod(0o755)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("SQ_")}
    return subprocess.run(
        [
            "bash",
            str(REPO / "tools" / "bazel_info_env.sh"),
            "bash",
            "-c",
            'printf "%s|%s|%s\\n" "$SQ_OUTPUT_BASE" "$SQ_REPOSITORY_CACHE" "$1"',
            "it",
            "an argument",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env={**clean, **env},
    )


def test_just_in_the_vm_gets_bazels_own_answers(tmp_path: Path) -> None:
    """The command runs with SQ_OUTPUT_BASE and SQ_REPOSITORY_CACHE from
    ``bazel info``, Windows' line end taken off, its arguments whole."""
    done = info_env(tmp_path)
    assert (done.returncode, done.stdout) == (
        0,
        "D:/sqb/abc|D:/c/bazel-repo|an argument\n",
    )


@pytest.mark.parametrize(
    "env",
    [{"FAKE_BASE": ""}, {"FAKE_REPO": ""}, {"FAKE_CODE": "37"}],
    ids=["no output base", "no repository cache", "bazel failed"],
)
def test_no_answer_from_bazel_runs_nothing(tmp_path: Path, env: dict[str, str]) -> None:
    """When bazel info fails or gives an empty answer, the command does not
    run, and the script fails with a Fix: line."""
    done = info_env(tmp_path, **env)
    assert done.returncode == 1
    assert done.stdout == ""
    assert "Fix:" in done.stderr


# The Windows probe's check of Bazel's output base, run here: its other
# checks fail off Windows and are not read.
SHELL_TEST = REPO / "engine/bazel/toolchain/probe/windows/shell_test.sh"


def probe_output_base(**env: str) -> str:
    """Run the probe with `env` and return what it said of the output base."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith("SQ_")}
    done = subprocess.run(
        ["bash", str(SHELL_TEST)],
        capture_output=True,
        text=True,
        check=False,
        env={**clean, **env},
    )
    lines = (done.stdout + done.stderr).splitlines()
    said = [
        line
        for i, line in enumerate(lines)
        if "output base" in line
        or (i and "output base" in lines[i - 1] and line.startswith("Fix:"))
    ]
    return "\n".join(said)


def test_the_probe_holds_the_vms_output_base_to_its_own_root() -> None:
    """In the Windows machine, which names its output root
    (SQ_BAZEL_OUTPUT_ROOT, D:/sqb), the output base is held under that root;
    on GitHub's runners, which name none, under C:/sqb, as before."""
    assert probe_output_base(
        SQ_OUTPUT_BASE="D:/sqb/abc", SQ_BAZEL_OUTPUT_ROOT="D:/sqb"
    ) == ("output base: D:/sqb/abc")
    assert probe_output_base(SQ_OUTPUT_BASE="C:\\sqb\\abc") == (
        "output base: C:\\sqb\\abc"
    )
    assert probe_output_base(SQ_OUTPUT_BASE="D:/sqb/abc") == (
        "FAIL: the output base D:/sqb/abc is not under C:/sqb\n"
        "Fix: copy engine/bazel/windows_runner.bazelrc to the runner's home "
        ".bazelrc (bazel.yml), or, in the Windows machine, check that its "
        "home .bazelrc names SQ_BAZEL_OUTPUT_ROOT's root"
    )
    assert probe_output_base(
        SQ_OUTPUT_BASE="C:/sqb/abc", SQ_BAZEL_OUTPUT_ROOT="D:/sqb"
    ).startswith("FAIL: the output base C:/sqb/abc is not under D:/sqb\n")


def still_compacting(state: Path, disk: str) -> None:
    """Have ``ps`` show a ``prl_disk_tool compact`` of `disk` still running,
    as one left by a Ctrl-C or a compaction past its time does."""
    (state / "ps").write_text(
        f"/sbin/launchd\nprl_disk_tool compact --hdd {disk}\n/usr/bin/true\n"
    )


@pytest.mark.parametrize("found", ["stopped", "suspended"])
def test_no_run_wakes_a_machine_whose_disk_compacts(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str], found: str
) -> None:
    """While a compaction the machines' lock no longer covers still runs on
    one of its disks, a run is refused with a Fix: line and the machine is
    neither started nor resumed."""
    (vm / "vm-state").write_text(f"{found}\n")
    still_compacting(vm, DISKS[1])
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 2
    err = capfd.readouterr().err
    assert "Fix: wait for prl_disk_tool to end" in err
    assert "Traceback" not in err
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"] == ["list"]
    assert (vm / "vm-state").read_text() == f"{found}\n"


def test_no_clean_wakes_a_machine_whose_disk_compacts(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """``just clean windows-vm`` is refused the same way, compacting nothing
    beside the compaction that runs."""
    (vm / "vm-state").write_text("stopped\n")
    still_compacting(vm, DISKS[0])
    assert _windows_vm.clean(tmp_path) == 2
    assert "Fix: wait for prl_disk_tool to end" in capfd.readouterr().err
    assert [w[1] for w in calls(vm) if w[0] == "prlctl"] == ["list"]
    assert compacted(vm) == []


def test_no_compaction_starts_beside_one_that_runs(tmp_path: Path, vm: Path) -> None:
    """The daily compaction finds one still running and starts none beside
    it, saying so with a Fix: line."""
    (vm / "vm-state").write_text("stopped\n")
    still_compacting(vm, DISKS[0])
    said: list[str] = []
    assert _windows_vm.compact(tmp_path, NOW, say=said.append) == []
    assert compacted(vm) == []
    assert any("Fix: wait for prl_disk_tool to end" in line for line in said)


def test_a_compaction_of_another_disk_is_not_the_machines(
    tmp_path: Path, vm: Path
) -> None:
    """A prl_disk_tool compacting some other machine's disk stops nothing."""
    still_compacting(vm, "/Users/t/Parallels/Other.pvm/harddisk.hdd")
    assert _windows_vm.run(tmp_path, "test", ["engine"], "fast") == 0


@pytest.mark.skipif(not Path("/bin/ps").exists(), reason="no ps here")
def test_a_compaction_still_running_is_found(tmp_path: Path) -> None:
    """``compacting`` finds, with the real ``ps``, a ``prl_disk_tool
    compact`` of one of the disks named, and only of those."""
    tool = tmp_path / "prl_disk_tool"
    tool.write_text("#!/bin/bash\nsleep 30 &\nwait $!\n")
    tool.chmod(0o755)
    child = subprocess.Popen([str(tool), "compact", "--hdd", DISKS[1]])
    try:
        deadline = time.monotonic() + 10
        while not _windows_vm.compacting(DISKS) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _windows_vm.compacting(DISKS) == [DISKS[1]]
    finally:
        child.kill()
        child.wait()
    assert _windows_vm.compacting(DISKS) == []


def _merged_order(state: Path) -> list[str]:
    """The clean after a merge's steps, in order: each ``prlctl`` change of
    state, the empty and the retrim in the machine, each compaction."""
    names = []
    for words in calls(state):
        if words[0] == "prlctl" and words[1] in ("resume", "start", "stop", "suspend"):
            names.append(words[1])
        elif words[0] == "ssh" and "--empty-disk-cache" in words[-1]:
            names.append("empty")
        elif words[0] == "ssh" and "-EncodedCommand " in words[-1]:
            names.append("retrim")
        elif words[:2] == ["prl_disk_tool", "compact"]:
            names.append("compact")
    return names


def test_empty_and_compact_shuts_a_suspended_vm_down_and_compacts_both_disks(
    tmp_path: Path, vm: Path
) -> None:
    """A suspended machine is resumed, its disk cache emptied in its clone,
    shut down and started (ReFS frees the deleted blocks only then), both
    drives retrimmed, shut down, and both disks compacted: left stopped."""
    assert _windows_vm.empty_and_compact(tmp_path) == 0
    assert _merged_order(vm) == [
        *("resume", "empty", "stop", "start", "retrim", "stop"),
        *("compact", "compact"),
    ]
    assert compacted(vm) == DISKS
    assert (vm / "vm-state").read_text() == "stopped\n"
    spec = _windows_vm.vm_spec("10.211.55.5")
    (empty,) = [w[-1] for w in calls(vm) if "--empty-disk-cache" in w[-1]]
    assert empty == _windows_vm.remote_command(
        spec, [*_windows_vm.EMPTY, "--empty-disk-cache"]
    )
    script = _windows_vm.RETRIM_SCRIPT
    assert script == (
        "Optimize-Volume -DriveLetter D -ReTrim; Optimize-Volume -DriveLetter C -ReTrim"
    )


def test_empty_and_compact_leaves_a_running_vm_running(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A machine found running may hold the user's work: its disk cache is
    emptied, but it is neither restarted, shut down nor compacted, said with
    a ``Fix:`` line."""
    (vm / "vm-state").write_text("running\n")
    assert _windows_vm.empty_and_compact(tmp_path) == 0
    assert _merged_order(vm) == ["empty"]
    assert (vm / "vm-state").read_text() == "running\n"
    assert "Fix: " in capfd.readouterr().err


def test_empty_and_compact_gives_a_failed_emptys_code(tmp_path: Path, vm: Path) -> None:
    """A refused empty (another checkout's server) is the clean's code: the
    machine is put back as found, suspended, and nothing is compacted."""
    (vm / "empty").write_text("2")
    assert _windows_vm.empty_and_compact(tmp_path) == 2
    assert _merged_order(vm) == ["resume", "empty", "suspend"]
    assert (vm / "vm-state").read_text() == "suspended\n"


def test_empty_and_compact_stopped_by_a_signal(
    tmp_path: Path, vm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl-C during the empty gives 130 and puts the machine back as it was
    found, suspended, nothing compacted."""
    real = _windows_vm._step

    def step(args: list[str]) -> int:
        if "--empty-disk-cache" in args[-1]:
            raise KeyboardInterrupt
        return real(args)

    monkeypatch.setattr(_windows_vm, "_step", step)
    assert _windows_vm.empty_and_compact(tmp_path) == 130
    assert (vm / "vm-state").read_text() == "suspended\n"
    assert compacted(vm) == []


def test_empty_and_compact_dry_asks_nothing(
    tmp_path: Path, vm: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """dry says what would run and asks nothing of the machine."""
    assert _windows_vm.empty_and_compact(tmp_path, dry=True) == 0
    assert calls(vm) == []
    out = capfd.readouterr().out
    assert "--empty-disk-cache" in out
    assert "Optimize-Volume" in out
    assert "prl_disk_tool compact" in out
