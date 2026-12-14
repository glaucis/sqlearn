"""The checks of the commits and of the files themselves, whatever they hold.

Each is a type of ``check``: ``commits`` and ``attribution`` read the messages
of the commits ``origin/main`` does not have; ``leftovers`` and ``files`` read
every file git tracks or would; ``workflows`` hands GitHub's files to
actionlint and zizmor. Each prints what it found and exits 1, and a check that
could not look (no tool, no ``origin/main``) fails with a ``Fix:`` line: it
never passes unlooked.
"""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "commitlint.config.mjs"
"""The commit conventions, as commitlint reads them."""

BASE = "refs/remotes/origin/main"
"""What was accepted already: the commits and the files before it are not new."""

LARGE = 2**20
"""The size past which a new file is refused, in bytes."""

ATTRIBUTION = re.compile(
    r"^\W*(co-authored-by:|generated with\b|claude-session:)", re.IGNORECASE
)
"""A line that credits a tool, or anyone, in a trailer (CLAUDE.md)."""

DEBUG = re.compile(rb"\[DEBUG" rb"-\w")
"""A log line of a debugging session, as it is tagged."""

MARKER = re.compile(rb"(<{7}|>{7}) ")
"""A line git leaves in a conflict; ``=======`` alone is also a heading."""

SPACES = re.compile(rb"[ \t]+\r?$")
"""Whitespace at a line's end."""

SPACED = ("*.md", "*.patch", "*.diff", "**/corpus/**")
"""Files where it has a meaning: a line break, a context line, an input."""

ACCEPTED = (0, 2)
"""commitlint's exit codes that accept a message: 2 is a warning."""


def _say(text: str) -> None:
    """Print `text`."""
    print(text, flush=True)  # noqa: T201


def _git(root: Path, *args: str) -> str | None:
    """Return what git prints in `root`, None when it fails."""
    done = subprocess.run(
        ["git", *args], cwd=root, check=False, capture_output=True, text=True
    )
    return done.stdout if done.returncode == 0 else None


def _listed(root: Path, *pathspecs: str) -> list[str]:
    """Return every file git tracks or would under `pathspecs` (every file
    when none is given), the checks' outputs among them, sorted."""
    out = _git(
        root,
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
        "--",
        *pathspecs,
    )
    names = sorted({name for name in (out or "").split("\0") if name})
    return [name for name in names if (root / name).is_file()]


def _root() -> Path:
    """Return the working tree holding the current directory."""
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return Path(top)


def _base(root: Path) -> str:
    """Return the commit what is new comes after: the one before a push, or main's.

    GitHub names the commit before a push (``SQ_BASE``): on main there is no
    other way to know what it brought. It is taken only when it is here and
    before HEAD, which a new or a rewritten branch's is not.
    """
    given = os.environ.get("SQ_BASE", "")
    if not re.fullmatch(r"[0-9a-f]{40}", given):
        return BASE
    before = _git(root, "merge-base", "--is-ancestor", given, "HEAD") is not None
    itself = (_git(root, "rev-parse", "HEAD") or "").strip() == given
    return given if before and not itself else BASE


def _messages(root: Path, *options: str) -> list[tuple[str, str]] | None:
    """Return each new commit, one line naming it and its message.

    None, said, when ``origin/main`` is not there: which commits are new is
    then not known.
    """
    log = ("log", *options, "--format=%h %s%x1f%B%x1e", f"{_base(root)}..HEAD")
    found = _git(root, *log)
    if found is None:
        _say("Which commits are new is not known: origin/main is not here.")
        _say("Fix: git fetch origin main")
        return None
    parts = (entry.strip("\n").split("\x1f", 1) for entry in found.split("\x1e"))
    return [(part[0], part[1]) for part in parts if len(part) == 2]


def _tool(name: str) -> str | None:
    """Return where `name` is, None, said, when it is not installed."""
    found = shutil.which(name)
    if found is None:
        _say(f"{name} is not installed, so nothing was checked.")
        locked = sys.platform != "win32"
        _say(f"Fix: {'bash tools/fetch.sh' if locked else f'install {name}'}")
    return found


REVERT = re.compile(r'Revert "(?P<inner>.+)"')
"""The subject git gives a revert."""

REVERTS = re.compile(r"^This reverts commit [0-9a-f]{40}\.$", re.MULTILINE)
"""The line git writes into a revert's body."""


def _linted(message: str) -> str:
    """Return the text commitlint is to read for `message`.

    Git's own revert (``Revert "<subject>"``, with ``This reverts commit
    <sha>.`` in its body) is not ``type: subject``, and the commit-msg hook
    lets it through; what it reverted is read instead, so a revert of a bad
    subject still fails. Anything else is read whole.
    """
    subject, _, body = message.partition("\n")
    found = REVERT.fullmatch(subject)
    if found is None or not REVERTS.search(body):
        return message
    inner = found["inner"]
    return _linted(inner + "\n" + body) if REVERT.fullmatch(inner) else inner


def commits(root: Path) -> int:
    """Check that each new commit's message has the project's form.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        1 when commitlint refuses a message or could not look, else 0.
    """
    # Git wrote a merge's message, and the hook lets it through too.
    messages = _messages(root, "--no-merges")
    tool = _tool("commitlint")
    if messages is None or tool is None:
        return 1

    def lint(entry: tuple[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                tool,
                "--config",
                str(root / "commitlint.config.mjs"),
                "--strict",
                "--no-color",
            ],
            cwd=root,
            input=_linted(entry[1]),
            check=False,
            capture_output=True,
            text=True,
        )

    # Each call is a subprocess (Node, about a second), so threads suffice;
    # map keeps the results in the order of the messages.
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        results = list(pool.map(lint, messages))
    code = 0
    for (name, _), done in zip(messages, results, strict=True):
        if done.returncode not in ACCEPTED:
            _say(f"{name}\n{done.stdout}{done.stderr}")
            code = 1
    return code


def attribution(root: Path) -> int:
    """Check that no new commit's message carries an attribution line.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        1 when a message has one or could not be read, else 0.
    """
    messages = _messages(root)
    if messages is None:
        return 1
    code = 0
    for name, message in messages:
        for line in message.splitlines():
            if ATTRIBUTION.match(line):
                _say(f"{name}\n  {line}\nFix: reword the commit without the line")
                code = 1
    return code


def _texts(root: Path) -> list[tuple[str, list[bytes]]]:
    """Return each text file, with its lines."""
    found = []
    for name in _listed(root):
        data = (root / name).read_bytes()
        if b"\0" not in data:
            found.append((name, data.split(b"\n")))
    return found


def leftovers(root: Path) -> int:
    """Check that no log line of a debugging session was left in.

    Markdown is not read: the rule itself is written there.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        1 when a line is found, else 0.
    """
    code = 0
    for name, lines in _texts(root):
        if name.endswith(".md"):
            continue
        for number, line in enumerate(lines, 1):
            if DEBUG.search(line):
                _say(f"{name}:{number}: a debugging session's log line")
                code = 1
    if code:
        _say("Fix: remove the lines")
    return code


def files(root: Path) -> int:
    """Check for what should be in no commit, whatever the file.

    A merge-conflict marker, whitespace at a line's end (outside ``SPACED``),
    a file over ``LARGE`` that ``origin/main`` does not have, a ``.DS_Store``.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        1 when one is found, else 0.
    """
    found = []
    spaced = {name for spec in SPACED for name in _listed(root, f":(glob)**/{spec}")}
    for name, lines in _texts(root):
        for number, line in enumerate(lines, 1):
            if MARKER.match(line):
                found.append(f"{name}:{number}: a merge-conflict marker")
            if name not in spaced and SPACES.search(line):
                found.append(f"{name}:{number}: whitespace at the end of the line")
    base = _base(root)
    for name in _listed(root):
        if Path(name).name == ".DS_Store":
            found.append(f"{name}: the Finder's, never committed")
        size = (root / name).stat().st_size
        if size > LARGE and _git(root, "cat-file", "-e", f"{base}:{name}") is None:
            found.append(f"{name}: {size / LARGE:.1f} MB, over the 1 MB a file may be")
    for line in found:
        _say(line)
    if found:
        _say("Fix: remove what is named, or add the file to .gitignore")
    return 1 if found else 0


def workflows(root: Path) -> int:
    """Check GitHub's workflow files, for mistakes and for weaknesses.

    zizmor looks offline (ADR 0006), at what it is at least fairly sure of.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        1 when either tool finds something or is not installed, else 0.
    """
    if not _listed(root, ".github/workflows"):
        return 0
    lint, audit = _tool("actionlint"), _tool("zizmor")
    if lint is None or audit is None:
        return 1
    level = ["--min-severity", "medium", "--min-confidence", "medium"]
    codes = [
        subprocess.run(argv, cwd=root, check=False).returncode
        for argv in (
            [lint, "-no-color"],
            [audit, "--offline", "--no-progress", *level, ".github"],
        )
    ]
    return 1 if any(codes) else 0


CHECKS: dict[str, Callable[[Path], int]] = {
    "commits": commits,
    "attribution": attribution,
    "leftovers": leftovers,
    "files": files,
    "workflows": workflows,
}
"""Each check by its type's name."""


def cli(argv: Sequence[str]) -> int:
    """Run the check named in the current working tree.

    Parameters
    ----------
    argv : sequence of str
        The check's name.

    Returns
    -------
    int
        Its exit code.
    """
    return CHECKS[argv[0]](_root())


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
