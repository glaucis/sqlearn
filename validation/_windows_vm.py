"""The Windows machine: Windows 11 arm64 under Parallels, on this Mac.

The machine stands for GitHub's ``windows-arm64`` place. It keeps its own
clone of the repository and its caches on a Dev Drive (``D:``), and is driven
over SSH as the user ``tomas``, never as SYSTEM and never through ``prlctl
exec``: nobody signs in to Windows after boot, and ``sshd`` runs anyway.

This module builds ``prlctl``'s and ``ssh``'s arguments and reads what
``prlctl list -i`` says; it runs nothing. It imports the standard library
only.
"""

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

VM_NAME = "Windows 11"
"""The machine's name in Parallels."""

CLONE = "D:\\src\\sqlearn"
"""The machine's own clone of the repository, on the Dev Drive."""

CACHE_ROOT = "D:\\sqlearn_cache"
"""The machine's cache root, on the Dev Drive."""

USER = "tomas"
"""The account every command runs as."""

KEY = "~/.config/sqlearn/windows_vm_key"
"""The private key the machine's ``sshd`` takes, outside ``~/.ssh``."""

KNOWN_HOSTS = "~/.config/sqlearn/known_hosts"
"""The host keys this machine trusts, a file of its own."""


@dataclass(frozen=True)
class VmSpec:
    """What the machine is made of.

    Attributes
    ----------
    name : str
        Its name in Parallels.
    clone : str
        Its clone of the repository, a Windows path.
    cache_root : str
        Its cache root, a Windows path.
    ssh_host : str
        The address ``ssh`` connects to (``prlctl list -i`` gives it).
    ssh_key : str
        The private key file, expanded.
    known_hosts : str
        The known-hosts file, expanded.
    user : str
        The account the login is.
    """

    name: str
    clone: str
    cache_root: str
    ssh_host: str
    ssh_key: str
    known_hosts: str
    user: str


def vm_spec(ssh_host: str) -> VmSpec:
    """Return the machine, reached at `ssh_host`; ``~`` in the key's and the
    known hosts' paths is this user's home."""
    home = Path.home()
    return VmSpec(
        name=VM_NAME,
        clone=CLONE,
        cache_root=CACHE_ROOT,
        ssh_host=ssh_host,
        ssh_key=str(home / KEY.removeprefix("~/")),
        known_hosts=str(home / KNOWN_HOSTS.removeprefix("~/")),
        user=USER,
    )


def exec_args(spec: VmSpec, command: Sequence[str]) -> list[str]:
    """Return the ``ssh`` arguments that run `command` in the machine as its
    user: key only, no prompt, the key given alone, host keys kept in a file
    of ours and a new host's accepted once."""
    return [
        "ssh",
        "-i",
        spec.ssh_key,
        "-o",
        f"UserKnownHostsFile={spec.known_hosts}",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "BatchMode=yes",
        f"{spec.user}@{spec.ssh_host}",
        *command,
    ]


def list_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that describe the machine."""
    return ["prlctl", "list", "-i", spec.name]


def resume_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that resume the machine."""
    return ["prlctl", "resume", spec.name]


def suspend_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that suspend the machine."""
    return ["prlctl", "suspend", spec.name]


def parse_state(listing: str) -> str:
    """Return the state ``prlctl list -i`` says: ``running``, ``suspended``,
    ``stopped`` or whatever Parallels names it.

    Raises
    ------
    ValueError
        When `listing` has no ``State:`` line, with a ``Fix:`` line.
    """
    found = re.search(r"^State:\s*(\S+)\s*$", listing, re.MULTILINE)
    if found is None:
        raise ValueError(
            "prlctl list -i gave no State line.\n"
            f"Fix: check that the machine {VM_NAME!r} exists (prlctl list -a)"
        )
    return found.group(1)


def parse_address(listing: str) -> str:
    """Return the first IPv4 address ``prlctl list -i`` gives the machine.

    Raises
    ------
    ValueError
        When it gives none (the machine is not running), with a ``Fix:`` line.
    """
    found = re.search(r"^\s*IP Addresses:\s*(.*)$", listing, re.MULTILINE)
    for word in re.split(r"[,\s]+", found.group(1)) if found else []:
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", word):
            return word
    raise ValueError(
        f"prlctl list -i gave {VM_NAME!r} no IPv4 address.\n"
        f"Fix: resume the machine (prlctl resume {VM_NAME!r}) and wait a moment"
    )


def state(spec: VmSpec) -> str:
    """Return the machine's state, asking ``prlctl``."""
    return parse_state(_listing(spec))


def address(spec: VmSpec) -> str:
    """Return the machine's IPv4 address, asking ``prlctl``."""
    return parse_address(_listing(spec))


def _listing(spec: VmSpec) -> str:
    """Return what ``prlctl list -i`` says of the machine."""
    done = subprocess.run(
        list_args(spec), check=False, capture_output=True, text=True, timeout=30
    )
    if done.returncode != 0:
        raise ValueError(
            f"prlctl could not describe {spec.name!r}: {done.stderr.strip()}\n"
            "Fix: install Parallels Desktop and check the machine's name"
        )
    return done.stdout
