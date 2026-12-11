"""The Windows machine's definition (``validation._windows_vm``): the
arguments ``prlctl`` and ``ssh`` are given, built here and never run, and
``prlctl list -i``'s output read from captured text."""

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
