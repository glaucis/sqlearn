"""The Linux wheel in the manylinux image: what it may need, its one tag, and the
trial on three Pythons with the network cut. Docker is faked: none runs here."""

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import sqlearn as sq
from validation import _manylinux, _wheel

REPO = Path(__file__).resolve().parents[2]

ARCHES = {"x64": "x86_64", "arm64": "aarch64"}
DIGEST = "0123456789abcdef" * 4
IMAGE = f"quay.io/pypa/manylinux_2_28_x86_64@sha256:{DIGEST}"
BUILT = "sqlearn-0.1.dev9-cp312-abi3-linux_x86_64.whl"
TAGGED = "sqlearn-0.1.dev9-cp312-abi3-manylinux_2_28_x86_64.whl"
SOUND = """\
  0x0000000000000001 (NEEDED)       Shared library: [libpthread.so.0]
  0x0000000000000001 (NEEDED)       Shared library: [libc.so.6]
     7: 0000000000000000     0 FUNC    GLOBAL DEFAULT   UND free@GLIBC_2.2.5
     9: 0000000000000000     0 FUNC    GLOBAL DEFAULT   UND fcntl64@GLIBC_2.28
"""
"""What llvm-readelf says of a module that runs on glibc 2.28."""

NEWER = SOUND + "    11: 0 0 FUNC GLOBAL DEFAULT UND __isoc23_strtol@GLIBC_2.38\n"

PYTHONS = ("3.12", "3.13", "3.14")

SHOWN = f"""
{TAGGED} is consistent with
the following platform tag: "manylinux_2_28_x86_64".

The wheel references external versioned symbols in these system-provided
shared libraries: libc.so.6 with versions {{'GLIBC_2.2.5', 'GLIBC_2.28'}},
libm.so.6 with versions {{'GLIBC_2.2.5'}}

This constrains the platform tag to "manylinux_2_28_x86_64". In order to
achieve a more compatible tag, you would need to recompile a new wheel from
source on a system with earlier versions of these libraries, such as a
recent manylinux image.

The following external shared libraries are required by the wheel:
{{"libc.so.6": "/lib64/libc.so.6", "libm.so.6": "/lib64/libm.so.6"}}
"""
"""What ``auditwheel -v show`` says of a sound wheel, wrapped as it wraps."""

DOCKER = """#!{python} -I
import json, sys
from pathlib import Path
here = Path({here!r})
argv = sys.argv[1:]
with (here / "calls").open("a") as calls:
    calls.write(json.dumps(argv) + "\\n")
told = json.loads((here / "told").read_text())
if argv[:2] == ["image", "inspect"]:
    sys.exit(0 if told.get("here") else 1)
if argv[0] == "pull":
    noted = (here / "calls").read_text().splitlines()
    asked = sum('"pull", "--quiet"' in x for x in noted)
    print("pull: no such host", file=sys.stderr)
    sys.exit(told["pull"] if asked <= told.get("fails", 99) else 0)
mounts = {{}}
for i, word in enumerate(argv):
    if word == "--mount":
        given = dict(x.split("=", 1) for x in argv[i + 1].split(",") if "=" in x)
        mounts[given["target"]] = Path(given["source"])
if "auditwheel" in argv and "show" in argv:
    print(told["show"], end="")
    sys.exit(told["shown"])
if "auditwheel" in argv:
    print("auditwheel: cannot repair", file=sys.stderr)
    for name in told["repaired"]:
        (mounts["/out"] / name).write_bytes((here / "repaired.whl").read_bytes())
    sys.exit(told["repair"])
held = sorted(path.name for path in mounts["/wheels"].iterdir())
with (here / "held").open("a") as out:
    out.write(json.dumps(held) + "\\n")
python = next(x for x in argv if x.startswith("cp3"))
python = python[2] + "." + python[3:]
code, said, wrong = told["tried"].get(python, [0, None, ""])
if said is None:
    said = "tried sqlearn 0.1.dev9 on CPython " + python + ", glibc 2.28"
print(said)
print(wrong, end="", file=sys.stderr)
sys.exit(code)
"""

CURL = """#!{python} -I
import sys
from pathlib import Path
here = Path({here!r})
with (here / "fetched").open("a") as out:
    out.write(" ".join(sys.argv[1:]) + "\\n")
name = sys.argv[-1].rpartition("/")[2]
content = here / ("served-" + name)
if not content.exists():
    print("curl: (6) no host", file=sys.stderr)
    sys.exit(6)
Path(sys.argv[sys.argv.index("--output") + 1]).write_bytes(content.read_bytes())
"""


def _numpy(python: str, arch: str) -> str:
    tag = "cp" + python.replace(".", "")
    return f"numpy-2.5.4-{tag}-{tag}-manylinux_2_27_{arch}.manylinux_2_28_{arch}.whl"


def _lock(names: list[str]) -> str:
    """A lock where sqlearn needs a package, which ours does not (ADR 0104):
    numpy, with the wheels of these names."""
    wheels = "".join(
        f'    {{ url = "https://files.example/{name}", '
        f'hash = "sha256:{hashlib.sha256(name.encode()).hexdigest()}" }},\n'
        for name in names
    )
    return (
        f'version = 1\n\n[[package]]\nname = "numpy"\nwheels = [\n{wheels}]\n\n'
        '[[package]]\nname = "pandas"\nwheels = []\n\n'
        '[[package]]\nname = "sqlearn"\ndependencies = [\n    { name = "numpy" },\n]\n'
    )


ALL = [_numpy(python, arch) for python in PYTHONS for arch in ARCHES.values()]


class Scene:
    """A wheel just built, and the programs that stand for the runner's."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dist = root / "dist"
        self.dist.mkdir()
        self.tools = root / "bin"
        self.tools.mkdir()
        self.say(pull=0, repair=0, repaired=[TAGGED], tried={}, show=SHOWN, shown=0)
        self.program("docker", DOCKER)
        self.program("curl", CURL)
        llvm = root / "llvm" / "bin"
        llvm.mkdir(parents=True)
        # A module here is the text that the real one would say of it.
        (llvm / "llvm-readelf").write_text(
            f'#!/bin/sh\necho "$@" >> "{root}/read"\n'
            'for last; do :; done\n/bin/cat "$last"\n'
        )
        (llvm / "llvm-readelf").chmod(0o755)
        for name in ALL:
            (root / f"served-{name}").write_text(name)
        (root / "uv.lock").write_text(_lock(ALL))
        (root / "images.txt").write_text(f"linux-x64 {IMAGE}\n")
        self.wheel = self.make(self.dist / BUILT, SOUND)
        self.repaired = self.make(root / "repaired.whl", SOUND)

    def program(self, name: str, text: str) -> None:
        """Put a stand-in on the PATH."""
        path = self.tools / name
        path.write_text(text.format(python=sys.executable, here=str(self.root)))
        path.chmod(0o755)

    def make(
        self,
        path: Path,
        said: str,
        tags: tuple[str, ...] = ("cp312-abi3-manylinux_2_28_x86_64",),
        more: dict[str, str] | None = None,
    ) -> Path:
        """A wheel whose module the stand-in for readelf says `said` of."""
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("_duckdb.abi3.so", said)
            lines = "".join(f"Tag: {tag}\n" for tag in tags)
            archive.writestr("sqlearn-0.1.dev9.dist-info/WHEEL", lines)
            for name, text in (more or {}).items():
                archive.writestr(name, text)
        return path

    def say(self, **told: object) -> None:
        """Tell the stand-in for Docker what to answer."""
        path = self.root / "told"
        before = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps({**before, **told}))

    def lines(self, name: str) -> list[str]:
        """What one stand-in noted."""
        path = self.root / name
        return path.read_text().splitlines() if path.exists() else []

    def calls(self) -> list[list[str]]:
        """What Docker was asked."""
        return [json.loads(line) for line in self.lines("calls")]

    def left(self) -> list[str]:
        """What is in dist/."""
        return sorted(path.name for path in self.dist.iterdir())


@pytest.fixture
def scene(tmp_path, monkeypatch):
    """Docker, curl and readelf faked on the PATH and under LLVM's root."""
    made = Scene(tmp_path)
    monkeypatch.setenv("PATH", f"{made.tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SQ_LLVM_ROOT", str(tmp_path / "llvm"))
    monkeypatch.setattr(_manylinux, "LOCK", tmp_path / "uv.lock")
    monkeypatch.setattr(_manylinux, "IMAGES", tmp_path / "images.txt")
    monkeypatch.setattr(_manylinux, "PAUSES", (0, 0, 0))
    return made


def _symbols(*versions: str) -> str:
    return "".join(f"  1: 0 0 FUNC UND name_{v}@GLIBC_{v}\n" for v in versions)


@pytest.mark.parametrize(
    ("versions", "newest"),
    [
        (("2.2.5", "2.9", "2.28"), (2, 28)),
        (("2.28", "2.9"), (2, 28)),
        (("2.9", "2.2.5"), (2, 9)),
        (("2.100", "2.28"), (2, 100)),
        (("2.2.5",), (2, 2)),
        (("3.1", "2.28"), (3, 1)),
        ((), (0, 0)),
    ],
)
def test_glibc_versions_are_numbers(versions, newest):
    """2.9 is older than 2.28, and 2.100 is newer."""
    assert _manylinux.newest_glibc(_symbols(*versions)) == newest


def test_a_version_of_libstdcxx_is_not_glibcs():
    """libstdc++'s 3.4.30 is no glibc."""
    said = _symbols("2.17") + "  2: 0 0 FUNC UND _Znwm@GLIBCXX_3.4.30\n"
    assert _manylinux.newest_glibc(said) == (2, 17)


@pytest.mark.parametrize("version", ["2.2.5", "2.9", "2.27", "2.28"])
def test_a_wheel_of_glibc_2_28_or_older_passes(version):
    """The floor itself is on it."""
    assert _manylinux.symbol_findings(_symbols(version)) == []


@pytest.mark.parametrize("version", ["2.29", "2.34", "2.100", "3.0"])
def test_a_wheel_above_glibc_2_28_is_refused(version):
    """Each symbol is named once, with its version, the sound ones not."""
    said = _symbols("2.28", version, version)
    assert _manylinux.symbol_findings(said) == [
        f"name_{version} needs GLIBC_{version}, and glibc 2.28 is the newest a "
        "wheel may need"
    ]


def test_a_glibc_version_that_is_no_number_is_refused():
    """glibc's own is in no ABI."""
    (found,) = _manylinux.symbol_findings(_symbols("2.28", "PRIVATE"))
    assert "GLIBC_PRIVATE" in found


@pytest.mark.parametrize("kind", ["RPATH", "RUNPATH"])
def test_a_folder_to_look_in_is_refused(kind):
    """A user's machine would search it: the folder of whoever built the wheel.
    auditwheel clears it only where it grafts a library."""
    said = f"{SOUND}  0x1d ({kind})      Library {kind.lower()}: [/home/x/lib]\n"
    (found,) = _manylinux.symbol_findings(said)
    assert "/home/x/lib" in found


@pytest.mark.parametrize(
    ("version", "refused"),
    [("2.2.5", False), ("2.28", False), ("2.36", True), ("ABI_DT_RELR", True)],
)
def test_a_version_that_no_symbol_has_is_read_too(version, refused):
    """A linker's mark of a newer glibc stands among the needs alone."""
    said = f"{SOUND}  0x0010:   Name: GLIBC_{version}  Flags: none  Version: 3\n"
    found = _manylinux.symbol_findings(said)
    assert any(f"GLIBC_{version}" in one for one in found) == refused
    assert len(found) == refused


@pytest.mark.parametrize(
    ("name", "ndx", "refused"),
    [
        ("cblas_dsyrk", "12", True),
        ("openblas_get_parallel", "12", True),
        ("cblas_dsyrk", "UND", False),
        ("sqlearn_cblas", "12", False),
        ("PyInit__duckdb", "12", False),
    ],
)
def test_a_blas_symbol_the_module_exports_is_refused(name, ndx, refused):
    """OpenBLAS is linked into the Linux module with its symbols hidden
    : exported, they could take the
     place of another module's BLAS, or the other way round."""
    line = f"    9: 0000000000123450   120 FUNC    GLOBAL DEFAULT {ndx:>4} {name}\n"
    found = _manylinux.symbol_findings(SOUND + line)
    assert len(found) == refused
    if refused:
        assert found == [f"it exports {name}, OpenBLAS's, which must stay hidden"]


def test_a_module_that_names_no_glibc_is_refused():
    """What readelf said was not understood, or there was no module: never sound."""
    (found,) = _manylinux.symbol_findings("no symbols here\n")
    assert "no symbol of glibc" in found


@pytest.mark.parametrize(
    "library",
    [
        *("libstdc++.so.6", "libgcc_s.so.1", "libz.so.1", "libc++.so.1"),
        *("libc.so.6-x.so", "libmvec.so.1", "libc.so.x6", "libcrypt.so.1"),
    ],
)
def test_a_library_that_is_not_glibcs_is_refused(library):
    """The wheel holds libstdc++ and libgcc (ADR 0085), and needs no other."""
    said = f"{SOUND}  0x1 (NEEDED)       Shared library: [{library}]\n"
    assert _manylinux.symbol_findings(said) == [
        f"it needs {library}, which is not glibc's"
    ]


@pytest.mark.parametrize(
    "library",
    [
        *("libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1"),
        *("ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1"),
    ],
)
def test_glibcs_own_libraries_pass(library):
    """Every machine of glibc 2.28 has them."""
    said = f"{SOUND}  0x1 (NEEDED)       Shared library: [{library}]\n"
    assert _manylinux.symbol_findings(said) == []


def test_every_library_in_the_wheel_is_read(scene):
    """What auditwheel grafts too, whatever comes after its .so."""
    wheel = scene.make(
        scene.root / "w.whl", SOUND, more={"sqlearn.libs/libx-1a.so.6": NEWER}
    )
    (found,) = _manylinux.elf_findings(wheel)
    assert found.startswith("sqlearn.libs/libx-1a.so.6: __isoc23_strtol needs")
    assert [line.split()[:3] for line in scene.lines("read")] == [
        ["--dyn-syms", "--dynamic", "--version-info"]
    ] * 2


def test_a_wheel_with_no_library_is_refused(scene):
    """Nothing was read, so nothing is known of it."""
    wheel = scene.root / "w.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("sqlearn/__init__.py", "")
    assert _manylinux.elf_findings(wheel) == ["it holds no library to read"]


@pytest.mark.parametrize("there", [True, False])
def test_a_readelf_that_fails_or_is_not_there_is_no_pass(scene, there):
    """Its words, or where to get it."""
    tool = scene.root / "llvm" / "bin" / "llvm-readelf"
    if there:
        tool.write_text("#!/bin/sh\necho not an ELF file >&2\nexit 1\n")
    else:
        tool.unlink()
    with pytest.raises(_manylinux.Refused) as said:
        _manylinux.elf_findings(scene.wheel)
    assert ("not an ELF file" in str(said.value)) == there
    assert "Fix: bash tools/fetch.sh" in str(said.value)


def test_a_real_library_is_read(tmp_path):
    """The locked readelf's own words, by its options: a library made with the
    lock's lld names its versions and what it needs as the rules read them."""
    tools = REPO / "tools" / ".pixi" / "envs" / "default" / "bin"
    if not (tools / "ld.lld").exists() or not (tools / "clang").exists():
        pytest.skip("bash tools/fetch.sh")

    def run(name: str, *command: str) -> str:
        done = subprocess.run(
            [str(tools / name), *command],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    function = ".globl {0}\n.type {0},@function\n{0}:\n"
    sources = {
        "c": function.format("free") + function.format("fcntl64") + " ret\n",
        "z": function.format("z") + " ret\n",
        "m": function.format("own")
        + " call free@PLT\n call fcntl64@PLT\n call z@PLT\n",
    }
    for name, text in sources.items():
        (tmp_path / f"{name}.s").write_text(text)
        to = ("--no-default-config", "--target=x86_64-linux-gnu", "-c")
        run("clang", *to, f"{name}.s", "-o", f"{name}.o")
    (tmp_path / "map").write_text(
        "GLIBC_2.2.5 { global: free; };\nGLIBC_2.29 { global: fcntl64; };\n"
    )
    shared = ("-shared", "-soname")
    script = "--version-script=map"
    run("ld.lld", *shared, "libc.so.6", script, "c.o", "-o", "c.so")
    run("ld.lld", *shared, "libz.so.1", "z.o", "-o", "z.so")
    told = ("-rpath", "/home/x/lib")
    run("ld.lld", *shared, "m.so", *told, "m.o", "c.so", "z.so", "-o", "m.so")
    found = _manylinux.symbol_findings(run("llvm-readelf", *_manylinux.READ, "m.so"))
    assert found == [
        "fcntl64 needs GLIBC_2.29, and glibc 2.28 is the newest a wheel may need",
        "it needs libz.so.1, which is not glibc's",
        "it is told to look for libraries in /home/x/lib",
    ]
    # A mark that lld writes among the needs, for no symbol.
    (tmp_path / "map").write_text(
        "GLIBC_2.2.5 { global: free; fcntl64; };\nGLIBC_2.36 { };\n"
        "GLIBC_ABI_DT_RELR { };\n"
    )
    run("ld.lld", *shared, "libc.so.6", script, "c.o", "-o", "c.so")
    packed = ("-z", "pack-relative-relocs")
    run("ld.lld", *shared, "p.so", *packed, "m.o", "c.so", "z.so", "-o", "p.so")
    found = _manylinux.symbol_findings(run("llvm-readelf", *_manylinux.READ, "p.so"))
    assert [one for one in found if "GLIBC_ABI_DT_RELR" in one] != []


@pytest.mark.parametrize("place", ["linux-x64", "linux-arm64"])
def test_the_image_is_named_by_its_digest(place):
    """Each place has one, of its own processor, and of the floor."""
    text = (REPO / "tools" / "images.txt").read_text()
    arch = ARCHES[place.removeprefix("linux-")]
    digest = {
        "x86_64": "e0adf18521ad35192df733a6c62d35df7801957d24e0470238aacecfab2188a3",
        "aarch64": "a3e02308c822fb6ce0d12248b0c941817ba5e1a1bc9e7bb5929f29c50eaa40a9",
    }[arch]
    assert _manylinux.image(text, place) == (
        f"quay.io/pypa/manylinux_2_28_{arch}@sha256:{digest}"
    )


@pytest.mark.parametrize(
    "named",
    [
        "quay.io/pypa/manylinux_2_28_x86_64",
        "quay.io/pypa/manylinux_2_28_x86_64:latest",
        f"quay.io/pypa/manylinux_2_28_x86_64@sha256:{DIGEST[:-1]}",
        f"quay.io/pypa/manylinux_2_28_x86_64@sha256:{DIGEST}0",
        f"quay.io/pypa/manylinux_2_28_x86_64@sha256:{DIGEST.upper()}",
        f"quay.io/pypa/manylinux_2_28_x86_64:latest@sha256:{DIGEST}",
        f"quay.io/pypa/manylinux_2_28_aarch64@sha256:{DIGEST}",
        f"quay.io/pypa/manylinux_2_34_x86_64@sha256:{DIGEST}",
        f"evil.example/pypa/manylinux_2_28_x86_64@sha256:{DIGEST}",
        f"{IMAGE} --privileged",
    ],
)
def test_an_image_that_is_not_pinned_is_refused(named):
    """A tag moves; another processor's, or another glibc's, would prove nothing."""
    with pytest.raises(_manylinux.Refused, match=r"(?s)linux-x64.*Fix: "):
        _manylinux.image(f"# a comment\nlinux-x64 {named}\n", "linux-x64")


@pytest.mark.parametrize("text", ["", f"linux-x64 {IMAGE}\nlinux-x64 {IMAGE}\n"])
def test_a_place_has_one_image(text):
    """None, or two, is no answer."""
    with pytest.raises(_manylinux.Refused, match=r"tools/images\.txt"):
        _manylinux.image(text, "linux-x64")


@pytest.mark.parametrize("python", PYTHONS)
@pytest.mark.parametrize("arch", ARCHES.values())
def test_what_the_wheel_needs_is_the_locks(python, arch):
    """One wheel for each Python and processor, with the lock's SHA-256."""
    text = _lock(ALL)
    ((url, sha),) = _manylinux.locked(text, python, arch)
    assert url.rpartition("/")[2] == _numpy(python, arch)
    assert len(sha) == 64
    assert f'"{url}", hash = "sha256:{sha}"' in text


def test_the_wheel_needs_nothing_of_our_lock():
    """sqlearn requires no package (ADR 0104): uv.lock names none for it, and
    nothing is fetched beside the wheel."""
    text = (REPO / "uv.lock").read_text()
    assert _manylinux.locked(text, "3.12", "x86_64") == []


@pytest.mark.parametrize(
    "names",
    [
        [],
        ["numpy-2.5.4-cp312-cp312-manylinux_2_34_x86_64.whl"],
        ["numpy-2.5.4-cp312-cp312-musllinux_1_2_x86_64.whl"],
        ["numpy-2.5.4-cp312-cp312-manylinux_2_28_aarch64.whl"],
        ["numpy-2.5.4-cp313-cp313-manylinux_2_28_x86_64.whl"],
        ["numpy-2.5.4-cp311-cp312-manylinux_2_28_x86_64.whl"],
        ["numpy-2.5.4-cp312-cp312t-manylinux_2_28_x86_64.whl"],
        [_numpy("3.12", "x86_64"), "numpy-2.5.4-cp312-cp312-manylinux_2_17_x86_64.whl"],
    ],
)
def test_a_lock_with_no_one_wheel_for_it_is_refused(names):
    """Of this Python and processor, on glibc 2.28: none, or two, is no answer."""
    with pytest.raises(_manylinux.Refused, match=r"(?s)numpy.*3\.12.*Fix: "):
        _manylinux.locked(_lock(names), "3.12", "x86_64")


def test_a_wheel_of_the_floor_itself_is_taken():
    """Its one tag may be glibc 2.28's."""
    name = "numpy-2.5.4-cp312-cp312-manylinux_2_28_x86_64.whl"
    ((url, _),) = _manylinux.locked(_lock([name]), "3.12", "x86_64")
    assert url == f"https://files.example/{name}"


def test_the_repair_runs_in_the_image(scene):
    """Its own auditwheel, for manylinux_2_28 alone, on the wheel as built, as this
    user, so that what it writes is ours."""
    out = scene.root / "out"
    out.mkdir()
    assert _manylinux.repair(scene.wheel, IMAGE, out) == out / TAGGED
    (call,) = scene.calls()
    at = call.index(IMAGE)
    assert call[at + 1 :] == [
        *("auditwheel", "repair", "--plat", "manylinux_2_28_x86_64", "--only-plat"),
        *("--wheel-dir", "/out", f"/in/{BUILT}"),
    ]
    assert call[:2] == ["run", "--rm"]
    assert call[call.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    assert [call[i + 1] for i, x in enumerate(call) if x == "--mount"] == [
        f"type=bind,source={scene.dist},target=/in,readonly",
        f"type=bind,source={out},target=/out",
    ]


def test_the_repair_is_the_wheels_processors(scene):
    """The arm64 wheel's tag is its own."""
    wheel = scene.make(scene.dist / BUILT.replace("x86_64", "aarch64"), SOUND)
    out = scene.root / "out"
    out.mkdir()
    _manylinux.repair(wheel, IMAGE, out)
    (call,) = scene.calls()
    assert call[call.index("--plat") + 1] == "manylinux_2_28_aarch64"


def test_a_repair_that_failed_is_refused(scene):
    """Its words are said, and no wheel it left is taken."""
    scene.say(repair=1)
    with pytest.raises(_manylinux.Refused, match=r"(?s)cannot repair.*Fix: "):
        _manylinux.repair(scene.wheel, IMAGE, scene.root)


@pytest.mark.parametrize("left", [[], [TAGGED, "sqlearn-2-cp312-abi3-x.whl"]])
def test_a_repair_leaves_one_wheel(scene, left):
    """None, or two, is no answer."""
    scene.say(repaired=left)
    out = scene.root / "out"
    out.mkdir()
    with pytest.raises(_manylinux.Refused, match=r"(?s)one wheel.*Fix: "):
        _manylinux.repair(scene.wheel, IMAGE, out)


def test_the_repaired_wheel_has_the_one_tag(scene):
    """In its name and inside it: an older one beside it would promise machines it
    was never tried on."""
    wheel = scene.make(scene.root / TAGGED, SOUND)
    assert _manylinux.tag_findings(wheel, "x86_64") == []


@pytest.mark.parametrize(
    "tag",
    [
        "manylinux_2_27_x86_64.manylinux_2_28_x86_64",
        "manylinux_2_27_x86_64",
        "manylinux_2_28_aarch64",
        "linux_x86_64",
    ],
)
def test_a_repaired_wheel_of_another_name_is_refused(scene, tag):
    """By its file's name, which is what pip reads."""
    wheel = scene.make(scene.root / f"sqlearn-0.1.dev9-cp312-abi3-{tag}.whl", SOUND)
    (found,) = _manylinux.tag_findings(wheel, "x86_64")
    assert wheel.name in found
    assert "manylinux_2_28_x86_64 alone" in found


@pytest.mark.parametrize(
    "tags",
    [
        (),
        ("cp312-abi3-linux_x86_64",),
        ("cp312-abi3-manylinux_2_27_x86_64", "cp312-abi3-manylinux_2_28_x86_64"),
        ("cp313-cp313-manylinux_2_28_x86_64",),
    ],
)
def test_a_repaired_wheel_of_another_tag_inside_is_refused(scene, tags):
    """Its WHEEL file's."""
    wheel = scene.make(scene.root / TAGGED, SOUND, tags)
    (found,) = _manylinux.tag_findings(wheel, "x86_64")
    assert "WHEEL" in found


def test_each_linux_wheel_is_tried_in_manylinux_2_28(scene):
    """On each Python of the image: in an environment of its own, the wheel and
    numpy installed from a folder filled beforehand, then the trial."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    assert _manylinux.tried(wheel, IMAGE) == []
    runs = scene.calls()
    assert len(runs) == 3
    for python, call, held in zip(PYTHONS, runs, scene.lines("held"), strict=True):
        tag = "cp" + python.replace(".", "")
        at = call.index(IMAGE)
        shell, options, script, _, *given = call[at + 1 :]
        assert (shell, options) == ("sh", "-euc")
        assert given == [tag, TAGGED, "0.1.dev9", _manylinux.TRIAL]
        assert '"/opt/python/$1-$1/bin/python" -m venv /tmp/tried' in script
        assert "pip install" in script
        assert "--no-index --find-links /wheels" in script
        assert json.loads(held) == sorted([_numpy(python, "x86_64"), TAGGED])
        (mount,) = [call[i + 1] for i, x in enumerate(call) if x == "--mount"]
        assert mount.endswith(",target=/wheels,readonly")
        assert call[call.index("--workdir") + 1] == "/tmp"
        assert call[call.index("--env") + 1] == "HOME=/tmp"


def test_nothing_in_the_image_reaches_the_network(scene):
    """Every container is without it, and none is pulled behind our back: the one
    pull is by the digest, and what is fetched is fetched outside."""
    assert _manylinux.main([str(scene.wheel)]) == 0
    pulls = [call for call in scene.calls() if call[0] == "pull"]
    runs = [call for call in scene.calls() if call[0] == "run"]
    assert pulls == [["pull", "--quiet", IMAGE]]
    assert len(runs) == 4
    asked = [call for call in scene.calls() if call[0] == "image"]
    assert asked == [["image", "inspect", IMAGE]]
    assert len(pulls) + len(runs) + len(asked) == len(scene.calls())
    for call in runs:
        options = call[: call.index(IMAGE)]
        assert options[options.index("--network") + 1] == "none"
        assert options.count("--network") == 1
        assert options[options.index("--pull") + 1] == "never"
        assert "--privileged" not in options


@pytest.mark.parametrize("python", PYTHONS)
def test_one_python_that_fails_fails_the_wheel(scene, python, capsys):
    """Whichever it is, and it is named; the wheel is not taken."""
    scene.say(tried={python: [1, "", "ImportError: no\n"]})
    assert _manylinux.main([str(scene.wheel)]) == 1
    out = capsys.readouterr().out
    assert f"CPython {python}: ImportError: no" in out
    assert out.count("ImportError") == 1
    assert "Fix:" in out
    assert scene.left() == [BUILT]
    assert len(scene.lines("held")) == 3


def test_a_trial_that_dies_without_a_word_is_a_failure(scene):
    """A crash says nothing on its way."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    scene.say(tried={"3.13": [139, "", ""]})
    (found,) = _manylinux.tried(wheel, IMAGE)
    assert found == "CPython 3.13: it said nothing (exit 139)"


@pytest.mark.parametrize(
    "said",
    [
        "",
        "tried sqlearn 0.1.dev9 on CPython 3.12, glibc 2.34",
        "tried sqlearn 0.1.dev8 on CPython 3.14, glibc 2.28",
        "tried sqlearn 0.1.dev9 on CPython 3.14, glibc 2.39",
        "not tried sqlearn 0.1.dev9 on CPython 3.14, glibc 2.28",
    ],
)
def test_a_trial_that_does_not_say_what_it_tried_is_a_failure(scene, said):
    """An exit of 0 alone proves nothing: the Python, the glibc and the version are
    said by the trial itself."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    scene.say(tried={"3.14": [0, said, ""]})
    (found,) = _manylinux.tried(wheel, IMAGE)
    assert found.startswith("CPython 3.14: ")
    assert "tried sqlearn 0.1.dev9 on CPython 3.14, glibc 2.28" in found


def test_a_download_that_is_not_the_locks_is_refused(scene):
    """Nothing of it is run."""
    (scene.root / f"served-{_numpy('3.12', 'x86_64')}").write_text("other bytes")
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    with pytest.raises(_manylinux.Refused, match=r"(?s)SHA-256.*Fix: "):
        _manylinux.tried(wheel, IMAGE)
    assert scene.calls() == []


def test_what_is_fetched_is_tried_again_and_reads_no_settings(scene):
    """A download that failed once is no failed wheel, and a .curlrc names nothing."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    assert _manylinux.tried(wheel, IMAGE) == []
    fetched = scene.lines("fetched")
    assert [line.rpartition("/")[2] for line in fetched] == [
        _numpy(python, "x86_64") for python in PYTHONS
    ]
    for line in fetched:
        assert line.startswith("-q --fail --location --proto =https ")
        assert " --retry 4 --retry-all-errors " in line


def test_a_runner_with_no_network_is_told_so(scene, capsys):
    """Nothing to install beside the wheel: not tried, so not taken."""
    (scene.root / f"served-{_numpy('3.13', 'x86_64')}").unlink()
    assert _manylinux.main([str(scene.wheel)]) == 1
    out = capsys.readouterr().out
    assert "curl: (6) no host" in out
    assert "Fix: check the network" in out
    assert scene.left() == [BUILT]


def test_an_image_that_cannot_be_pulled_is_said(scene, capsys):
    """No network, or the registry's no; nothing runs after it."""
    scene.say(pull=1)
    assert _manylinux.main([str(scene.wheel)]) == 1
    out = capsys.readouterr().out
    assert "pull: no such host" in out
    assert "Fix: check the network" in out
    assert [call[0] for call in scene.calls()] == ["image", *["pull"] * 4]
    assert scene.left() == [BUILT]


@pytest.mark.parametrize("fails", [1, 3])
def test_a_pull_is_tried_again(scene, fails):
    """A registry's error is no failed wheel."""
    scene.say(pull=1, fails=fails)
    assert _manylinux.main([str(scene.wheel)]) == 0
    assert sum(call[0] == "pull" for call in scene.calls()) == fails + 1


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_the_image_is_fetched_before_the_build(scene, machine, monkeypatch, capsys):
    """Its failure costs seconds, and what is there is pulled no more."""
    arm = IMAGE.replace("x86_64", "aarch64")
    (scene.root / "images.txt").write_text(f"linux-x64 {IMAGE}\nlinux-arm64 {arm}\n")
    monkeypatch.setattr(_manylinux.platform, "machine", lambda: machine)
    assert _manylinux.main(["--ready"]) == 0
    named = IMAGE if machine == "x86_64" else arm
    assert scene.calls()[-1] == ["pull", "--quiet", named]
    scene.say(pull=1)
    assert _manylinux.main(["--ready"]) == 1
    assert "Fix:" in capsys.readouterr().out
    scene.say(here=True)
    assert _manylinux.main(["--ready"]) == 0


def test_another_processor_has_no_image(scene, monkeypatch, capsys):
    """No place builds there."""
    monkeypatch.setattr(_manylinux.platform, "machine", lambda: "riscv64")
    assert _manylinux.main(["--ready"]) == 1
    said = capsys.readouterr().out
    assert "riscv64" in said
    assert "Fix:" in said
    assert scene.calls() == []


def test_what_hangs_is_ended(scene, monkeypatch, capsys):
    """A module that hangs on import would hold the job for hours."""
    monkeypatch.setattr(_manylinux, "MINUTES", 0.01)
    scene.program("docker", "#!/bin/sh\nexec sleep 30\n")
    assert _manylinux.main([str(scene.wheel)]) == 1
    said = capsys.readouterr().out
    assert "took more than" in said
    assert "Fix:" in said
    assert scene.left() == [BUILT]


def test_words_that_are_no_text_are_said_all_the_same(scene, capsys):
    """Never a traceback in place of a Fix: line."""
    scene.program("docker", "#!/bin/sh\nprintf '\\377 wrong' >&2\nexit 1\n")
    assert _manylinux.main([str(scene.wheel)]) == 1
    assert "wrong" in capsys.readouterr().out


def test_a_machine_without_docker_is_told_so(scene, capsys, monkeypatch):
    """Never a wheel that was not tried."""
    (scene.tools / "docker").unlink()
    monkeypatch.setenv("PATH", str(scene.tools))
    assert _manylinux.main([str(scene.wheel)]) == 1
    out = capsys.readouterr().out
    assert "Docker is not here" in out
    assert "Fix: build it on GitHub (just build linux package)" in out
    assert scene.left() == [BUILT]


def test_the_wheel_that_was_tried_takes_the_place_of_the_built_one(scene, capsys):
    """dist/ holds it alone: what is tried is what is shipped."""
    assert _manylinux.main([str(scene.wheel)]) == 0
    assert scene.left() == [TAGGED]
    assert (scene.dist / TAGGED).read_bytes() == scene.repaired.read_bytes()
    assert "tried on CPython 3.12, 3.13 and 3.14" in capsys.readouterr().out


def test_a_wheel_half_copied_is_no_wheel(scene, monkeypatch):
    """Cut short, it has no name that a release ships."""
    own = _manylinux.shutil.copyfile

    def cut(source, target):
        if Path(target).parent != scene.dist:
            return own(source, target)
        Path(target).write_bytes(b"half")
        raise OSError("No space left on device")

    monkeypatch.setattr(_manylinux.shutil, "copyfile", cut)
    with pytest.raises(OSError, match="No space"):
        _manylinux.main([str(scene.wheel)])
    assert [name for name in scene.left() if name.endswith(".whl")] == [BUILT]


def _install(tmp_path: Path, pip: int) -> tuple[int, list[list[str]]]:
    """Run what a container runs, under the real sh, with Pythons that note what
    they are told."""
    python = tmp_path / "opt" / "cp313-cp313" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        f"#!{sys.executable} -I\n"
        "import json, shutil, sys\nfrom pathlib import Path\n"
        f"with Path({str(tmp_path / 'log')!r}).open('a') as log:\n"
        "    log.write(json.dumps([sys.argv[0], *sys.argv[1:]]) + '\\n')\n"
        "if sys.argv[1:3] == ['-m', 'venv']:\n"
        "    to = Path(sys.argv[3]) / 'bin'\n"
        "    to.mkdir(parents=True)\n"
        "    shutil.copy(sys.argv[0], to / 'python')\n"
        f"if sys.argv[1:3] == ['-m', 'pip']:\n    sys.exit({pip})\n"
    )
    python.chmod(0o755)
    script = _manylinux.INSTALL.replace("/opt/python", str(tmp_path / "opt"))
    script = script.replace("/tmp/tried", str(tmp_path / "tried"))
    done = subprocess.run(
        ["sh", "-euc", script, "sh", "cp313", TAGGED, "0.1.dev9", "the trial"],
        check=False,
    )
    return done.returncode, [
        json.loads(line) for line in (tmp_path / "log").read_text().splitlines()
    ]


def test_what_a_container_runs(tmp_path):
    """The wheel and what it needs, from the folder alone, in an environment whose
    Python runs the trial with the version."""
    code, said = _install(tmp_path, 0)
    tried = f"{tmp_path}/tried/bin/python"
    pip = "-m pip install --quiet --disable-pip-version-check --no-index"
    assert (code, said) == (
        0,
        [
            [
                f"{tmp_path}/opt/cp313-cp313/bin/python",
                "-m",
                "venv",
                f"{tmp_path}/tried",
            ],
            [tried, *pip.split(), "--find-links", "/wheels", f"/wheels/{TAGGED}"],
            [tried, "-c", "the trial", "0.1.dev9"],
        ],
    )


def test_a_failed_install_tries_nothing(tmp_path):
    """Its code is the container's."""
    code, said = _install(tmp_path, 7)
    assert code == 7
    assert len(said) == 2


def test_a_container_is_started_so_and_no_other_way(scene):
    """Each word of it: a mount, an option or an entry more would prove another
    thing."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    assert _manylinux.tried(wheel, IMAGE) == []
    call = scene.calls()[0]
    (mount,) = [call[i + 1] for i, x in enumerate(call) if x == "--mount"]
    assert call[: call.index(IMAGE)] == [
        *("run", "--rm", "--pull", "never", "--network", "none"),
        *("--user", f"{os.getuid()}:{os.getgid()}"),
        *("--env", "HOME=/tmp", "--workdir", "/tmp", "--mount", mount),
    ]


def test_a_wheel_that_needs_a_newer_glibc_reaches_no_image(scene, capsys):
    """Refused by its own symbols, before auditwheel, which names them otherwise."""
    scene.make(scene.wheel, NEWER)
    assert _manylinux.main([str(scene.wheel)]) == 1
    out = capsys.readouterr().out
    assert "_duckdb.abi3.so: __isoc23_strtol needs GLIBC_2.38" in out
    assert "Fix:" in out
    assert scene.calls() == []
    assert scene.left() == [BUILT]


def test_what_the_repair_made_is_read_again(scene, capsys):
    """What ships is its wheel, with what it may have grafted."""
    scene.make(scene.repaired, SOUND, more={"sqlearn.libs/libz-1.so.1": NEWER})
    assert _manylinux.main([str(scene.wheel)]) == 1
    assert "sqlearn.libs/libz-1.so.1: " in capsys.readouterr().out
    assert scene.left() == [BUILT]


def test_a_repair_with_another_tag_is_not_taken(scene, capsys):
    """Nor tried."""
    other = TAGGED.replace("manylinux_2_28", "manylinux_2_27")
    scene.say(repaired=[other])
    assert _manylinux.main([str(scene.wheel)]) == 1
    assert f"{other} is not tagged" in capsys.readouterr().out
    assert scene.left() == [BUILT]
    assert scene.lines("held") == []


@pytest.mark.parametrize(
    "name",
    [
        "sqlearn-0.1.dev9-cp312-abi3-macosx_27_0_arm64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-linux_riscv64.whl",
        "sqlearn-0.1.dev9-cp312-abi3-x86_64.whl",
        TAGGED,
        "numpy.whl",
    ],
)
def test_a_wheel_that_no_linux_place_builds_is_refused(scene, capsys, name):
    """It is the one just built, before it is tagged."""
    scene.make(scene.dist / name, SOUND)
    assert _manylinux.main([str(scene.dist / name)]) == 1
    out = capsys.readouterr().out
    assert name in out
    assert "Fix:" in out
    assert scene.calls() == []


@pytest.mark.parametrize("given", [[], ["a.whl", "b.whl"]])
def test_one_wheel_is_tried(given, capsys):
    """dist/ holds one; none, or two, is no answer."""
    assert _manylinux.main(given) == 1
    said = "Fix: just build local package, or name one wheel\n"
    assert capsys.readouterr().out == said


def _trial(before: str, version: str) -> subprocess.CompletedProcess[str]:
    """The trial's own text, run here, where the glibc is said for it."""
    glibc = "import os\nos.confstr = lambda name: 'glibc 2.28'\n"
    return subprocess.run(
        [sys.executable, "-c", f"{glibc}{before}\n{_manylinux.TRIAL}", version],
        capture_output=True,
        text=True,
        check=False,
    )


VERSION = sq.version().split(",")[0].split()[1]


def test_the_trial_says_what_it_tried():
    """Run on this checkout's module: the smoke, a query and an error caught."""
    done = _trial("", VERSION)
    minor = ".".join(str(x) for x in sys.version_info[:2])
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == (f"tried sqlearn {VERSION} on CPython {minor}, glibc 2.28\n")


QUERY = """
import duckdb
own = duckdb.connect
class Connection:
    def __init__(self):
        self.it = own()
    def execute(self, text):
        self.it = own().execute(text) if "extension" in text else self.other(text)
        return self
    def fetchall(self):
        return self.it.fetchall()
    def fetchone(self):
        return self.it.fetchone()
    def other(self, text):
        {other}
duckdb.connect = Connection
"""


@pytest.mark.parametrize(
    ("other", "said"),
    [
        ("return own().execute('SELECT 11')", "11"),
        (
            "return own().execute('SELECT 10')",
            "was not raised",
        ),
        (
            "\n        if 'sum' in text: return own().execute(text)"
            "\n        raise KeyError('not its own')",
            "KeyError",
        ),
    ],
)
def test_the_trial_fails_on_a_wrong_answer_and_an_error_not_its_own(other, said):
    """A sum that is wrong, an error that is not raised, one of another kind."""
    done = _trial(QUERY.replace("{other}", other), VERSION)
    assert done.returncode != 0
    assert said in done.stderr
    assert "tried" not in done.stdout


def test_the_trial_is_the_smoke_and_more():
    """What every wheel is asked, then what the image alone can answer."""
    assert _manylinux.TRIAL.startswith(_wheel.SMOKE)
    done = _trial("", "0.0.1")
    assert done.returncode != 0
    assert "not sqlearn 0.0.1" in done.stderr


def _shown(scene: Scene) -> list[list[str]]:
    """The calls of Docker that ran auditwheel."""
    return [call for call in scene.calls() if "auditwheel" in call]


def test_a_tried_wheel_is_not_repaired(scene, capsys):
    """Tagged by Bazel already: auditwheel shows it, the image tries it, and the
    wheel is left as it was, under its own name."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    scene.wheel.unlink()
    before = wheel.read_bytes()
    assert _manylinux.main(["--tried", str(wheel)]) == 0
    (show,) = _shown(scene)
    at = show.index(IMAGE)
    assert show[at + 1 :] == ["auditwheel", "-v", "show", f"/in/{TAGGED}"]
    (mount,) = [show[i + 1] for i, x in enumerate(show) if x == "--mount"]
    assert mount == f"type=bind,source={scene.dist.resolve()},target=/in,readonly"
    assert not any("repair" in call for call in scene.calls())
    assert len(scene.lines("held")) == 3
    assert wheel.read_bytes() == before
    assert scene.left() == [TAGGED]
    assert f"{TAGGED}: tried on CPython 3.12, 3.13 and 3.14" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name",
    [BUILT, "sqlearn-0.1.dev9-cp312-abi3-manylinux_2_34_x86_64.whl"],
)
def test_tried_refuses_a_linux_tag(scene, capsys, name):
    """A wheel not tagged manylinux_2_28 by its build is never retagged here: it
    reaches no image."""
    wheel = scene.make(scene.dist / name, SOUND)
    assert _manylinux.main(["--tried", str(wheel)]) == 1
    out = capsys.readouterr().out
    assert (
        f"{name} is not tagged manylinux_2_28_x86_64 or manylinux_2_28_aarch64" in out
    )
    assert "Fix: tag it by its build (sq_wheel's platform_tag, " in out
    assert scene.calls() == []


def test_tried_reads_the_wheels_own_symbols_first(scene, capsys):
    """A newer glibc's symbol is refused before any image runs."""
    wheel = scene.make(scene.dist / TAGGED, NEWER)
    assert _manylinux.main(["--tried", str(wheel)]) == 1
    out = capsys.readouterr().out
    assert "_duckdb.abi3.so: __isoc23_strtol needs GLIBC_2.38" in out
    assert "Fix:" in out
    assert scene.calls() == []


@pytest.mark.parametrize(
    ("show", "shown", "said"),
    [
        (
            SHOWN.replace('tag: "manylinux_2_28', 'tag: "manylinux_2_34'),
            0,
            "auditwheel names manylinux_2_34_x86_64 as its platform, not "
            "manylinux_2_28_x86_64 or an older glibc's of x86_64",
        ),
        (
            SHOWN.replace(
                '"libm.so.6": "/lib64/libm.so.6"',
                '"libm.so.6": "/lib64/libm.so.6", "libgomp.so.1": "/usr/lib64/x.so"',
            ),
            0,
            "auditwheel lists libgomp.so.1, a library not glibc's, as one it needs",
        ),
        (SHOWN, 1, "auditwheel show exited 1"),
        ("", 0, "auditwheel names no platform of the wheel"),
    ],
)
def test_tried_refuses_what_show_does_not_name(scene, capsys, show, shown, said):
    """Two reads must agree: another tag, a library to graft, a failure or no
    answer at all is refused, and nothing is tried."""
    wheel = scene.make(scene.dist / TAGGED, SOUND)
    scene.say(show=show, shown=shown)
    assert _manylinux.main(["--tried", str(wheel)]) == 1
    out = capsys.readouterr().out
    assert f"{TAGGED}: {said}" in out
    assert "Fix:" in out
    assert len(_shown(scene)) == 1
    assert scene.lines("held") == []


@pytest.mark.parametrize(
    "words",
    [
        "The wheel requires no external shared libraries! :)",
        "The following external shared libraries are required by the wheel:\n"
        '{"libc.so.6": null}',
    ],
)
def test_what_show_says_of_a_sound_wheel_passes(words):
    """Its tag, and glibc's libraries alone or none, in either of auditwheel's
    words."""
    said = SHOWN.partition("The following")[0] + words + "\n"
    assert _manylinux.show_findings(said, "x86_64") == []


def test_a_library_to_eliminate_is_refused():
    """A more compatible tag's library to drop is a library outside glibc."""
    said = (
        SHOWN
        + "\nIn order to achieve the tag platform tag 'manylinux_2_17_x86_64' the\n"
        "following shared library dependencies will need to be eliminated:\n\n"
        "libz.so.1\n"
    )
    (found,) = _manylinux.show_findings(said, "x86_64")
    assert "libz.so.1" in found


@pytest.mark.parametrize("tag", ["manylinux_2_26_x86_64", "manylinux_2_17_x86_64"])
def test_show_may_name_a_tag_its_symbols_allow_below_the_floor(tag):
    """auditwheel names the most compatible tag the wheel's symbols allow (run
    47466158710 said manylinux_2_26_x86_64): what runs on glibc 2.26 runs on
    2.28, as ``auditwheel repair --plat manylinux_2_28`` would take it."""
    said = SHOWN.replace("manylinux_2_28_x86_64", tag)
    assert _manylinux.show_findings(said, "x86_64") == []


@pytest.mark.parametrize(
    "tag",
    [
        "manylinux_2_29_x86_64",
        "manylinux_2_26_aarch64",
        "linux_x86_64",
        "manylinux2014_x86_64",
        "musllinux_1_2_x86_64",
    ],
)
def test_show_refuses_a_tag_above_the_floor_or_of_another_kind(tag):
    """A newer glibc, another processor, no policy at all, or a name it cannot
    read as manylinux_2_<minor>_<arch> is refused."""
    said = SHOWN.replace('tag: "manylinux_2_28_x86_64"', f'tag: "{tag}"')
    (found,) = _manylinux.show_findings(said, "x86_64")
    assert found == (
        f"auditwheel names {tag} as its platform, not manylinux_2_28_x86_64 or "
        "an older glibc's of x86_64"
    )
