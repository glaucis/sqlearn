"""The Linux machine: Ubuntu arm64 under Apple's ``container``, on this Mac.

The machine stands for GitHub's ``linux-arm64`` place. It shares the checkout
at the path it has on the Mac, keeps the folders a Linux build writes there
(the locked tools, ``.venv``, ``build``) on disks of its own, and its caches
on another, mounted where the Mac's cache root is, so the Bazel wrapper finds
the same root and writes nothing. Every command in it runs as uid 501, never
root, but for the first-start step on the volumes.

This module builds ``container``'s arguments and runs nothing; the image is
``tools/linux-vm/Containerfile``, its pins ``tools/linux-vm/image.txt``. It
imports the standard library and ``_stores`` only.
"""

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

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
    """

    kind: Literal["bind", "volume"]
    source: str
    target: str
    size: str | None = None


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
        Mount("volume", f"{prefix}-{suffix}", str(root / folder), bound)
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
        made.append(["container", "volume", "create", "-s", mount.size, mount.source])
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
