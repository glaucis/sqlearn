"""Clang alone compiles on Linux (ADR 0085): no checked file outside docs/ and
Markdown names the variable that once kept GCC for the release.

The test reads what its target declares (tests/checks/BUILD.bazel): every
checked file (//:checked_files), from its copy. No git, so it is cached.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

GCC = "SQ_LINUX_" + "GCC"
"""What once kept GCC for the release, in two parts so that no file holds it."""


def gcc_mentions(root: Path) -> list[str]:
    """Return the paths under `root`, outside docs/ and Markdown, naming GCC."""
    found: list[str] = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if name.startswith("docs/") or name.endswith(".md") or not path.is_file():
            continue
        if GCC in path.read_text(encoding="utf-8", errors="replace"):
            found.append(name)
    return found


def test_a_planted_mention_is_reported_with_its_path(tmp_path: Path) -> None:
    """A file naming the variable is reported by path; the same text in docs/
    or Markdown, and a clean file, are not."""
    for name, text in {
        "justfile": f"export {GCC}=1\n",
        "src/clean.cpp": "int main() {}\n",
        "docs/page.txt": GCC,
        "README.md": GCC,
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert gcc_mentions(tmp_path) == ["justfile"]


def test_nothing_asks_for_gcc() -> None:
    """Clang alone compiles on Linux (ADR 0085)."""
    assert (REPO / "justfile").is_file(), "the copy holds no checked file"
    assert gcc_mentions(REPO) == []
