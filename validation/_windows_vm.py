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
(``just test windows-vm engine``). ``clean`` trims its caches inside it now
(``just clean windows-vm``), and ``compact`` compacts its disk images on the
Mac when the daily clean finds it due and the machine stopped. It imports the
standard library only, and ``run``, ``clean`` and ``compact`` the Linux
machine's module (``validation._linux_vm``), for its lock and its stop, inside
themselves: that module needs ``fcntl``.
"""

import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from validation import _passes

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

HOST_KEY_ALIAS = "sqlearn-windows-vm"
"""The name the machine's host key is kept and checked under in
``KNOWN_HOSTS``, whatever address Parallels' DHCP gives it: a new address
is no new host, and whatever holds an old one is no longer trusted."""

RUN_REF = "refs/sqlearn/run"
"""The one ref of the clone's that a run's snapshot is pushed to, forced each
run: never a branch, so a push never meets the clone's checked-out one."""

GIT_ROOT = "C:\\Program Files\\Git"
"""Git for Windows' folder in the machine, its installer's default."""


def git_paths() -> tuple[str, str, str]:
    """Return what the machine runs of Git for Windows, all under
    ``GIT_ROOT``: Bazel's shell (``BAZEL_SH``), the folders put first on the
    ``PATH`` (``GIT_BIN``) and the push's receive-pack (``RECEIVE_PACK``)."""
    bash = f"{GIT_ROOT}\\bin\\bash.exe"
    receive = f'"{bash.replace(chr(92), "/")}" -c "eval git receive-pack $0"'
    return bash, f"{GIT_ROOT}\\bin;{GIT_ROOT}\\usr\\bin", receive


BAZEL_SH = git_paths()[0]
"""The bash Bazel's shell actions run in, as ``bazel.yml`` sets it."""

RUNNER_BAZELRC = Path("engine") / "bazel" / "windows_runner.bazelrc"
"""GitHub's Windows runners' home ``.bazelrc``, in the checkout; the
machine's is this file with Bazel's output root on the Dev Drive."""

RUNNER_OUTPUT_ROOT = "startup --output_user_root=C:/sqb"
"""The runner file's output root line, short for Windows' path limit."""

OUTPUT_ROOT_PATH = "D:/sqb"
"""Bazel's output root in the machine: as short as the runner's, on the Dev
Drive, outside the cache root."""

OUTPUT_ROOT = f"startup --output_user_root={OUTPUT_ROOT_PATH}"
"""The machine's output root line."""

OUTPUT_ROOT_VARIABLE = "SQ_BAZEL_OUTPUT_ROOT"
"""The variable every command in the machine gets, naming
``OUTPUT_ROOT_PATH``, so the daily clean that ends a ``just`` command there
judges Bazel's output bases where they are (``validation._stores``' own
``OUTPUT_ROOT_VARIABLE``)."""

TRIM = ["uv", "run", "--locked", "python", "-m", "validation._stores", "--trim-root"]
"""The command that trims the machine's cache root and Bazel's output root
now, due or not: the clean on demand inside it."""

COMPACT_STAMP = ".windows-compacted"
"""The file in the Mac's cache root whose time is the last compaction of the
machine's disks, or the last day it was due and the machine was not stopped."""

COMPACT_DAYS = 7
"""How many days the daily clean waits between two compactions."""

TIMED_OUT = 124
"""The code a compaction is given when it outlives ``COMPACT_SECONDS``, as
``timeout(1)`` gives."""

COMPACT_SECONDS: float = 3600
"""How long one disk's compaction may take before the clean stops waiting
for it; it is left to finish."""

STOP_SECONDS: float = 120
"""How long ``prlctl stop`` (Windows shut down, never killed) may take."""

HOME_BAZELRC = "%USERPROFILE%\\.bazelrc"
"""The machine's home ``.bazelrc``, which Bazel reads after the
workspace's, as ``cmd.exe`` names it."""

LEFTOVER = "just.exe"
"""The program a run starts in the machine: one left running, by a Ctrl-C
that ended only the Mac's ssh, is ended with its tree before the next carry.
Bazel's server, detached from it, is left warm."""

NOT_FOUND = 128
"""``taskkill``'s code when no such process runs."""

GIT_BIN = git_paths()[1]
"""Git for Windows' bash and its tools, put first on the ``PATH`` of every
command run in the machine: ``just``'s recipes run in ``bash`` (the root
justfile's ``shell``), and the installer puts only ``Git\\cmd`` on the
``PATH``, where a ``bash`` found otherwise may be WSL's."""

READY_SECONDS: float = 60
"""How long the machine may take, once resumed, to answer over SSH before
the run gives up on it."""

RESET_SECONDS: float = 180
"""How long a machine the run woke may take to answer over ssh after its one
reset: Windows sometimes resumes with its network stuck (no address, ssh
refused, 2026-12-16), and a reset brought ssh back in about 50 s."""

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
    of ours under ``HOST_KEY_ALIAS`` and the machine's accepted once."""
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
        f"HostKeyAlias={HOST_KEY_ALIAS}",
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


RECEIVE_PACK = git_paths()[2]
"""The program a push runs in the machine. git names the clone to it in
single quotes (``'D:/src/sqlearn'``), which ``cmd.exe``, Windows' OpenSSH's
shell, passes on as part of the path (``does not appear to be a git
repository``, seen 2026-12-11); Git for Windows' bash gets them as ``$0`` and
its ``eval`` takes them off. Seen to work for this path, plain words alone:
``clone_url`` refuses a clone path with a space or a quote."""


def clone_url(spec: VmSpec) -> str:
    """Return the URL ``git push`` gives the clone: scp's form, the Windows
    path with forward slashes (``tomas@host:D:/src/sqlearn``).

    Raises
    ------
    ValueError
        For a clone path that is not one plain word (``_SAFE_WORD``), which
        ``RECEIVE_PACK``'s ``eval`` would split or unquote, with a ``Fix:``
        line.
    """
    path = spec.clone.replace(chr(92), "/")
    if not _SAFE_WORD.fullmatch(path):
        raise ValueError(
            f"The Windows machine's clone path {spec.clone!r} is not one plain "
            "word, which the push's receive-pack is seen to pass on.\n"
            "Fix: keep the clone at a path without spaces or quotes (CLONE)"
        )
    return f"{spec.user}@{spec.ssh_host}:{path}"


def push_args(spec: VmSpec, commit: str, url: str | None = None) -> list[str]:
    """Return the ``git`` arguments, run in the Mac's checkout, that push
    `commit` into the clone's run ref, forced, over the same ssh as
    `exec_args`.

    The push skips the Mac's pre-push hook: it guards pushes to GitHub
    (``pins_test``, which a moved submodule fails), and this push publishes
    nothing. A push to the machine runs its receive-pack through
    ``RECEIVE_PACK``; one to `url`, a path of this Mac's, runs git's own.
    """
    return [
        "git",
        "-c",
        f"core.sshCommand={shlex.join(_ssh(spec))}",
        "push",
        "--quiet",
        "--no-verify",
        *([f"--receive-pack={RECEIVE_PACK}"] if url is None else []),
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

    Its tree is the record of passes' key, ``_passes.working_tree``, built
    through a copy of the index, never the real one, so the index, the
    stash, the refs and the working files are left as they were; only its
    objects are written into the object store, reachable from no ref. (``git
    stash create`` would miss untracked files.)

    Raises
    ------
    CarryError
        When `root` is no git checkout or git fails, with a ``Fix:`` line.
    """
    fix = f"Fix: check that {root} is a git checkout with a commit"
    head = _git(root, ["rev-parse", "--verify", "HEAD"], fix=fix)
    try:
        tree = _passes.working_tree(root)
    except _passes.PassesError as error:
        raise CarryError(str(error)) from None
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
        # The clone fetches each submodule's pin from its upstream: a
        # submodule at a commit made on the Mac alone is not there.
        pinned = (
            "; a submodule at a commit missing from its upstream (made on this "
            "Mac alone) cannot be fetched there: push that commit to the "
            "submodule's upstream, or check out one it has"
            if step == "the clone's submodules' update"
            else ""
        )
        _run(
            wrap(command),
            cwd=where,
            step=step,
            fix=(
                f"Fix: read git's message above{pinned}; if the clone "
                f"{spec.clone} is broken, clone it again"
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


def reset_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that reset (restart) the machine."""
    return ["prlctl", "reset", spec.name]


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
        whole, or a quoted one ending in a backslash, with a ``Fix:`` line.
    """
    if _SAFE_WORD.fullmatch(word):
        return word
    if set(word) & set('"%!'):
        raise ValueError(
            f"{word!r} cannot be passed to the Windows machine's cmd.exe.\n"
            'Fix: leave out the ", % or ! in it'
        )
    if word.endswith("\\"):
        # A closing "\" would read as an escaped quote, the word left open.
        raise ValueError(
            f"{word!r} ends in a backslash, which would escape its closing "
            "quote in the Windows machine.\nFix: leave out the last backslash"
        )
    return f'"{word}"'


def remote_command(spec: VmSpec, *steps: Sequence[str]) -> str:
    """Return the line the machine runs for `steps`, each a command's words:
    with ``_line``, the one place that knows the shell ``sshd`` hands it to,
    ``cmd.exe`` (Windows' OpenSSH's default; no ``DefaultShell`` is set).

    Raises
    ------
    ValueError
        For a word ``cmd.exe`` cannot pass on, with a ``Fix:`` line.
    """
    return _line(spec, *(" ".join(_cmd_word(w) for w in step) for step in steps))


def _line(spec: VmSpec, *commands: str) -> str:
    """Return the line that goes into the clone (``cd /d``, which changes
    the drive too), sets the cache root with forward slashes (as
    ``bazel.yml``'s ``cygpath -m``: a ``.bazelrc`` reads a backslash as an
    escape), uv's cache in it (``UV_CACHE_DIR``, as the justfile sets it,
    for a command such as ``TRIM`` that runs uv outside ``just``: uv's own
    place is on C:) and Bazel's shell, puts Git for Windows' bash first on
    the ``PATH`` (``GIT_BIN``), names Bazel's output root
    (``OUTPUT_ROOT_VARIABLE``), then runs `commands`, cmd's own text, each only
    after the one before passed; its code is theirs."""
    root = spec.cache_root.replace(chr(92), "/")
    return " && ".join(
        [
            f"cd /d {spec.clone}",
            f'set "SQ_CACHE={root}"',
            f'set "UV_CACHE_DIR={root}/uv"',
            f'set "{OUTPUT_ROOT_VARIABLE}={OUTPUT_ROOT_PATH}"',
            f'set "BAZEL_SH={BAZEL_SH}"',
            f'set "PATH={GIT_BIN};%PATH%"',
            *commands,
        ]
    )


def home_bazelrc(root: Path) -> str:
    """Return the machine's home ``.bazelrc``: the checkout's
    ``RUNNER_BAZELRC`` at `root` with its output root on the Dev Drive.

    Raises
    ------
    ValueError
        When the file is missing or names no ``RUNNER_OUTPUT_ROOT`` line,
        with a ``Fix:`` line.
    """
    path = root / RUNNER_BAZELRC
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(
            f"{path} could not be read: {error}\n"
            "Fix: run from a sqlearn checkout, which holds it"
        ) from None
    lines = text.splitlines(keepends=True)
    found = [i for i, line in enumerate(lines) if line.strip() == RUNNER_OUTPUT_ROOT]
    if len(found) != 1:
        raise ValueError(
            f"{path} does not name its output root as {RUNNER_OUTPUT_ROOT!r} "
            "once, so the Windows machine's cannot be put on D:.\n"
            "Fix: teach validation/_windows_vm.py the file's new line "
            "(RUNNER_OUTPUT_ROOT)"
        )
    lines[found[0]] = lines[found[0]].replace(RUNNER_OUTPUT_ROOT, OUTPUT_ROOT)
    return "".join(lines)


def _install_bazelrc(spec: VmSpec, text: str) -> int:
    """Write `text` into the machine's home ``.bazelrc`` when it differs
    from what is there, so Bazel's server is not restarted for nothing;
    return the write's code, 0 when nothing was written."""
    try:
        found = subprocess.run(
            exec_args(spec, [f'type "{HOME_BAZELRC}"']),
            check=False,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        found = None
    if found is not None:
        if found.returncode == SSH_FAILED:
            return SSH_FAILED
        there = found.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
        if found.returncode == 0 and there == text:
            return 0
    new = f"{HOME_BAZELRC}.new"
    line = _line(spec, f'cat > "{new}"', f'move /y "{new}" "{HOME_BAZELRC}" > nul')
    try:
        done = subprocess.run(
            exec_args(spec, [line]),
            check=False,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        _say(
            f"The machine's home .bazelrc could not be written: {error}\n"
            f"Fix: check that {HOME_BAZELRC} is writable in the machine"
        )
        return 1
    if done.returncode not in (0, SSH_FAILED):
        _say(
            "The machine's home .bazelrc could not be written: "
            f"{done.stderr.decode('utf-8', 'replace').strip()}\n"
            f"Fix: check that {HOME_BAZELRC} is writable in the machine"
        )
    return done.returncode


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


def _reached(base: VmSpec, seconds: float | None = None) -> VmSpec | None:
    """Wait, for at most ``READY_SECONDS``, until the machine has an address
    and answers over ssh there; return it reached at that address, None
    when it never did."""
    deadline = time.monotonic() + (READY_SECONDS if seconds is None else seconds)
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


def _answering(base: VmSpec, woke: dict[str, object]) -> VmSpec | None:
    """Wait until the machine answers over ssh (``_reached``); a machine this
    run woke that does not is reset once, and waited for again for at most
    ``RESET_SECONDS``: Windows sometimes resumes with its network stuck. A
    machine that was already running is never reset: it may hold the user's
    own work. None when it still does not answer."""
    spec = _reached(base)
    if spec is not None or not woke.get("woke"):
        return spec
    _say(
        f"The machine {base.name!r} did not answer over ssh within "
        f"{READY_SECONDS:g} s of waking: resetting it once (Windows sometimes "
        "resumes with its network stuck)."
    )
    if _step(reset_args(base)):
        return None
    return _reached(base, RESET_SECONDS)


def _down(spec: VmSpec, why: str) -> int:
    """Say that the machine failed, `why`, and return ``MACHINE_DOWN``."""
    _say(
        f"The machine {spec.name!r} {why}: its failure, not the command's.\n"
        f"Fix: prlctl reset {shlex.quote(spec.name)} and wait a minute "
        "(Windows sometimes resumes with its network stuck), or prlctl list "
        f"-i {shlex.quote(spec.name)} and start it in Parallels Desktop if it "
        "will not resume; then the same just command again"
    )
    return MACHINE_DOWN


def _woken(base: VmSpec, woke: dict[str, object]) -> int:
    """Resume the machine, or start it when stopped; return the step's code,
    ``MACHINE_DOWN`` when it is in a state neither reaches, or ``REFUSED``,
    said with a ``Fix:`` line, while ``prl_disk_tool`` still compacts one of
    its disks (``compacting``): the machines' lock does not outlast a
    compaction left to finish. `woke` gets
    the state found (``"found"``), and ``"woke"`` set just before the
    resume or start runs: only then does the run suspend the machine after;
    one found running is left running.

    Raises
    ------
    ValueError
        When ``prlctl`` cannot say its state, with a ``Fix:`` line.
    """
    listing = _listing(base)
    now = woke["found"] = parse_state(listing)
    if now == "running":
        return 0
    if now in ("suspended", "paused"):
        args = resume_args(base)
    elif now == "stopped":
        args = start_args(base)
    else:
        return _down(base, f"is {now}, which a run neither resumes nor starts")
    if busy := compacting(disks(listing)):
        _say(_still_compacting(base, busy))
        return REFUSED
    woke["woke"] = True
    if code := _step(args):
        return _down(base, f"did not resume ({shlex.join(args)} gave {code})")
    return 0


FETCH = (["bash", "tools/fetch.sh"], ["bash", "tools/bazel_cache_rc.sh", "."])
"""The steps that bring the machine's tools to the lock and write the
workspace's ``.bazelrc.cache`` (Bazel's stores in the cache root), as
``bazel.yml``'s Windows step: Windows has no Bazel wrapper to write it."""


BAZEL_INFO = ["bash", "tools/bazel_info_env.sh"]
"""What ``just`` runs under in the machine: the script that gives it Bazel's
own answers (``SQ_OUTPUT_BASE``, ``SQ_REPOSITORY_CACHE``), as ``bazel.yml``'s
step "Where Bazel keeps its files on Windows" does, in the same ssh command,
since no variable crosses from one to the next. The Windows probe
(``//engine/bazel/toolchain/probe/windows:shell_test``) reads them."""


def _ended(spec: VmSpec) -> int:
    """End a ``LEFTOVER`` still running in the machine, with its tree;
    return 0 when one was ended or none ran, else the code, said with a
    ``Fix:`` line (``SSH_FAILED`` left to the caller to say). None running
    is the usual case, and taskkill's complaint of it is not shown."""
    kill = ["taskkill", "/F", "/T", "/IM", LEFTOVER]
    args = exec_args(spec, [remote_command(spec, kill)])
    try:
        done = subprocess.run(args, check=False, capture_output=True, text=True)
    except OSError as error:
        _say(f"{args[0]} could not run: {error}")
        return 127
    code = 128 - done.returncode if done.returncode < 0 else done.returncode
    if code != NOT_FOUND:
        sys.stdout.write(done.stdout)
        sys.stdout.flush()
        sys.stderr.write(done.stderr)
        sys.stderr.flush()
    if code in (0, NOT_FOUND):
        return 0
    if code != SSH_FAILED:
        _say(
            f"A {LEFTOVER} left by an earlier run could not be ended ({code}).\n"
            f"Fix: end it in the machine (taskkill /F /T /IM {LEFTOVER}); then "
            "the same just command again"
        )
    return code


def _lost(spec: VmSpec, what: str) -> int:
    """Say that ssh's connection failed under `what`; ``MACHINE_DOWN``."""
    return _down(spec, f"stopped answering over ssh ({what})")


def _in_the_machine(
    base: VmSpec,
    root: Path,
    words: Sequence[str],
    rc: str,
    woke: dict[str, object],
    commit: str | None,
) -> int:
    """Wake the machine, wait until it answers, end what an earlier run left
    running, carry `commit` (when None, a snapshot of the working files of
    the checkout at `root`), write the
    home ``.bazelrc`` `rc` when it differs, bring its tools to the lock and
    run `words`.

    ``tools/fetch.sh`` runs every time, as in the Linux machine: on Windows
    it fetches Bazel alone, and costs a second when nothing changed."""
    if code := _woken(base, woke):
        return code
    spec = _answering(base, woke)
    if spec is None:
        return _down(base, "did not answer over ssh, a reset included where it woke it")
    if code := _ended(spec):
        return _lost(spec, "taskkill") if code == SSH_FAILED else code
    try:
        carry(spec, snapshot(root) if commit is None else commit, root=root)
    except CarryError as error:
        _say(str(error))
        return 1
    if code := _install_bazelrc(spec, rc):
        return _lost(spec, "the home .bazelrc") if code == SSH_FAILED else code
    for what, line in (
        ("the fetch", remote_command(spec, *FETCH)),
        (words[0], remote_command(spec, [*BAZEL_INFO, *words])),
    ):
        code = _step(exec_args(spec, [line]))
        if code == SSH_FAILED:
            return _lost(spec, what)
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
    """Run ``just <options> <task> local <types> <depth>`` in the machine
    (``run_words``), the working files carried as they are.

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
        ``run_words``'s code.
    """
    return run_words(root, [task, "local", *types, depth], options=options, dry=dry)


def run_words(
    root: Path,
    words: Sequence[str],
    *,
    options: Sequence[str] = (),
    dry: bool = False,
    snapshot: str | None = None,
) -> int:
    """Run ``just <options> <words>`` in the machine: a task's
    ``<task> local <types> <depth>``, or the loop's platform stages
    (``_loop.machine_words``).

    Under the machines' one lock (the Linux machine's ``lock_path``), the
    Linux machine is stopped if it runs, the Windows machine resumed (or
    started when stopped) and waited for until it answers over ssh
    (``READY_SECONDS``), the working files carried into its clone
    (``snapshot``, ``carry``; the commit `snapshot` when given), its tools
    brought to the lock (``tools/fetch.sh``), the command run with its
    output streamed here (``remote_command``), and the machine suspended
    whatever happened, Ctrl-C, SIGTERM and SIGHUP included, as the Linux
    machine is stopped.
    The suspend itself is deaf to them. A command ssh started in the machine
    may outlive a Ctrl-C there, and is suspended with it.

    Parameters
    ----------
    root : Path
        The checkout, the main one or a worktree.
    words : sequence of str
        The words after ``just`` and the options.
    options : sequence of str
        The options given, each ``name=value``.
    dry : bool
        Say what would run, and call no ``prlctl`` and no ``ssh``.
    snapshot : str, optional
        The commit to carry (the loop's, of the content the Mac keyed);
        a new ``snapshot`` of the working files when None.

    Returns
    -------
    int
        The command's exit code; ``REFUSED`` when ``prlctl`` is missing or
        cannot say the machine's state, said with a ``Fix:`` line;
        ``MACHINE_DOWN`` when the machine did not resume, did not answer, or
        stopped answering; ``REFUSED`` while ``prl_disk_tool`` still
        compacts one of its disks; 1 when the carry failed; ``STOPPED`` (or 128 and
        the signal's number) when a signal stopped the run; a failing
        step's code.
    """
    root = root.resolve()
    words = ["just", *options, *words]
    shown = vm_spec("<its address>")
    try:
        fetch = remote_command(shown, *FETCH)
        command = remote_command(shown, [*BAZEL_INFO, *words])
        rc = home_bazelrc(root)
    except ValueError as error:
        _say(str(error))
        return REFUSED
    if dry:
        carried = "the working files" if snapshot is None else f"the commit {snapshot}"
        print(  # noqa: T201
            "would stop the Linux machine if it runs, resume "
            f"{VM_NAME!r}, end a {LEFTOVER} left running there, carry "
            f"{carried} into {CLONE}, write {HOME_BAZELRC} with "
            f"{OUTPUT_ROOT!r} where it differs, run over ssh\n"
            f"  {fetch}\n  {command}\nand suspend it if this run woke it",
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
    woke: dict[str, object] = {"woke": False, "found": None}
    suspended: bool | None = None
    try:
        with _linux_vm._signals_stop(), _linux_vm._held(_linux_vm.lock_path()):
            try:
                if not _linux_vm.stop_if_running():
                    return REFUSED
                return _in_the_machine(base, root, words, rc, woke, snapshot)
            except ValueError as error:
                _say(str(error))
                return REFUSED
            finally:
                if woke["woke"]:
                    suspended = _suspend(base, _linux_vm)
                elif woke["found"] == "running":
                    _say(
                        f"The machine {VM_NAME!r} was running before this run: "
                        "it is left running."
                    )
    except (KeyboardInterrupt, _linux_vm._Stopped) as signalled:
        code = signalled.code if isinstance(signalled, _linux_vm._Stopped) else STOPPED
    # A signal stopped the run: a machine this run did not wake is left as
    # it was; else it is suspended here, if the signal came before the
    # suspend could start, and said suspended only once that succeeded.
    if not woke["woke"]:
        _say(f"Stopped; this run did not wake {VM_NAME!r}: it is left as it was.")
        return code
    if suspended is None:
        suspended = _suspend(base, _linux_vm)
    if suspended:
        _say(f"Stopped; the machine {VM_NAME!r} is suspended.")
    else:
        _say("Stopped.")
    return code


def disks(listing: str) -> list[str]:
    """Return the image of each hard disk ``prlctl list -i`` gives the
    machine (its ``hdd<n>`` lines' ``image='...'``), in its order."""
    return re.findall(r"^\s*hdd\d+\b.*?\bimage='([^']+)'", listing, re.MULTILINE)


PS = ["ps", "-A", "-ww", "-o", "command="]
"""The arguments that list every process's command line, whole."""


def compacting(images: Sequence[str]) -> list[str]:
    """Return those of `images` a ``prl_disk_tool compact`` still compacts,
    as ``ps`` lists it: one left running by a Ctrl-C or past
    ``COMPACT_SECONDS``, after the machines' lock was let go, or started by
    hand.

    Raises
    ------
    ValueError
        When ``ps`` cannot list the processes, with a ``Fix:`` line: the
        machine is not woken nor compacted unseen.
    """
    try:
        done = subprocess.run(
            PS, check=False, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        done = None
        why = str(error)
    else:
        why = done.stderr.strip()
    if done is None or done.returncode != 0:
        raise ValueError(
            f"ps could not say whether prl_disk_tool still compacts: {why}\n"
            f"Fix: check that {shlex.join(PS)} lists the processes"
        )
    tools = [
        line
        for line in done.stdout.splitlines()
        if "prl_disk_tool" in line and " compact" in line
    ]
    return [image for image in images if any(image in line for line in tools)]


def _still_compacting(base: VmSpec, busy: Sequence[str]) -> str:
    """Return what is said when `busy`, disks of the machine, still compact."""
    return (
        f"The machine {base.name!r} is left as it is: prl_disk_tool still "
        f"compacts {', '.join(busy)}.\nFix: wait for prl_disk_tool to end "
        "(pgrep -fl prl_disk_tool), then the same just command again"
    )


def compact_args(disk: str) -> list[str]:
    """Return the arguments that compact the disk image `disk` with
    Parallels' own tool: never its ``--force``, which would drop a suspended
    machine's state."""
    return ["prl_disk_tool", "compact", "--hdd", disk]


def stop_args(spec: VmSpec) -> list[str]:
    """Return the ``prlctl`` arguments that shut Windows down, never killed."""
    return ["prlctl", "stop", spec.name]


def _compact_due(cache_root: Path, now: float) -> bool:
    """Return whether the compaction is due at `now`: ``COMPACT_STAMP`` in
    `cache_root` is missing or ``COMPACT_DAYS`` old."""
    try:
        stamp = (cache_root / COMPACT_STAMP).stat().st_mtime
    except OSError:
        return True
    return now - stamp >= COMPACT_DAYS * 24 * 3600


def _stamp(cache_root: Path, now: float) -> None:
    """Set ``COMPACT_STAMP``'s time to `now`; a stamp that cannot be written
    makes the compaction due again tomorrow, no more."""
    stamp = cache_root / COMPACT_STAMP
    try:
        stamp.touch()
        os.utime(stamp, (now, now))
    except OSError:
        pass


def _compact_disk(disk: str, say: Callable[[str], None]) -> tuple[int, str]:
    """Compact `disk`, waiting at most ``COMPACT_SECONDS``; return the code
    and what the tool said, ``TIMED_OUT`` when it still runs. The tool runs
    in a session of its own, so a Ctrl-C that stops the command does not
    stop it halfway: it finishes by itself, which is said, and the Ctrl-C
    reaches the caller. One that comes while the tool is being started may
    come before it runs or after, which is said too."""
    try:
        child = subprocess.Popen(
            compact_args(disk),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as error:
        return 127, str(error)
    except KeyboardInterrupt:
        say(
            f"{disk} may be compacting by itself: the Ctrl-C came as "
            "prl_disk_tool started. The machine stays stopped until it ends "
            "(pgrep -fl prl_disk_tool)."
        )
        raise
    try:
        _, err = child.communicate(timeout=COMPACT_SECONDS)
    except subprocess.TimeoutExpired:
        return TIMED_OUT, f"still compacting after {COMPACT_SECONDS:g} s"
    except KeyboardInterrupt:
        say(
            f"{disk} finishes compacting by itself; the machine stays stopped "
            "until it ends."
        )
        raise
    return child.returncode, (err or "").strip()


def _compact(
    base: VmSpec, cache_root: Path, now: float, say: Callable[[str], None]
) -> tuple[list[str], int]:
    """Compact every disk of the machine when it is stopped, the machines'
    lock held, and stamp `cache_root`; a machine in any other state is left
    as it is, said with a ``Fix:`` line. Return the disks compacted and the
    first failure's code, 0 when none failed.

    Raises
    ------
    ValueError
        When ``prlctl`` cannot describe the machine, with a ``Fix:`` line.
    """
    listing = _listing(base)
    now_state = parse_state(listing)
    _stamp(cache_root, now)
    if now_state != "stopped":
        say(
            f"The Windows machine's disks were not compacted: it is {now_state}, "
            "and Parallels compacts a stopped machine's alone without dropping "
            f"its state.\nFix: shut Windows down (prlctl stop "
            f"{shlex.quote(base.name)}), then just clean windows-vm"
        )
        return [], 0
    found = disks(listing)
    if not found:
        say(
            "The Windows machine's disks were not compacted: prlctl list -i "
            f"names no disk image of {base.name!r}.\nFix: prlctl list -i "
            f"{shlex.quote(base.name)}, and teach validation/_windows_vm.py "
            "(disks) its Hardware lines if they changed"
        )
        return [], 1
    if busy := compacting(found):
        say(_still_compacting(base, busy))
        return [], 1
    say("compacting the Windows machine's disks (minutes; Ctrl-C leaves it to finish)")
    done: list[str] = []
    failed = 0
    for disk in found:
        code, said = _compact_disk(disk, say)
        if code == 0:
            done.append(disk)
            say(f"compacted the Windows machine's disk {disk}")
            continue
        if code == TIMED_OUT:
            say(
                f"The Windows machine's disk {disk} is {said}: left to finish, "
                "and no other disk started beside it.\nFix: wait for "
                "prl_disk_tool to end, then just clean windows-vm with the "
                "machine stopped"
            )
            return done, code
        say(
            f"The Windows machine's disk {disk} was not compacted ({code}): "
            f"{said}\nFix: {shlex.join(compact_args(disk))} with the machine "
            "stopped"
        )
        failed = failed or code
    return done, failed


def compact(
    cache_root: Path, now: float, *, say: Callable[[str], None] | None = None
) -> list[str]:
    """Compact the machine's disks on the Mac when it is due, part of the
    daily clean of the Mac's cache root `cache_root`.

    Due once every ``COMPACT_DAYS`` (``COMPACT_STAMP``); then every disk
    image is compacted with Parallels' own tool (``compact_args``) when the
    machine is stopped. A suspended or running machine is never woken, shut
    down nor compacted: that is said once, with a ``Fix:`` line, and the
    stamp written, so it is said once a week, not every day. Nor is a
    machine one of whose disks ``prl_disk_tool`` still compacts
    (``compacting``). It does nothing where Parallels is not installed, nor
    while a run holds the machines' lock (the next day tries again), and
    raises nothing but a Ctrl-C's ``KeyboardInterrupt``, once it said that
    the disk finishes compacting by itself: the command then ends with 130.

    Parameters
    ----------
    cache_root : Path
        The Mac's cache root, which holds the stamp.
    now : float
        The time, in seconds since the epoch.
    say : callable, optional
        What each line is told to; standard error when omitted.

    Returns
    -------
    list of str
        The disk images compacted.
    """
    say = say or _say
    if shutil.which("prlctl") is None or shutil.which("prl_disk_tool") is None:
        return []
    if not _compact_due(cache_root, now):
        return []
    from validation import _linux_vm

    try:
        with _linux_vm._try_held(_linux_vm.lock_path()) as held:
            if not held:
                return []
            try:
                return _compact(vm_spec(""), cache_root, now, say)[0]
            except ValueError as error:
                _stamp(cache_root, now)
                say(f"The Windows machine's disks were not compacted: {error}")
                return []
    except OSError:
        return []


def _stop_vm(base: VmSpec, linux: "ModuleType") -> bool:
    """Shut Windows down, deaf to signals but for at most ``STOP_SECONDS``,
    and return whether it stopped; say so with a ``Fix:`` line when not."""
    args = stop_args(base)
    with linux._deaf():
        try:
            done = subprocess.run(
                args, check=False, capture_output=True, timeout=STOP_SECONDS
            )
        except subprocess.TimeoutExpired:
            _say(f"{shlex.join(args)} took over {STOP_SECONDS:g} s: given up.")
            stopped = False
        except OSError:
            stopped = False
        else:
            stopped = done.returncode == 0
    if not stopped:
        _say(
            f"The machine {base.name!r} could not be shut down, and may still "
            f"run.\nFix: {shlex.join(args)}"
        )
    return stopped


def _trimmed_inside(base: VmSpec, woke: dict[str, object]) -> int:
    """Wake the machine, wait until it answers, end what an earlier run left
    running (``_ended``), as a run does, so the trim never removes what it
    still uses, and trim its cache root and Bazel's output root (``TRIM``)
    in its clone; return the trim's code, or the ending's."""
    if code := _woken(base, woke):
        return code
    spec = _answering(base, woke)
    if spec is None:
        return _down(base, "did not answer over ssh, a reset included where it woke it")
    if code := _ended(spec):
        return _lost(spec, "taskkill") if code == SSH_FAILED else code
    code = _step(exec_args(spec, [remote_command(spec, TRIM)]))
    if code == SSH_FAILED:
        return _lost(spec, "the trim")
    if code:
        _say(
            f"The trim in the machine failed ({code}).\nFix: read its message "
            "above; a clone older than this clean lacks --trim-root, so run a "
            "command there first, which carries the code (just test windows-vm "
            "python), then just clean windows-vm again; a clone that is not "
            "there is made by the set-up (docs/architecture/setup.md, "
            '"The Windows machine")'
        )
    return code


def _put_back(base: VmSpec, woke: dict[str, object], linux: "ModuleType") -> bool:
    """Put a machine this clean woke back as it was found: shut down when it
    was stopped, else suspended. Return whether it is."""
    if woke["found"] == "stopped":
        return _stop_vm(base, linux)
    return _suspend(base, linux)


def clean(root: Path, *, dry: bool = False) -> int:
    """Clean the machine now: ``just clean windows-vm``.

    Under the machines' one lock, the Linux machine stopped if it runs, the
    machine is woken (resumed, or started when stopped), a ``LEFTOVER``
    an earlier run left running ended, and its cache root
    ``D:\\sqlearn_cache`` and Bazel's output root ``D:/sqb`` trimmed to their
    bounds inside it (``TRIM``, run in its clone as it was last carried:
    nothing is carried). Then it is put back as it was found:
    suspended, shut down, or left running. A machine found stopped, shut
    down again, has its disk images compacted on the Mac (``compact_args``);
    any other is not, which is said with a ``Fix:`` line.

    Parameters
    ----------
    root : Path
        The Mac's checkout, whose cache root keeps ``COMPACT_STAMP``.
    dry : bool
        Say what would run, and call no ``prlctl`` and no ``ssh``.

    Returns
    -------
    int
        0; the trim's code when it failed; 1 when a compaction failed or the
        machine could not be put back; ``REFUSED`` when ``prlctl`` is
        missing or cannot say the machine's state, or while
        ``prl_disk_tool`` still compacts one of its disks; ``MACHINE_DOWN``
        when it did not wake or answer; ``STOPPED`` (or 128 and the signal's number)
        when a signal stopped the clean.
    """
    if dry:
        print(  # noqa: T201
            "would stop the Linux machine if it runs, wake "
            f"{VM_NAME!r}, end a {LEFTOVER} left running there, run over "
            f"ssh\n  {remote_command(vm_spec('<its address>'), TRIM)}\nput it "
            "back as it was found, and, when it was stopped, compact each disk "
            "with\n  prl_disk_tool compact --hdd <disk>",
            flush=True,
        )
        return 0
    return _cleaned(root, _trimmed_inside, shut_down=False)


def empty_and_compact(root: Path, *, dry: bool = False) -> int:
    """Empty the machine's Bazel disk cache and give the freed space back to
    the Mac: the Windows part of ``just clean local merged``.

    As ``clean``, under the machines' one lock, the Linux machine stopped if
    it runs: the machine woken, a ``LEFTOVER`` ended, ``EMPTY`` run in its
    clone (the output base on ``D:/sqb``, ``main``'s build, kept). A machine
    found running may hold the user's work: it is left running, neither
    restarted nor compacted, said with a ``Fix:`` line. Any other is shut
    down and started again (ReFS gives the deleted blocks up only then, the
    trial of 2026-12-21), both drives retrimmed (``RETRIM_SCRIPT``), shut
    down, and its disks compacted on the Mac: left stopped.

    Parameters
    ----------
    root : Path
        The Mac's checkout, whose cache root keeps ``COMPACT_STAMP``.
    dry : bool
        Say what would run, and call no ``prlctl`` and no ``ssh``.

    Returns
    -------
    int
        ``clean``'s codes, the empty's or the retrim's code in place of the
        trim's.
    """
    if dry:
        print(  # noqa: T201
            "would stop the Linux machine if it runs, wake "
            f"{VM_NAME!r}, end a {LEFTOVER} left running there, run over "
            f"ssh\n  {remote_command(vm_spec('<its address>'), EMPTY_WORDS)}\n"
            "shut it down and start it, run over ssh\n  powershell "
            f"-EncodedCommand <{RETRIM_SCRIPT}>\nshut it down, and compact "
            "each disk with\n  prl_disk_tool compact --hdd <disk>\n(a machine "
            "found running is only emptied)",
            flush=True,
        )
        return 0
    return _cleaned(root, _emptied_inside, shut_down=True)


def _cleaned(
    root: Path,
    inside: Callable[[VmSpec, dict[str, object]], int],
    *,
    shut_down: bool,
) -> int:
    """``clean``'s and ``empty_and_compact``'s run: under the machines'
    lock, the Linux machine stopped if it runs, `inside` run (it wakes the
    machine), the machine put back as found or, with `shut_down`, shut down
    when it was not found running, then compacted when stopped."""
    from validation import _linux_vm

    if shutil.which("prlctl") is None:
        _say(
            "prlctl, Parallels Desktop's tool the Windows machine runs in, is "
            "not installed.\nFix: install Parallels Desktop "
            '(docs/architecture/setup.md, "The Windows machine")'
        )
        return REFUSED
    try:
        cache = _stores_cache_root(root)
    except ValueError as error:
        _say(str(error))
        return REFUSED
    base = vm_spec("")
    woke: dict[str, object] = {"woke": False, "found": None}
    back: bool | None = None
    code = 0
    finished = False
    try:
        with _linux_vm._signals_stop(), _linux_vm._held(_linux_vm.lock_path()):
            try:
                if not _linux_vm.stop_if_running():
                    return REFUSED
                code = inside(base, woke)
                finished = True
            except ValueError as error:
                _say(str(error))
                return REFUSED
            finally:
                found = woke["found"]
                if (
                    shut_down
                    and finished
                    and not code
                    and found
                    not in (
                        None,
                        "running",
                    )
                ):
                    back = _stop_vm(base, _linux_vm)
                    woke["found"] = "stopped" if back else found
                elif woke["woke"]:
                    back = _put_back(base, woke, _linux_vm)
                elif found == "running":
                    _say(f"The machine {VM_NAME!r} was running: it is left running.")
            if woke["found"] != "stopped" or not back:
                if woke["found"] not in (None, "stopped"):
                    again = (
                        "just clean local merged"
                        if shut_down
                        else "just clean windows-vm"
                    )
                    _say(
                        f"The machine's disks were not compacted: it was "
                        f"{woke['found']}, and only a stopped machine's are.\n"
                        f"Fix: shut Windows down (prlctl stop {shlex.quote(VM_NAME)}), "
                        f"then {again}"
                    )
                return code or (1 if back is False else 0)
            try:
                failed = _compact(base, cache, time.time(), _say)[1]
            except ValueError as error:
                _say(str(error))
                return code or REFUSED
            return code or (1 if failed else 0)
    except (KeyboardInterrupt, _linux_vm._Stopped) as signalled:
        stopped = (
            signalled.code if isinstance(signalled, _linux_vm._Stopped) else STOPPED
        )
    if woke["woke"] and back is None:
        back = _put_back(base, woke, _linux_vm)
    _say("Stopped." if back is not False else "Stopped; the machine may still run.")
    return stopped


def _stores_cache_root(root: Path) -> Path:
    """The Mac's cache root of the checkout `root` (``_stores``)."""
    from validation import _stores

    return _stores.cache_root_of(root)


EMPTY = ["uv", "run", "--locked", "python", "-m", "validation._stores"]
"""The command before ``--empty-disk-cache`` that empties Bazel's disk cache in
the machine's clone (``_stores.empty_disk_cache``)."""

EMPTY_WORDS = [*EMPTY, "--empty-disk-cache"]
"""``EMPTY`` with its word: what the machine runs."""

RETRIM_SCRIPT = (
    "Optimize-Volume -DriveLetter D -ReTrim; Optimize-Volume -DriveLetter C -ReTrim"
)
"""The PowerShell that tells Parallels which blocks of both drives are free,
sent encoded (``-EncodedCommand``): cmd.exe passes no ``;`` bare."""


def retrim_words() -> list[str]:
    """Return the machine's command that runs ``RETRIM_SCRIPT``."""
    encoded = base64.b64encode(RETRIM_SCRIPT.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-EncodedCommand", encoded]


def _emptied_inside(base: VmSpec, woke: dict[str, object]) -> int:
    """Wake the machine, end a ``LEFTOVER`` and run ``EMPTY_WORDS`` in its
    clone; then, unless it was found running, shut it down, start it, and
    retrim its drives. Return the first failing step's code, 0 when none."""
    if code := _woken(base, woke):
        return code
    spec = _answering(base, woke)
    if spec is None:
        return _down(base, "did not answer over ssh, a reset included where it woke it")
    if code := _ended(spec):
        return _lost(spec, "taskkill") if code == SSH_FAILED else code
    code = _step(exec_args(spec, [remote_command(spec, EMPTY_WORDS)]))
    if code == SSH_FAILED:
        return _lost(spec, "the empty")
    if code or woke["found"] == "running":
        return code
    from validation import _linux_vm

    if not _stop_vm(base, _linux_vm):
        return 1
    if code := _step(start_args(base)):
        return _down(base, f"did not start again ({code})")
    spec = _reached(base)
    if spec is None:
        return _down(base, "did not answer over ssh after its restart")
    code = _step(exec_args(spec, [remote_command(spec, retrim_words())]))
    return _lost(spec, "the retrim") if code == SSH_FAILED else code
