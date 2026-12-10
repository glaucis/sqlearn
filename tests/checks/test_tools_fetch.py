"""The tools' fetch (``tools/fetch.sh``, ADR 0084): what is downloaded has the
checksum the repository pins, pixi installs its lock alone, and ``tools/bin``
holds the chosen tools and no linker.

It runs in a scratch folder, on archives made here: no test reaches the network.
"""

import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows keeps its own tools (#89)"
)

PLACES = {
    ("Darwin", "arm64"): ("aarch64-apple-darwin", "darwin_arm64", "darwin-arm64"),
    ("Linux", "x86_64"): ("x86_64-unknown-linux-musl", "linux_x64", "linux-x86_64"),
    ("Linux", "aarch64"): ("aarch64-unknown-linux-musl", "linux_arm64", "linux-arm64"),
}
"""Each place's names in pixi's and gitleaks' archives and in Bazel's binary."""

WINDOWS = {"AMD64": "windows-x86_64", "ARM64": "windows-arm64"}
"""Each Windows processor, as the registry names it, and its Bazel binary's
name, which ends in ``.exe`` on Windows alone. Windows takes Bazel and nothing
else: tools/pixi.lock has no Windows platform (ADR 0084)."""

REG = """#!/bin/sh
echo "$@" >> "{log}"
printf '\r\nHKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Control\\'
printf 'Session Manager\\Environment\r\n'
printf '    PROCESSOR_ARCHITECTURE    REG_SZ    {machine}\r\n\r\n'
"""
"""Windows' reg, as Git's bash finds it, answering for one processor, its lines
ended as Windows ends them."""

BUILDIFIER = {
    ("Darwin", "arm64"): "buildifier-darwin-arm64",
    ("Linux", "x86_64"): "buildifier-linux-amd64",
    ("Linux", "aarch64"): "buildifier-linux-arm64",
}
"""Each place's buildifier release binary, served as itself, its version in the
address alone."""

LINKED = (
    "cmake",
    "ctest",
    "ninja",
    "ccache",
    "actionlint",
    "zizmor",
    "include-what-you-use",
    "iwyu_tool.py",
)
"""The tools of the environment that ``tools/bin`` links to."""

IN_THE_ENVIRONMENT = (*LINKED, "node", "ld", "ar", "ranlib", "clang", "clang++", "cc")
"""What the fake environment holds, the programs never to be linked too."""

PIXI = """#!/bin/sh
echo "$@" >> "{log}"
echo "PIXI_NO_CONFIG=$PIXI_NO_CONFIG" >> "{log}.env"
echo "PIXI_CACHE_DIR=$PIXI_CACHE_DIR" >> "{log}.env"
env > "{log}.vars"
if [ -e "{broken}" ]; then echo "pixi: no"; exit 3; fi
for tool in {tools}; do
    mkdir -p .pixi/envs/default/bin
    printf '#!/bin/sh\\necho "%s $*"\\n' "$tool" > ".pixi/envs/default/bin/$tool"
    chmod +x ".pixi/envs/default/bin/$tool"
done
mkdir -p .pixi/envs/default/lib/node_modules/@commitlint/cli
: > .pixi/envs/default/lib/node_modules/@commitlint/cli/cli.js
"""
"""A pixi that notes its arguments and installs where it is started."""

CURL = """#!/bin/sh
echo "$@" >> "{log}.args"
out=
for arg in "$@"; do
    case "$arg" in
        https://*) url=$arg ;;
    esac
    if [ "$last" = --output ]; then out=$arg; fi
    last=$arg
done
echo "$url" >> "{log}"
if [ -e "{broken}" ]; then
    printf half > "$out"
    exit 18
fi
cp "{served}/$(basename "$url")" "$out"
"""
"""A curl that serves the archives made here, or stops half way."""


def _archive(path: Path, name: str, text: str) -> str:
    """Write an archive holding the program `name`, and return its SHA-256."""
    data = text.encode()
    with tarfile.open(path, "w:gz") as tar:
        member = tarfile.TarInfo(name)
        member.size, member.mode = len(data), 0o755
        tar.addfile(member, io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Scratch:
    """A checkout with the real script, and everything around it made here."""

    def __init__(self, root: Path) -> None:
        self.tools = root / "repo" / "tools"
        self.tools.mkdir(parents=True)
        self.served = root / "served"
        self.served.mkdir()
        self.path = root / "path"
        self.path.mkdir()
        self.pixi_log = root / "pixi.log"
        self.curl_log = root / "curl.log"
        self.no_network = root / "no-network"
        self.no_install = root / "no-install"
        for name in ("fetch.sh", "commitlint", "cache_root.sh"):
            shutil.copy(TOOLS / name, self.tools / name)
        for name in ("pixi.toml", "pixi.lock"):
            (self.tools / name).write_text(f"{name}\n")
        self.serve("1")
        self._program(
            "curl",
            CURL.format(log=self.curl_log, broken=self.no_network, served=self.served),
        )

    def _program(self, name: str, text: str) -> None:
        """Put a program on the PATH the script is given."""
        (self.path / name).write_text(text)
        (self.path / name).chmod(0o755)

    def serve(
        self, version: str, *, tools: tuple[str, ...] = IN_THE_ENVIRONMENT
    ) -> None:
        """Make each place's archives, and checksums.txt of them."""
        lines = []
        for name in BUILDIFIER.values():
            text = f'#!/bin/sh\necho buildifier {version} {name} "$@"\n'
            (self.served / name).write_text(text)
            own = hashlib.sha256(text.encode()).hexdigest()
            lines.append(f"{own}  https://example.invalid/{version}/{name}\n")
        for bazel in WINDOWS.values():
            name = f"bazel-{version}-{bazel}.exe"
            text = f'#!/bin/sh\necho bazel {version} {bazel} "$@"\n'
            (self.served / name).write_text(text)
            own = hashlib.sha256(text.encode()).hexdigest()
            lines.append(f"{own}  https://example.invalid/{version}/{name}\n")
        for pixi, gitleaks, bazel in PLACES.values():
            name = f"bazel-{version}-{bazel}"
            text = f'#!/bin/sh\necho bazel {version} {bazel} "$@"\n'
            (self.served / name).write_text(text)
            own = hashlib.sha256(text.encode()).hexdigest()
            lines.append(f"{own}  https://example.invalid/{version}/{name}\n")
            for name, program, text in (
                (
                    f"pixi-{pixi}.tar.gz",
                    "pixi",
                    PIXI.format(
                        log=self.pixi_log,
                        broken=self.no_install,
                        tools=" ".join(tools),
                    )
                    + f"# {version} {pixi}\n",
                ),
                (
                    f"gitleaks_{version}_{gitleaks}.tar.gz",
                    "gitleaks",
                    f"#!/bin/sh\necho gitleaks {version} {gitleaks}\n",
                ),
            ):
                digest = _archive(self.served / name, program, text)
                lines.append(f"{digest}  https://example.invalid/{version}/{name}\n")
                own = hashlib.sha256(text.encode()).hexdigest()
                lines.append(f"{own}  {name}:{program}\n")
        (self.tools / "checksums.txt").write_text("".join(lines))

    def reserve(self, which: str, text: str, mode: int = 0o755) -> None:
        """Serve another program, and pin it."""
        lines = []
        for line in (self.tools / "checksums.txt").read_text().splitlines():
            digest, rest = line.split("  ")
            name = rest.rsplit("/", 1)[-1].partition(":")[0]
            if name.startswith(which):
                data = text.encode()
                if which in {"bazel", "buildifier"}:
                    (self.served / name).write_bytes(data)
                    digest = hashlib.sha256(data).hexdigest()
                elif rest.endswith(f":{which}"):
                    digest = hashlib.sha256(data).hexdigest()
                else:
                    with tarfile.open(self.served / name, "w:gz") as tar:
                        member = tarfile.TarInfo(which)
                        member.size, member.mode = len(data), mode
                        tar.addfile(member, io.BytesIO(data))
                    digest = hashlib.sha256(
                        (self.served / name).read_bytes()
                    ).hexdigest()
            lines.append(f"{digest}  {rest}\n")
        (self.tools / "checksums.txt").write_text("".join(lines))

    def system(self, name: str, machine: str) -> None:
        """Make uname answer for another machine."""
        self._program(
            "uname",
            f'#!/bin/sh\ncase "$1" in -s) echo {name} ;; -m) echo {machine} ;; esac\n',
        )

    def windows(self, machine: str) -> None:
        """Make the machine Git's bash on Windows, its processor `machine` in
        the registry: uname says x86_64 on every Windows processor, since
        Git's bash is an x64 program, emulated on arm64."""
        self.system("MINGW64_NT-10.0-26100", "x86_64")
        self._program("reg", REG.format(log=self.path / "reg.log", machine=machine))

    def run(
        self, *args: str, cwd: Path | None = None, **env: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the script from another folder, on a PATH of its own."""
        return subprocess.run(
            ["bash", *(args or (str(self.tools / "fetch.sh"),))],
            cwd=cwd or self.tools.parent.parent,
            env={
                "PATH": f"{self.path}:/usr/bin:/bin",
                "HOME": str(self.tools.parent.parent),
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def installs(self) -> list[str]:
        """The arguments of each call of pixi."""
        return self.pixi_log.read_text().splitlines() if self.pixi_log.exists() else []

    def downloads(self) -> list[str]:
        """The files curl was asked for."""
        if not self.curl_log.exists():
            return []
        return [url.rsplit("/", 1)[1] for url in self.curl_log.read_text().split()]

    def left_over(self) -> list[str]:
        """What a fetch makes and takes away again, still there."""
        return sorted(p.name for p in (self.tools / ".pixi-bin").glob(".fetch*"))

    def tree(self) -> dict[str, tuple[str, int]]:
        """What `tools/` holds: each file's content or a link's target, and when
        it was made."""
        found = {}
        for path in sorted(self.tools.rglob("*")):
            if path.is_symlink():
                found[str(path)] = (str(path.readlink()), path.lstat().st_mtime_ns)
            elif path.is_file() and "/.pixi/" not in str(path):
                found[str(path)] = (path.read_text(), path.stat().st_mtime_ns)
        return found


@pytest.fixture
def scratch(tmp_path: Path) -> Scratch:
    """A checkout the script may write in."""
    return Scratch(tmp_path)


def test_the_tools_are_fetched(scratch: Scratch) -> None:
    """pixi and gitleaks are in place, and each chosen tool runs by its name."""
    done = scratch.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert os.access(scratch.tools / ".pixi-bin" / "pixi", os.X_OK)
    for tool in LINKED:
        ran = subprocess.run(
            [scratch.tools / "bin" / tool, "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert ran.stdout == f"{tool} --version\n"
    ran = subprocess.run(
        [scratch.tools / "bin" / "gitleaks"], capture_output=True, text=True, check=True
    )
    assert ran.stdout.startswith("gitleaks 1 ")
    ran = subprocess.run(
        [scratch.tools / "bin" / "bazel", "--version"],
        cwd=scratch.tools.parent,  # no MODULE.bazel above: no rc is written
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout.startswith("bazel 1 ")
    ran = subprocess.run(
        [scratch.tools / "bin" / "buildifier", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout.startswith("buildifier 1 ")


def test_the_links_hold_no_linker(scratch: Scratch) -> None:
    """tools/bin comes first on the PATH, so it holds the chosen tools alone: no
    linker, archiver or compiler of the environment's."""
    assert scratch.run().returncode == 0
    held = {p.name for p in (scratch.tools / "bin").iterdir()}
    assert held == {*LINKED, "gitleaks", "bazel", "buildifier", "commitlint"}


def test_bazel_is_its_own_pinned_release_binary(scratch: Scratch) -> None:
    """Bazel is a program beside pixi and gitleaks, its binary pinned as it is
    served (no archive); ``tools/bin/bazel`` runs that one, never another Bazel
    on the PATH."""
    assert scratch.run().returncode == 0
    assert os.access(scratch.tools / ".pixi-bin" / "bazel", os.X_OK)
    text = (scratch.tools / "bin" / "bazel").read_text()
    assert '"$here/../.pixi-bin/bazel"' in text


def test_fetch_writes_the_bazel_wrapper(scratch: Scratch) -> None:
    """``tools/bin/bazel`` is a script that names the cache root's scripts, not
    a link."""
    assert scratch.run().returncode == 0
    wrapper = scratch.tools / "bin" / "bazel"
    assert not wrapper.is_symlink()
    assert os.access(wrapper, os.X_OK)
    text = wrapper.read_text()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "cache_root.sh" in text
    assert "bazel_cache_rc.sh" in text


def test_buildifier_is_its_own_pinned_release_binary(scratch: Scratch) -> None:
    """buildifier is served as itself too, its binary pinned, and
    ``tools/bin/buildifier`` leads to it, never to another on the PATH."""
    assert scratch.run().returncode == 0
    link = scratch.tools / "bin" / "buildifier"
    assert os.readlink(link) == "../.pixi-bin/buildifier"
    assert os.access(scratch.tools / ".pixi-bin" / "buildifier", os.X_OK)


def test_bazelversion_names_the_pinned_bazel() -> None:
    """``.bazelversion``'s one line is the version of the five Bazel binaries
    ``tools/checksums.txt`` pins, so a Bazel started some other way (bazelisk,
    an editor's plug-in) asks for the same one."""
    pinned = re.findall(
        r"/bazelbuild/bazel/releases/download/([^/\s]+)/bazel-",
        (TOOLS / "checksums.txt").read_text(),
    )
    assert len(pinned) == 5
    assert len(set(pinned)) == 1
    assert (REPO / ".bazelversion").read_text() == f"{pinned[0]}\n"


def test_commitlint_runs_by_the_environments_node(scratch: Scratch) -> None:
    """Its own script looks for node and for a variable that only an activated
    environment sets: ours calls the locked node, whatever the PATH."""
    assert scratch.run().returncode == 0
    ran = subprocess.run(
        [scratch.tools / "bin" / "commitlint", "--from", "a b"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    cli = "lib/node_modules/@commitlint/cli/cli.js --from a b\n"
    assert ran.stdout.startswith("node /")
    assert ran.stdout.endswith(cli)


def test_pixi_is_always_called_locked(scratch: Scratch) -> None:
    """Never without: pixi rewrites a lock that does not match otherwise."""
    assert scratch.run().returncode == 0
    assert scratch.run().returncode == 0
    assert scratch.installs() == ["install --locked", "install --locked"]


@pytest.mark.parametrize("which", ["pixi", "gitleaks", "bazel", "buildifier"])
def test_a_file_with_another_checksum_is_refused(scratch: Scratch, which: str) -> None:
    """The file is named, nothing of it is put in place, and nothing runs."""
    for path in scratch.served.glob(f"{which}*"):
        path.write_bytes(path.read_bytes() + b"x")
    done = scratch.run()
    assert done.returncode == 1
    assert f"is not the pinned {which}: its SHA-256 is" in done.stderr
    assert "Fix:" in done.stderr
    assert not (scratch.tools / ".pixi-bin" / which).exists()
    assert not (scratch.tools / "bin").exists()
    assert scratch.installs() == []
    assert scratch.left_over() == []


def test_a_fetch_that_stopped_half_way_starts_clean(scratch: Scratch) -> None:
    """A download cut short, and one killed before it could clean up, leave
    nothing that the next fetch takes for a tool."""
    scratch.no_network.touch()
    done = scratch.run()
    assert done.returncode == 1
    assert "pixi could not be downloaded" in done.stderr
    assert "Fix:" in done.stderr
    assert not (scratch.tools / ".pixi-bin" / "pixi").exists()
    assert scratch.left_over() == []
    (scratch.tools / ".pixi-bin" / ".fetch.killed").mkdir(parents=True)
    (scratch.tools / ".pixi-bin" / ".fetch.killed" / "pixi").write_text("half")
    scratch.no_network.unlink()
    assert scratch.run().returncode == 0
    assert scratch.left_over() == []
    assert os.access(scratch.tools / ".pixi-bin" / "pixi", os.X_OK)


def test_fetching_again_changes_nothing(scratch: Scratch) -> None:
    """What is there is not downloaded again, nor written again."""
    assert scratch.run().returncode == 0
    before, asked = scratch.tree(), scratch.downloads()
    assert len(asked) == 4
    scratch.no_network.touch()
    assert scratch.run().returncode == 0
    assert scratch.tree() == before
    assert scratch.downloads() == asked


def test_a_new_checksum_fetches_the_new_file(scratch: Scratch) -> None:
    """A version moved in checksums.txt replaces the program here."""
    assert scratch.run().returncode == 0
    scratch.serve("2")
    assert scratch.run().returncode == 0
    ran = subprocess.run(
        [scratch.tools / "bin" / "gitleaks"], capture_output=True, text=True, check=True
    )
    assert ran.stdout.startswith("gitleaks 2 ")


@pytest.mark.parametrize("which", ["pixi", "gitleaks", "bazel", "buildifier"])
def test_a_program_changed_in_place_is_fetched_again(
    scratch: Scratch, which: str
) -> None:
    """A program is what its archive held, or it is fetched again."""
    assert scratch.run().returncode == 0
    program = scratch.tools / ".pixi-bin" / which
    good = program.read_text()
    program.write_text("#!/bin/sh\necho planted\n")
    assert scratch.run().returncode == 0
    assert program.read_text() == good


def test_a_refused_install_changes_no_link(scratch: Scratch) -> None:
    """pixi refusing (a lock that left the manifest) stops the fetch, said."""
    assert scratch.run().returncode == 0
    before = scratch.tree()
    scratch.no_install.touch()
    done = scratch.run()
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert scratch.tree() == before


def test_a_tool_the_environment_lacks_is_named(scratch: Scratch) -> None:
    """No link to nothing: the tool is named, and the old links stay."""
    assert scratch.run().returncode == 0
    before = {p.name for p in (scratch.tools / "bin").iterdir()}
    scratch.serve("2", tools=tuple(t for t in IN_THE_ENVIRONMENT if t != "ninja"))
    shutil.rmtree(scratch.tools / ".pixi")
    done = scratch.run()
    assert done.returncode == 1
    assert "ninja" in done.stderr
    assert "Fix:" in done.stderr
    assert {p.name for p in (scratch.tools / "bin").iterdir()} == before


def test_a_link_no_longer_chosen_goes(scratch: Scratch) -> None:
    """What was put in tools/bin by anything else does not stay first on PATH."""
    assert scratch.run().returncode == 0
    (scratch.tools / "bin" / "ld").symlink_to("/usr/bin/true")
    assert scratch.run().returncode == 0
    assert not (scratch.tools / "bin" / "ld").is_symlink()
    assert scratch.left_over() == []


@pytest.mark.parametrize(("system", "machine"), list(PLACES))
def test_each_place_takes_its_own_files(
    scratch: Scratch, system: str, machine: str
) -> None:
    """The archives of the machine's system and processor, and no other's."""
    scratch.system(system, machine)
    assert scratch.run().returncode == 0
    pixi, gitleaks, bazel = PLACES[system, machine]
    assert scratch.downloads() == [
        f"pixi-{pixi}.tar.gz",
        f"gitleaks_1_{gitleaks}.tar.gz",
        f"bazel-1-{bazel}",
        BUILDIFIER[system, machine],
    ]


@pytest.mark.parametrize("machine", list(WINDOWS))
def test_windows_takes_its_processors_bazel_alone(
    scratch: Scratch, machine: str
) -> None:
    """The registry's processor, not uname's (x86_64 on arm64 too), names the
    binary; pixi, gitleaks and buildifier are not asked for, and said so; the
    binary is in place as bazel.exe, copied into bin/."""
    scratch.windows(machine)
    done = scratch.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert scratch.downloads() == [f"bazel-1-{WINDOWS[machine]}.exe"]
    assert "PROCESSOR_ARCHITECTURE" in (scratch.path / "reg.log").read_text()
    assert scratch.installs() == []
    assert "not fetched on Windows" in done.stdout
    assert f"Bazel: https://example.invalid/1/bazel-1-{WINDOWS[machine]}.exe" in (
        done.stdout
    )
    program = scratch.tools / ".pixi-bin" / "bazel.exe"
    copied = scratch.tools / "bin" / "bazel.exe"
    assert os.access(program, os.X_OK)
    assert not copied.is_symlink()
    assert copied.read_bytes() == program.read_bytes()
    assert sorted(p.name for p in (scratch.tools / "bin").iterdir()) == ["bazel.exe"]
    assert scratch.left_over() == []


def test_windows_fetching_again_changes_nothing(scratch: Scratch) -> None:
    """What is in place is kept, as elsewhere."""
    scratch.windows("ARM64")
    assert scratch.run().returncode == 0
    before = scratch.tree()
    done = scratch.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert scratch.downloads() == ["bazel-1-windows-arm64.exe"]
    assert scratch.tree() == before


@pytest.mark.parametrize("machine", ["x86", "IA64", ""])
def test_another_windows_processor_is_refused(scratch: Scratch, machine: str) -> None:
    """No Bazel is pinned for it: said, with nothing fetched."""
    scratch.windows(machine)
    done = scratch.run()
    assert done.returncode == 1
    assert "No tools are locked" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.downloads() == []


@pytest.mark.parametrize(
    ("system", "machine"),
    [("Darwin", "x86_64"), ("Linux", "riscv64"), ("MINGW64_NT-10.0", "x86_64")],
)
def test_another_machine_is_refused(
    scratch: Scratch, system: str, machine: str
) -> None:
    """No tools are locked for it: said, with nothing fetched."""
    scratch.system(system, machine)
    done = scratch.run()
    assert done.returncode == 1
    assert f"{system} {machine}" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.downloads() == []


def test_a_place_with_no_checksum_is_refused(scratch: Scratch) -> None:
    """A file that checksums.txt does not name is never downloaded."""
    text = (scratch.tools / "checksums.txt").read_text().splitlines(keepends=True)
    kept = [line for line in text if "gitleaks" not in line]
    (scratch.tools / "checksums.txt").write_text("".join(kept))
    done = scratch.run()
    assert done.returncode == 1
    assert "gitleaks" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.downloads() == []


def test_a_folder_with_a_space_in_its_name_works(tmp_path: Path) -> None:
    """A checkout may lie anywhere."""
    scratch = Scratch(tmp_path / "a folder")
    done = scratch.run()
    assert done.returncode == 0, done.stdout + done.stderr
    test_commitlint_runs_by_the_environments_node(scratch)


def test_cdpath_does_not_lead_to_another_checkout(tmp_path: Path) -> None:
    """`bash tools/fetch.sh` is this checkout's, whatever CDPATH says."""
    here, other = Scratch(tmp_path / "here"), Scratch(tmp_path / "other")
    done = here.run(
        "tools/fetch.sh",
        cwd=here.tools.parent,
        CDPATH=str(other.tools.parent),
    )
    assert done.returncode == 0, done.stderr
    assert (here.tools / "bin").is_dir()
    assert not (other.tools / "bin").exists()


def test_cdpath_does_not_break_commitlint(scratch: Scratch) -> None:
    """Called by a relative path, as a hook may, with CDPATH set."""
    assert scratch.run().returncode == 0
    (scratch.tools.parent / "else" / "tools" / "bin").mkdir(parents=True)
    ran = subprocess.run(
        ["tools/bin/commitlint", "--version"],
        cwd=scratch.tools.parent,
        env={"PATH": "/usr/bin:/bin", "CDPATH": str(scratch.tools.parent / "else")},
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout.endswith("cli.js --version\n")
    assert "/else/" not in ran.stdout


@pytest.mark.parametrize("link", [".pixi-bin", ".pixi", ".pixi/envs"])
def test_a_folder_that_is_a_link_is_refused(
    scratch: Scratch, tmp_path: Path, link: str
) -> None:
    """Nothing is written through a link: the folder it leads to is not ours."""
    outside = tmp_path / "outside"
    outside.mkdir()
    for name in ("pixi", "gitleaks"):
        (outside / name).write_text("mine")
    (scratch.tools / link).parent.mkdir(exist_ok=True)
    (scratch.tools / link).symlink_to(outside)
    done = scratch.run()
    assert done.returncode == 1
    assert link in done.stderr
    assert "Fix:" in done.stderr
    assert {p.name: p.read_text() for p in outside.iterdir()} == {
        "pixi": "mine",
        "gitleaks": "mine",
    }
    assert scratch.downloads() == []


def test_a_bin_that_is_a_link_is_replaced(scratch: Scratch, tmp_path: Path) -> None:
    """A folder elsewhere with the same links runs other programs: the link
    goes, and what it leads to is left as it is."""
    assert scratch.run().returncode == 0
    outside = tmp_path / "outside"
    shutil.copytree(scratch.tools / "bin", outside, symlinks=True)
    shutil.rmtree(scratch.tools / "bin")
    (scratch.tools / "bin").symlink_to(outside)
    before = sorted(p.name for p in outside.iterdir())
    assert scratch.run().returncode == 0
    assert not (scratch.tools / "bin").is_symlink()
    assert (scratch.tools / "bin" / "cmake").exists()
    assert sorted(p.name for p in outside.iterdir()) == before


def test_pixis_settings_are_not_read(scratch: Scratch) -> None:
    """The user's may move the environment elsewhere."""
    assert scratch.run().returncode == 0
    env = scratch.pixi_log.with_name("pixi.log.env").read_text()
    assert env.splitlines()[0] == "PIXI_NO_CONFIG=true"


def test_settings_in_the_environments_folder_are_refused(scratch: Scratch) -> None:
    """pixi reads that file whatever it is told, and git does not show it."""
    (scratch.tools / ".pixi").mkdir()
    (scratch.tools / ".pixi" / "config.toml").write_text("")
    done = scratch.run()
    assert done.returncode == 1
    assert ".pixi/config.toml" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.installs() == []


def test_a_download_is_tried_again(scratch: Scratch) -> None:
    """GitHub answered one with 618 (run 46689610139), which curl does not think worth
    another try, unless told that every failure is."""
    scratch.run()
    for line in scratch.curl_log.with_name("curl.log.args").read_text().splitlines():
        assert "--retry 4 --retry-all-errors" in line


def test_curl_reads_no_settings_and_fails_on_an_error_page(scratch: Scratch) -> None:
    """A .curlrc may name other files to write. Its refusal must come first. An
    error page is no archive, a moved one is followed, over https alone, and a
    stalled connection ends."""
    assert scratch.run().returncode == 0
    for line in scratch.curl_log.with_name("curl.log.args").read_text().splitlines():
        args = line.split()
        assert args[0] == "-q"
        assert {"--fail", "--location"} <= set(args)
        assert args[args.index("--proto") + 1] == "=https"
        assert args[args.index("--connect-timeout") + 1] == "30"
        assert args[args.index("--speed-limit") + 1] == "1000"
        assert args[args.index("--speed-time") + 1] == "60"


def test_two_fetches_at_once_do_not_meet(scratch: Scratch) -> None:
    """The second says that one is running, and touches nothing of it."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(f"{os.getpid()}\n")
    (scratch.tools / ".pixi-bin" / ".fetch.live").mkdir(parents=True)
    done = scratch.run()
    assert done.returncode == 1
    assert str(os.getpid()) in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.left_over() == [".fetch-lock", ".fetch.live"]
    assert scratch.downloads() == []


@pytest.mark.parametrize("pid", ["dead", None])
def test_the_lock_of_a_killed_fetch_is_taken(scratch: Scratch, pid: str | None) -> None:
    """Its process is gone, or it was killed before it wrote who it was."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    lock.mkdir(parents=True)
    if pid:
        gone = subprocess.Popen(["true"])
        gone.wait()
        (lock / "pid").write_text(f"{gone.pid}\n")
    assert scratch.run().returncode == 0
    assert scratch.left_over() == []


@pytest.mark.parametrize(
    "lost", ["bin/node", "lib/node_modules/@commitlint/cli/cli.js"]
)
def test_commitlints_parts_are_looked_for(scratch: Scratch, lost: str) -> None:
    """Its script in tools/bin is no link, so what it calls is checked too."""
    assert scratch.run().returncode == 0
    (scratch.tools / ".pixi" / "envs" / "default" / lost).unlink()
    pixi = scratch.tools / ".pixi-bin" / "pixi"
    scratch.reserve("pixi", "#!/bin/sh\nexit 0\n")
    done = scratch.run()
    assert pixi.read_text() == "#!/bin/sh\nexit 0\n"
    assert done.returncode == 1
    assert lost.rsplit("/", 1)[1] in done.stderr
    assert "Fix:" in done.stderr


@pytest.mark.parametrize(
    "path",
    [
        ".pixi-bin/pixi",
        ".pixi-bin/gitleaks",
        ".pixi-bin/bazel",
        ".pixi-bin/buildifier",
    ],
)
def test_a_program_that_cannot_run_is_made_again(scratch: Scratch, path: str) -> None:
    """Its bytes are right and its mode is not."""
    assert scratch.run().returncode == 0
    (scratch.tools / path).chmod(0o644)
    done = scratch.run()
    assert done.returncode == 0, done.stderr
    assert os.access(scratch.tools / path, os.X_OK)


def test_an_archive_whose_program_has_no_mode_still_runs(scratch: Scratch) -> None:
    """The program is executable whatever the archive says."""
    scratch.reserve("gitleaks", "#!/bin/sh\necho gitleaks\n", mode=0o600)
    assert scratch.run().returncode == 0
    assert os.access(scratch.tools / ".pixi-bin" / "gitleaks", os.X_OK)


@pytest.mark.parametrize("which", ["pixi", "gitleaks"])
def test_an_archive_with_another_program_is_refused(
    scratch: Scratch, which: str
) -> None:
    """The archive is the pinned one, and the program in it is not."""
    path = scratch.tools / "checksums.txt"
    text = re.sub(
        rf"(?m)^[0-9a-f]{{64}}(  \S+:{which})$", "0" * 64 + r"\1", path.read_text()
    )
    path.write_text(text)
    done = scratch.run()
    assert done.returncode == 1
    assert which in done.stderr
    assert "0" * 64 in done.stderr
    assert "Fix:" in done.stderr
    assert not (scratch.tools / ".pixi-bin" / which).exists()


def test_a_note_beside_a_program_proves_nothing(scratch: Scratch) -> None:
    """A planted program is fetched again, whatever else was planted with it."""
    assert scratch.run().returncode == 0
    program = scratch.tools / ".pixi-bin" / "gitleaks"
    good = program.read_text()
    program.write_text("#!/bin/sh\necho planted\n")
    own = hashlib.sha256(program.read_bytes()).hexdigest()
    program.with_name("gitleaks.sha256").write_text(f"{own} {own}\n")
    assert scratch.run().returncode == 0
    assert program.read_text() == good


def test_the_programs_folder_holds_the_programs_alone(scratch: Scratch) -> None:
    """No note is left beside them."""
    assert scratch.run().returncode == 0
    held = sorted(p.name for p in (scratch.tools / ".pixi-bin").iterdir())
    assert held == ["bazel", "buildifier", "gitleaks", "pixi"]


def test_deep_installs_the_environment_afresh(scratch: Scratch) -> None:
    """What the environment holds is put aside, and pixi is given an empty cache:
    on Linux an installed file may share its bytes with the cache's."""
    assert scratch.run().returncode == 0
    (scratch.tools / ".pixi" / "envs" / "default" / "planted").write_text("")
    log = scratch.pixi_log.with_name("pixi.log.env")
    log.write_text("")
    fetch = str(scratch.tools / "fetch.sh")
    done = scratch.run(fetch, "deep", PIXI_CACHE_DIR="/nowhere/mine")
    assert done.returncode == 0, done.stderr
    assert not (scratch.tools / ".pixi" / "envs" / "default" / "planted").exists()
    assert (scratch.tools / "bin" / "cmake").exists()
    cache = log.read_text().splitlines()[1]
    assert cache.startswith(
        f"PIXI_CACHE_DIR={scratch.tools.resolve()}/.pixi-bin/.fetch."
    )
    assert scratch.left_over() == []


def test_deep_that_fails_keeps_what_was_there(scratch: Scratch) -> None:
    """Without a network, the environment is not taken away."""
    assert scratch.run().returncode == 0
    scratch.no_install.touch()
    done = scratch.run(str(scratch.tools / "fetch.sh"), "deep")
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert (scratch.tools / ".pixi" / "envs" / "default" / "bin" / "cmake").exists()
    assert scratch.left_over() == []


@pytest.mark.parametrize("how", ["INT", "TERM", "HUP", "KILL"])
def test_deep_that_is_stopped_keeps_what_was_there(scratch: Scratch, how: str) -> None:
    """Ctrl-C, a closed terminal or a kill while pixi downloads: the old
    environment is back, at the latest with the next fetch, network or not."""
    assert scratch.run().returncode == 0
    scratch.reserve("pixi", f'#!/bin/sh\nkill -{how} "$PPID"\nsleep 1\nexit 1\n')
    done = scratch.run(str(scratch.tools / "fetch.sh"), "deep")
    # A signal ends it with its own code, and is not waited past.
    ends = {"INT": 130, "TERM": 143, "HUP": 129, "KILL": -9}
    assert done.returncode == ends[how]
    cmake = scratch.tools / ".pixi" / "envs" / "default" / "bin" / "cmake"
    if how == "KILL":
        assert not cmake.exists()
        scratch.reserve("pixi", "#!/bin/sh\nexit 1\n")
        scratch.run()
    assert cmake.exists()
    assert scratch.left_over() == []


def test_deep_whose_install_lacks_a_tool_keeps_what_was_there(
    scratch: Scratch,
) -> None:
    """What pixi installed is not what it should be: the old one stays."""
    assert scratch.run().returncode == 0
    scratch.reserve("pixi", "#!/bin/sh\nmkdir -p .pixi/envs/default/bin\n")
    done = scratch.run(str(scratch.tools / "fetch.sh"), "deep")
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert (scratch.tools / ".pixi" / "envs" / "default" / "bin" / "cmake").exists()
    assert scratch.left_over() == []


def test_pixis_variables_are_not_inherited(scratch: Scratch) -> None:
    """Only where its cache is: the others change what it installs, or stop it."""
    done = scratch.run(
        PIXI_CONFIG_FILE="/x",
        PIXI_OVERRIDE_PLATFORM="linux-64",
        CONDA_OVERRIDE_OSX="1",
        PIXI_CACHE_DIR="/cache",
        RATTLER_CACHE_DIR="/rattler",
    )
    assert done.returncode == 0, done.stderr
    held = scratch.pixi_log.with_name("pixi.log.vars").read_text().split()
    assert sorted(v for v in held if re.match("PIXI|CONDA|RATTLER", v)) == [
        "PIXI_CACHE_DIR=/cache",
        "PIXI_NO_CONFIG=true",
        "RATTLER_CACHE_DIR=/rattler",
    ]


def test_fetch_caches_packages_under_the_root(scratch: Scratch, tmp_path: Path) -> None:
    """pixi's downloads go to ``<root>/pixi``, both variables naming it."""
    root = tmp_path / "root"
    done = scratch.run(SQ_CACHE=str(root))
    assert done.returncode == 0, done.stderr
    held = scratch.pixi_log.with_name("pixi.log.vars").read_text().split()
    assert f"PIXI_CACHE_DIR={root}/pixi" in held
    assert f"RATTLER_CACHE_DIR={root}/pixi" in held
    assert (root / "pixi").is_dir()


def test_a_relative_cache_root_is_refused(scratch: Scratch) -> None:
    """The root is always ``tools/cache_root.sh``'s, which refuses a
    ``SQ_CACHE`` that is no whole path: nothing is installed, and no folder
    is made where the fetch was started."""
    done = scratch.run(SQ_CACHE="relative")
    assert done.returncode != 0
    assert "SQ_CACHE must be a whole path" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.installs() == []
    assert not (scratch.tools.parent.parent / "relative").exists()


def _dead() -> int:
    """The number of a process that has ended."""
    gone = subprocess.Popen(["true"])
    gone.wait()
    return gone.pid


def test_a_dead_lock_is_taken_by_one(scratch: Scratch) -> None:
    """While one takes it, another refuses, and touches nothing."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(f"{_dead()}\n")
    (scratch.tools / ".pixi-bin" / ".fetch-take").mkdir(parents=True)
    done = scratch.run()
    assert done.returncode == 1
    assert ".fetch-take" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.left_over() == [".fetch-lock", ".fetch-take"]
    assert scratch.downloads() == []


def test_a_lock_of_another_fetch_is_left(scratch: Scratch) -> None:
    """A fetch that lost its lock takes away no other's."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    scratch.reserve("pixi", f'#!/bin/sh\necho 1 > "{lock}/pid"\nexit 1\n')
    assert scratch.run().returncode == 1
    assert (lock / "pid").read_text() == "1\n"


def test_a_lock_that_is_a_file_is_named(scratch: Scratch) -> None:
    """Not a bare message of rmdir's."""
    (scratch.tools / ".pixi-bin").mkdir()
    (scratch.tools / ".pixi-bin" / ".fetch-lock").write_text("")
    done = scratch.run()
    assert done.returncode == 1
    assert ".fetch-lock" in done.stderr
    assert "Fix:" in done.stderr


def test_the_pixi_of_a_killed_fetch_is_waited_for(scratch: Scratch) -> None:
    """The fetch is gone and its pixi still writes: the next one refuses."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(f"{_dead()}\n")
    (lock / "pixi").write_text(f"{os.getpid()}\n")
    done = scratch.run()
    assert done.returncode == 1
    assert f"process {os.getpid()}" in done.stderr
    assert "Fix:" in done.stderr
    (lock / "pixi").write_text(f"{_dead()}\n")
    assert scratch.run().returncode == 0
    assert scratch.left_over() == []


def test_the_lock_names_pixis_process(scratch: Scratch) -> None:
    """So that the next fetch can ask whether it lives."""
    lock = scratch.tools / ".pixi-bin" / ".fetch-lock"
    said = scratch.tools.parent / "said"
    scratch.reserve(
        "pixi",
        f'#!/bin/sh\nsleep 1\necho "$$ $(cat "{lock}/pixi")" > "{said}"\nexit 1\n',
    )
    assert scratch.run().returncode == 1
    own, named = said.read_text().split()
    assert own == named


def test_a_stopped_fetch_stops_its_pixi(scratch: Scratch) -> None:
    """Ctrl-C's signal may reach the script alone."""
    said = scratch.tools.parent / "said"
    scratch.reserve(
        "pixi",
        f'#!/bin/sh\nkill -TERM "$PPID"\nsleep 3\necho lived > "{said}"\n',
    )
    done = scratch.run()
    assert done.returncode == 143
    time.sleep(4)
    assert not said.exists()


def test_a_fetch_stopped_just_before_pixi_starts_cleans_up(scratch: Scratch) -> None:
    """A signal between the script's note that pixi starts and its start."""
    said = scratch.tools.parent / "said"
    scratch.reserve("pixi", f'#!/bin/sh\necho started > "{said}"\n')
    # bash sources BASH_ENV first; its DEBUG trap runs before each command,
    # and signals the script once, as it is about to start pixi.
    hook = scratch.tools.parent / "hook.sh"
    hook.write_text(
        'trap \'[ "${starting:-}" = yes ] && [ -z "${sent:-}" ] && '
        "sent=yes && kill -TERM $$' DEBUG\n"
    )
    done = scratch.run(BASH_ENV=str(hook))
    assert done.returncode == 143, done.stderr
    assert not said.exists()
    assert scratch.left_over() == []


def test_two_environments_put_aside_are_not_chosen_between(scratch: Scratch) -> None:
    """Which one is whole is not the script's to say."""
    for name in (".fetch.a", ".fetch.b"):
        (scratch.tools / ".pixi-bin" / name / "environment").mkdir(parents=True)
    done = scratch.run()
    assert done.returncode == 1
    assert ".fetch.a" in done.stderr
    assert ".fetch.b" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.left_over() == [".fetch.a", ".fetch.b"]


def test_a_leftover_that_cannot_be_written_goes(scratch: Scratch) -> None:
    """A package's folder may be read-only."""
    left = scratch.tools / ".pixi-bin" / ".fetch.x" / "environment2" / "folder"
    left.mkdir(parents=True)
    (left / "file").write_text("")
    left.chmod(0o555)
    done = scratch.run()
    assert done.returncode == 0, done.stderr
    assert scratch.left_over() == []


def _placed(scratch: Scratch) -> os.stat_result:
    return (scratch.tools / "bin").stat()


def test_fetch_leaves_an_identical_bin_alone(scratch: Scratch) -> None:
    """Its folder is not moved: in the Linux machine it is the Mac's, shared."""
    assert scratch.run().returncode == 0
    before = _placed(scratch)
    time.sleep(0.05)
    assert scratch.run().returncode == 0
    after = _placed(scratch)
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    (scratch.tools / "bin" / "bazel").chmod(0o700)
    assert scratch.run().returncode == 0
    assert (scratch.tools / "bin" / "bazel").stat().st_mode & 0o777 == 0o755
    assert _placed(scratch).st_ino != before.st_ino


def test_fetch_works_inside_pixi_bin(scratch: Scratch) -> None:
    """The work folder and the lock are in the programs' folder, a volume of the
    Linux machine, and never in the shared tools/."""
    seen = scratch.tools.parent / "seen"
    scratch.reserve(
        "pixi",
        f'#!/bin/sh\ncd "$(dirname "$0")/.."\nls -a . > "{seen}"\n'
        f'echo -- >> "{seen}"\nls -a .pixi-bin >> "{seen}"\nexit 1\n',
    )
    assert scratch.run().returncode == 1
    top, inside = seen.read_text().split("\n--\n")
    assert ".fetch" not in top
    assert ".fetch-lock" in inside
    assert not any(p.name.startswith(".fetch") for p in scratch.tools.iterdir())


STAT = """#!/bin/sh
case "$1 $2" in
    "-c %d") {gnu} ;;
    "-f %d") case "$3" in *.pixi-bin*) echo 2 ;; *) echo 1 ;; esac; exit 0 ;;
esac
exec /usr/bin/stat "$@"
"""
"""A stat that puts .pixi-bin on another device than the rest, as GNU's
(`-c %d`) or BSD's (`-f %d` alone, `-c` refused)."""


@pytest.mark.parametrize("flavour", ["gnu", "bsd"])
def test_a_bin_that_differs_is_not_moved_across_devices(
    scratch: Scratch, flavour: str
) -> None:
    """In the machine the shared tools/bin is the Mac's: it is not copied over."""
    assert scratch.run().returncode == 0
    bin_ = scratch.tools / "bin" / "bazel"
    bin_.chmod(0o700)
    before = (scratch.tools / "bin").stat().st_ino
    gnu = (
        'case "$3" in *.pixi-bin*) echo 2 ;; *) echo 1 ;; esac; exit 0'
        if flavour == "gnu"
        else "exit 1"
    )
    scratch._program("stat", STAT.format(gnu=gnu))
    done = scratch.run()
    assert done.returncode == 1
    assert "tools/bin" in done.stderr
    assert "Fix:" in done.stderr
    assert "on the Mac" in done.stderr
    assert (scratch.tools / "bin").stat().st_ino == before
    assert bin_.stat().st_mode & 0o777 == 0o700
    assert scratch.left_over() == []


def test_deep_is_refused_on_a_mounted_environment(scratch: Scratch) -> None:
    """Its 1.8 GB would be moved out of the machine's volume, into the share."""
    assert scratch.run().returncode == 0
    scratch._program("mountpoint", '#!/bin/sh\n[ "$2" = "$MOUNTED" ]\n')
    asked = scratch.installs()
    done = scratch.run(
        str(scratch.tools / "fetch.sh"), "deep", MOUNTED=str(scratch.tools / ".pixi")
    )
    assert done.returncode == 1
    assert "tools/.pixi" in done.stderr
    assert "Fix:" in done.stderr
    assert "volume" in done.stderr
    assert scratch.installs() == asked
    assert (scratch.tools / ".pixi" / "envs" / "default" / "bin" / "cmake").exists()
    assert scratch.left_over() == []


def test_another_word_is_refused(scratch: Scratch) -> None:
    """Nothing, or deep."""
    done = scratch.run(str(scratch.tools / "fetch.sh"), "sweep")
    assert done.returncode == 1
    assert "sweep" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.downloads() == []


def test_a_folder_where_a_program_goes_is_refused(scratch: Scratch) -> None:
    """Moving a file onto a folder puts it inside, and says nothing."""
    (scratch.tools / ".pixi-bin" / "gitleaks").mkdir(parents=True)
    done = scratch.run()
    assert done.returncode == 1
    assert ".pixi-bin/gitleaks" in done.stderr
    assert "Fix:" in done.stderr
    assert list((scratch.tools / ".pixi-bin" / "gitleaks").iterdir()) == []


def test_a_hidden_file_in_bin_goes_too(scratch: Scratch) -> None:
    """tools/bin holds what the script puts there and nothing else."""
    assert scratch.run().returncode == 0
    (scratch.tools / "bin" / ".x").write_text("")
    assert scratch.run().returncode == 0
    assert not (scratch.tools / "bin" / ".x").exists()


def test_a_last_line_without_its_end_is_read(scratch: Scratch) -> None:
    """An editor may leave it off."""
    path = scratch.tools / "checksums.txt"
    lines = path.read_text().splitlines()
    lines.sort(key=lambda line: "gitleaks" in line)
    for pixi, gitleaks, _ in PLACES.values():
        path.write_text("\n".join(sorted(lines, key=lambda x: gitleaks in x)))
        system, machine = next(k for k, v in PLACES.items() if v[0] == pixi)
        scratch.system(system, machine)
        assert scratch.run().returncode == 0, gitleaks


def test_windows_line_ends_are_named(scratch: Scratch) -> None:
    """Not "no line for this machine", which is not what is wrong."""
    path = scratch.tools / "checksums.txt"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    done = scratch.run()
    assert done.returncode == 1
    assert "line ends" in done.stderr
    assert "Fix:" in done.stderr


def test_two_lines_for_one_file_are_refused(scratch: Scratch) -> None:
    """Which of the two is meant is not the script's to choose."""
    path = scratch.tools / "checksums.txt"
    text = path.read_text()
    path.write_text(text + text.replace("/1/", "/old/"))
    done = scratch.run()
    assert done.returncode == 1
    assert "two lines" in done.stderr
    assert "Fix:" in done.stderr
    assert scratch.downloads() == []


def test_a_link_among_the_leftovers_is_not_followed(
    scratch: Scratch, tmp_path: Path
) -> None:
    """What a link leads to is never removed."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_text("mine")
    (scratch.tools / ".pixi-bin").mkdir(exist_ok=True)
    (scratch.tools / ".pixi-bin" / ".fetch.link").symlink_to(outside)
    assert scratch.run().returncode == 0
    assert (outside / "file").read_text() == "mine"


def test_a_folder_that_is_not_the_tools_is_refused(scratch: Scratch) -> None:
    """Without the manifest beside it, the script removes and writes nothing."""
    (scratch.tools / "pixi.toml").unlink()
    (scratch.tools / ".pixi-bin" / ".fetch.mine").mkdir(parents=True)
    done = scratch.run()
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert (scratch.tools / ".pixi-bin" / ".fetch.mine").is_dir()


def test_the_real_checksums_cover_each_place() -> None:
    """Two archives a place, over https, and the program in each, and Bazel's
    and buildifier's release binaries, each with a whole SHA-256."""
    lines = (TOOLS / "checksums.txt").read_text().splitlines()
    assert len(lines) == 6 * len(PLACES) + len(WINDOWS)
    where = (
        r"(https://github\.com/\S+\.tar\.gz|\S+\.tar\.gz:(pixi|gitleaks)"
        r"|https://github\.com/bazelbuild/bazel/releases/download/9\.3\.3/"
        r"bazel-9\.3\.3-(darwin-arm64|linux-x86_64|linux-arm64"
        r"|windows-x86_64\.exe|windows-arm64\.exe)"
        r"|https://github\.com/bazel-contrib/buildtools/releases/download/v10\.2\.0/"
        r"buildifier-(darwin-arm64|linux-amd64|linux-arm64))"
    )
    for line in lines:
        assert re.fullmatch(rf"[0-9a-f]{{64}}  {where}", line)
    for buildifier in BUILDIFIER.values():
        assert sum(line.endswith(f"/v10.2.0/{buildifier}") for line in lines) == 1
    for bazel in WINDOWS.values():
        assert sum(line.endswith(f"/bazel-9.3.3-{bazel}.exe") for line in lines) == 1
    for pixi, gitleaks, bazel in PLACES.values():
        assert sum(line.endswith(f"/bazel-9.3.3-{bazel}") for line in lines) == 1
        assert sum(f"/v0.85.0/pixi-{pixi}." in line for line in lines) == 1
        assert (
            sum(f"/v8.30.1/gitleaks_8.30.1_{gitleaks}." in line for line in lines) == 1
        )


def test_the_real_manifest_names_exact_versions() -> None:
    """Every tool is at one version, on each place, from conda-forge alone; what
    starts everything else (just, uv) and a libc++ for Linux are not in it."""
    manifest = tomllib.loads((TOOLS / "pixi.toml").read_text())
    assert manifest["workspace"]["channels"] == ["conda-forge"]
    assert manifest["workspace"]["platforms"] == [
        "osx-arm64",
        "linux-64",
        "linux-aarch64",
    ]
    targets = manifest["target"]
    tables = [manifest["dependencies"], *(t["dependencies"] for t in targets.values())]
    for table in tables:
        for name, version in table.items():
            if name != "clang-no-conda-cfg":
                assert re.fullmatch(r"==\d+(\.\d+)+", version), name
        assert not {"just", "uv", "python"} & set(table)
    for place in ("linux-64", "linux-aarch64"):
        assert not {"libcxx", "libcxx-devel"} & set(targets[place]["dependencies"])


@pytest.mark.parametrize("place", ["osx-arm64", "linux-64", "linux-aarch64"])
def test_the_real_lock_holds_each_tool_with_its_checksum(place: str) -> None:
    """Every package the lock names has a SHA-256, and each tool is there."""
    lock = (TOOLS / "pixi.lock").read_text()
    packages = re.split(r"(?m)^- conda: ", lock.partition("\npackages:\n")[2])[1:]
    assert packages
    digest = re.compile(r"(?m)^  sha256: [0-9a-f]{64}$")
    assert [p.split("\n", 1)[0] for p in packages if not digest.search(p)] == []
    for tool in (
        "cmake-4.5.1",
        "ninja-1.13.2",
        "ccache-4.14.3",
        "actionlint-1.7.12",
        "zizmor-1.33.1",
        "clang-23.1.6",
        "clang-tools-23.1.6",
        "llvm-tools-23.1.6",
        "lld-23.1.6",
        "include-what-you-use-0.27",
    ):
        assert f"/{place}/{tool}-" in lock
    assert "/noarch/commitlint-21.3.0-" in lock


def test_this_machines_place_is_known() -> None:
    """The tests run on a place the tools are locked for."""
    assert (platform.system(), platform.machine()) in PLACES
