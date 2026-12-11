"""The Windows machine's definition (``validation._windows_vm``): the
arguments ``prlctl`` and ``ssh`` are given, built here and never run, and
``prlctl list -i``'s output read from captured text."""

import dataclasses
import shlex
import subprocess
from pathlib import Path

import pytest

from validation import _windows_vm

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
