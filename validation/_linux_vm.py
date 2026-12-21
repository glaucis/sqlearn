"""The Linux machine: Ubuntu arm64 under Apple's ``container``, on this Mac.

The machine stands for GitHub's ``linux-arm64`` place. It shares the checkout
at the path it has on the Mac, keeps the folders a Linux build writes there
(the locked tools, ``.venv``, ``build``) on disks of its own, and its caches
on another, mounted where the Mac's cache root is, so the Bazel wrapper finds
the same root and writes nothing. Every command in it runs as uid 501, never
root, but for the first-start step on the volumes.

This module builds ``container``'s arguments, and ``run`` runs a command of
``just`` in the machine (``just test linux-vm engine``); the image is
``tools/linux-vm/Containerfile``, its pins ``tools/linux-vm/image.txt``. It
imports the standard library and ``_stores`` only.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from validation import _stores

NAME = "sqlearn-linux"
"""The machine's name, and its image's: one machine at a time."""

IMAGE_FILE = Path(__file__).resolve().parents[1] / "tools" / "linux-vm" / "image.txt"
"""The image's pins: the base by digest, Ubuntu's snapshot, uv and just."""

CONTAINERFILE = IMAGE_FILE.parent / "Containerfile"
"""What the image is built from, every pin an argument."""

CACHE_VOLUME = f"{NAME}-cache"
"""The machine's cache root, one for every checkout, as the Mac's is."""

UID = 501
"""The machine's user, ``sqlearn``: the Mac's own uid, so a file the machine
writes in the shared folder is Tomas's there."""

# Each folder of the checkout a Linux build writes, by its volume's suffix,
# with its bound; the cache root's bound is the spec's for the whole root.
# The bounds are first guesses, from the probe's sizes (the environment is
# 1.8 GB); task 6 of part 3 revisits them with the stores page.
OVERLAYS: tuple[tuple[str, str, str], ...] = (
    ("pixi", "tools/.pixi", "8g"),
    ("pixi-bin", "tools/.pixi-bin", "2g"),
    ("venv", ".venv", "4g"),
    ("build", "build", "4g"),
)
CACHE_BOUND = "60g"

LABEL = "checkout"
"""The label of an overlay volume: the checkout's path, by which the daily
clean knows the volume of a checkout that no longer exists."""

UV_PYTHON = "uv-python"
"""uv's Python, in the cache root: on the cache volume, whose bound covers it,
not on the machine's root file system, which no bound reaches."""

_PINS = ("base", "snapshot", "runner", "uv", "just")


@dataclass(frozen=True)
class Mount:
    """One mount of the machine.

    Attributes
    ----------
    kind : {"bind", "volume"}
        A folder of the Mac shared, or one of ``container``'s volumes.
    source : str
        The Mac's folder, or the volume's name.
    target : str
        Where the machine sees it.
    size : str or None
        A volume's bound, as ``container volume create -s`` reads it
        (``8g``); None for a shared folder.
    checkout : str or None
        The checkout a volume belongs to, written into it as a label so the
        daily clean knows the volume of a checkout that is gone; None for a
        shared folder and for the cache volume, which every checkout shares.
    """

    kind: Literal["bind", "volume"]
    source: str
    target: str
    size: str | None = None
    checkout: str | None = None


@dataclass(frozen=True)
class MachineSpec:
    """What the machine is made of.

    Attributes
    ----------
    name : str
        Its name in ``container``.
    cpus : int
        The cores it is given.
    memory : str
        Its memory, as ``container`` reads it (``8g``).
    mounts : tuple of Mount
        The shared folders, then the volumes, the cache's last.
    """

    name: str
    cpus: int
    memory: str
    mounts: tuple[Mount, ...]


@dataclass(frozen=True)
class Image:
    """The pins of ``image.txt``.

    Attributes
    ----------
    base : str
        Ubuntu 24.04's image, by its digest.
    snapshot : str
        The snapshot of Ubuntu's archive the packages come from, as its URL
        names it (``snapshot.ubuntu.com/ubuntu/<snapshot>``).
    runner : str
        GitHub's runner the machine stands for.
    uv, uv_sha256 : str
        uv's version and its archive's SHA-256.
    just, just_sha256 : str
        just's version and its archive's SHA-256.
    """

    base: str
    snapshot: str
    runner: str
    uv: str
    uv_sha256: str
    just: str
    just_sha256: str


def _main_checkout(root: Path) -> Path:
    """Return the main checkout of the checkout at `root`: the parent of git's
    common folder, `root` itself unless it is a worktree."""
    out = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        message = f"{root} is no git checkout, so the machine has none to share."
        raise ValueError(f"{message}\nFix: name the sqlearn checkout")
    return Path(out.stdout.strip()).resolve().parent


def _volume_prefix(root: Path) -> str:
    """Return the prefix of the volumes of the checkout at `root`: each
    checkout's overlays are its own (a ``.venv`` names its folder)."""
    digest = hashlib.sha256(str(root).encode()).hexdigest()[:8]
    return f"{NAME}-{digest}"


def machine_spec(root: Path) -> MachineSpec:
    """Return the machine for the checkout at `root`.

    Parameters
    ----------
    root : Path
        The checkout, the main one or a worktree.

    Returns
    -------
    MachineSpec
        Six cores and 8 GB; the checkout shared at its own path (a worktree's
        main checkout too, when the worktree lies outside it); the four
        overlay volumes; the cache volume at the cache root's path.

    Raises
    ------
    ValueError
        When `root` is no checkout, or no cache root is known, with a
        ``Fix:`` line.
    """
    root = root.resolve()
    main = _main_checkout(root)
    shared = [main] if root.is_relative_to(main) else [root, main]
    binds = [Mount("bind", str(folder), str(folder)) for folder in shared]
    prefix = _volume_prefix(root)
    overlays = [
        Mount("volume", f"{prefix}-{suffix}", str(root / folder), bound, str(root))
        for suffix, folder, bound in OVERLAYS
    ]
    cache_root = str(_stores.cache_root_of(root))
    cache = Mount("volume", CACHE_VOLUME, cache_root, CACHE_BOUND)
    return MachineSpec(NAME, 6, "8g", (*binds, *overlays, cache))


def create_args(spec: MachineSpec) -> list[str]:
    """Return the ``container run`` arguments that create the machine.

    It runs ``sleep`` under an init, kept for ``container exec``. Both
    ``--masked-path NONE`` and ``--read-only-path NONE`` empty
    ``container``'s lists of hidden and read-only ``/proc`` paths, without
    which Bazel's linux-sandbox cannot mount a ``/proc`` of its own (the
    probe of part 3's task 2; both flags are experimental in 1.7.1).
    """
    args = ["container", "run", "-d", "--init", "--name", spec.name]
    args += ["--cpus", str(spec.cpus), "--memory", spec.memory]
    args += ["--masked-path", "NONE", "--read-only-path", "NONE"]
    for mount in spec.mounts:
        args += ["-v", f"{mount.source}:{mount.target}"]
    return [*args, image_name(), "sleep", "infinity"]


def volume_args(spec: MachineSpec) -> list[list[str]]:
    """Return one ``container volume create`` a volume of `spec`, each with the
    bound its mount carries (a volume is a sparse disk image of 512 GB
    unless bounded).

    Raises
    ------
    ValueError
        When a volume carries no bound, with a ``Fix:`` line.
    """
    made = []
    for mount in spec.mounts:
        if mount.kind != "volume":
            continue
        if not mount.size:
            message = f"The volume {mount.source} has no bound."
            raise ValueError(f"{message}\nFix: give its Mount a size, as 4g")
        args = ["container", "volume", "create", "-s", mount.size]
        if mount.checkout:
            args += ["--label", f"{LABEL}={mount.checkout}"]
        made.append([*args, mount.source])
    return made


_FIRST_START = (
    "set -e; "
    'for d in "$@"; do '
    f'chown {UID}:{UID} "$d"; '
    'if [ -d "$d/lost+found" ]; then rmdir "$d/lost+found"; fi; '
    "done"
)


def first_start_args(spec: MachineSpec) -> list[str]:
    """Return the ``container run`` arguments of the first-start step.

    The one command run as root, once, after the volumes are made and before
    the machine is: a machine of its own, removed when it ends, that mounts
    the volumes alone, each at ``/v/<name>``, gives each (a root-owned ext4
    disk) to uid 501 and removes its empty ``lost+found``. It mounts no
    share and names no path of the checkout: a root lookup in the shared
    folder shows its files as root's to uid 501 for a moment, and git
    refuses them.
    """
    volumes = [m.source for m in spec.mounts if m.kind == "volume"]
    args = ["container", "run", "--rm", "--user", "0"]
    args += ["--name", f"{spec.name}-first-start"]
    for volume in volumes:
        args += ["-v", f"{volume}:/v/{volume}"]
    args += [image_name(), "sh", "-c", _FIRST_START, "sh"]
    return [*args, *(f"/v/{volume}" for volume in volumes)]


def read_image(path: Path) -> Image:
    """Return the pins of the image file at `path`: a pin a line, its name, a
    space and its value (uv's and just's with their SHA-256 after); ``#``
    starts a comment.

    Raises
    ------
    ValueError
        When a pin is missing, with a ``Fix:`` line.
    """
    found: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        words = line.split("#", 1)[0].split()
        if words:
            found[words[0]] = words[1:]
    missing = [
        pin
        for pin in _PINS
        if len(found.get(pin, [])) != (2 if pin in ("uv", "just") else 1)
    ]
    if missing:
        message = f"{path} lacks the pins {', '.join(missing)}."
        raise ValueError(
            f"{message}\nFix: give each its line, as `uv <version> <sha256>`"
        )
    return Image(
        base=found["base"][0],
        snapshot=found["snapshot"][0],
        runner=found["runner"][0],
        uv=found["uv"][0],
        uv_sha256=found["uv"][1],
        just=found["just"][0],
        just_sha256=found["just"][1],
    )


def _given() -> dict[str, str]:
    """Return the image's build arguments: every pin of ``image.txt`` and the
    user's uid."""
    image = read_image(IMAGE_FILE)
    return {
        "BASE": image.base,
        "SNAPSHOT": image.snapshot,
        "UV": image.uv,
        "UV_SHA256": image.uv_sha256,
        "JUST": image.just,
        "JUST_SHA256": image.just_sha256,
        "UID": str(UID),
    }


def image_name() -> str:
    """Return the image's name: ``sqlearn-linux`` and a tag from the digest of
    its Containerfile and its build arguments, so a change to either names a
    new image."""
    given = "\n".join(f"{key}={value}" for key, value in _given().items())
    digest = hashlib.sha256(CONTAINERFILE.read_bytes() + given.encode())
    return f"{NAME}:{digest.hexdigest()[:12]}"


def build_args() -> list[str]:
    """Return the ``container build`` arguments of the image: the same for
    every checkout, since it names none."""
    args = ["container", "build", "--tag", image_name()]
    args += ["--file", str(CONTAINERFILE)]
    for key, value in _given().items():
        args += ["--build-arg", f"{key}={value}"]
    return [*args, str(CONTAINERFILE.parent)]


def _listed(*words: str) -> list[dict[str, Any]]:
    """Return what ``container <words> --format json`` lists, as far as it
    has the shape this module reads (each item a ``configuration`` with a
    string ``name`` and, if any, ``labels`` of strings); an empty list when
    it fails, times out or answers in another shape."""
    found = _container(*words, "--format", "json", timeout=CLEAN_SECONDS)
    if found.returncode != 0:
        return []
    try:
        items = []
        for item in json.loads(found.stdout):
            configuration = item["configuration"]
            labels = configuration.get("labels") or {}
            if isinstance(configuration["name"], str) and isinstance(labels, dict):
                items.append(item)
        return items
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def _away(checkout: str) -> bool:
    """Return whether `checkout` is gone, not just out of reach: a path under
    ``/Volumes/<name>`` whose disk is not mounted is not gone."""
    path = Path(checkout)
    if path.exists():
        return False
    parts = path.parts
    return not (
        len(parts) > 2 and parts[1] == "Volumes" and not Path(*parts[:3]).exists()
    )


def stale_volumes(listing: Sequence[dict[str, Any]]) -> list[str]:
    """Return the names of the volumes in `listing` whose checkout is gone:
    an overlay (``sqlearn-linux-<hash>-<folder>``) labelled with a path that
    no longer exists. The cache volume, one with no label (made before the
    label, its checkout unknown), any not ours, and one whose checkout lies
    on a disk under ``/Volumes`` that is not mounted (away, not gone) are
    never named."""
    names = []
    for item in listing:
        configuration = item["configuration"]
        name = configuration["name"]
        checkout = (configuration.get("labels") or {}).get(LABEL)
        if (
            name.startswith(f"{NAME}-")
            and name != CACHE_VOLUME
            and checkout
            and _away(checkout)
        ):
            names.append(name)
    return names


def stale_images(
    listing: Sequence[dict[str, Any]], keep: Collection[str] = ()
) -> list[str]:
    """Return the names of the machine's images in `listing` but the current
    one and those in `keep`: ``container`` names a local image under the
    registry's full name (``docker.io/library/sqlearn-linux:<tag>``). The
    current tag is this checkout's (a hash of its Containerfile and pins), so
    `keep` holds the image the machine was made from, which another
    checkout's clean would otherwise remove: ``container image delete`` does
    not refuse an image a machine was made from (container 1.7.1)."""
    current = image_name()
    return [
        name
        for item in listing
        if (name := item["configuration"]["name"])
        .rsplit("/", 1)[-1]
        .startswith(f"{NAME}:")
        and name.rsplit("/", 1)[-1] != current
        and name not in keep
        and name.rsplit("/", 1)[-1] not in keep
    ]


CLEAN_SECONDS: float = 10
"""How long each of the clean's ``container`` calls but a delete may take: a
hung service must not hang the end of a ``just`` command."""

DELETE_SECONDS: float = 60
"""How long one of the clean's deletes may take."""


def _machines_image() -> tuple[bool, str | None]:
    """Return what is known of the image the machine ``NAME`` was made from,
    as ``(known, image)``: ``(True, None)`` when ``container list --all``
    answers and names no such machine; ``(True, reference)`` when it names
    one and ``inspect`` gives its image; ``(False, None)`` for anything else
    (a timeout, an error, a shape not read, from either call), in which the
    image is unknown and none may be deleted."""
    listed = _container("list", "--all", "--format", "json", timeout=CLEAN_SECONDS)
    if listed.returncode != 0:
        return False, None
    try:
        names = [item["configuration"]["id"] for item in json.loads(listed.stdout)]
    except (ValueError, KeyError, TypeError):
        return False, None
    if NAME not in names:
        return True, None
    found = _container("inspect", NAME, timeout=CLEAN_SECONDS)
    if found.returncode != 0:
        return False, None
    try:
        (machine,) = json.loads(found.stdout)
        reference = machine["configuration"]["image"]["reference"]
    except (ValueError, KeyError, TypeError):
        return False, None
    return (True, reference) if isinstance(reference, str) else (False, None)


def clean(*, say: Callable[[str], None] | None = None) -> list[str]:
    """Remove what the machine left behind that no run needs: the overlay
    volumes of a checkout that no longer exists (a worktree removed; not one
    whose disk under ``/Volumes`` is away) and the images of an older tag,
    one at each build of a new image, but the one the machine was made from;
    when that is not known (``container`` times out or errs) no image goes.
    Part of the daily clean of the Mac's cache root; it does nothing where
    ``container`` is not installed or its service not running, and never
    starts it. It takes the machine's lock without waiting and does nothing
    when a run holds it (a build of the image is under way). Each ``container``
    call is time-bounded (``CLEAN_SECONDS``, ``DELETE_SECONDS``): a call that
    hangs or fails leaves what it was about for the next day, and nothing
    raises. A volume a machine mounts is refused by ``container`` itself.

    Parameters
    ----------
    say : callable, optional
        What each removal is told to; standard error when omitted.

    Returns
    -------
    list of str
        The names removed.
    """
    say = say or _say
    if shutil.which("container") is None:
        return []
    try:
        with _try_held(lock_path()) as held:
            if not held:
                return []
            return _clean(say)
    except OSError:
        return []


def _clean(say: Callable[[str], None]) -> list[str]:
    """Remove what ``clean`` removes, the lock held."""
    if _container("system", "status", timeout=CLEAN_SECONDS).returncode != 0:
        return []
    known, image = _machines_image()
    # An image not known to be the machine's may be: none is deleted.
    images = (
        stale_images(_listed("image", "list"), {image} if image else ())
        if known
        else []
    )
    removed = []
    for kind, names in (
        ("volume", stale_volumes(_listed("volume", "list"))),
        ("image", images),
    ):
        for name in names:
            done = _container(kind, "delete", name, timeout=DELETE_SECONDS)
            if done.returncode == 0:
                removed.append(name)
                say(f"removed the Linux machine's {kind} {name}")
    return removed


REFUSED = 2
"""The exit code of a run refused before the machine did anything, as
``validation._command``'s."""

STOPPED = 130
"""The exit code of a run stopped by Ctrl-C, as the shell gives it."""

MACHINE_DOWN = 125
"""The exit code of a run whose machine was not running when it should
have been: the machine's failure, not the command's (125, as ``docker run``
gives for its own failures)."""

STOP_SECONDS: float = 60
"""How long ``container stop`` may take before it is given up: it runs deaf
to signals, so a hung service would otherwise leave the run unstoppable
(``container`` gives a machine 5 s to end before killing it)."""

HOME = "/home/sqlearn"
"""The home folder of the machine's user."""

_SIGNALS = (signal.SIGTERM, signal.SIGHUP)
"""The signals that stop a run as Ctrl-C does, the machine stopped first."""


class _Stopped(Exception):  # noqa: N818
    """A signal stopped the run; its code is the shell's for it."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


def lock_path() -> Path:
    """Return the lock held for a run: the machine's, so one for every
    checkout and every cache root (there is one machine, ``NAME``), in this
    user's own caches, never in a checkout. The Windows machine's runs hold
    it too (``validation._windows_vm``): one machine runs at a time."""
    return Path.home() / "Library" / "Caches" / f"{NAME}.lock"


def _say(text: str) -> None:
    """Write `text` to standard error, at once."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


def _container(
    *words: str, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run ``container`` quietly, and return what it said; with a `timeout`,
    a call that takes longer is killed and answers 124 (as ``timeout(1)``)."""
    try:
        return subprocess.run(
            ["container", *words],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["container", *words], 124, "", "")


def _step(args: Sequence[str]) -> int:
    """Run one command, its output streamed to the terminal, and return its
    exit code; a command ended by a signal gives 128 and its number, as the
    shell says it."""
    code = subprocess.run(list(args), check=False).returncode
    return 128 - code if code < 0 else code


def _refused() -> str | None:
    """Return why ``container`` cannot run a machine, None when it can."""
    if shutil.which("container") is None:
        return (
            "container, Apple's tool the Linux machine runs in, is not installed.\n"
            "Fix: install Apple's container (docs/architecture/setup.md, "
            '"The Linux machine")'
        )
    if _container("system", "status").returncode != 0:
        return "container's service is not running.\nFix: container system start"
    return None


@contextlib.contextmanager
def _held(path: Path) -> Iterator[None]:
    """Hold the lock at `path`, saying once that the run waits when another
    holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            _say(
                "Another run is in the Linux or the Windows machine: this one "
                f"waits ({path})."
            )
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


@contextlib.contextmanager
def _try_held(path: Path) -> Iterator[bool]:
    """Hold the lock at `path` if it is free, without waiting; say whether it
    is held."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


@contextlib.contextmanager
def _signals_stop() -> Iterator[None]:
    """Turn SIGTERM and SIGHUP into ``_Stopped`` for the run, so its
    ``finally`` stops the machine; the handlers found are put back after.
    Python sets handlers in its main thread alone: elsewhere, none is set."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(number: int, _frame: object) -> None:
        raise _Stopped(128 + number)

    found = {number: signal.signal(number, stop) for number in _SIGNALS}
    try:
        yield
    finally:
        for number, handler in found.items():
            signal.signal(number, handler)


def _inspect(spec: MachineSpec) -> dict[str, Any] | None:
    """Return what ``container inspect`` says of the machine, None when
    there is none.

    Raises
    ------
    ValueError
        When it says it in a shape not ``container`` 1.7.1's, with a
        ``Fix:`` line.
    """
    found = _container("inspect", spec.name)
    if found.returncode != 0:
        return None
    try:
        (machine,) = json.loads(found.stdout)
        machine["status"]["state"]
        machine["configuration"]["image"]["reference"]
        machine["configuration"]["mounts"]
    except (ValueError, KeyError, TypeError) as error:
        message = (
            f"container inspect {spec.name} answered in a shape this run does "
            f"not read ({error!r}); it reads container 1.7.1's."
        )
        raise ValueError(
            f"{message}\nFix: install container 1.7.1, or teach "
            "validation/_linux_vm.py the new shape"
        ) from error
    return machine


def _running(spec: MachineSpec) -> bool:
    """Return whether the machine is running."""
    machine = _inspect(spec)
    return machine is not None and machine["status"]["state"] == "running"


def _unlike(machine: dict[str, Any], spec: MachineSpec) -> str | None:
    """Return how `machine` differs from `spec`, its image first, then its
    mounts at the spec's places; None when it was made from `spec`."""
    configuration = machine["configuration"]
    # container names a local image under the registry's full name
    # (docker.io/library/sqlearn-linux:<tag>).
    image = configuration["image"]["reference"]
    if not (image == image_name() or image.endswith(f"/{image_name()}")):
        return f"made from another image ({image})"
    mounts = {m["destination"] for m in configuration["mounts"]}
    if not {m.target for m in spec.mounts} <= mounts:
        return "made for another checkout"
    return None


def _made(spec: MachineSpec) -> int:
    """Make the machine of `spec`: each volume not there yet, then the
    one-off step that gives the volumes to uid 501 (every time a machine is
    made, so a first start stopped half way is mended), then the machine."""
    missing = [
        args
        for args in volume_args(spec)
        if _container("volume", "inspect", args[-1]).returncode != 0
    ]
    for args in missing:
        if code := _step(args):
            return code
    if code := _step(first_start_args(spec)):
        return code
    return _step(create_args(spec))


@contextlib.contextmanager
def _deaf() -> Iterator[None]:
    """Ignore Ctrl-C, SIGTERM and SIGHUP while the block runs, and put the
    handlers found back after: a signal then would kill the ``container
    stop`` under way and leave the machine running. A signal that comes
    meanwhile is lost. In the main thread alone, as Python allows."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    numbers = (signal.SIGINT, *_SIGNALS)
    found = {number: signal.signal(number, signal.SIG_IGN) for number in numbers}
    try:
        yield
    finally:
        for number, handler in found.items():
            signal.signal(number, handler)


def _stop(spec: MachineSpec) -> bool:
    """Stop the machine, deaf to signals while it stops but for at most
    ``STOP_SECONDS``, and return whether it did; say so with a ``Fix:`` line
    when it is left running."""
    with _deaf():
        try:
            done = subprocess.run(
                ["container", "stop", spec.name],
                check=False,
                capture_output=True,
                timeout=STOP_SECONDS,
            )
        except subprocess.TimeoutExpired:
            _say(f"container stop {spec.name} took over {STOP_SECONDS:g} s: given up.")
            stopped = False
        else:
            stopped = done.returncode == 0
    if not stopped:
        _say(
            f"The machine {spec.name} could not be stopped, and may still run.\n"
            f"Fix: container stop {spec.name}"
        )
    return stopped


def stop_if_running() -> bool:
    """Stop the machine if it runs, for the Windows machine's run, which
    holds the same lock: one machine at a time. Return whether it is left
    not running; with no ``container``, or its service down, there is none
    running. A stop that fails is said with a ``Fix:`` line."""
    if shutil.which("container") is None:
        return True
    if _container("system", "status").returncode != 0:
        return True
    # Only its name is read, by _inspect and _stop alike.
    spec = MachineSpec(name=NAME, cpus=0, memory="", mounts=())
    try:
        machine = _inspect(spec)
    except ValueError as error:
        _say(str(error))
        return False
    if machine is None or machine["status"]["state"] != "running":
        return True
    _say(f"Stopping the Linux machine {NAME}: one machine runs at a time.")
    return _stop(spec)


def _ready(spec: MachineSpec) -> int:
    """Make the image and the machine where missing, and start it: a
    machine made for another checkout or image is made again, its volumes
    kept."""
    if _container("image", "inspect", image_name()).returncode != 0:
        _say(f"Building the machine's image, {image_name()}.")
        if code := _step(build_args()):
            return code
    machine = _inspect(spec)
    if machine is not None and (unlike := _unlike(machine, spec)):
        _say(f"The machine {spec.name} was {unlike}: made again.")
        if machine["status"]["state"] == "running":
            _stop(spec)
        if code := _step(["container", "rm", spec.name]):
            return code
        machine = None
    if machine is None:
        return _made(spec)
    if machine["status"]["state"] != "running":
        return _step(["container", "start", spec.name])
    return 0


def _down(spec: MachineSpec) -> int:
    """Say that the machine is not running, and return ``MACHINE_DOWN``."""
    _say(
        f"The machine {spec.name} is not running: its failure, not the "
        f"command's.\nFix: container logs {spec.name}; then the same just "
        "command again"
    )
    return MACHINE_DOWN


def _exec(root: Path, *words: str) -> list[str]:
    """Return ``container exec`` of `words` in the checkout at `root`, as
    uid 501, never root: a root lookup in the shared folder shows its files
    as root's to uid 501 for a moment, and git refuses them."""
    args = ["container", "exec", "--user", str(UID), "--workdir", str(root)]
    args += ["-e", f"HOME={HOME}"]
    if named := os.environ.get("SQ_CACHE"):
        args += ["-e", f"SQ_CACHE={named}"]
    try:
        cache = _stores.cache_root_of(root)
    except ValueError:
        pass  # machine_spec refuses with the same message
    else:
        args += ["-e", f"UV_PYTHON_INSTALL_DIR={cache / UV_PYTHON}"]
    return [*args, NAME, *words]


def _in_the_machine(spec: MachineSpec, root: Path, command: Sequence[str]) -> int:
    """Make the machine ready, bring its tools to the lock and run `command`
    in the checkout at `root`.

    ``tools/fetch.sh`` runs every time: it costs a second when nothing
    changed, and after a change of ``pixi.lock`` or ``checksums.txt`` it is
    the only thing that brings the machine's tools to the lock, which
    ``just`` inside would otherwise refuse."""
    if code := _ready(spec):
        return code
    if not _running(spec):
        return _down(spec)
    if code := _step(_exec(root, "bash", "tools/fetch.sh")):
        return _down(spec) if not _running(spec) else code
    code = _step(command)
    if code not in (0, STOPPED) and not _running(spec):
        return _down(spec)
    return code


def trim_args() -> list[str]:
    """Return the ``container run`` arguments that trim the cache volume.

    The machine runs without ``CAP_SYS_ADMIN``, so ``fstrim`` in it is
    refused, as root too; a one-off machine of the image, as root with that
    one capability, mounting the cache volume alone (no share, no path of
    the checkout), gives its freed blocks back to the Mac. Run with the
    machine stopped: it gave 39.1 GB back to 18.0 GB in the trial of the
    clean after a merge (2026-12-21).
    """
    return [
        *("container", "run", "--rm", "--user", "0"),
        *("--cap-add", "CAP_SYS_ADMIN", "--name", f"{NAME}-trim"),
        *("-v", f"{CACHE_VOLUME}:/v", image_name()),
        *("fstrim", "-v", "/v"),
    ]


EMPTY = ["uv", "run", "--locked", "python", "-m", "validation._stores"]
"""The machine's part of the clean after a merge, before its word
``--empty-disk-cache``: Bazel's disk cache emptied in the machine."""


def empty_inside(root: Path, *, dry: bool = False) -> int:
    """Empty the machine's Bazel disk cache and give the freed space back to
    the Mac: the Linux part of ``just clean local merged``.

    As ``run_words`` does, under the machine's lock: the machine started,
    ``EMPTY`` run in it (the output base, ``main``'s build, kept), the
    machine stopped whatever happened; then, only when both went well, the
    cache volume trimmed (``trim_args``).

    Parameters
    ----------
    root : Path
        The checkout, the main one or a worktree.
    dry : bool
        Say what would run, and call no ``container``.

    Returns
    -------
    int
        0; the empty's or the trim's code; 1 when the machine could not be
        stopped; ``run_words``'s ``REFUSED``, ``MACHINE_DOWN`` or
        ``STOPPED``.
    """
    root = root.resolve()
    command = _exec(root, *EMPTY, "--empty-disk-cache")
    if dry:
        print(  # noqa: T201
            f"would start the machine {NAME}, run bash tools/fetch.sh in it, "
            f"then\n  {shlex.join(command)}\nstop it, then\n  "
            f"{shlex.join(trim_args())}",
            flush=True,
        )
        return 0
    return _locked(root, command, after=lambda: _step(trim_args()))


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
    (``run_words``).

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
        Say what would run, and call no ``container``.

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
) -> int:
    """Run ``just <options> <words>`` in the machine: a task's
    ``<task> local <types> <depth>``, or the loop's platform stages
    (``_loop.machine_words``).

    The image, the volumes and the machine are made where missing, the
    machine started, its locked tools brought to the lock
    (``tools/fetch.sh``, a second when nothing changed), the command run
    with its output streamed here, and the machine stopped whatever
    happened, Ctrl-C, SIGTERM and SIGHUP included,
    under the machine's lock (``lock_path``). The stop itself is deaf to
    them: a signal while it runs is lost, and the command's code stands.

    ``SQ_CACHE`` is passed when this environment has it, which under
    ``just`` is always: the root justfile exports the cache root it found.
    It is the path the cache volume is mounted at, so the machine finds the
    same root either way.

    Parameters
    ----------
    root : Path
        The checkout, the main one or a worktree.
    words : sequence of str
        The words after ``just`` and the options.
    options : sequence of str
        The options given, each ``name=value``.
    dry : bool
        Say what would run, and call no ``container``.

    Returns
    -------
    int
        The command's exit code; ``REFUSED`` when ``container`` cannot run,
        said with a ``Fix:`` line; ``MACHINE_DOWN`` when the machine was
        not running; ``STOPPED`` (or 128 and the signal's number) when a
        signal stopped the run; a failing step's code.
    """
    root = root.resolve()
    command = _exec(root, "just", *options, *words)
    if dry:
        print(  # noqa: T201
            f"would make the image, volumes and machine {NAME} where missing, "
            "start it, run bash tools/fetch.sh in it, then\n"
            f"  {shlex.join(command)}\nand stop it",
            flush=True,
        )
        return 0
    return _locked(root, command)


def _locked(
    root: Path, command: Sequence[str], after: Callable[[], int] | None = None
) -> int:
    """Run `command` in the machine of the checkout `root` under the
    machine's lock, the machine stopped whatever happened, then `after`
    (still under the lock, the machine stopped) when the command passed and
    the stop succeeded; ``run_words``'s codes."""
    if refused := _refused():
        _say(refused)
        return REFUSED
    try:
        spec = machine_spec(root)
    except ValueError as error:
        _say(str(error))
        return REFUSED
    entered = False
    stopped: bool | None = None
    try:
        with _signals_stop(), _held(lock_path()):
            entered = True
            try:
                code = _in_the_machine(spec, root, command)
            except ValueError as error:
                _say(str(error))
                code = REFUSED
            finally:
                stopped = _stop(spec)
            if code or after is None:
                return code
            return after() if stopped else 1
    except (KeyboardInterrupt, _Stopped) as signalled:
        code = signalled.code if isinstance(signalled, _Stopped) else STOPPED
    # A signal stopped the run: before the lock was held, the machine was
    # never touched; else it is stopped here, if the signal came before the
    # stop could start, and said stopped only once the stop succeeded.
    if not entered:
        _say(f"Stopped while waiting for the lock: this run never started {NAME}.")
        return code
    if stopped is None:
        stopped = _stop(spec)
    if stopped:
        _say(f"Stopped; the machine {spec.name} is stopped.")
    else:
        _say("Stopped.")
    return code
