# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-01 · Branch: `main` · Last pushed: `fdd140d`; the commits after
it are documents alone, local, not pushed · Checks: passing (`just verify local`
on `8fca667`; on GitHub `just verify everywhere`, run 46531698627 on `a2a7097`,
and the push's checks and the site on `fdd140d`)

Verify with: `just verify local` (`just verify local deep` is the release
tier)

## Start here

#92's building is done: the justfile and GitHub's actions are built, merged and
measured. **Next: the locked tools' plan and the last decision of the brief**
(below, "Waiting on the user"), which close #92; or what he picks from "Next
up".

1. The justfile's manual is the root `justfile`'s comment; what its build
   decided on its own is `docs/specs/justfile.md` §7.2.
2. How GitHub's side works: `docs/architecture/setup.md` ("Where work runs") and
   `docs/architecture/stores.md` ("The two layers"). What runs where is one
   table, `validation/_places.py`.
3. `just test linux x64 engine`, `just build linux package` and `just verify
   everywhere` start runs of the branch checked out. They refuse work that is
   not pushed, and each run needs Tomas's go-ahead. A whole run is 63 minutes
   cold and 27 warm.
4. A push to any branch starts the checks (4 minutes), and one to `main` the
   site too (3 minutes warm): push documents with the next change, on his word.

Tomas did not read the specs back ("i will not read, i trust in you"): where a
quote does not sound like what he meant, that is a misunderstanding to raise
with him, not a ruling to follow. He was told once, wrongly, that no sweep had
passed here: one did, on 2026-11-28 (`sqlearn-checks/sweep.json`); none since
the justfile rewrite.

Before work on the builds, the caches, the C++ tools, DuckDB's behaviour, git
worktrees or subagents, read that part of `docs/agents/traps.md`.

## In progress

- [verified] **The locked tools** (ADRs 0084 and 0085): the plan's Tasks 1 to 3
  are done: the lock, `tools/fetch.sh` and the proof
  (`python -m validation._tools`), each reviewed and its findings fixed; the
  last fixes had no review. Nothing uses them yet. Task 4 is next, macOS takes
  its tools from the lock; `PYTHONDONTWRITEBYTECODE=1` goes wherever a check
  calls a Python script of the environment's, whose `__pycache__` the proof
  names. Linux and bash 5 never ran the fetch; the two Linux environments were
  proved on the Mac (`docs/plans/2026-12-01-locked-tools.md`).

Nothing else is half done. What is known and left:

- [verified] **The actions, never run:** Windows in the new workflows, the
  release, and the weekly check (Mondays by itself). Nor has the bound on the
  cache layers (`d6206e0`) run for the wheels, which need it most: watch that
  their layers stop growing (8.8, 3.2 and 3.3 MB on 2026-11-30).
- [verified] **Known of the actions:** a release's wheels are compiled from
  source alone, and the module its tests run on is not; Linux's `sweep` is
  `deep`, the audit being macOS's; a place's wheel waits for every place.
- [verified] **The review's minors, deferred:** a race that can delete a new
  DuckDB layer (one cold run); the runner's compilers in the manylinux key;
  `Machine.minutes` read by nothing; `just validate linux all` refuses with no
  words; `python=3.12` is not told from the default; no pause between two looks
  at a run; a force-push to `main` is checked by nothing; options beside `build
  ... package` are dropped. The review's fixes (`b8979bd`) have had no second
  review, but every one but the release's has run since.
- [verified] **The justfile's review** (`a72f372`, `215dc91`), left of its 33
  points: `dry=yes` reads the last build, so after a compiler or CMake change it
  can say "would be skipped" where the run would not; a skipped `package` keeps
  the version of the commit it was built at. Its fixes have had no second
  review.
- [assumed] **#89, Windows: paused by Tomas after stage 2 of four.** Stages 1
  and 2 were green under the old workflow; stage 3 (the wheels, `f96ebfe`) is
  written and not run green; stage 4 is untouched. It starts now by `just verify
  windows` and `just build windows package`; stage 4 is also taking `staged` off
  in `validation/_places.py`. Spec `docs/specs/windows.md`, plan
  `docs/plans/2026-11-30-windows.md`, runs and problems in
  `docs/questions/windows-what-works-and-what-fails.md`.
- [assumed] **Phase 1 step 3's minor review findings**, left:
  `brew install llvm` is unpinned; on Linux `dev` and `tsan` build with GCC, not
  LLVM as the recipe says; the wheel's check neither installs the official
  `duckdb` beside it nor cuts the network; apt.llvm.org's key has no pinned
  fingerprint. The whole list is in `git show 2b2580d:HANDOFF.md`.

## Waiting on the user

- **One decision of the brief** (`docs/questions/sqlearn-complete-setup.md`,
  A4), put with an example, the options and their costs: update pull requests by
  a bot. The other three, Bazel, DuckDB's version and the tools' pinning, are
  ruled (below). It and the locked tools close #92. (since 2026-11-30)
- **The locked tools' plan** (`docs/plans/2026-12-01-locked-tools.md`, rewritten
  for Clang): his reading, and how Tasks 2 to 10 are executed. Task 6 asks for a
  benchmark first. (since 2026-12-01)
- **The branch `pixi-probe`**: delete it, here and on GitHub? (since 2026-12-01)
- **C++26**: the C++23 rule's condition was the agent's, not his, and four
  options are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **pixi 0.85.0 came from Homebrew** on 2026-12-01 at 06:17, and no command of
  the session's installed it: his, or not? (since 2026-12-01)
- **The old workflow's scan results** (`release-tier.yml:codeql`) are still on
  GitHub beside the new ones: an alert fixed later stays open there until they
  are deleted. Two CodeQL alerts stay open on his word (2026-11-30): cpptrace's
  `elf.cpp`, lines 94 and 289, an overflow its 16-bit fields rule out. (since
  2026-12-01)
- **Delete the merged branches?** `actions-redesign` and `justfile-rewrite`,
  here and on GitHub; both still hold `.idea/` in their history, which is
  untracked and in the Trash. (since 2026-12-01)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` (ruled) is proposed. (since 2026-11-30)
- **Whether bazelisk and Docker still have a use** on this Mac: the Bazel
  prototype's worktree is removed, and ADR 0083 took Docker out of the plan.
  (since 2026-11-30)
- **`.DS_Store` in `.gitignore`?** It is ignored in this clone only
  (`.git/info/exclude`). (since 2026-11-30)
- **Six tests read `build/<this Python's tag>`** and skip without it on 3.13
  and 3.14 (`tests/engine/test_presets.py`, `test_sanitizers.py`,
  `tests/validation/test__crash_report.py`): switch them to
  `validation._groups.installed_build`? It may bring new failures. (since
  2026-11-29)
- **An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS**
  (#87): first find which LLVM release has it. (since 2026-11-29)
- **A ruling, with step 4's measurement** (ADR 0065): Linux's libstdc++
  builds define `_GLIBCXX_ASSERTIONS` in every flavour, release included, the
  agent's call of 2026-11-28.
- **The first benchmarks, `just bench local all`** (ADR 0081): `bench_buffer`
  and its profile, seconds each, on an idle machine. Awaits your go-ahead.
- **Only if storage is ever wanted past 10 GB:** the organisation's Actions
  budget above $0. Storage is 1.2 GB.

## Next up

- **A sandbox of our own around a sweep's checks** (ADR 0080, its section of
  2026-12-01): ruled, **not to be started until Tomas says so**. A trial first.
- **A sweep**, the first since the justfile rewrite (`just verify local sweep`):
  its audit takes up to an hour on every core, so on his word.
- **#91**, half done: a cold run still compiles DuckDB twice; a warm one
  neither.
- **The push checks' time**: 3 of their 4 minutes install the macOS tools, all
  of them; a shorter list would cut it.
- **The module's fingerprint, taken once a command**: it costs 6 to 13 seconds
  and every type that reads it pays it, so a `verify` that skips everything
  takes over a minute.
- **The long shell bodies into script files**, linted and tested (the justfile
  spec, §8, point 2).
- **Move the tools out of `validation/`** (Tomas, 2026-11-30, "A then C"):
  the folder holds the validation runners' framework and about 25 tooling
  scripts under one word. The justfile work put its
  modules there too (the justfile spec, §8).
- **#89, Windows**, stage 3, then stage 4.
- **Phase 1 step 4: the review and the measurements** (spec §3.7 of
  `docs/specs/native-engine-phase-1.md`), the last piece of the preparation
  before the rewrite: the libraries kept or replaced; sqlearn's DuckDB build
  against the official one; the hardened standard library's cost. The last
  two are benchmarks, each on Tomas's go-ahead (ADR 0072).
- **Then the rewrite's first group**, its plan first. With its first
  validation runner: `validate` joins the selection's own checks, and every
  system's machines in `validation/_places.py` (ADR 0016), and #86's item 13.
- **The first GPU kernel** (#84) needs a CMake rule that compiles Metal on
  macOS alone, and the Metal toolchain on GitHub's macOS runner, which is
  not checked.
- Trim the old Python's dependencies when nothing active uses them (numpy
  leaves the runtime once XᵀX and `eigh` are C++, ADR 0063, with an ADR
  replacing 0057). The published validation pages (ADR 0016) are still to
  build. Free-threaded Python: `docs/questions/free-threaded-python.md`. #75
  is fixed in the C++, not in Python. After the rebuild: the rest of
  exploration, then the application.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`.

- Background work writes to `tasks/*.output`: a command that reads "the newest"
  finds its own output and feeds on it, up to 5 GB. Name the file. (2026-11-30)
- A test seen passing with its code broken proves nothing: look at why before
  going on. It found an unstable cache hash once, and three weak tests.
  (2026-11-30)
- `No sweep has passed here.` is printed by scratch repositories too: the record
  is `sqlearn-checks/sweep.json` in git's common directory. (2026-12-01)
- The pre-commit hook needs the built module (`ty`): a worktree without it
  cannot commit. A throwaway branch is committed from this checkout.
  (2026-11-30)

## Just finished

- **Ruled by Tomas: Clang is Linux's only compiler** (ADR 0085), not built.
  (2026-12-01)
- **libstdc++, libgcc and glibc's start files allowed by name** (Tomas; ADR
  0066's amendment): the list, `NOTICE` and the check, which reads the linker's
  map on Linux. Not run on a runner yet. (2026-12-01)
- **Ruled by Tomas: pixi locks the tools**, with a check of our own (ADR 0084).
  (2026-12-01)
- **Ruled by Tomas: the comparisons with other libraries run on every system**
  (ADR 0016); building it comes with the first runner. (2026-12-01)
- **Ruled by Tomas: one DuckDB version for now**, a list later (ADR 0061).
  (2026-12-01)
- **Ruled by Tomas: Bazel**, weighed again at his asking: option C, a sandbox of
  our own, not started for now (ADR 0080,
  `docs/questions/archived/bazel-weighed-again.md`). (2026-12-01)
- **The scan's first run** by `scan.yml` (46582974648, on `fdd140d`, 4.8
  minutes): green, the same two alerts and nothing new. (2026-12-01)
- **#93, #94, #95 and #96** closed, and #92's building done: merged, run and
  measured; the wheels' layers are bounded. On the way: a runner's own CMake
  ahead of ours (`ab16701`), and C++ tests that built DuckDB first (`8c888a6`).
  (2026-12-01)
- **The actions, #92, Tasks 1 to 10** of the plan: `edc2cfb` to the branch's
  head. Found on the way: the cache's hash changed on every call where
  `SQ_LLVM_ROOT` names an LLVM that is not there, the Linux wheels' runner
  (`f751105`). (2026-11-30)
- **The justfile rewrite, #92**: `4e31b6a` to `ea415bd`. Fixed on the way:
  tornado's open redirect (`757bf1f`); two failures left by #89, six mutants at
  old lines (`09da7e0`) and the Windows sources in the Mac's coverage gate
  (`46b9294`); the review's findings (`a72f372`); a wheel build moving the
  module's fingerprint (`215dc91`). (2026-11-30)
