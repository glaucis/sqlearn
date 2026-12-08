"""The fuzz corpus's cap (``just test local fuzz``).

Each ``just test local fuzz`` merges the inputs it found into the committed corpus,
``engine/fuzz/corpus/<target>/``, which every build replays. A corpus may
hold at most :data:`MAX_FILES` files and :data:`MAX_BYTES` bytes, so it
cannot grow without anyone seeing: the repository keeps every file in its
history, each test run replays all of them, and the replay program takes
each file on its command line. The recipe passes :data:`MAX_LEN` to
libFuzzer as ``-max_len``, so no input it writes is longer. Bazel's merge
run (``bazel run //engine/fuzz:merge_<target>``, engine/bazel/fuzz.sh) checks
the cap with :func:`main`, naming its own program in the fix
(``--program``).
"""

from __future__ import annotations

import sys
from pathlib import Path

MAX_FILES = 500
"""The most files one target's corpus holds."""

MAX_BYTES = 1_048_576
"""The most bytes one target's corpus holds, its files together."""

MAX_LEN = 4096
"""The longest input libFuzzer makes (``-max_len``): the corpus's largest
file when the cap was set."""

PROGRAM = (
    "$(tools/bin/bazel cquery --config=llvm --config=fuzzing --output=files "
    "//engine/fuzz:fuzz_{target})"
)
"""The fuzz program a fix runs when none is given: Bazel's, in the fuzzing
flavour, ``{target}`` the corpus's target."""


def problems(corpus: Path, program: str | None = None) -> list[str]:
    """Return what makes `corpus`, one target's directory, break the cap.

    Each problem names the target, what it holds against the cap, and the
    fix, which runs `program`: by default Bazel's fuzzing program,
    ``//engine/fuzz:fuzz_<target>``, as ``PROGRAM`` names it.
    """
    files = sorted(p for p in corpus.iterdir() if p.is_file())
    size = sum(p.stat().st_size for p in files)
    target = corpus.name
    program = program or PROGRAM.format(target=target)
    fix = (
        f"Fix: keep only the inputs that add coverage: run "
        f"{program} -merge=1 <an empty directory> "
        f"engine/fuzz/corpus/{target}, then replace engine/fuzz/corpus/{target}'s "
        "files with that directory's and commit them"
    )
    found = []
    if len(files) > MAX_FILES:
        found.append(
            f"fuzz corpus {target} holds {len(files)} files, at most {MAX_FILES}. {fix}"
        )
    if size > MAX_BYTES:
        found.append(
            f"fuzz corpus {target} holds {size} bytes, at most {MAX_BYTES}. {fix}"
        )
    return found


def main(argv: list[str]) -> int:
    """Check each corpus directory in `argv`; print its problems.

    ``--program <path>`` first names the fuzz program the fix runs; it must
    be followed by at least one corpus, or nothing would be checked.

    Returns:
        0 when every corpus keeps the cap, 1 otherwise, 2 for ``--program``
        with no corpus after it.
    """
    program = None
    if argv[:1] == ["--program"]:
        if len(argv) < 3:
            print(  # noqa: T201
                "--program <path> names no corpus to check.\n"
                "Fix: --program <path> engine/fuzz/corpus/<target> ..."
            )
            return 2
        program, argv = argv[1], argv[2:]
    found = [p for corpus in argv for p in problems(Path(corpus), program)]
    for problem in found:
        print(problem)  # noqa: T201
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
