"""Hold the ccache version repos.bzl asks on Windows to `just runner tools`' pin.

DuckDB's step on Windows takes the ccache `just runner tools` installs
(`just/tools.just`'s `_tools-windows`, its zip pinned by SHA-256), and
`@sq_build_tools` refuses any other: `_WINDOWS_CCACHE` in
`engine/bazel/toolchain/repos.bzl` is that recipe's `version=`. The two are
written twice, so this test fails when one moves without the other.

    windows_ccache_pin_test.py <repos.bzl> <the justfiles, tools.just among them>
"""

import re
import sys
from pathlib import Path

_IN_REPOS = re.compile(r'^_WINDOWS_CCACHE = "([^"]+)"$', re.MULTILINE)
_IN_RECIPE = re.compile(
    r"^_tools-windows arch:\n(?:[ \t].*\n)*?[ \t]+version=(\S+)$", re.MULTILINE
)


def _say(*lines: str) -> None:
    """Write each line to the test's log."""
    sys.stdout.write("".join(line + "\n" for line in lines))


def _one(pattern: re.Pattern[str], path: Path, what: str) -> str | None:
    """Return the one match of `pattern` in `path`, or say why there is none."""
    found = pattern.findall(path.read_text())
    if len(found) == 1:
        return found[0]
    _say(
        f"{path}: {len(found)} definitions of {what}, not one.",
        f"Fix: keep {what} written once in {path.name}, as this test reads it",
    )
    return None


def main(argv: list[str]) -> int:
    """Return 0 when both files give the same ccache version, 1 otherwise."""
    recipes = [Path(arg) for arg in argv[1:] if Path(arg).name == "tools.just"]
    if not argv or len(recipes) != 1:
        _say("Usage: windows_ccache_pin_test.py <repos.bzl> <the justfiles ...>")
        return 1
    repos, recipe = Path(argv[0]), recipes[0]
    asked = _one(_IN_REPOS, repos, "_WINDOWS_CCACHE")
    pinned = _one(_IN_RECIPE, recipe, "_tools-windows' version=")
    if asked is None or pinned is None:
        return 1
    if asked != pinned:
        _say(
            f"repos.bzl asks ccache {asked} on Windows; "
            f"just runner tools pins {pinned}.",
            "Fix: move _WINDOWS_CCACHE in engine/bazel/toolchain/repos.bzl "
            "with the pin",
        )
        return 1
    _say(f"ccache {asked} in both.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
