"""The Windows machine: Windows 11 arm64 under Parallels, on this Mac.

The machine stands for GitHub's ``windows-arm64`` place. It keeps its own
clone of the repository and its caches on a Dev Drive (``D:``), and is driven
over SSH as the user ``tomas``, never as SYSTEM and never through ``prlctl
exec``: nobody signs in to Windows after boot, and ``sshd`` runs anyway.

This module builds ``prlctl``'s, ``ssh``'s and ``git``'s arguments and reads
what ``prlctl list -i`` says. The Mac's working files cross by a snapshot (a
commit of the working tree made through a temporary index, the Mac's own index,
stash and refs untouched) pushed over SSH into one ref of the machine's clone,
which checks it out. It imports the standard library only.
"""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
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

RUN_REF = "refs/sqlearn/run"
"""The one ref of the clone's that a run's snapshot is pushed to, forced each
run: never a branch, so a push never meets the clone's checked-out one."""

SNAPSHOT_AUTHOR = {
    "GIT_AUTHOR_NAME": "sqlearn snapshot",
    "GIT_AUTHOR_EMAIL": "snapshot@sqlearn.invalid",
    "GIT_COMMITTER_NAME": "sqlearn snapshot",
    "GIT_COMMITTER_EMAIL": "snapshot@sqlearn.invalid",
}
"""The snapshot commit's author, whatever the user's configuration says."""


class CarryError(RuntimeError):
    """A snapshot or a carry that failed; its message ends with a ``Fix:``
    line."""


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
    return [*_ssh(spec), f"{spec.user}@{spec.ssh_host}", *command]


def _ssh(spec: VmSpec) -> list[str]:
    """Return ``ssh`` and its options, the host not yet named."""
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
    ]


def clone_url(spec: VmSpec) -> str:
    """Return the URL ``git push`` gives the clone: scp's form, the Windows
    path with forward slashes (``tomas@host:D:/src/sqlearn``)."""
    return f"{spec.user}@{spec.ssh_host}:{spec.clone.replace(chr(92), '/')}"


def push_args(spec: VmSpec, commit: str, url: str | None = None) -> list[str]:
    """Return the ``git`` arguments, run in the Mac's checkout, that push
    `commit` into the clone's run ref, forced, over the same ssh as
    `exec_args`.

    The push skips the Mac's pre-push hook: it guards pushes to GitHub
    (``pins_test``, which a moved submodule fails), and this push publishes
    nothing.
    """
    return [
        "git",
        "-c",
        f"core.sshCommand={shlex.join(_ssh(spec))}",
        "push",
        "--quiet",
        "--no-verify",
        url if url is not None else clone_url(spec),
        f"+{commit}:{RUN_REF}",
    ]


def clone_commands(spec: VmSpec, commit: str) -> list[list[str]]:
    """Return the commands the clone runs, in order, once `commit` is in it:
    check it out detached, discarding any edit; point the submodules at
    their upstreams and check each out at its pin, fetched from there; and
    remove untracked files but not ignored ones (``git clean -ffd``, no
    ``-x``), so Bazel's links and the clone's build folders stay. A file
    carried before and gone now leaves by the checkout itself."""
    git = ["git", "-C", spec.clone]
    return [
        [*git, "checkout", "--quiet", "--detach", "--force", commit],
        [*git, "submodule", "--quiet", "sync", "--recursive"],
        [*git, "submodule", "--quiet", "update", "--init", "--recursive", "--force"],
        [*git, "clean", "-ffd", "--quiet"],
    ]


def snapshot(root: Path) -> str:
    """Return a commit of the working tree at `root`, as it is: staged,
    unstaged and untracked files, ignored ones left out, each submodule at
    its own HEAD; HEAD itself when nothing differs.

    The commit is built through a copy of the index, never the real one, so
    the index, the stash, the refs and the working files are left as they
    were; only its objects are written into the object store, reachable from
    no ref. (``git stash create`` would miss untracked files.)

    Raises
    ------
    CarryError
        When `root` is no git checkout or git fails, with a ``Fix:`` line.
    """
    fix = f"Fix: check that {root} is a git checkout with a commit"
    head = _git(root, ["rev-parse", "--verify", "HEAD"], fix=fix)
    index = root / _git(root, ["rev-parse", "--git-path", "index"], fix=fix)
    with tempfile.TemporaryDirectory(prefix="sqlearn-snapshot-") as scratch:
        temporary = Path(scratch) / "index"
        if index.is_file():
            shutil.copyfile(index, temporary)
        env = {"GIT_INDEX_FILE": str(temporary)}
        _git(root, ["add", "--all"], fix=fix, env=env)
        tree = _git(root, ["write-tree"], fix=fix, env=env)
    if tree == _git(root, ["rev-parse", "HEAD^{tree}"], fix=fix):
        return head
    return _git(
        root,
        [
            "commit-tree",
            "--no-gpg-sign",
            tree,
            "-p",
            head,
            "-m",
            "sqlearn: the Mac's working files, for a run on Windows",
        ],
        fix=fix,
        env=SNAPSHOT_AUTHOR,
    )


def carry(
    spec: VmSpec,
    commit: str,
    *,
    root: Path | None = None,
    url: str | None = None,
    remote: Callable[[list[str]], list[str]] | None = None,
) -> None:
    """Push `commit` from the Mac's checkout at `root` (the current folder
    when ``None``) into the machine's clone and check it out there, its
    submodules updated (`push_args`, then `clone_commands`).

    `url` replaces `clone_url`, and `remote` turns each of the clone's
    commands into what runs it (`exec_args` when ``None``): a test gives a
    local path and runs the commands here.

    Raises
    ------
    CarryError
        When the push or a command in the clone fails, with a ``Fix:`` line.
    """
    where = root if root is not None else Path.cwd()
    wrap = remote if remote is not None else (lambda command: exec_args(spec, command))
    _run(
        push_args(spec, commit, url),
        cwd=where,
        fix=(
            f"Fix: check that {spec.user} can ssh to {spec.ssh_host} with "
            f"{spec.ssh_key} and that {spec.clone} is a git clone there"
        ),
    )
    for command in clone_commands(spec, commit):
        _run(
            wrap(command),
            cwd=where,
            fix=(
                f"Fix: read git's message above; if the clone {spec.clone} is "
                "broken, clone it again"
            ),
        )


def _git(
    root: Path, args: list[str], *, fix: str, env: Mapping[str, str] | None = None
) -> str:
    """Run git in `root` and return its output, stripped."""
    return _run(["git", *args], cwd=root, fix=fix, env=env).strip()


def _run(
    args: list[str],
    *,
    cwd: Path,
    fix: str,
    env: Mapping[str, str] | None = None,
    timeout: float = 900,
) -> str:
    """Run `args` in `cwd` with `env` over this environment and return what
    it printed; any failure, a missing program or a timeout included, is a
    `CarryError` ending with `fix`."""
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            env={**os.environ, **env} if env else None,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CarryError(
            f"{shlex.join(args[:2])} could not run: {error}\n{fix}"
        ) from None
    if done.returncode != 0:
        raise CarryError(
            f"{shlex.join(args[:2])} ... failed ({done.returncode}): "
            f"{done.stderr.strip()}\n{fix}"
        )
    return done.stdout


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
