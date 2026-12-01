"""Where LLVM's tools are: one prefix for every check that runs them.

The prefix is ``SQ_LLVM_ROOT`` when it is set. On macOS it is else the locked
one (ADR 0084), the environment beside the tools that ``SQ_TOOLS`` names, this
checkout's when nothing does; on Linux, until ADR 0085 is built, Homebrew's. So
do ``engine/cmake/toolchain-llvm.cmake`` and the justfile's ``llvm`` find it.
"""

import os
import sys
from pathlib import Path

LINUX = Path("/home/linuxbrew/.linuxbrew/opt/llvm")
"""Homebrew's LLVM prefix on Linux."""


def root() -> Path:
    """Return LLVM's prefix, the directory holding ``bin/clang++``."""
    if named := os.environ.get("SQ_LLVM_ROOT"):
        return Path(named)
    if sys.platform != "darwin":
        return LINUX
    here = Path(__file__).resolve().parents[1] / "tools" / "bin"
    tools = Path(os.environ.get("SQ_TOOLS") or here)
    return tools.parent / ".pixi" / "envs" / "default"


def bin_dir() -> Path:
    """Return the directory of LLVM's programs."""
    return root() / "bin"


def libcxx_dir() -> Path:
    """Return the directory of LLVM's libc++: Homebrew keeps it in ``lib/c++``,
    conda-forge in ``lib``."""
    homebrews = root() / "lib" / "c++"
    return homebrews if homebrews.is_dir() else root() / "lib"
