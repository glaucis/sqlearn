---
type: question
tags: [bazel, cmake, build-system, sandbox, hermeticity, test-selection, decision]
summary: "A question document re-weighing Bazel against staying on CMake, recording the answer (option C: stay, add a sandbox of our own, do not start for now) and the evidence behind it."
related: [docs/adr/archived/0080-the-engine-stays-on-cmake-for-now.md]
mdindex: [type=1f5087, tags=7a7820, summary=ee66f7, related=ec385e, qmd=6d709c]
qmd: {metadata: {type: question, tags: [bazel, cmake, build-system, sandbox, hermeticity, test-selection, decision], archived: true}}
---
# Bazel, weighed again

Answered by Tomas on 2026-12-01: **option C, not started for now** ("C but do
not start for now"). Recorded in
[ADR 0080](../../adr/archived/0080-the-engine-stays-on-cmake-for-now.md).

Tomas, 2026-12-01: "weigh it again" (decision 2 of the brief, #92). Nothing was
built for this: it rests on the prototype's report of 2026-11-28, Bazel's
documentation read on 2026-12-01, and two small trials on the Mac. The criterion
is ADR 0080's: accuracy, not speed.

## What the prototype left untried, and what is known now

| Item | Known now | How |
| --- | --- | --- |
| Undeclared reads, the one thing Bazel does and today does not | caught only by a relative path, **on every system**: "Processes can freely access all files on the file system", and a source file is hidden "unless they know the absolute paths to them" | Bazel's sandboxing page |
| The same, hermetic | Linux alone, by a flag marked experimental (the host's files not mounted); macOS by blocking named paths, not confirmed | Bazel's source; the flag's page was read in part |
| Our tests | 46 of 68 Python test files find the repository by an absolute path, so by default Bazel's sandbox would not see most of what they read | counted in the tree |
| Windows | a build for arm64 is documented; testing there, and a sandbox there, are not established | Bazel's pages |
| Offline | vendor mode builds with no network; the Central Registry is asked by default | Bazel's pages |
| Licence | Apache-2.0: allowed, and it would not ship | its LICENSE |
| Releases | a major version about every 12 months, which may break; 9 is supported to December 2028 | Bazel's release page |
| Caches on GitHub | a disk cache without a server works; its cleaning by size and age is experimental | Bazel's caching page |
| DuckDB | unchanged: one opaque CMake step, rebuilt whole when a flag changes. Today it is cached per file: a warm run compiles none of it | the report; run 46531698627 |
| The identical library | unchanged: not met | the report, item 7 |
| Every check that is not a C++ test | unchanged: each needs rules written, none tried | the report, item 6 |

## What has changed on our side since ADR 0080

- The report's item 2, where Bazel was finer, came from linking static
  libraries. The groups' test programs link them now (`2ea9fcb`).
- The justfile and the actions are built on the present selection (#92).
- A sweep passed on 2026-11-28, before the justfile rewrite: no missed rerun.
  None has run since.
- The selection is not free: 3,699 lines, and 30 commits named `fix` in its
  modules since 2026-11-21. Most closed ways it could have missed a rerun, found
  by review and not by a failure. The last was the other way: a test that reran
  every time (`ab16701`). Bazel would replace about 1,600 of the lines
  (`_ctest.py`, and the CMake part of `_groups.py`); the Python sets and every
  other check stay ours until rules exist.

## A third way: the sandbox without Bazel

Bazel's sandbox on macOS is `sandbox-exec`. It can be used directly. Tried on
2026-12-01, one profile that denies reading `docs/`:

- a test that reads `docs/` fails, naming the file, though it reads by an
  absolute path;
- a test that does not passes unchanged;
- a child process started by the denied one is denied too.

So `just verify local sweep` could run each Python set and each C++ group with
the repository denied but for the inputs its record declares. An undeclared
read then fails the sweep and names the file. It is stricter than Bazel's
default on this point, needs no new build system, and sits where the claims are
audited already.

What is not known: how many reads today's declarations miss (finding them is the
point); whether git, uv and the compilers started by a test need exceptions;
Linux (its namespaces could do the same; not tried) and Windows (nothing).
Apple calls `sandbox-exec` deprecated; Bazel's macOS sandbox stands on it too.

## The options

| | Option | What it gives | What it costs |
| --- | --- | --- | --- |
| A | Stay, as ADR 0080 has it | nothing new | undeclared reads stay uncaught |
| B | Move to Bazel | finer selection of some checks; a cache for every action; undeclared relative reads | rules for every check but the C++ tests, never tried; DuckDB opaque; a library that differs from the one built now; Linux and Windows untried; a major release a year |
| C | Stay, and put the sweep's checks in a sandbox of our own | undeclared reads caught by any path, on the Mac | a small module and its tests; the declarations it finds wrong are fixed; a deprecated tool of Apple's |

## Recommendation

**C.** The gain that made Bazel worth weighing is had without it, and better for
how these tests read. Bazel's other gains are speed and fineness, which ADR
0080 set aside. The check-in before Phase 4 stays.

Before building it, one trial: run every set once under the sandbox and count
what it catches. If it catches nothing, C is still a guard; if it drowns in
exceptions, it falls, and B is looked at again with that knowledge.
