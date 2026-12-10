"""Raw memory stays in the raw layer (ADR 0065): no file of the engine outside
engine/src/raw/ and its tests names the raw layer's allocation functions.

The test reads what its target declares (tests/engine/BUILD.bazel): every
checked file under engine/ (//:checked_engine_files). No git; the submodules
are other repositories, and Bazel lists none of their files.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# The functions Buffer allocates and frees with; everything else holds a Buffer.
RAW = re.compile(r"\b(allocate_aligned|free_aligned)\b")

ALLOWED = ("engine/src/raw/", "engine/tests/raw/")


def raw_mentions(root: Path) -> list[str]:
    """Return `path: line` for each line under `root`/engine that names the raw
    allocation, outside the raw layer and its tests."""
    found: list[str] = []
    for path in sorted((root / "engine").rglob("*")):
        name = path.relative_to(root).as_posix()
        if name.startswith(ALLOWED) or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        found += [f"{name}: {line}" for line in text.splitlines() if RAW.search(line)]
    return found


def test_a_planted_mention_outside_the_raw_layer_is_found(tmp_path: Path) -> None:
    """A file naming allocate_aligned outside the raw layer is reported; the
    same line in the raw layer or its tests, and a clean file, are not."""
    for name, text in {
        "engine/src/core/bad.cpp": "auto* p = allocate_aligned(8);\n",
        "engine/src/core/good.cpp": "Buffer b;\n",
        "engine/src/raw/buffer.cpp": "free_aligned(p);\n",
        "engine/tests/raw/buffer_test.cpp": "allocate_aligned(1);\n",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert raw_mentions(tmp_path) == [
        "engine/src/core/bad.cpp: auto* p = allocate_aligned(8);"
    ]


def test_the_raw_allocation_is_named_only_in_the_raw_layer() -> None:
    """allocate_aligned and free_aligned appear in engine/src/raw/ and its tests
    alone. The copy must hold the raw layer itself, a file of it naming them,
    or an empty copy would pass with nothing read."""
    raw = REPO / "engine" / "src" / "raw"
    assert raw.is_dir(), (
        f"{raw} is not in the test's copy, so nothing was read.\n"
        "Fix: declare //:checked_engine_files in tests/engine/BUILD.bazel"
    )
    assert any(
        RAW.search(path.read_text(encoding="utf-8", errors="replace"))
        for path in raw.rglob("*")
        if path.is_file()
    ), f"no file under {raw} names the raw allocation: the copy is not the engine's"
    assert raw_mentions(REPO) == []
