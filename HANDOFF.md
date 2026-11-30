# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-11-30 · Branch: `justfile-rewrite` (#92), cut from `main` at
`4e16954`; its commits after `cefb6ad` are local, not pushed · Last commit: this
handoff's · Checks: see "In progress"

Verify with: `just verify local` (`just verify local deep` is the release
tier)

## Start here

The justfile of #92 is **built** on `justfile-rewrite`, everything `local`, with
Tomas's go-ahead of 2026-11-30 ("do as much as you can without myself... write
plan and execute it"). The GitHub Actions half is specified and not begun.

1. `docs/specs/justfile.md`: what was built; its §7.2 lists what the build
   decided on its own, each **proposed** until Tomas says.
2. `docs/specs/github-actions.md`: next. §9.1 to §9.4 hold the facts found that
   needed no runner; §10 the order.

Tomas did not read the specs back ("i will not read, i trust in you"): where a
quote does not sound like what he meant, that is a misunderstanding to raise
with him, not a ruling to follow.

Before work on the builds, the caches, the C++ tools, DuckDB's behaviour, git
worktrees or subagents, read that part of `docs/agents/traps.md`: the traps
of every earlier session, moved out of this file on 2026-11-30.

## In progress

- [verified] **#92, the justfile: built and reviewed, not pushed, not merged.**
  Plan `docs/plans/archived/2026-11-30-justfile.md`. On `a72f372` `just verify
  local` passed every piece and `just build local module deep` built from
  source; what came after is in "Just finished". **Never run:** any of it on
  GitHub (the workflows were edited with the recipes and checked by actionlint
  and zizmor alone), on Linux or on Windows; `just verify local deep` and
  `sweep`; any benchmark.
- [verified] **A passed `verify` is not remembered while `.idea/` differs from
  the last commit**: CLion rewrote `.idea/sqlearn.iml` and `.idea/vcs.xml` on
  2026-11-30. They are Tomas's, left as they are.
- [verified] **#89, Windows: paused by Tomas after stage 2 of four**
  (2026-11-30). Stages 1 and 2 are green on both Windows runners; stage 3
  (the wheels, `f96ebfe`) is written and not run green; stage 4 is untouched.
  It resumes after #92 merges, with the new names. Spec
  `docs/specs/windows.md`, plan `docs/plans/2026-11-30-windows.md`, every run
  and problem in `docs/questions/windows-what-works-and-what-fails.md`.
- [verified] **Phase 1 step 3's minor review findings**, left: the tag is
  checked only in the last job; `brew install llvm` is unpinned; on Linux
  `dev` and `tsan` build with GCC, not LLVM as the recipe says;
  `check-wheel` neither installs the official `duckdb` beside it nor cuts
  the network; apt.llvm.org's key has no pinned fingerprint. The whole list
  is in `git show 2b2580d:HANDOFF.md`.

## Waiting on the user

- **Push `justfile-rewrite`, and a comment on #92?** A push starts no workflow.
  (since 2026-11-30)
- **`vulnerabilities` in every `verify`?** It is the one check that asks the
  network: `verify` fails offline, and on a new advisory with no change of ours
  (the justfile spec's §7.2). (since 2026-11-30)
- **The justfile spec's §7.2**: what the build decided on its own. (since
  2026-11-30)
- **`.idea/`**: commit CLion's two edits, or stop tracking them? (since
  2026-11-30)
- **A go-ahead for each run on GitHub** the research needs: ccache reading
  from two stores; `docstrings` and `typing` with no build; the Linux
  wheels' ccache (the actions' spec, §9, points 2, 4, 6). (since 2026-11-30)
- **Four decisions of the brief never put to you** (the actions' spec, §9,
  point 11): that Bazel is not adopted now, on which both specs rest;
  DuckDB's version as a list; how tool versions are pinned; update pull
  requests by a bot. (since 2026-11-30)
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
- **The first `just bench-queue`** (ADR 0081): `bench_buffer` and its
  profile, seconds each, on an idle machine. Awaits your go-ahead.
- **Only if storage is ever wanted past 10 GB:** the organisation's Actions
  budget above $0. Storage is 2.67 GB.

## Next up

- **The plan for the actions, then their build** on a second branch cut from
  this one (the actions' spec, §10, steps 3 and 4), and one whole `verify
  everywhere` before the merge, with Tomas's go-ahead.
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

- A private recipe named `_build-<x>` is a type of `build`: a helper needs
  another name (`_tools-build`). (2026-11-30)
- A nested `just --justfile` runs in the justfile's folder unless given
  `--working-directory`. (2026-11-30)
- A test that replaces a whole module's answer (`_memory.due`) cannot see that
  the module answers nothing: the review found the sweep blind to the Python
  tests that way. (2026-11-30)
- Building a wheel writes into the module's build folder. Anything that reads
  that folder must not read the build environment's place. (2026-11-30)
- The module's fingerprint takes about 13 seconds, and each type that reads it
  pays it, so a whole `verify` that skips everything takes over a minute.
  Keeping one answer for a command is not done. (2026-11-30)
- `mull.yml` names survivors by line: an edit above one fails `test local
  mutate`. Compare the code of the old line and the new before moving a
  position. (2026-11-30)

- A text edit that cuts from one marker to the next needs both markers
  unique in the file: an end marker of `3.` matched `#93.` and removed four
  points of a spec, found only by reading the result. Read the lines back
  after such an edit. (2026-11-30)
- `xcodebuild` answers only once Xcode is the active developer folder:
  `sudo xcode-select -s` comes before `sudo xcodebuild -license`. The Metal
  compiler is a download of its own (`xcodebuild -downloadComponent
  MetalToolchain`, 839 MB); asked for again, it fails with "Failed fetching
  catalog", which means nothing. (2026-11-30)
- Making Xcode active changed the compiler stamp (the folder, not the
  version) and nothing was compiled again: the build folders name the
  compiler `/usr/bin/c++`. uv rebuilt sqlearn's install in 9 seconds.
  (2026-11-30)
- uv keeps one built copy of sqlearn for every commit built: 630 copies and
  8.2 GB on 2026-11-30, deleted by hand; `uv cache prune` then freed 38 GiB
  of entries nothing used and broke nothing here. Until `clean` learns to
  bound them (the justfile spec, §6.8) they grow again. (2026-11-30)
- A push to a branch starts no workflow, and only a run on `main` saves a
  cache: a cache design cannot be proven warm from a branch. (2026-11-30)
- macOS's `sed` has no `\\|` in a pattern: use two `-e` or `grep -E`.
  (2026-11-30)
- The docs tagger wrote non-paths into `related:` of both new specs (`ADR
  0083`, `"#92"`); `just links` did not refuse them this time. Check a new
  file's frontmatter by eye. (2026-11-30)
- commitlint refuses a first line over 72 characters and warns on a
  capital after the type (`docs: Xcode...`). (2026-11-30)

## Just finished

- **The justfile rewrite, #92**: `4e31b6a` to this commit. Found on the way and
  fixed: tornado's open redirect (`757bf1f`); two failures left by #89, six
  mutants at old lines (`09da7e0`) and the Windows sources in the Mac's coverage
  gate (`46b9294`); the review's findings (`a72f372`); the fingerprint that a
  wheel build moved. #93, uv's copies of sqlearn, is bounded. (2026-11-30)
- **The two specs for #92**, `docs/specs/justfile.md` and
  `docs/specs/github-actions.md`: `c7e0155` to `4183ebc`. (2026-11-30)
- **Six GitHub caches deleted by hand**, on Tomas's word: the four Windows
  ones built with debug information (6.4 GB) and two empty leftovers (#95).
  Storage 8.94 GB to 2.67 GB; nine are kept until the new workflows save
  their own. `6f25761`. (2026-11-30)
- **41 GB freed on the Mac**, on Tomas's word: uv's copies of sqlearn, `uv
  cache prune`, `.venvs/`, six preset folders the release tier alone uses,
  the Bazel prototype's worktree (its branch is kept, local), the parked
  stale builds. What was removed is rebuilt by the first `just verify`.
  `a2a6a92`. (2026-11-30)
- **The Linux wheels get a cache** (#96): ccache 4.14.3, its static builds,
  pinned by SHA-256 in the actions' spec, §6.6; a release builds every wheel
  from nothing. Specified, not wired. `8308120`, `4183ebc`. (2026-11-30)
- **Tools.** Installed: actionlint, zizmor, hyperfine (the agent), shfmt,
  pyright, Xcode 27.2 (Tomas), the Metal toolchain (the agent). The
  inventory and what the new tools found on today's files: the actions'
  spec, §6.7. `4e9c671` to `e7c6f4f`. (2026-11-30)
- **pyright is on for the agent in this project**, by name in
  `.claude/settings.json`, replacing Tomas's note of 2026-11-27. It is for
  finding things; ty and mypy alone say whether the types are right.
  `57bb0e7`. (2026-11-30)
- **The handoff drained**: its traps and the reference on the release tier's
  caches moved, unchanged, to `docs/agents/traps.md`; the items of #90 and
  earlier under "Just finished" are in `git show 57bb0e7:HANDOFF.md`.
  (2026-11-30)
