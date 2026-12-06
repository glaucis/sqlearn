"""The raw layer relaxes only its pointer checks (ADR 0065).

Run as:

    raw_relaxed_test.py --clang-tidy <program> --settings <engine/.clang-tidy>
        --raw-settings <engine/src/raw/.clang-tidy>

The two settings files are copied into a tree of TEST_TMPDIR at their own
places, beside an empty source of engine/src/core/ and one of
engine/src/raw/, and clang-tidy lists the checks it runs on each. Those of
raw are those of core less exactly the pointer-bounds family
(cppcoreguidelines-pro-bounds-*) and reinterpret_cast
(cppcoreguidelines-pro-type-reinterpret-cast), both of which core runs.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

RELAXED = "cppcoreguidelines-pro-type-reinterpret-cast"
BOUNDS = "cppcoreguidelines-pro-bounds-"


def _enabled(tidy: Path, source: Path) -> set[str]:
    """Return the checks clang-tidy runs on `source`, by the settings it finds."""
    done = subprocess.run(
        [str(tidy), "--list-checks", str(source), "--"],
        cwd=source.parent,
        env={"PATH": "/usr/bin:/bin", "HOME": str(source.parent)},
        capture_output=True,
        text=True,
        check=True,
    )
    return {row.strip() for row in done.stdout.splitlines()[1:] if row.strip()}


def main(argv: list[str]) -> int:
    """Return 0 when raw's checks are core's less exactly the relaxed ones."""
    parser = argparse.ArgumentParser(description="The raw layer's relaxation.")
    parser.add_argument("--clang-tidy", required=True)
    parser.add_argument("--settings", required=True)
    parser.add_argument("--raw-settings", required=True)
    given = parser.parse_args(argv)
    root = Path(os.environ["TEST_TMPDIR"]) / "tree"
    sources = {}
    for group in ("core", "raw"):
        folder = root / "engine" / "src" / group
        folder.mkdir(parents=True)
        sources[group] = folder / "unit.cpp"
        sources[group].write_text("")
    shutil.copyfile(given.settings, root / "engine" / ".clang-tidy")
    shutil.copyfile(given.raw_settings, root / "engine" / "src" / "raw" / ".clang-tidy")
    tidy = Path(given.clang_tidy).absolute()
    core = _enabled(tidy, sources["core"])
    raw = _enabled(tidy, sources["raw"])
    off = core - raw
    wanted = {c for c in core if c == RELAXED or c.startswith(BOUNDS)}
    problems = []
    if not core:
        problems.append(
            "clang-tidy lists no check for core: the settings were not read"
        )
    if raw - core:
        problems.append(f"raw runs checks core does not: {sorted(raw - core)}")
    if off != wanted:
        problems.append(f"raw leaves out {sorted(off)}, not exactly {sorted(wanted)}")
    if RELAXED not in off or f"{BOUNDS}pointer-arithmetic" not in off:
        problems.append(
            f"raw does not leave out {RELAXED} and {BOUNDS}pointer-arithmetic"
        )
    for problem in problems:
        print(problem, file=sys.stderr)  # noqa: T201
    if problems:
        print(  # noqa: T201
            "Fix: engine/src/raw/.clang-tidy turns off the pointer-bounds "
            "family and reinterpret_cast alone, inheriting the rest (ADR 0065)",
            file=sys.stderr,
        )
        return 1
    print(f"core runs {len(core)} checks; raw all but {sorted(off)}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
