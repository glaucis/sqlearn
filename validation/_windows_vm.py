"""The Windows machine: Windows 11 arm64 under Parallels, on this Mac.

The machine stands for GitHub's ``windows-arm64`` place. It keeps its own
clone of the repository and its caches on a Dev Drive (``D:``), and is driven
over SSH as the user ``tomas``, never as SYSTEM and never through ``prlctl
exec``: nobody signs in to Windows after boot, and ``sshd`` runs anyway.

This module builds ``prlctl``'s, ``ssh``'s and ``git``'s arguments and reads
what ``prlctl list -i`` says. The Mac's working files cross by a snapshot (a
commit of the working tree made through a temporary index, the Mac's own index,
stash and refs untouched) pushed over SSH into one ref of the machine's clone,
which checks it out. ``run`` runs a command of ``just`` in the machine
(``just test windows-vm engine``). It imports the standard library only, and
``run`` the Linux machine's module (``validation._linux_vm``), for its lock
and its stop, inside itself: that module needs ``fcntl``.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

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

GIT_BIN = "C:\\Program Files\\Git\\bin;C:\\Program Files\\Git\\usr\\bin"
"""Git for Windows' bash and its tools, put first on the ``PATH`` of every
command run in the machine: ``just``'s recipes run in ``bash`` (the root
justfile's ``shell``), and the installer puts only ``Git\\cmd`` on the
``PATH``, where a ``bash`` found otherwise may be WSL's."""

READY_SECONDS: float = 60
"""How long the machine may take, once resumed, to answer over SSH before
the run gives up on it."""

SUSPEND_SECONDS: float = 60
"""How long ``prlctl suspend`` may take before it is given up: it runs deaf
to signals, so a hung Parallels would otherwise leave the run unstoppable."""

REFUSED = 2
"""The exit code of a run refused before the machine did anything, as the
Linux machine's."""

STOPPED = 130
"""The exit code of a run stopped by Ctrl-C, as the shell gives it."""

MACHINE_DOWN = 125
"""The exit code of a run whose machine did not resume or answer: the
machine's failure, not the command's, as the Linux machine's."""

SSH_FAILED = 255
"""The exit code ``ssh`` gives for its own failure (no connection, a
connection lost), never a remote command's own."""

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
        # A machine that does not answer, or stops answering (suspended
        # under the run), ends ssh with 255 instead of hanging it.
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=4",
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


CLONE_STEPS = (
    "the clone's checkout",
    "the clone's submodules' sync",
    "the clone's submodules' update",
    "the clone's clean",
)
"""Each of ``clone_commands``' commands, as a failure names it."""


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
        step="the push into the machine's clone",
        fix=(
            f"Fix: check that {spec.user} can ssh to {spec.ssh_host} with "
            f"{spec.ssh_key} and that {spec.clone} is a git clone there"
        ),
    )
    for step, command in zip(CLONE_STEPS, clone_commands(spec, commit), strict=True):
        _run(
            wrap(command),
            cwd=where,
            step=step,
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
    step: str | None = None,
) -> str:
    """Run `args` in `cwd` with `env` over this environment and return what
    it printed; any failure, a missing program or a timeout included, is a
    `CarryError` naming `step` (the command's first two words when ``None``)
    and ending with `fix`."""
    what = step if step is not None else shlex.join(args[:2])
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
        raise CarryError(f"{what} could not run: {error}\n{fix}") from None
    if done.returncode != 0:
        raise CarryError(
            f"{what} failed ({done.returncode}): {done.stderr.strip()}\n{fix}"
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
    """Return what ``prlctl list -i`` says of the machine.

    Raises
    ------
    ValueError
        When ``prlctl`` is missing, hangs or fails, with a ``Fix:`` line.
    """
    try:
        done = subprocess.run(
            list_args(spec), check=False, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(
            f"prlctl could not describe {spec.name!r}: {error}\n"
            "Fix: install Parallels Desktop, or check that it answers "
            f"(prlctl list -i {shlex.quote(spec.name)})"
        ) from None
    if done.returncode != 0:
        raise ValueError(
            f"prlctl could not describe {spec.name!r}: {done.stderr.strip()}\n"
            "Fix: install Parallels Desktop and check the machine's name"
        )
    return done.stdout


def start_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that start the machine when it is
    stopped, not suspended."""
    return ["prlctl", "start", spec.name]


_SAFE_WORD = re.compile(r"[\w.,:/=+@-]+")


def _cmd_word(word: str) -> str:
    """Return `word` as ``cmd.exe`` passes it on: bare when it holds no
    character ``cmd`` reads, else in double quotes.

    Raises
    ------
    ValueError
        For a word with ``"``, ``%`` or ``!``, which no quoting passes on
        whole, with a ``Fix:`` line.
    """
    if _SAFE_WORD.fullmatch(word):
        return word
    if set(word) & set('"%!'):
        raise ValueError(
            f"{word!r} cannot be passed to the Windows machine's cmd.exe.\n"
            'Fix: leave out the ", % or ! in it'
        )
    return f'"{word}"'


def remote_command(spec: VmSpec, words: Sequence[str]) -> str:
    """Return the line the machine runs for `words`: the one place that
    knows the shell ``sshd`` hands it to, ``cmd.exe`` (Windows' OpenSSH's
    default; no ``DefaultShell`` is set).

    It goes into the clone (``cd /d``, which changes the drive too), sets
    the cache root, puts Git for Windows' bash first on the ``PATH``
    (``GIT_BIN``), then runs `words`, each step only after the one before
    passed; its code is `words`' own.
    """
    return " && ".join(
        [
            f"cd /d {spec.clone}",
            f'set "SQ_CACHE={spec.cache_root}"',
            f'set "PATH={GIT_BIN};%PATH%"',
            " ".join(_cmd_word(word) for word in words),
        ]
    )


def _say(text: str) -> None:
    """Write `text` to standard error, at once."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


def _step(args: Sequence[str]) -> int:
    """Run one command, its output streamed to the terminal, and return its
    exit code; a command ended by a signal gives 128 and its number, as the
    shell says it."""
    try:
        code = subprocess.run(list(args), check=False).returncode
    except OSError as error:
        _say(f"{args[0]} could not run: {error}")
        return 127
    return 128 - code if code < 0 else code


def _answers(spec: VmSpec) -> bool:
    """Return whether the machine answers over ssh now."""
    try:
        done = subprocess.run(
            exec_args(spec, ["exit 0"]),
            check=False,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _reached(base: VmSpec) -> VmSpec | None:
    """Wait, for at most ``READY_SECONDS``, until the machine has an address
    and answers over ssh there; return it reached at that address, None
    when it never did."""
    deadline = time.monotonic() + READY_SECONDS
    while True:
        try:
            host = address(base)
        except ValueError:
            host = None
        if host is not None and _answers(reached := vm_spec(host)):
            return reached
        if time.monotonic() >= deadline:
            return None
        time.sleep(1)


def _down(spec: VmSpec, why: str) -> int:
    """Say that the machine failed, `why`, and return ``MACHINE_DOWN``."""
    _say(
        f"The machine {spec.name!r} {why}: its failure, not the command's.\n"
        f"Fix: prlctl list -i {shlex.quote(spec.name)}, and start it in "
        "Parallels Desktop if it will not resume; then the same just command "
        "again"
    )
    return MACHINE_DOWN


def _woken(base: VmSpec) -> int:
    """Resume the machine, or start it when stopped; return the step's code,
    or ``MACHINE_DOWN`` when it is in a state neither reaches.

    Raises
    ------
    ValueError
        When ``prlctl`` cannot say its state, with a ``Fix:`` line.
    """
    now = state(base)
    if now == "running":
        return 0
    if now in ("suspended", "paused"):
        args = resume_args(base)
    elif now == "stopped":
        args = start_args(base)
    else:
        return _down(base, f"is {now}, which a run neither resumes nor starts")
    if code := _step(args):
        return _down(base, f"did not resume ({shlex.join(args)} gave {code})")
    return 0


def _in_the_machine(base: VmSpec, root: Path, words: Sequence[str]) -> int:
    """Wake the machine, wait until it answers, carry the working files of
    the checkout at `root`, bring its tools to the lock and run `words`.

    ``tools/fetch.sh`` runs every time, as in the Linux machine: on Windows
    it fetches Bazel alone, and costs a second when nothing changed."""
    if code := _woken(base):
        return code
    spec = _reached(base)
    if spec is None:
        return _down(base, f"did not answer over ssh within {READY_SECONDS:g} s")
    try:
        carry(spec, snapshot(root), root=root)
    except CarryError as error:
        _say(str(error))
        return 1
    for step in (["bash", "tools/fetch.sh"], list(words)):
        code = _step(exec_args(spec, [remote_command(spec, step)]))
        if code == SSH_FAILED:
            return _down(spec, f"stopped answering over ssh ({step[0]} ...)")
        if code:
            return code
    return 0


def _suspend(base: VmSpec, linux: "ModuleType") -> bool:
    """Suspend the machine, deaf to signals while it does but for at most
    ``SUSPEND_SECONDS``, and return whether it did; say so with a ``Fix:``
    line when it is left running."""
    args = suspend_args(base)
    with linux._deaf():
        try:
            done = subprocess.run(
                args, check=False, capture_output=True, timeout=SUSPEND_SECONDS
            )
        except subprocess.TimeoutExpired:
            _say(f"{shlex.join(args)} took over {SUSPEND_SECONDS:g} s: given up.")
            suspended = False
        except OSError:
            suspended = False
        else:
            suspended = done.returncode == 0
    if not suspended:
        _say(
            f"The machine {base.name!r} could not be suspended, and may still "
            f"run.\nFix: {shlex.join(args)}"
        )
    return suspended


def run(
    root: Path,
    task: str,
    types: Sequence[str],
    depth: str,
    *,
    options: Sequence[str] = (),
    dry: bool = False,
) -> int:
    """Run ``just <options> <task> local <types> <depth>`` in the machine.

    Under the machines' one lock (the Linux machine's ``lock_path``), the
    Linux machine is stopped if it runs, the Windows machine resumed (or
    started when stopped) and waited for until it answers over ssh
    (``READY_SECONDS``), the working files carried into its clone
    (``snapshot``, ``carry``), its tools brought to the lock
    (``tools/fetch.sh``), the command run with its output streamed here
    (``remote_command``), and the machine suspended whatever happened,
    Ctrl-C, SIGTERM and SIGHUP included, as the Linux machine is stopped.
    The suspend itself is deaf to them. A command ssh started in the machine
    may outlive a Ctrl-C there, and is suspended with it.

    Parameters
    ----------
    root : Path
        The checkout, the main one or a worktree.
    task : str
        ``check``, ``test``, ``validate`` or ``build``.
    types : sequence of str
        The task's types.
    depth : str
        ``fast``, ``deep`` or ``sweep``.
    options : sequence of str
        The options given, each ``name=value``.
    dry : bool
        Say what would run, and call no ``prlctl`` and no ``ssh``.

    Returns
    -------
    int
        The command's exit code; ``REFUSED`` when ``prlctl`` is missing or
        cannot say the machine's state, said with a ``Fix:`` line;
        ``MACHINE_DOWN`` when the machine did not resume, did not answer, or
        stopped answering; 1 when the carry failed; ``STOPPED`` (or 128 and
        the signal's number) when a signal stopped the run; a failing
        step's code.
    """
    root = root.resolve()
    words = ["just", *options, task, "local", *types, depth]
    shown = vm_spec("<its address>")
    try:
        fetch, command = (
            remote_command(shown, step) for step in (["bash", "tools/fetch.sh"], words)
        )
    except ValueError as error:
        _say(str(error))
        return REFUSED
    if dry:
        print(  # noqa: T201
            "would stop the Linux machine if it runs, resume "
            f"{VM_NAME!r}, carry the working files into {CLONE}, run over ssh\n"
            f"  {fetch}\n  {command}\nand suspend it",
            flush=True,
        )
        return 0
    from validation import _linux_vm

    if shutil.which("prlctl") is None:
        _say(
            "prlctl, Parallels Desktop's tool the Windows machine runs in, is "
            "not installed.\nFix: install Parallels Desktop "
            '(docs/architecture/setup.md, "The Windows machine")'
        )
        return REFUSED
    base = vm_spec("")
    entered = False
    woken = False
    suspended: bool | None = None
    try:
        with _linux_vm._signals_stop(), _linux_vm._held(_linux_vm.lock_path()):
            entered = True
            try:
                if not _linux_vm.stop_if_running():
                    return REFUSED
                woken = True
                return _in_the_machine(base, root, words)
            except ValueError as error:
                _say(str(error))
                return REFUSED
            finally:
                if woken:
                    suspended = _suspend(base, _linux_vm)
    except (KeyboardInterrupt, _linux_vm._Stopped) as signalled:
        code = signalled.code if isinstance(signalled, _linux_vm._Stopped) else STOPPED
    # A signal stopped the run: before the machine was woken, it was never
    # touched; else it is suspended here, if the signal came before the
    # suspend could start, and said suspended only once that succeeded.
    if not entered or not woken:
        _say(f"Stopped before the run woke {VM_NAME!r}: it was not touched.")
        return code
    if suspended is None:
        suspended = _suspend(base, _linux_vm)
    if suspended:
        _say(f"Stopped; the machine {VM_NAME!r} is suspended.")
    else:
        _say("Stopped.")
    return code
