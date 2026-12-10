"""The proof of the tools (``validation/_tools.py``, ADR 0084): what is installed
is what the lock names, file by file.

Each test runs on an environment made here, as pixi records one.
"""

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from validation import _tools

REPO = Path(__file__).resolve().parents[2]
CHANNEL = "https://conda.anaconda.org/conda-forge"
PLACE = "osx-arm64"
BUILD = "27B52"
"""The Xcode build a made checkout accepts, and its Xcode has."""


def xcode(folder: Path, build: str) -> Path:
    """An Xcode of one build, as Apple lays it out: its developer folder."""
    contents = folder / f"Xcode-{build}.app" / "Contents"
    (contents / "Developer").mkdir(parents=True)
    with (contents / "version.plist").open("wb") as handle:
        plistlib.dump({"ProductBuildVersion": build, "CFBundleVersion": "1"}, handle)
    return contents / "Developer"


def sha(data: bytes | str) -> str:
    """The SHA-256 of some bytes."""
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


class Made:
    """A checkout whose tools hold, for a test to spoil."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.tools = root / "tools"
        self.env = self.tools / ".pixi" / "envs" / "default"
        self.meta = self.env / "conda-meta"
        self.meta.mkdir(parents=True)
        (self.env / "CACHEDIR.TAG").write_text("pixi's")
        (self.meta / "history").write_text("pixi's")
        (self.meta / "pixi_env_prefix").write_text(str(self.meta.resolve()))
        self.locked: dict[str, list[tuple[str, str]]] = {PLACE: []}
        for tool in _tools.LINKED:
            self.package(tool, files={f"bin/{tool}": f"program {tool}\n"})
        self.package(
            "commitlint",
            subdir="noarch",
            files={
                "bin/node": "program node\n",
                "lib/node_modules/@commitlint/cli/cli.js": "cli\n",
            },
        )
        self.package(
            "llvm",
            files={"bin/clang-23": "clang\n", "lib/a/b.txt": "data\n"},
            links={"bin/clang": "clang-23", "lib/share": "a"},
        )
        (self.tools / "links.txt").write_text(
            f"{PLACE} lib/share a\nlinux-64 bin/other there\n"
        )
        (self.tools / ".pixi-bin").mkdir()
        programs = []
        for name in ("pixi", "gitleaks", "bazel", "buildifier"):
            self.program(self.tools / ".pixi-bin" / name, f"program {name}\n")
        for where, other in _tools.ARCHIVES.items():
            programs += [
                f"{sha('archive')}  https://example.invalid/{other[0]}\n",
                f"{sha('program pixi\n')}  {other[0]}:pixi\n",
                f"{sha('archive')}  https://example.invalid/gitleaks_1_{other[1]}\n",
                f"{sha('program gitleaks\n')}  gitleaks_1_{other[1]}:gitleaks\n",
                f"{sha('program bazel\n')}  https://example.invalid/"
                f"bazel-1-{_tools.BAZEL[where]}\n",
                f"{sha('program buildifier\n')}  https://example.invalid/v1/"
                f"buildifier-{_tools.BUILDIFIER[where]}\n",
            ]
        (self.tools / "checksums.txt").write_text("".join(programs))
        self.program(self.tools / "commitlint", "#!/bin/sh\n")
        self.expect([BUILD])
        (self.tools / "bin").mkdir()
        for tool in _tools.LINKED:
            self.link(tool, f"../.pixi/envs/default/bin/{tool}")
        self.link("gitleaks", "../.pixi-bin/gitleaks")
        self.program(
            self.tools / "bin" / "bazel",
            '#!/bin/sh\nsh "$d/../bazel_cache_rc.sh"\nexec "$d/../.pixi-bin/bazel"\n',
        )
        self.link("buildifier", "../.pixi-bin/buildifier")
        self.link("commitlint", "../commitlint")
        self.lock()

    def expect(self, builds: list[str]) -> None:
        """Write the Xcode builds tools/expected.toml accepts."""
        listed = ", ".join(f'"{b}"' for b in builds)
        runner = "/Applications/X.app/Contents/Developer"
        (self.tools / "expected.toml").write_text(
            f'[xcode]\nbuilds = [{listed}]\nrunner = "{runner}"\n'
        )

    def program(self, path: Path, text: str) -> None:
        """Write a program."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def link(self, name: str, target: str) -> None:
        """Link a name of tools/bin."""
        path = self.tools / "bin" / name
        path.unlink(missing_ok=True)
        path.symlink_to(target)

    def package(
        self,
        name: str,
        *,
        files: dict[str, str],
        links: dict[str, str] | None = None,
        subdir: str = PLACE,
        build: str = "h1_0",
        rewritten: tuple[str, ...] = (),
    ) -> None:
        """Install a package and lock it."""
        paths = []
        for path, text in files.items():
            self.program(self.env / path, text)
            entry = {"_path": path, "path_type": "hardlink", "sha256": sha(text)}
            if path in rewritten:
                entry |= {"sha256": sha("placeholder"), "sha256_in_prefix": sha(text)}
            paths.append(entry)
        for path, target in (links or {}).items():
            (self.env / path).parent.mkdir(parents=True, exist_ok=True)
            (self.env / path).symlink_to(target)
            held = files.get(str(Path(path).parent / target), "")
            paths.append({"_path": path, "path_type": "softlink", "sha256": sha(held)})
        url = f"{CHANNEL}/{subdir}/{name}-1.0-{build}.conda"
        record = {
            "name": name,
            "version": "1.0",
            "build": build,
            "sha256": sha(url),
            "url": url,
            "paths_data": {"paths": paths},
        }
        (self.meta / f"{name}-1.0-{build}.json").write_text(json.dumps(record))
        self.locked[PLACE].append((url, sha(url)))

    def record(self, name: str) -> Path:
        """A package's record."""
        return next(self.meta.glob(f"{name}-1.0-*.json"))

    def edit(self, name: str, change: Callable[[dict[str, Any]], object]) -> None:
        """Change a package's record."""
        path = self.record(name)
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))

    def lock(self) -> None:
        """Write the lock of what was locked."""
        out = ["version: 7", "environments:", "  default:", "    packages:"]
        for place, packages in self.locked.items():
            out += [f"      {place}:", *(f"      - conda: {u}" for u, _ in packages)]
        out += ["packages:"]
        every = {p for packages in self.locked.values() for p in packages}
        for url, digest in sorted(every):
            out += [f"- conda: {url}", f"  sha256: {digest}", "  depends:", "  - x"]
        (self.tools / "pixi.lock").write_text("\n".join(out) + "\n")

    def problems(self, *, deep: bool = False) -> list[str]:
        """What does not hold."""
        return _tools.problems(self.root, deep=deep)


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Made:
    """A checkout whose tools hold, on macOS arm64, with an accepted Xcode."""
    monkeypatch.setattr(_tools, "place", lambda: PLACE)
    monkeypatch.setenv("DEVELOPER_DIR", str(xcode(tmp_path, BUILD)))
    return Made(tmp_path / "repo")


def test_a_whole_environment_holds(made: Made) -> None:
    """Nothing to say, on a first look, a second and a deep one."""
    assert made.problems() == []
    assert made.problems() == []
    assert made.problems(deep=True) == []


def _insert(made: Made, before: str, line: str) -> None:
    """Put a line in the lock before the first line that starts so."""
    path = made.tools / "pixi.lock"
    text = path.read_text()
    assert before in text
    path.write_text(text.replace(before, line + before, 1))


def _hop(made: Made) -> None:
    """Lead a link out of the environment and back in."""
    hop = made.root / "hop"
    hop.symlink_to(made.env / "bin/clang-23")
    (made.env / "bin/clang").unlink()
    (made.env / "bin/clang").symlink_to(
        os.path.relpath(hop, (made.env / "bin").resolve())
    )


def _through(made: Made, tail: str) -> None:
    """Lead a link out through a folder that leads back in."""
    out = made.root / "out"
    out.mkdir()
    (out / "back").symlink_to((made.env / "bin").resolve())
    (made.env / "bin/clang").unlink()
    up = os.path.relpath(out, (made.env / "bin").resolve())
    (made.env / "bin/clang").symlink_to(f"{up}/{tail}/clang-23")


def _elsewhere(made: Made, folder: str) -> None:
    """Put a folder beside the checkout, and a link to it in its place."""
    shutil.move(made.root / folder, made.root.parent / "elsewhere")
    (made.root / folder).symlink_to(made.root.parent / "elsewhere")


SPOILED: dict[str, tuple[Callable[[Made], object], str]] = {
    "a replaced tool": (
        lambda m: m.program(m.env / "bin/ninja", "planted ninja\n"),
        "bin/ninja",
    ),
    "a replaced library": (
        lambda m: (m.env / "lib/a/b.txt").write_text("DATA\n"),
        "lib/a/b.txt",
    ),
    "a missing file": (lambda m: (m.env / "lib/a/b.txt").unlink(), "lib/a/b.txt"),
    "a file for a link": (
        lambda m: (
            (m.env / "bin/clang").unlink(),
            m.program(m.env / "bin/clang", "clang\n"),
        ),
        "bin/clang",
    ),
    "a link for a file": (
        lambda m: (
            shutil.move(m.env / "bin/ninja", m.root / "ninja"),
            (m.env / "bin/ninja").symlink_to(m.root / "ninja"),
        ),
        "bin/ninja",
    ),
    "a folder for a file": (
        lambda m: ((m.env / "bin/ninja").unlink(), (m.env / "bin/ninja").mkdir()),
        "bin/ninja",
    ),
    "a link to another file of the environment": (
        lambda m: (
            (m.env / "bin/clang").unlink(),
            (m.env / "bin/clang").symlink_to("ninja"),
        ),
        "bin/clang",
    ),
    "a link out of the environment": (
        lambda m: (
            (m.env / "bin/clang").unlink(),
            (m.env / "bin/clang").symlink_to("/usr/bin/true"),
        ),
        "bin/clang",
    ),
    "a linked folder that leads outside": (
        lambda m: (
            (m.env / "lib/share").unlink(),
            (m.env / "lib/share").symlink_to("/usr"),
        ),
        "lib/share",
    ),
    "a linked folder that leads to another": (
        lambda m: (
            (m.env / "lib/share").unlink(),
            (m.env / "lib/share").symlink_to("../bin"),
        ),
        "lib/share",
    ),
    "a listed link that its package does not have": (
        lambda m: (m.tools / "links.txt").write_text(
            f"{PLACE} lib/share a\n{PLACE} bin/gone there\n"
        ),
        "bin/gone",
    ),
    "a link that is listed twice": (
        lambda m: (m.tools / "links.txt").write_text(
            f"{PLACE} lib/share a\n{PLACE} lib/share b\n"
        ),
        "links.txt",
    ),
    "a line of the links that is none": (
        lambda m: (m.tools / "links.txt").write_text(f"{PLACE} lib/share\n"),
        "links.txt",
    ),
    "no list of the links": (lambda m: (m.tools / "links.txt").unlink(), "links.txt"),
    "a listed link led to an empty file": (
        lambda m: (
            m.package("keep", files={"lib/.keep": "", "lib/b.txt": "b"}),
            m.package("cc", files={}, links={"bin/clang++": "clang-23"}),
            m.edit("cc", lambda d: d["paths_data"]["paths"][0].update(sha256=sha(""))),
            m.lock(),
            (m.tools / "links.txt").write_text(
                f"{PLACE} bin/clang++ clang-23\n{PLACE} lib/share a\n"
            ),
            (m.env / "bin/clang++").unlink(),
            (m.env / "bin/clang++").symlink_to("../lib/.keep"),
        ),
        "bin/clang++",
    ),
    "a link of an empty digest that is not listed": (
        lambda m: (
            m.package("keep", files={"lib/.keep": ""}),
            m.package("cc", files={}, links={"bin/cc": "../lib/.keep"}),
            m.lock(),
        ),
        "bin/cc",
    ),
    "a listed link that its record could prove": (
        lambda m: (
            (m.tools / "links.txt").write_text(
                f"{PLACE} bin/clang elsewhere\n{PLACE} lib/share a\n"
            ),
        ),
        "bin/clang",
    ),
    "a link that goes out and comes back": (_hop, "bin/clang"),
    "a link through a folder outside": (
        lambda m: _through(m, "back"),
        "bin/clang",
    ),
    "a link out of the environment and back by its path": (
        lambda m: _through(
            m, os.path.relpath((m.env / "bin").resolve(), (m.root / "out").resolve())
        ),
        "bin/clang",
    ),
    "a commitlint that cannot run": (
        lambda m: (m.tools / "commitlint").chmod(0o644),
        "tools/commitlint cannot run",
    ),
    "a commitlint that is a link": (
        lambda m: (
            shutil.move(m.tools / "commitlint", m.root / "commitlint"),
            (m.tools / "commitlint").symlink_to(m.root / "commitlint"),
        ),
        "tools/commitlint is missing, or is a link",
    ),
    "no commitlint": (
        lambda m: (m.tools / "commitlint").unlink(),
        "tools/commitlint",
    ),
    "a section of the lock twice": (
        lambda m: (m.tools / "pixi.lock").write_text(
            (m.tools / "pixi.lock").read_text() + "environments:\n"
        ),
        "is not understood",
    ),
    "a version twice": (
        lambda m: (m.tools / "pixi.lock").write_text(
            "version: 7\n" + (m.tools / "pixi.lock").read_text()
        ),
        "is not understood",
    ),
    "a list in the lock where there is none": (
        lambda m: _insert(m, "environments:\n", "- conda: x\n"),
        "is not understood",
    ),
    "a link by a whole path": (
        lambda m: (
            (m.env / "bin/clang").unlink(),
            (m.env / "bin/clang").symlink_to((m.env / "bin/clang-23").resolve()),
        ),
        "bin/clang",
    ),
    "an environment installed elsewhere": (
        lambda m: (m.meta / "pixi_env_prefix").write_text("/other/conda-meta"),
        "installed in another folder",
    ),
    "an environment that does not say where it was installed": (
        lambda m: (m.meta / "pixi_env_prefix").unlink(),
        "installed in another folder",
    ),
    "a program of the environment that cannot run": (
        lambda m: (m.env / "bin/clang-23").chmod(0o644),
        "bin/clang-23",
    ),
    "a record deeper down": (
        lambda m: (
            (m.meta / "sub").mkdir(),
            (m.meta / "sub" / "evil.json").write_text("{}"),
        ),
        "conda-meta/sub/evil.json",
    ),
    "a record that is a link": (
        lambda m: (
            shutil.move(m.record("ninja"), m.root / "ninja.json"),
            (m.meta / "ninja-1.0-h1_0.json").symlink_to(m.root / "ninja.json"),
        ),
        "ninja-1.0-h1_0.json",
    ),
    "a file of pixi's that is a link": (
        lambda m: (
            (m.env / "CACHEDIR.TAG").unlink(),
            (m.env / "CACHEDIR.TAG").symlink_to("bin/ninja"),
        ),
        "CACHEDIR.TAG",
    ),
    "a record whose address is a list": (
        lambda m: m.edit("ninja", lambda d: d.update(url=[])),
        "ninja",
    ),
    "a record nested without end": (
        lambda m: m.record("ninja").write_text("[" * 100_000),
        "ninja",
    ),
    "a record that is a pipe": (
        lambda m: (m.record("ninja").unlink(), os.mkfifo(m.meta / "ninja-1.0-x.json")),
        "ninja",
    ),
    "a record with an empty path": (
        lambda m: m.edit(
            "ninja", lambda d: d["paths_data"]["paths"][0].update(_path="")
        ),
        "it lists the path ''",
    ),
    "a file of two packages": (
        lambda m: (
            m.package("twin", files={"bin/ninja": "program ninja\n"}),
            m.lock(),
        ),
        "two packages",
    ),
    "a line of the lock that is not understood": (
        lambda m: _insert(m, f"      - conda: {CHANNEL}", "        build: x\n"),
        "is not understood",
    ),
    "a package of another kind in the lock": (
        lambda m: _insert(m, "      - conda: ", "      - pypi: https://x/y.whl\n"),
        "is not understood",
    ),
    "a second environment in the lock": (
        lambda m: _insert(m, "packages:\n- conda", "  other:\n    packages:\n"),
        "is not understood",
    ),
    "a package twice in the lock": (
        lambda m: (m.tools / "pixi.lock").write_text(
            (m.tools / "pixi.lock").read_text()
            + f"- conda: {m.locked[PLACE][0][0]}\n  sha256: {sha('other')}\n"
        ),
        "is not understood",
    ),
    "two checksums of one package": (
        lambda m: _insert(m, "  depends:\n", f"  sha256: {sha('other')}\n"),
        "is not understood",
    ),
    "a lock with no version": (
        lambda m: (m.tools / "pixi.lock").write_text(
            (m.tools / "pixi.lock").read_text().replace("version: 7\n", "")
        ),
        "is not of version 7",
    ),
    "a package listed twice for the place": (
        lambda m: _insert(
            m, "packages:\n- ", f"      - conda: {m.locked[PLACE][0][0]}\n"
        ),
        "or has it twice",
    ),
    "a lock of another version": (
        lambda m: (m.tools / "pixi.lock").write_text(
            (m.tools / "pixi.lock").read_text().replace("version: 7", "version: 8")
        ),
        "is not understood: version: 8",
    ),
    "a program's checksum twice": (
        lambda m: (m.tools / "checksums.txt").write_text(
            (m.tools / "checksums.txt").read_text() * 2
        ),
        "a line it cannot have",
    ),
    "a program's checksum that is none": (
        lambda m: (m.tools / "checksums.txt").write_text(
            (m.tools / "checksums.txt").read_text().replace(sha("program pixi\n"), "ab")
        ),
        "a line it cannot have",
    ),
    "an address of a program it does not know": (
        lambda m: (m.tools / "checksums.txt").write_text(
            (m.tools / "checksums.txt").read_text()
            + f"{sha('x')}  https://example.invalid/v1/other-{_tools.BAZEL[PLACE]}\n"
        ),
        "an address of no program it knows: https://example.invalid/v1/other-",
    ),
    "a program it does not know, with its fix": (
        lambda m: (m.tools / "checksums.txt").write_text(
            (m.tools / "checksums.txt").read_text()
            + f"{sha('x')}  https://example.invalid/v1/other-{_tools.BAZEL[PLACE]}\n"
        ),
        "Fix: name its program in validation/_tools.py's _programs",
    ),
    "a pixi that cannot run": (
        lambda m: (m.tools / ".pixi-bin/pixi").chmod(0o644),
        ".pixi-bin/pixi cannot run",
    ),
    "the programs elsewhere": (
        lambda m: _elsewhere(m, "tools/.pixi-bin"),
        ".pixi-bin/pixi",
    ),
    "the tools elsewhere": (
        lambda m: _elsewhere(m, "tools"),
        "tools is a link",
    ),
    "pixi's folder elsewhere": (
        lambda m: _elsewhere(m, "tools/.pixi"),
        "tools/.pixi is a link",
    ),
    "the environments elsewhere": (
        lambda m: _elsewhere(m, "tools/.pixi/envs"),
        "tools/.pixi/envs is a link",
    ),
    "a link to nothing": (
        lambda m: (
            (m.env / "bin/clang").unlink(),
            (m.env / "bin/clang").symlink_to("gone"),
        ),
        "bin/clang",
    ),
    "a file no package has": (
        lambda m: m.program(m.env / "bin/ld", "linker\n"),
        "bin/ld",
    ),
    "a link no package has": (
        lambda m: (m.env / "bin/cc").symlink_to("clang"),
        "bin/cc",
    ),
    "a folder moved and linked": (
        lambda m: (
            shutil.move(m.env / "lib", m.root / "lib"),
            (m.env / "lib").symlink_to(m.root / "lib"),
        ),
        "lib",
    ),
    "a tool that cannot run": (
        lambda m: (m.env / "bin/ninja").chmod(0o644),
        "ninja",
    ),
    "another build of a package": (
        lambda m: m.edit(
            "ninja",
            lambda d: d.update(
                url=d["url"].replace("h1_0", "h1_1"), sha256=sha("other")
            ),
        ),
        "ninja",
    ),
    "a package with another checksum": (
        lambda m: m.edit("ninja", lambda d: d.update(sha256=sha("other"))),
        "ninja",
    ),
    "a package that is not installed": (
        lambda m: m.record("llvm").unlink(),
        "llvm",
    ),
    "a package the lock lacks": (
        lambda m: (m.package("extra", files={}), m.locked[PLACE].pop()),
        "extra",
    ),
    "a record that is not JSON": (
        lambda m: m.record("ninja").write_text("{"),
        "ninja",
    ),
    "a record that lists nothing": (
        lambda m: m.edit("ninja", lambda d: d.pop("paths_data")),
        "ninja",
    ),
    "a record with no checksum of a file": (
        lambda m: m.edit("ninja", lambda d: d["paths_data"]["paths"][0].pop("sha256")),
        "bin/ninja",
    ),
    "a record that names a file outside": (
        lambda m: m.edit(
            "ninja", lambda d: d["paths_data"]["paths"][0].update(_path="../../x")
        ),
        "it lists the path '../../x'",
    ),
    "a record that names a file by its whole path": (
        lambda m: m.edit(
            "ninja", lambda d: d["paths_data"]["paths"][0].update(_path="/bin/sh")
        ),
        "it lists the path '/bin/sh'",
    ),
    "a record of an unknown kind of file": (
        lambda m: m.edit(
            "ninja", lambda d: d["paths_data"]["paths"][0].update(path_type="pipe")
        ),
        "bin/ninja",
    ),
    "a link of tools/bin that leads elsewhere": (
        lambda m: m.link("ninja", "/usr/bin/true"),
        "tools/bin/ninja",
    ),
    "a program in tools/bin": (
        lambda m: (
            (m.tools / "bin/ninja").unlink(),
            m.program(m.tools / "bin/ninja", "x"),
        ),
        "tools/bin/ninja",
    ),
    "a missing link": (
        lambda m: (m.tools / "bin/cmake").unlink(),
        "tools/bin/cmake",
    ),
    "a link that is not chosen": (
        lambda m: m.link("ld", "../.pixi/envs/default/bin/clang"),
        "tools/bin/ld",
    ),
    "a hidden file in tools/bin": (
        lambda m: (m.tools / "bin/.x").write_text(""),
        "tools/bin/.x",
    ),
    "tools/bin elsewhere": (
        lambda m: (
            shutil.move(m.tools / "bin", m.tools / "bin2"),
            (m.tools / "bin").symlink_to("bin2"),
        ),
        "tools/bin is missing, or is a link",
    ),
    "the environment elsewhere": (
        lambda m: (
            shutil.move(m.env, m.root / "env"),
            m.env.symlink_to(m.root / "env"),
        ),
        "tools/.pixi/envs/default",
    ),
    "a replaced gitleaks": (
        lambda m: m.program(m.tools / ".pixi-bin/gitleaks", "planted\n"),
        ".pixi-bin/gitleaks",
    ),
    "a replaced pixi": (
        lambda m: m.program(m.tools / ".pixi-bin/pixi", "planted\n"),
        ".pixi-bin/pixi",
    ),
    "a pixi that is a link": (
        lambda m: (
            shutil.move(m.tools / ".pixi-bin/pixi", m.root / "pixi"),
            (m.tools / ".pixi-bin/pixi").symlink_to(m.root / "pixi"),
        ),
        ".pixi-bin/pixi",
    ),
    "a replaced bazel": (
        lambda m: m.program(m.tools / ".pixi-bin/bazel", "planted\n"),
        ".pixi-bin/bazel",
    ),
    "a bazel that is not there": (
        lambda m: (m.tools / ".pixi-bin/bazel").unlink(),
        ".pixi-bin/bazel",
    ),
    "a bazel link elsewhere": (
        lambda m: (
            (m.tools / "bin/bazel").unlink(),
            m.link("bazel", "/usr/bin/true"),
        ),
        "tools/bin/bazel",
    ),
    "a bazel script that is not the wrapper": (
        lambda m: m.program(m.tools / "bin/bazel", "#!/bin/sh\necho planted\n"),
        "tools/bin/bazel",
    ),
    "a replaced buildifier": (
        lambda m: m.program(m.tools / ".pixi-bin/buildifier", "planted\n"),
        ".pixi-bin/buildifier",
    ),
    "a buildifier that is not there": (
        lambda m: (m.tools / ".pixi-bin/buildifier").unlink(),
        ".pixi-bin/buildifier",
    ),
    "a buildifier link elsewhere": (
        lambda m: (
            (m.tools / "bin/buildifier").unlink(),
            m.link("buildifier", "/usr/bin/true"),
        ),
        "tools/bin/buildifier",
    ),
    "a gitleaks that is not there": (
        lambda m: (m.tools / ".pixi-bin/gitleaks").unlink(),
        ".pixi-bin/gitleaks",
    ),
    "settings of pixi's": (
        lambda m: (m.tools / ".pixi/config.toml").write_text(""),
        ".pixi/config.toml",
    ),
    "no lock": (lambda m: (m.tools / "pixi.lock").unlink(), "pixi.lock"),
    "no checksums": (lambda m: (m.tools / "checksums.txt").unlink(), "checksums.txt"),
}
"""Each way the tools may stop holding: how, and what the problem must name."""


@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize("how", SPOILED)
def test_what_does_not_hold_is_named(made: Made, how: str, deep: bool) -> None:
    """After a look that found nothing: what it remembered hides no change."""
    assert made.problems() == []
    spoil, named = SPOILED[how]
    spoil(made)
    found = made.problems(deep=deep)
    assert found
    assert any(named in problem for problem in found), found


@pytest.mark.parametrize("how", SPOILED)
def test_a_first_look_names_it_too(made: Made, how: str) -> None:
    """With nothing remembered."""
    spoil, named = SPOILED[how]
    spoil(made)
    assert any(named in problem for problem in made.problems())


@pytest.mark.parametrize("where", ["tools/bin", "tools/.pixi/envs/default/lib"])
def test_the_finders_file_is_no_problem(made: Made, where: str) -> None:
    """macOS writes one in any folder it shows; a link of that name is none."""
    path = made.root / where / ".DS_Store"
    path.write_bytes(b"Bud1")
    assert made.problems() == []
    path.unlink()
    path.symlink_to("/usr/bin/true")
    assert made.problems()


def test_folders_without_end_are_a_problem_and_no_crash(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux allows paths that are deeper than Python recurses."""

    def deep(self: object) -> None:
        raise RecursionError("too deep")

    monkeypatch.setattr(_tools._Proof, "files", deep)
    found = made.problems()
    assert len(found) == 1
    assert "could not be read" in found[0]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
@pytest.mark.parametrize(
    "folder",
    [
        "tools/bin",
        "tools/.pixi-bin",
        "tools/.pixi-bin/pixi",
        "tools/.pixi",
        "tools/.pixi/envs/default",
        "tools/.pixi/envs/default/conda-meta",
        "tools/.pixi/envs/default/bin",
        "tools/pixi.lock",
    ],
)
def test_what_cannot_be_read_is_a_problem_and_no_crash(made: Made, folder: str) -> None:
    """It says so, and is never taken for proved."""
    (made.root / folder).chmod(0)
    try:
        assert made.problems(deep=True)
    finally:
        (made.root / folder).chmod(0o755)


def test_a_moved_checkout_does_not_hold(made: Made, tmp_path: Path) -> None:
    """pixi wrote the old folder's path into its files: a copy of a checkout would
    run the first one's tools."""
    moved = Made.__new__(Made)
    moved.root = tmp_path / "copy"
    shutil.copytree(made.root, moved.root, symlinks=True)
    found = moved.problems()
    assert len(found) == 1
    assert "installed in another folder" in found[0]


def test_a_program_with_no_mode_of_its_own_is_known(made: Made) -> None:
    """Some files of bin/ are no programs, as their packages have them."""
    name = sorted(_tools.NOT_RUN)[0]
    made.package("odd", files={name: "odd\n"})
    (made.env / name).chmod(0o644)
    made.lock()
    assert made.problems() == []


@pytest.mark.parametrize("what", ["fifo", "nested"])
def test_what_was_remembered_may_be_anything(made: Made, what: str) -> None:
    """It neither hangs nor stops the look."""
    path = made.tools / ".pixi" / _tools.REMEMBERED
    assert made.problems() == []
    path.unlink(missing_ok=True)
    if what == "fifo":
        os.mkfifo(path)
    else:
        path.write_text("[" * 100_000)
    assert made.problems() == []


def test_what_a_killed_look_left_goes(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A half-written memory is taken away by a later look, once it is old."""
    left = made.tools / ".pixi" / f"{_tools.REMEMBERED}half"
    left.write_text("{")
    assert made.problems() == []
    assert left.exists()
    old = left.stat().st_mtime - 7200
    os.utime(left, (old, old))
    assert made.problems() == []
    assert not left.exists()


def test_what_is_remembered_is_the_files_own(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its size, both its times, its inode and its SHA-256, and not another's that
    was put in its place: a difference in any hashes it again."""
    monkeypatch.setattr(_tools, "SETTLED", 0)
    assert made.problems() == []
    path = made.tools / ".pixi" / _tools.REMEMBERED
    known = json.loads(path.read_text())
    info = (made.env / "bin/ninja").stat()
    assert known["bin/ninja"] == [
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_ino,
        sha("program ninja\n"),
    ]
    for at in range(4):
        spoiled = json.loads(json.dumps(known))
        spoiled["bin/ninja"][at] += 1
        path.write_text(json.dumps(spoiled))
        read: list[Path] = []
        real = _tools._digest
        with monkeypatch.context() as patch:
            patch.setattr(
                _tools, "_digest", lambda p, r=read, d=real: (r.append(p), d(p))[1]
            )
            assert made.problems() == []
        assert made.env / "bin/ninja" in read, at


def test_a_file_rewritten_for_its_prefix_holds(made: Made) -> None:
    """pixi writes the environment's path into some files: the record has their
    digest after it."""
    made.package(
        "curl",
        files={"lib/curl.pc": "prefix=/here\n"},
        rewritten=("lib/curl.pc",),
        links={"lib/link.pc": "curl.pc"},
    )
    made.edit(
        "curl", lambda d: d["paths_data"]["paths"][1].update(sha256=sha("placeholder"))
    )
    made.lock()
    assert made.problems() == []
    (made.env / "lib/curl.pc").write_text("prefix=/there\n")
    assert any("lib/curl.pc" in problem for problem in made.problems())


def test_a_link_its_record_cannot_prove_holds_as_it_is_listed(made: Made) -> None:
    """pixi records a digest of nothing for a link to another package's file:
    the repository says where it leads."""
    made.package("clang", files={}, links={"bin/clang++": "clang-23"})
    made.edit(
        "clang", lambda d: d["paths_data"]["paths"][0].update(sha256=sha("nothing"))
    )
    made.lock()
    found = made.problems()
    assert len(found) == 1
    assert "bin/clang++" in found[0]
    assert "tools/links.txt" in found[0]
    links = made.tools / "links.txt"
    links.write_text(links.read_text() + f"{PLACE} bin/clang++ clang-23\n")
    assert made.problems() == []
    (made.env / "bin/clang++").unlink()
    (made.env / "bin/clang++").symlink_to("ninja")
    assert any("bin/clang++" in problem for problem in made.problems())


def test_the_links_that_must_be_listed_are_printed(
    made: Made, capsys: pytest.CaptureFixture[str]
) -> None:
    """What to write in tools/links.txt when a version moves, for a place."""
    made.package("clang", files={}, links={"bin/clang++": "clang-23"})
    made.edit(
        "clang", lambda d: d["paths_data"]["paths"][0].update(sha256=sha("nothing"))
    )
    (made.tools / "links.txt").unlink()
    assert _tools.cli(["links", "linux-64"], made.root, made.env) == 0
    assert capsys.readouterr().out == (
        "linux-64 bin/clang++ clang-23\nlinux-64 lib/share a\n"
    )


@pytest.mark.parametrize(
    "words", [["links"], ["links", "windows"], ["links", "a", "b"]]
)
def test_the_links_are_asked_for_a_place(made: Made, words: list[str]) -> None:
    """One that tools are locked for, and its name."""
    with pytest.raises(SystemExit):
        _tools.cli(words, made.root)


def test_the_links_of_no_environment_are_an_error(
    made: Made, capsys: pytest.CaptureFixture[str]
) -> None:
    """Written to a file, an empty list would be taken for the real one."""
    assert _tools.cli(["links", PLACE], made.root, made.root / "nowhere") == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert "Fix:" in said.err


def test_an_environment_without_such_links_is_an_error(
    made: Made, capsys: pytest.CaptureFixture[str]
) -> None:
    """There is always one, so none means that nothing was read."""
    made.edit("llvm", lambda d: d["paths_data"]["paths"].pop())
    assert _tools.cli(["links", PLACE], made.root, made.env) == 1
    assert "Fix:" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("spoil", "named"),
    [
        (lambda m: m.record("ninja").write_text("{"), "ninja"),
        (lambda m: (m.env / "bin/clang").unlink(), "bin/clang"),
        (
            lambda m: (
                (m.env / "bin/clang").unlink(),
                (m.env / "bin/clang").write_text("clang\n"),
            ),
            "bin/clang",
        ),
        (
            lambda m: (
                (m.env / "bin/clang").unlink(),
                (m.env / "bin/clang").symlink_to("/bin/ls"),
            ),
            "bin/clang",
        ),
        (lambda m: m.program(m.env / "bin/ninja", "planted\n"), "bin/ninja"),
    ],
)
def test_the_links_of_a_spoiled_environment_are_an_error(
    made: Made,
    capsys: pytest.CaptureFixture[str],
    spoil: Callable[[Made], object],
    named: str,
) -> None:
    """What is printed is committed and then believed: it comes of an environment
    that is whole."""
    spoil(made)
    assert _tools.cli(["links", PLACE], made.root, made.env) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert named in said.err


def test_the_real_links_name_each_place() -> None:
    """clang itself is one of them everywhere, and no line is twice there."""
    lines = (REPO / "tools" / "links.txt").read_text().splitlines()
    assert len(set(lines)) == len(lines)
    assert lines == sorted(lines)
    for name in _tools.ARCHIVES:
        for tool in ("clang", "clang++"):
            assert f"{name} bin/{tool} clang-23" in lines
    assert {line.split()[0] for line in lines} == set(_tools.ARCHIVES)


def test_a_changed_file_with_its_old_times_is_found(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Setting a file's times back does not hide that it changed: when its inode
    was last touched cannot be set."""
    monkeypatch.setattr(_tools, "SETTLED", 0)
    tool = made.env / "bin/ninja"
    old = tool.stat().st_mtime_ns - 3_600_000_000_000
    os.utime(tool, ns=(old, old))
    assert made.problems() == []
    remembered = json.loads((made.tools / ".pixi" / _tools.REMEMBERED).read_text())
    assert "bin/ninja" in remembered
    with tool.open("r+") as out:
        out.write("program NINJA")
    os.utime(tool, ns=(old, old))
    assert any("bin/ninja" in problem for problem in made.problems())


def test_a_second_look_reads_no_file_again(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What did not change since it was hashed is not hashed again; deep hashes
    everything."""
    monkeypatch.setattr(_tools, "SETTLED", 0)
    assert made.problems() == []
    read: list[Path] = []
    real = _tools._digest

    def counted(path: Path) -> str:
        read.append(path)
        return real(path)

    monkeypatch.setattr(_tools, "_digest", counted)
    assert made.problems() == []
    assert [p for p in read if made.env in p.parents] == []
    assert made.problems(deep=True) == []
    assert made.env / "bin/ninja" in read
    assert made.env / "lib/a/b.txt" in read


def test_a_file_just_written_is_not_remembered(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change in the same instant could have the same times, so a file is
    remembered only once it is older than that."""
    monkeypatch.setattr(_tools, "SETTLED", 3600)
    assert made.problems() == []
    read: list[Path] = []
    real = _tools._digest
    monkeypatch.setattr(_tools, "_digest", lambda p: (read.append(p), real(p))[1])
    assert made.problems() == []
    assert made.env / "bin/ninja" in read


@pytest.mark.parametrize("text", ["", "{", "[]", '{"bin/ninja": 3}'])
def test_what_was_remembered_may_be_unreadable(made: Made, text: str) -> None:
    """It is made again, and the answer does not change."""
    assert made.problems() == []
    (made.tools / ".pixi" / _tools.REMEMBERED).write_text(text)
    assert made.problems() == []
    made.program(made.env / "bin/ninja", "planted\n")
    (made.tools / ".pixi" / _tools.REMEMBERED).write_text(text)
    assert any("bin/ninja" in problem for problem in made.problems())


def test_a_failed_file_is_never_remembered_as_good(made: Made) -> None:
    """It is named on each look until it is repaired."""
    made.program(made.env / "bin/ninja", "planted\n")
    for _ in range(3):
        assert any("bin/ninja" in problem for problem in made.problems())
    made.program(made.env / "bin/ninja", "program ninja\n")
    assert made.problems() == []


def test_a_checkout_that_cannot_be_written_is_still_proved(made: Made) -> None:
    """Not remembering is no problem of the tools'."""
    (made.tools / ".pixi").chmod(0o555)
    try:
        assert made.problems() == []
    finally:
        (made.tools / ".pixi").chmod(0o755)


def test_no_environment_says_how_to_fetch_it(made: Made) -> None:
    """One problem, not one for each of thousands of files."""
    shutil.rmtree(made.tools / ".pixi")
    found = made.problems()
    assert len(found) == 1
    assert "tools/.pixi" in found[0]


def test_many_problems_are_cut_short(made: Made) -> None:
    """A whole folder gone is not a page for each file."""
    made.package("big", files={f"share/big/{i}": f"{i}" for i in range(300)})
    made.lock()
    shutil.rmtree(made.env / "share/big")
    found = made.problems()
    assert len(found) == _tools.SHOWN + 1
    assert f"{300 - _tools.SHOWN} more" in found[-1]


def test_a_machine_with_no_locked_tools_is_named(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows keeps its own tools until its port resumes."""
    monkeypatch.setattr(_tools, "place", lambda: None)
    found = made.problems()
    assert len(found) == 1
    assert "No tools are locked" in found[0]


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("darwin", "arm64", "osx-arm64"),
        ("linux", "x86_64", "linux-64"),
        ("linux", "aarch64", "linux-aarch64"),
        ("darwin", "x86_64", None),
        ("win32", "AMD64", None),
    ],
)
def test_the_place_is_pixis_name_for_the_machine(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str | None
) -> None:
    """Its platform and processor, as the lock names them."""
    monkeypatch.setattr(_tools.sys, "platform", system)
    monkeypatch.setattr(_tools.platform, "machine", lambda: machine)
    assert _tools.place() == expected


def test_another_platforms_packages_do_not_change_the_identity(made: Made) -> None:
    """A tool of Linux's reruns nothing here."""
    made.locked["linux-64"] = [(f"{CHANNEL}/linux-64/ninja-1.0-h1_0.conda", sha("1"))]
    made.lock()
    before = _tools.identity(made.root)
    made.locked["linux-64"] = [(f"{CHANNEL}/linux-64/ninja-2.0-h1_0.conda", sha("2"))]
    made.lock()
    path = made.tools / "checksums.txt"
    path.write_text(path.read_text().replace("linux_x64", "linux_x64_2"))
    links = made.tools / "links.txt"
    links.write_text(links.read_text().replace("bin/other there", "bin/other here"))
    assert _tools.identity(made.root) == before


def test_each_thing_that_moves_a_tool_moves_the_identity(made: Made) -> None:
    """A package's version, build or checksum, one more, one less, a program."""
    seen = [_tools.identity(made.root)]
    url, digest = made.locked[PLACE][0]
    for changed in (
        (url.replace("1.0", "1.1"), digest),
        (url.replace("h1_0", "h1_1"), digest),
        (url, sha("another")),
    ):
        made.locked[PLACE][0] = changed
        made.lock()
        seen.append(_tools.identity(made.root))
    made.locked[PLACE].append((f"{CHANNEL}/noarch/more-1.0-0.conda", sha("more")))
    made.lock()
    seen.append(_tools.identity(made.root))
    path = made.tools / "checksums.txt"
    path.write_text(path.read_text().replace(sha("program gitleaks\n"), sha("other")))
    seen.append(_tools.identity(made.root))
    path.write_text(path.read_text().replace(sha("program bazel\n"), sha("other")))
    seen.append(_tools.identity(made.root))
    path.write_text(
        path.read_text().replace(sha("program buildifier\n"), sha("another one"))
    )
    seen.append(_tools.identity(made.root))
    links = made.tools / "links.txt"
    links.write_text(links.read_text().replace("lib/share a", "lib/share b"))
    seen.append(_tools.identity(made.root))
    (made.tools / "commitlint").write_text("#!/bin/sh\nanother\n")
    seen.append(_tools.identity(made.root))
    assert len(set(seen)) == len(seen)
    assert all(len(each) == 64 for each in seen)


def test_the_identity_needs_no_environment(made: Made) -> None:
    """It is what the repository asks for, before anything is fetched."""
    before = _tools.identity(made.root)
    shutil.rmtree(made.tools / ".pixi")
    assert _tools.identity(made.root) == before


def test_the_command_prints_each_problem_and_one_fix(
    made: Made, capsys: pytest.CaptureFixture[str]
) -> None:
    """On standard error, and exits 1; nothing to say exits 0."""
    assert _tools.cli([], made.root) == 0
    made.program(made.env / "bin/ninja", "planted\n")
    made.link("cmake", "/usr/bin/true")
    capsys.readouterr()
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert "bin/ninja" in err
    assert "tools/bin/cmake" in err
    assert err.count("Fix:") == 1
    assert "bash tools/fetch.sh deep" in err


def test_a_commitlint_that_cannot_run_is_put_right_by_git(
    made: Made, capsys: pytest.CaptureFixture[str]
) -> None:
    """It is the repository's file: no fetch touches it."""
    (made.tools / "commitlint").chmod(0o644)
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert "fetch.sh" not in err
    assert "Fix: git diff" in err


@pytest.mark.parametrize("name", ["pixi.lock", "checksums.txt", "links.txt"])
def test_a_fault_of_the_repository_files_has_its_own_fix(
    made: Made, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Fetching again repairs none of them."""
    (made.tools / name).write_text("?")
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert "fetch.sh" not in err
    assert "Fix: git diff" in err


def test_a_machine_without_tools_is_not_told_to_fetch(
    made: Made, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fetch would refuse it too."""
    monkeypatch.setattr(_tools, "place", lambda: None)
    assert _tools.cli([], made.root) == 1
    assert "fetch.sh" not in capsys.readouterr().err


def test_the_command_takes_deep(
    made: Made, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`deep` hashes every file, and any other word is refused."""
    asked: list[bool] = []
    monkeypatch.setattr(
        _tools, "problems", lambda root, *, deep: (asked.append(deep), [])[1]
    )
    assert _tools.cli(["deep"], made.root) == 0
    assert _tools.cli([], made.root) == 0
    assert asked == [True, False]
    with pytest.raises(SystemExit):
        _tools.cli(["sweep"], made.root)
    capsys.readouterr()


def test_the_module_runs_by_the_standard_library_alone(made: Made) -> None:
    """As the recipes call it, before the project's environment exists: a Python
    with nothing installed."""
    done = subprocess.run(
        [sys.executable, "-S", "-m", "validation._tools", "sweep"],
        cwd=REPO,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert "takes nothing, deep, developer, or links" in done.stderr, done.stderr


def test_the_links_are_those_of_the_fetch() -> None:
    """The proof and the fetch name the same tools."""
    text = (REPO / "tools" / "fetch.sh").read_text()
    assert f"for tool in {' '.join(_tools.LINKED)}; do" in text


def test_a_listed_xcode_passes(made: Made) -> None:
    """One of the builds tools/expected.toml names, of several."""
    made.expect(["27A9275", BUILD])
    assert made.problems() == []


def test_another_xcode_stops_the_run(
    made: Made,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """It compiles what ships: the line names both builds and the file to change,
    and the fix is no fetch."""
    other = xcode(tmp_path / "other", "27A9275")
    monkeypatch.setenv("DEVELOPER_DIR", str(other))
    assert made.problems() == [
        f"Xcode 27A9275 is in use ({other}), and tools/expected.toml accepts "
        f"{BUILD} alone"
    ]
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert err.count("Fix:") == 1
    assert "fetch.sh" not in err
    assert "DEVELOPER_DIR" in err
    assert "tools/expected.toml" in err.partition("Fix:")[2]


def test_an_xcode_and_a_tool_wrong_say_both_fixes(
    made: Made,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each fault has its own repair."""
    monkeypatch.setenv("DEVELOPER_DIR", str(xcode(tmp_path / "other", "27A9275")))
    made.program(made.env / "bin/ninja", "planted\n")
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert err.count("Fix:") == 2
    assert "bash tools/fetch.sh deep" in err
    assert "DEVELOPER_DIR" in err


def test_the_command_line_tools_alone_stop_the_run(
    made: Made,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """They have no build of Xcode's to hold, nor one to accept: the fix is an
    Xcode."""
    folder = tmp_path / "CommandLineTools"
    folder.mkdir()
    monkeypatch.setenv("DEVELOPER_DIR", str(folder))
    assert made.problems() == [
        f"No Xcode is in use ({folder} has no version.plist beside it), and "
        f"tools/expected.toml accepts {BUILD} alone"
    ]
    assert _tools.cli([], made.root) == 1
    fix = capsys.readouterr().err.partition("Fix:")[2]
    assert "xcode-select --switch" in fix
    assert "add its build" not in fix


def test_without_developer_dir_the_xcode_is_xcode_selects(
    made: Made, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What xcrun takes: DEVELOPER_DIR when set, else the one xcode-select chose."""
    chosen = xcode(tmp_path / "chosen", "27A9275")
    made.program(tmp_path / "bin" / "xcode-select", f"#!/bin/sh\necho {chosen}\n")
    monkeypatch.delenv("DEVELOPER_DIR")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    assert made.problems() == [
        f"Xcode 27A9275 is in use ({chosen}), and tools/expected.toml accepts "
        f"{BUILD} alone"
    ]


@pytest.mark.parametrize(
    ("found", "system"),
    [("/an/Xcode.app/Contents/Developer", "darwin"), (None, "linux")],
)
def test_developer_prints_the_xcode_bazel_is_handed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    found: str | None,
    system: str,
) -> None:
    """``python -m validation._tools developer``, full.sh's: the developer
    folder ``just`` hands Bazel, or nothing off macOS, where it hands none."""
    monkeypatch.setattr(_tools, "developer_dir", lambda: found)
    monkeypatch.setattr(_tools.sys, "platform", system)
    assert _tools.cli(["developer"]) == 0
    assert capsys.readouterr().out == (f"{found}\n" if found else "")


def test_developer_refuses_where_the_proof_accepts_no_xcode(
    made: Made, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """On macOS, an Xcode the proof refuses: full.sh stops there, with the
    proof's words and its ``Fix:``, so a bare full.sh and ``just`` never test
    under two Xcodes and split Bazel's cache unseen."""
    chosen = xcode(tmp_path / "chosen", "27A9275")
    monkeypatch.setenv("DEVELOPER_DIR", str(chosen))
    monkeypatch.setattr(_tools.sys, "platform", "darwin")
    monkeypatch.setattr(_tools, "_checkout", lambda: made.root)
    assert _tools.cli(["developer"]) == 1
    done = capsys.readouterr()
    assert done.out == ""
    assert "Xcode 27A9275 is in use" in done.err
    assert "Fix:" in done.err


@pytest.mark.parametrize("text", ["?", "[xcode]\n", '[xcode]\nbuilds = "27B52"\n'])
def test_an_unreadable_expected_file_is_put_right_by_git(
    made: Made, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """No fetch repairs it."""
    (made.tools / "expected.toml").write_text(text)
    assert _tools.cli([], made.root) == 1
    err = capsys.readouterr().err
    assert "tools/expected.toml" in err
    assert "Fix: git diff" in err


def test_the_accepted_xcode_moves_the_identity(made: Made) -> None:
    """Accepting another build reruns what passed with the first."""
    before = _tools.identity(made.root)
    made.expect(["27C10"])
    assert _tools.identity(made.root) != before


def test_a_comment_in_the_expected_file_moves_nothing(made: Made) -> None:
    """The word is of the builds, not of the file's text."""
    before = _tools.identity(made.root)
    path = made.tools / "expected.toml"
    path.write_text("# a note\n" + path.read_text())
    assert _tools.identity(made.root) == before


def test_linux_holds_no_xcode(made: Made, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its compiler is in the lock: no expected.toml is read there."""
    made.locked["linux-64"] = made.locked.pop(PLACE)
    made.lock()
    links = made.tools / "links.txt"
    links.write_text("linux-64 lib/share a\n")
    monkeypatch.setattr(_tools, "place", lambda: "linux-64")
    (made.tools / "expected.toml").unlink()
    assert made.problems() == []
    assert len(_tools.identity(made.root)) == 64


@pytest.mark.skipif(
    not (REPO / "tools" / ".pixi").is_dir(), reason="bash tools/fetch.sh"
)
def test_the_real_tools_hold() -> None:
    """What this checkout fetched is what it locks, every file of it."""
    assert _tools.problems(REPO, deep=True) == []


@pytest.fixture
def used(made: Made, monkeypatch: pytest.MonkeyPatch) -> Made:
    """A checkout whose tools a command proved."""
    monkeypatch.setenv("SQ_TOOLS", str(made.tools / "bin"))
    monkeypatch.delenv("SQ_LLVM_ROOT", raising=False)
    monkeypatch.setattr(_tools, "place", lambda: PLACE)
    path = f"{made.tools / 'bin'}{os.pathsep}{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("SQ_PROVED", _tools.token())
    return made


def test_the_tools_in_use_are_the_locks(used: Made) -> None:
    """The same word while nothing moves, installed or not."""
    assert _tools.in_use() == _tools.identity(used.root)


def test_a_moved_tool_is_another_word(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same version built again, proved again."""
    before = _tools.in_use()
    url, digest = used.locked[PLACE][0]
    used.locked[PLACE][0] = (url.replace("h1_0", "h1_1"), digest)
    used.lock()
    monkeypatch.setenv("SQ_PROVED", _tools.token())
    assert _tools.in_use() != before


def test_another_platforms_tool_is_the_same_word(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Linux tool reruns nothing on macOS."""
    before = _tools.in_use()
    used.locked["linux-64"] = [(f"{CHANNEL}/linux-64/a-2.0-h1_0.conda", sha("a"))]
    used.lock()
    assert _tools.in_use() == before


def test_tools_nothing_proved_are_looked_at(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A check started by hand: what holds is the same word as a command's."""
    monkeypatch.delenv("SQ_PROVED")
    monkeypatch.setattr(_tools, "problems", lambda root: [])
    monkeypatch.setattr(_tools, "_own", lambda: used.root)
    assert _tools.in_use() == _tools.identity(used.root)


def test_tools_that_are_not_the_locked_ones_match_no_record(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One word for this process, so that a run is of one place, and of no other."""
    monkeypatch.delenv("SQ_PROVED")
    monkeypatch.setattr(_tools, "problems", lambda root: ["ninja is another"])
    monkeypatch.setattr(_tools, "_own", lambda: used.root)
    found = _tools.in_use()
    assert found == _tools.in_use()
    assert found.startswith("not the locked tools ")
    assert _tools.identity(used.root) not in found
    monkeypatch.setattr(_tools, "_RUN", "another process")
    assert _tools.in_use() != found


def test_an_unreadable_lock_matches_no_record(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It may name anything."""
    (used.tools / "pixi.lock").write_text("")
    monkeypatch.delenv("SQ_PROVED")
    found = _tools.in_use()
    assert found.startswith("not the locked tools ")
    monkeypatch.setattr(_tools, "_RUN", "another process")
    assert _tools.in_use() != found


def test_another_llvm_is_not_the_locked_tools(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing proves it, and it may move and look the same; the locked one, named,
    is the locked one."""
    before = _tools.in_use()
    locked = used.tools / ".pixi" / "envs" / "default"
    monkeypatch.setenv("SQ_LLVM_ROOT", str(locked))
    assert _tools.in_use() == before
    for other in ("/another", "relative"):
        monkeypatch.setenv("SQ_LLVM_ROOT", other)
        assert _tools.in_use() == f"not the locked tools {_tools._RUN}"


@pytest.mark.parametrize("wrong", ["", "tools/bin", "{tools}/nowhere", "/", "{other}"])
def test_tools_that_are_not_first_are_not_the_ones_in_use(
    used: Made, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, wrong: str
) -> None:
    """What lies on the disk proves nothing of what the PATH finds."""
    said = wrong.format(tools=used.tools, other=tmp_path / "other" / "tools" / "bin")
    monkeypatch.setenv("SQ_TOOLS", said)
    monkeypatch.setenv("SQ_PROVED", _tools.token())
    assert _tools.in_use().startswith("not the locked tools ")


@pytest.mark.parametrize(
    "tool", ["ninja", "ccache", "gitleaks", "bazel", "buildifier", "commitlint"]
)
def test_a_tool_found_before_the_locked_one_is_seen(
    used: Made, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tool: str
) -> None:
    """Homebrew's, first on the PATH of a check started by hand."""
    used.program(tmp_path / "first" / tool, "#!/bin/sh\n")
    path = f"{tmp_path / 'first'}{os.pathsep}{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    assert _tools.in_use().startswith("not the locked tools ")


@pytest.mark.parametrize("wrong", ["tools/bin", "{tools}/nowhere", "/"])
def test_the_proof_refuses_a_folder_that_is_no_tools_folder(
    used: Made,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    wrong: str,
) -> None:
    """It would prove one folder, and the PATH have another."""
    monkeypatch.setenv("SQ_TOOLS", wrong.format(tools=used.tools))
    monkeypatch.delenv("SQ_PROVED")
    assert _tools.cli([]) == 1
    said = capsys.readouterr().err
    assert "which is no checkout's tools/bin by its whole path" in said
    assert "Fix: unset it" in said


def test_what_is_recorded_was_looked_at_after_it_ran(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool replaced meanwhile leaves the word as it was."""
    looked: list[list[str]] = [[], ["ninja is another"]]
    monkeypatch.setattr(_tools, "problems", lambda root: looked.pop(0))
    assert _tools.trusted()
    assert not _tools.trusted()
    assert looked == []


def test_nothing_is_recorded_of_other_tools(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing would ever match it, and it would push out what does."""
    monkeypatch.setattr(_tools, "problems", lambda root: [])
    monkeypatch.setenv("SQ_LLVM_ROOT", "/another")
    assert not _tools.trusted()


def test_where_nothing_is_locked_everything_is_recorded(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows keeps its own tools."""
    monkeypatch.setattr(_tools, "place", lambda: None)
    monkeypatch.setenv("SQ_TOOLS", "")
    assert _tools.trusted()


def test_where_nothing_is_locked_there_is_one_word(
    used: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows keeps its own tools, and its records."""
    monkeypatch.setattr(_tools, "place", lambda: None)
    monkeypatch.delenv("SQ_PROVED")
    assert _tools.in_use() == _tools.in_use() == _tools.identity(used.root)


def test_another_checkouts_tools_must_be_of_this_lock(
    used: Made, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """They hold there, and are not the ones these files lock."""
    monkeypatch.delenv("SQ_PROVED")
    monkeypatch.setattr(_tools, "problems", lambda root: [])
    here = tmp_path / "here"
    (here / "tools").mkdir(parents=True)
    (here / "tools" / "pixi.lock").write_text("another\n")
    monkeypatch.setattr(_tools, "_own", lambda: here)
    assert _tools.in_use().startswith("not the locked tools ")
