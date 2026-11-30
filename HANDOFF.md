# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-11-30 · Branch: `actions-redesign` (#92), cut from
`justfile-rewrite` at `6131678` · pushed · Checks: passing on
the Mac (`just verify local`, every piece) and on the push

Verify with: `just verify local` (`just verify local deep` is the release
tier)

## Start here

**Next: the first runs on GitHub**, each on Tomas's word, in this order. The
actions (#92's second half) are built by
`docs/plans/2026-11-30-github-actions.md`, Tasks 1 to 10, and reviewed once.

1. Done on 2026-11-30: `.idea/` is untracked and in the Trash; the stubs are on
   `main` (`40052db`); `actions-redesign` is pushed; the push's checks are green
   (run 46460482240, 4.3 minutes, 3 of them `prepare`); `just test linux x64
   engine` started, waited and printed its table, green (run 46461583835).
   Until the merge, `main` and `justfile-rewrite` still track `.idea/`.
2. The C++ tests' start without the module is measured: 71 s, from 996 (run
   46467358433). Both Linux wheels are green (runs 46468469085, 46468475361), 17
   minutes cold, ccache working in the container, its files read back.
3. **`just verify everywhere deep`, run 46472431496, 57 minutes: red.** Every
   piece passed on both macOS machines, and on Linux all but `test python`: the
   same three tests on both processors, `must_not_compile` "not recorded ... not
   known" in the scratch engine
   (`test_a_must_not_compile_test_reruns_when_a_header_changes`,
   `test_a_change_to_one_groups_file_runs_that_group_only`,
   `test_due_names_the_label_a_change_reruns`). No wheel was built, as ruled;
   the cleaning ran and kept all nine caches.
   **The cause, found and fixed (`ab16701`):** `uv run --no-project` took
   Ubuntu's own Python and put its scripts folder, `/usr/local/bin`, first on
   the `PATH`, with the image's CMake 3.31; that writes a compile command's
   output relative, which `_target_parts` did not match. Runners now take uv's
   own Python alone, and the match takes both.
4. **Green: `just verify everywhere deep`, run 46498221613 on `de904d1`, 86
   minutes cold**: all 43 pieces on the four machines, and the three wheels; the
   cleaning kept all nine caches.
5. Next, on Tomas's word: the merge. `main` has one commit this branch has not,
   the stubs (`40052db`); the branch holds the whole files.
6. After it: a run on `main` saves the caches, a second measures them. Never run
   in the new workflows: the scan, the site's new file, Windows, the release.

The justfile is **built**: the root `justfile`'s comment is its manual, and
`docs/specs/justfile.md` §7.2 lists what the build decided on its own.

Tomas did not read the specs back ("i will not read, i trust in you"): where a
quote does not sound like what he meant, that is a misunderstanding to raise
with him, not a ruling to follow.

Before work on the builds, the caches, the C++ tools, DuckDB's behaviour, git
worktrees or subagents, read that part of `docs/agents/traps.md`.

## In progress

- [verified] **#92, the actions: built, reviewed, pushed; two runs green.** The
  review found two faults that would have broken the first run and six more;
  fixed, each with a test seen failing, and the fixes have had no second review.
  Deferred, its minors: a race that can delete a new DuckDB layer (one cold
  run); the runner's compilers in the manylinux key; `Machine.minutes` read by
  nothing; `just validate linux all` refuses with no words; `python=3.12` is not
  told from the default; no pause between two looks at a run; a force-push to
  `main` is checked by nothing; options beside `build ... package` are dropped.
- [verified] **Known of the actions:** a release's wheels are compiled from
  source alone, and the module its tests run on is not; Linux's `sweep` is
  `deep`, the audit being macOS's; a place's wheel waits for every place.

- [verified] **#92, the justfile: built, reviewed, pushed, not merged.** Plan
  `docs/plans/archived/2026-11-30-justfile.md`; code: `just/*.just`,
  `validation/_words.py`, `_command.py`, `_memory.py`, `_tree.py`, `_sweep.py`,
  `_hygiene.py`. A second `just verify local` skipped all 18 pieces that
  remember a pass.
- [verified] **Never run:** anything on GitHub, Linux or Windows. The workflows'
  calls were changed with the recipes and read by actionlint and zizmor alone.
  Also `just verify local deep` and `sweep` (an hour or more; they wait on
  nothing), the audit, `clean local builds` and `caches`, any benchmark.
- [verified] **What the workflows do differently**, to watch in the first run:
  the macOS job runs `check all`, then the tests as a `sweep` with the audit;
  both coverage gates moved to `macos-engine`; Linux runs the Python tests by
  sets, where it ran one plain pytest, and checks the lockfile first; the
  Windows jobs run one step a preset and no lockfile check; the macOS and
  Windows wheels go through `build local package` (licences not checked on
  Windows); macOS installs actionlint, zizmor and commitlint, and just is
  pinned at 1.59.0.
- [verified] **The review's fixes (`a72f372`, `215dc91`) have had no second
  review.** Left as it is, of its 33 points: `dry=yes` reads the last build, so
  after a compiler or CMake change it can say "would be skipped" where the run
  would not; an explicit `python=3.12` cannot be told from the default, so
  `verify local deep` then tests every Python; a skipped `package` keeps the
  version of the commit it was built at.
- [assumed] **#89, Windows: paused by Tomas after stage 2 of four.** Stages 1
  and 2 are green on both Windows runners; stage 3 (the wheels, `f96ebfe`) is
  written and not run green; stage 4 is untouched. Its jobs call the new names.
  Spec `docs/specs/windows.md`, plan `docs/plans/2026-11-30-windows.md`, runs
  and problems in `docs/questions/windows-what-works-and-what-fails.md`.
- [assumed] **Phase 1 step 3's minor review findings**, left: the tag is
  checked only in the last job; `brew install llvm` is unpinned; on Linux
  `dev` and `tsan` build with GCC, not LLVM as the recipe says; the wheel's
  check neither installs the official `duckdb` beside it nor cuts the network;
  apt.llvm.org's key has no pinned fingerprint. The whole list is in
  `git show 2b2580d:HANDOFF.md`.

## Waiting on the user

- **Windows before or after the merge?** He ruled that #89 resumes after it,
  and the actions' spec §10 wants a whole `verify everywhere` before it, which
  includes Windows. Recommended: merge on macOS and Linux green, Windows started
  by its own name, #89 after; the plan is written on that. (since 2026-11-30)
- **How a new workflow file is tried.** GitHub starts one by hand only once it
  is on `main` (§9.3). Recommended, and the plan's Task 1: stub files on `main`
  early, with the by-hand trigger alone; GitHub then runs the branch's version
  of them. (since 2026-11-30)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` (ruled) is proposed. (since 2026-11-30)
- **Four decisions of the brief** (the actions' spec, §9, point 11): that Bazel
  is not adopted now, put to him on 2026-11-30 and not answered in words (he
  said to start the justfile, which rests on it); DuckDB's version as a list;
  how tool versions are pinned; update pull requests by a bot. (since
  2026-11-30)
- **A go-ahead for each run on GitHub** the research needs: ccache reading
  from two stores; `docstrings` and `typing` with no build; the Linux
  wheels' ccache (the actions' spec, §9, points 2, 4, 6). (since 2026-11-30)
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
  budget above $0. Storage is 2.67 GB.

## Next up

- **The module's fingerprint, taken once a command**: it costs 6 to 13 seconds
  and every type that reads it pays it, so a `verify` that skips everything
  takes over a minute.
- **The long shell bodies into script files**, linted and tested (the justfile
  spec, §8, point 2).
- **Move the tools out of `validation/`** (Tomas, 2026-11-30, "A then C"):
  the folder holds the validation runners' framework and about 25 tooling
  scripts under one word. After the justfile work, which for now puts its
  new module there too (the justfile spec, §8).
- **#89, Windows**, resumed after the merge: stage 3, then stage 4.
- **Phase 1 step 4: the review and the measurements** (spec §3.7 of
  `docs/specs/native-engine-phase-1.md`), the last piece of the preparation
  before the rewrite: the libraries kept or replaced; sqlearn's DuckDB build
  against the official one; the hardened standard library's cost. The last
  two are benchmarks, each on Tomas's go-ahead (ADR 0072).
- **Then the rewrite's first group**, its plan first. With its first
  validation runner: `validate` joins the selection's own checks, and #86's
  item 13.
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

- `uv run` puts its Python's scripts folder first on the `PATH`: a system Python
  brings the system's tools with it, ahead of the ones a job installed.
  (2026-11-30)
- A private recipe named `_build-<x>` is a type of `build`: a helper needs
  another name (`_tools-build`). (2026-11-30)
- A nested `just --justfile` runs in the justfile's folder unless given
  `--working-directory`. (2026-11-30)
- A test that replaces a whole module's answer (`_memory.due`) cannot see that
  the module answers nothing: the review found the sweep blind to the Python
  tests that way. (2026-11-30)
- Building a wheel writes into the module's build folder. Anything that reads
  that folder must not read the build environment's place. (2026-11-30)
- `mull.yml` names survivors by line: an edit above one fails `test local
  mutate`. Compare the code of the old line and the new before moving a
  position. (2026-11-30)
- A run reads the files while it goes: an edit during `verify` makes a piece
  "not recorded", and the IDE's own writes make the tree uncheckable. Start a
  long run in the background and edit nothing until it ends. (2026-11-30)
- "Passed" in the closing table is not the whole answer: the fault of the wheel
  build showed only in one "not recorded" line and in what ran again after.
  Read the log, and run the command twice. (2026-11-30)
- `--no-project` in `command` (the root `justfile`) is needed: with the project,
  uv builds DuckDB first, on runners whose jobs build nothing. (2026-11-30)

## Just finished

- **The actions, #92, Tasks 1 to 10** of the plan: `edc2cfb` to the branch's
  head. Found on the way: the cache's hash changed on every call where
  `SQ_LLVM_ROOT` names an LLVM that is not there, the Linux wheels' runner
  (`f751105`). (2026-11-30)
- **The justfile rewrite, #92**: `4e31b6a` to `ea415bd`. Fixed on the way:
  tornado's open redirect (`757bf1f`); two failures left by #89, six mutants at
  old lines (`09da7e0`) and the Windows sources in the Mac's coverage gate
  (`46b9294`); the review's findings (`a72f372`); a wheel build moving the
  module's fingerprint (`215dc91`). (2026-11-30)
- **#93 is bounded on the branch** (`trim`, `validation/_stores.py`); the issue
  stays open until the merge. (2026-11-30)
- **Ruled by Tomas:** `vulnerabilities` stays in `verify` (`ea415bd`, and on
  #92). (2026-11-30)
- **The facts for the actions that need no runner**: the actions' spec, §9.1 to
  §9.4 (`4e31b6a`). (2026-11-30)
