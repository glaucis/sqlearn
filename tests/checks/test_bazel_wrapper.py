"""Bazel's wrapper (``tools/bin/bazel``) and the script that writes its cache
rc (``tools/bazel_cache_rc.sh``): Bazel's three stores live in the cache root,
and the root reaches the repository rules as ``SQ_CACHE``.

The wrapper is what ``tools/fetch.sh`` writes; here it is written the same way,
into a scratch ``tools/`` holding the real scripts and a fake Bazel that prints
its arguments. Windows has no wrapper (part 4), so its jobs call the script.

``startup --output_user_root`` in the imported rc was found honoured by Bazel
9.3.3 (``bazel info output_base`` names the root), so the wrapper passes no
startup option of its own.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows has no wrapper yet (part 4)"
)

FAKE = '#!/bin/sh\nfor a in "$@"; do echo "arg:$a"; done\n'
"""A Bazel that prints one line a given argument."""


def written_wrapper() -> str:
    """The wrapper as fetch.sh writes it: the text between its markers."""
    text = (TOOLS / "fetch.sh").read_text()
    found = re.search(r"<<'WRAPPER'\n(.*?)\nWRAPPER\n", text, re.S)
    assert found, "fetch.sh writes no wrapper"
    return str(found.group(1)) + "\n"


class Scratch:
    """A tools folder with the real scripts and a fake Bazel, and a workspace."""

    def __init__(self, root: Path) -> None:
        self.tools = root / "tools"
        (self.tools / "bin").mkdir(parents=True)
        (self.tools / ".pixi-bin").mkdir()
        for name in ("cache_root.sh", "bazel_cache_rc.sh"):
            shutil.copy(TOOLS / name, self.tools / name)
        fake = self.tools / ".pixi-bin" / "bazel"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        wrapper = self.tools / "bin" / "bazel"
        wrapper.write_text(written_wrapper())
        wrapper.chmod(0o755)
        self.workspace = root / "ws"
        (self.workspace / "sub" / "deeper").mkdir(parents=True)
        (self.workspace / "MODULE.bazel").write_text("")
        self.cache = root / "the cache"
        self.rc = self.workspace / ".bazelrc.cache"

    def run(
        self, *args: str, cwd: Path | None = None, cache: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the wrapper from ``cwd`` (the workspace by default)."""
        return subprocess.run(
            [str(self.tools / "bin" / "bazel"), *args],
            cwd=cwd or self.workspace,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.workspace),
                "SQ_CACHE": str(cache or self.cache),
            },
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture
def scratch(tmp_path: Path) -> Scratch:
    """A scratch tools folder and workspace."""
    return Scratch(tmp_path.resolve())


def lines(root: Path) -> list[str]:
    """The four lines the rc holds for ``root``."""
    return [
        f"startup --output_user_root={root}/bazel",
        f"common --disk_cache={root}/bazel-disk",
        f"common --repository_cache={root}/bazel-repo",
        f"common --repo_env=SQ_CACHE={root}",
    ]


def test_wrapper_writes_the_three_paths_and_the_root(
    scratch: Scratch, tmp_path: Path
) -> None:
    """The rc holds exactly the four lines, the root being the cache root:
    its three stores, and the root itself for the repository rules
    (``engine/bazel/toolchain/repos.bzl``), so a bare ``tools/bin/bazel`` and
    a ``just`` command give them the same value."""
    root = tmp_path / "root"
    done = scratch.run("info", cache=root)
    assert done.returncode == 0, done.stderr
    assert scratch.rc.read_text().splitlines() == lines(root)


def test_wrapper_leaves_an_unchanged_file_alone(scratch: Scratch) -> None:
    """A second run keeps the file's time, so Bazel does not restart its server."""
    scratch.run("info")
    os.utime(scratch.rc, ns=(1_000_000_000, 1_000_000_000))
    scratch.run("info")
    assert scratch.rc.stat().st_mtime_ns == 1_000_000_000


def test_wrapper_rewrites_a_changed_root(scratch: Scratch, tmp_path: Path) -> None:
    """Another root rewrites the file."""
    scratch.run("info")
    other = tmp_path / "other"
    scratch.run("info", cache=other)
    assert scratch.rc.read_text().splitlines() == lines(other)


def test_wrapper_passes_arguments_through(scratch: Scratch) -> None:
    """``test //a:b --config=dev`` reaches Bazel as given."""
    done = scratch.run("test", "//a:b", "--config=dev", "x y")
    assert done.stdout.splitlines() == [
        "arg:test",
        "arg://a:b",
        "arg:--config=dev",
        "arg:x y",
    ]


def test_wrapper_quotes_a_root_with_a_space(scratch: Scratch) -> None:
    """A root with a space is quoted, so Bazel reads one value."""
    scratch.run("info")
    assert str(scratch.cache) in scratch.rc.read_text()
    assert " " in str(scratch.cache)
    assert scratch.rc.read_text().splitlines() == [
        f'startup --output_user_root="{scratch.cache}/bazel"',
        f'common --disk_cache="{scratch.cache}/bazel-disk"',
        f'common --repository_cache="{scratch.cache}/bazel-repo"',
        f'common --repo_env=SQ_CACHE="{scratch.cache}"',
    ]


def test_wrapper_writes_the_workspaces_file_from_a_subfolder(
    scratch: Scratch,
) -> None:
    """The file goes beside MODULE.bazel found upward, not into the subfolder."""
    done = scratch.run("info", cwd=scratch.workspace / "sub" / "deeper")
    assert done.returncode == 0, done.stderr
    assert scratch.rc.is_file()
    assert not (scratch.workspace / "sub" / "deeper" / ".bazelrc.cache").exists()


def test_wrapper_outside_a_workspace_writes_nothing(
    scratch: Scratch, tmp_path: Path
) -> None:
    """With no MODULE.bazel above, Bazel is run as it is."""
    outside = tmp_path / "outside"
    outside.mkdir()
    done = scratch.run("version", cwd=outside)
    assert done.stdout == "arg:version\n"
    assert not scratch.rc.exists()
    assert list(outside.iterdir()) == []


def test_wrapper_fails_with_the_roots_refusal(scratch: Scratch) -> None:
    """A refused root stops the wrapper before Bazel, with the Fix: line."""
    done = subprocess.run(
        [str(scratch.tools / "bin" / "bazel"), "info"],
        cwd=scratch.workspace,
        env={"PATH": os.environ["PATH"], "SQ_CACHE": "relative"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "Fix:" in done.stderr
    assert done.stdout == ""
    assert not scratch.rc.exists()


def test_the_script_writes_the_file_for_the_folder_it_is_given(
    scratch: Scratch, tmp_path: Path
) -> None:
    """Windows' jobs call the script, not the wrapper."""
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    done = subprocess.run(
        ["bash", str(scratch.tools / "bazel_cache_rc.sh"), str(folder)],
        env={"PATH": os.environ["PATH"], "SQ_CACHE": str(tmp_path / "r")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert (folder / ".bazelrc.cache").read_text().splitlines() == lines(tmp_path / "r")
