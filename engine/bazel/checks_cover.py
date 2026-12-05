"""The cover test's body (//:checks_cover_test, engine/bazel/checks.bzl).

Run as:

    checks_cover.py --checkout-of <a file of the checkout>
        --taken <place> ... [--excluded <place> ...]
        [--left-out <folder>=<reason> ...]
        [--clang-format-settings <place> ...] [--typed <place> ...]

Every file of ours is checked or named as left out. The files git lists in
the checkout (`git ls-files --cached --others --exclude-standard`: committed,
added, or new and not ignored), less a submodule's gitlink and those of a
folder `--left-out` names with its reason (a folder Bazel never sees,
.bazelignore's), are each taken by a check (`--taken`, every package's
`:checked_files`) or left out by sq_checks' `exclude` (`--excluded`, every
package's `:excluded_files`); a file git lists that is neither fails, named.
A file a check takes that git does not list (it ignores it: a tool's cache, a
build's output, a file of one machine) fails too, named. A `--left-out`
folder git lists no file of, or given with no reason, fails: the list never
outlives its folders. A `.clang-format` git lists that is not among
`--clang-format-settings` (//engine:clang_format_settings, what the C++
format checks copy) fails, named: those checks would not read it. When
`--typed` is given (//:typing_test's files), a Python file git lists under
src/, tests/, docs/ or validation/ that is not among them fails, named:
ty and mypy would not see it.

The checkout is the folder `--checkout-of`'s real path lies in, at its
place: the test reads git's state of the checkout itself, so its target is
`external` and `no-cache`.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

FIX_UNTAKEN = (
    "Fix: call sq_checks() in the BUILD.bazel of its package "
    "(engine/bazel/checks.bzl), or name it in that call's exclude with its reason"
)
FIX_IGNORED = (
    "Fix: keep its folder out of Bazel's sight (REPO.bazel's ignore_directories), "
    "or name it in sq_checks' exclude with its reason"
)


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="The cover test's body (//:checks_cover_test)."
    )
    parser.add_argument("--checkout-of", required=True)
    parser.add_argument("--taken", action="extend", nargs="*", default=[])
    parser.add_argument("--excluded", action="extend", nargs="*", default=[])
    parser.add_argument("--left-out", action="append", default=[])
    parser.add_argument(
        "--clang-format-settings", action="extend", nargs="*", default=[]
    )
    parser.add_argument("--typed", action="extend", nargs="*")
    return parser.parse_args(argv)


def _git(checkout: Path, *arguments: str) -> list[str]:
    """Return git's NUL-separated answer, one entry an item."""
    done = subprocess.run(
        ["git", "-C", str(checkout), *arguments],
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        sys.exit(
            f"git {' '.join(arguments)} failed in {checkout}: "
            f"{done.stderr.decode(errors='replace').strip()}\n"
            "Fix: run the test from a checkout git can read"
        )
    return [e for e in done.stdout.decode().split("\0") if e]


def listed(checkout: Path) -> set[str]:
    """Return the files git lists that are there, less the submodules."""
    gitlinks = {
        entry.split("\t", 1)[1]
        for entry in _git(checkout, "ls-files", "--stage", "-z")
        if entry.startswith("160000 ")
    }
    return {
        path
        for path in _git(
            checkout, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
        )
        if path not in gitlinks and (checkout / path).is_file()
    }


CLANG_FORMAT = (".clang-format", "_clang-format")
"""clang-format's settings files, which it searches upward for."""

TYPED = ("src/", "tests/", "docs/", "validation/")
"""The folders whose Python //:typing_test declares: ty's and mypy's, and
validation/, which their Python imports."""


def untyped(found: set[str], typed: set[str]) -> list[str]:
    """Return a refusal of each Python file of TYPED the typing test lacks."""
    missing = sorted(
        p
        for p in found
        if p.startswith(TYPED) and p.endswith((".py", ".pyi")) and p not in typed
    )
    if not missing:
        return []
    listed_ = "".join(f"  {p}\n" for p in missing)
    return [
        f"{len(missing)} Python files //:typing_test does not declare:\n{listed_}"
        "Fix: give them to //:typing_files (BUILD.bazel), through the "
        ":python_files of their package (engine/bazel/checks.bzl)"
    ]


def problems(
    found: set[str],
    taken: set[str],
    excluded: set[str],
    left_out: dict[str, str],
    clang_format: frozenset[str] = frozenset(),
) -> list[str]:
    """Return each file neither checked nor named, and each taken and ignored.

    And each clang-format settings file git lists that the C++ format
    checks do not copy (`clang_format`, //engine:clang_format_settings): it
    would govern its folder's C++ in the checkout and not in their copies.
    """
    lines = []
    if not taken:
        lines.append(
            "No file was given as taken: the cover test compared nothing.\n"
            "Fix: give it every package's :checked_files (//:checks_cover_test)"
        )
    for folder, reason in sorted(left_out.items()):
        if not reason.strip():
            lines.append(
                f"--left-out {folder} has no reason.\n"
                "Fix: say why its files are checked by none of the checks"
            )
        if not any(p.startswith(folder + "/") for p in found):
            lines.append(
                f"--left-out names {folder}, of which git lists no file.\n"
                "Fix: take it off the list (//:checks_cover_test)"
            )
    ours = {p for p in found if not any(p.startswith(f + "/") for f in left_out)}
    untaken = sorted(ours - taken - excluded)
    if untaken:
        listed_ = "".join(f"  {p}\n" for p in untaken)
        lines.append(
            f"{len(untaken)} files git lists that no check takes and no exclude "
            f"names:\n{listed_}{FIX_UNTAKEN}"
        )
    unread = sorted(
        p
        for p in found
        if p.rpartition("/")[2] in CLANG_FORMAT
        and p not in clang_format
        and not any(p.startswith(f + "/") for f in left_out)
    )
    if unread:
        listed_ = "".join(f"  {p}\n" for p in unread)
        lines.append(
            f"{len(unread)} clang-format settings files the C++ format checks do "
            f"not copy:\n{listed_}"
            "Fix: add each to //engine:clang_format_settings (engine/BUILD.bazel), "
            "exported from its package if it lies in another"
        )
    ignored = sorted(taken - found)
    if ignored:
        listed_ = "".join(f"  {p}\n" for p in ignored)
        lines.append(
            f"{len(ignored)} files a check takes that git does not list (it "
            f"ignores them):\n{listed_}{FIX_IGNORED}"
        )
    return lines


def main(argv: list[str]) -> int:
    """Return 0 when every file of ours is checked or named as left out."""
    arguments = _arguments(argv)
    given = Path(arguments.checkout_of)
    real = given.resolve()
    checkout = (
        real.parents[len(given.parts) - 1] if not given.is_absolute() else real.parent
    )
    left_out = dict(e.partition("=")[::2] for e in arguments.left_out)
    found = listed(checkout)
    # A file of the root package is given as ./<name> ($(rootpaths)).
    taken = {os.path.normpath(p) for p in arguments.taken}
    excluded = {os.path.normpath(p) for p in arguments.excluded}
    clang_format = frozenset(
        os.path.normpath(p) for p in arguments.clang_format_settings
    )
    lines = problems(found, taken, excluded, left_out, clang_format)
    if arguments.typed is not None:
        lines += untyped(found, {os.path.normpath(p) for p in arguments.typed})
    for line in lines:
        print(line, file=sys.stderr)  # noqa: T201
    if lines:
        return 1
    print(  # noqa: T201
        f"{len(found)} files git lists: {len(taken)} checked, "
        f"{len(excluded)} excluded by name, "
        f"{len(left_out)} folders left out with a reason."
    )
    return 0


if __name__ == "__main__":
    os.environ.setdefault("GIT_OPTIONAL_LOCKS", "0")
    sys.exit(main(sys.argv[1:]))
