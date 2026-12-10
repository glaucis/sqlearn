"""The Linux machine's definition (``validation._linux_vm``): the arguments
``container`` is given, built here and never run, and the image's pins."""

import itertools
import re
import subprocess
from pathlib import Path

import pytest

from validation import _linux_vm, _places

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
