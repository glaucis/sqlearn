---
type: plan
tags: [bazel, build-system, cut-over, docs, adr, measurements, pass-mark]
summary: "Plan of part 7d of the move to Bazel, the last quarter of the cut-over: the architecture pages, the ADRs, the specs, CLAUDE.md and README rewritten for the commands as built; the two timings of the pass mark measured on the branch's last code, the tooling's size counted again, the disk cache's clean-up seen to run; then the pass mark line by line, the whole-branch review, just verify local, the plans archived and the move's row ticked on the branch, the merge, and main's old cache layers deleted. It depends on parts 7a to 7c."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/plans/archived/2026-12-07-bazel-part-7a-the-commands-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7c-the-deletions.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0008-just-task-runner.md, docs/adr/0071-fused-multiply-add-only-on-purpose.md, docs/adr/0089-the-linear-algebra-functions.md, docs/specs/archived/foundation.md, docs/architecture/testing.md, docs/architecture/setup.md, HANDOFF.md]
---
# The move to Bazel, part 7d: the docs and the pass mark

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every page, ADR, spec and rule that states the old build or the
old commands says what is built (spec §8's row 7: "the docs, `CLAUDE.md`, the
stores page"); the pass mark's two timings are measured on the branch's last
code; the pass mark is read line by line; the branch is reviewed whole,
verified, its plans archived and the move ticked on the branch, then merged.

**Depends on parts [7a](2026-12-07-bazel-part-7a-the-commands-on-bazel.md),
[7b](2026-12-07-bazel-part-7b-the-workflows-on-bazel.md) and
[7c](2026-12-07-bazel-part-7c-the-deletions.md)**, done first on the same
branch `bazel-part-7`. 7a's shared sections hold here as written. The tasks
keep 7a's numbering.

**Architecture:** no code but what a doc's test finds wrong. The pages are
written from the commands as they run (`just --list`, the root `justfile`'s
comment, each `just/*.just`'s), never from the plans; `//tests/docs:
test_commands` and `:test_links` hold every command and link they name.

**Spec:** spec §8's row 7, §5 ("Until the cut-over", rewritten as built),
§6.6, §9; the inventory's §7 (every doc that names a command, with its
lines of 2026-12-03); the index plan's part 7 items on the docs (the
selection's plans and spec, `foundation.md`, ADRs 0071 and 0089, the
inventory's §7 pages, "Properties retired" shown to Tomas, the tooling
counted again, part 1's finding 3).

## Review focus (7d's own, beside 7a's)

1. **A page that describes the plan, not the build**: a command, a tag or a
   path named as the plans wrote it and not as built. Each page's commands
   run once by the writer (a list in the task's report).
2. **A rule left in two forms**: `CLAUDE.md`, ADR 0090, the spec's §5 and the
   testing page each saying when the full tier runs; one wording, the others
   linking it.
3. **A timing taken on a cache the run did not use**: ruling 1's protocol,
   the build events read for the module's link.

---

### Task 19: The architecture pages and the README

**Files:**

- Modify: `docs/architecture/testing.md` (rewritten: the two tiers as
  built; each task and type and what it runs under Bazel, from 7a's
  `SELECTIONS` and `ROWS`; `fast`, `deep`, `sweep`, `dry=`, `flavor=`; the
  closing table; the full tier's rows; the tests' targets
  (`//engine/src/<g>:<g>_test`, part 5a's item), the Python targets, the
  checks' targets and tags, the validation runners; the hook tests;
  coverage; the benchmarks' identity; what a bare `bazel build //engine/...`
  builds (the sanitized DuckDB on macOS) and that `just build local engine`
  does not; the sections on selecting by group, the passes, the worker
  count, `tests.json`, CTest and the presets gone; the leak checks'
  `MallocNanoZone=0`, set by Bazel, part 5a's item, written as built),
  `docs/architecture/setup.md` (a new laptop: `just setup` as task 3 made
  it; `just build local module` after a C++ change; Bazel, no longer "beside
  CMake"; clangd on Bazel's database; the bare `xcode-select` trap, ruling
  9; the recipes' list), `docs/architecture/stores.md` (as task 18 left it,
  read once more whole: every row's command exists, the GitHub table's
  entries as 7b left them, the disk cache's bound as task 21 sees it),
  `docs/architecture/validation.md` ("Under Bazel, until part 7" becomes
  "Under Bazel": the gate, `just build local results`, `:results` for
  inspection, ruling 10), `docs/architecture/layout.md`, `overview.md`,
  `python-versions.md` (3.13 and 3.14 are the full tier's twins),
  `crash-reports.md` (`build/module/_duckdb.map`), `workflow.md`,
  `writing.md`, `libraries.md` (scikit-build-core's row out or retired with
  its reason; CMake, Ninja, ccache and gersemi kept for DuckDB's step; every
  tool's `just` command as built), `README.md`, `docs/agents/traps.md` (one
  line at its top: the recipes it names before 2026-12-07 are history; the
  traps that still hold moved into `HANDOFF.md`'s "Dead ends and traps" by
  the main session), `docs/architecture/index.md` and `README.md` of
  `docs/architecture/` only if a page's title changed
- Test: `//tests/docs:test_commands`, `:test_links`, `//:docs_test`,
  `just check local links libraries spelling`

- [x] **Step 1: The failing test**: `just check local links libraries` and
  `//tests/docs:test_commands` on the tree after 7c → fail, listing each
  command and link the deletions left dangling (the list written in the
  report, with task 17's docs hits).
- [x] **Step 2: Write** the pages, each command named run once on this Mac
  (by-hand ones too: `just build local database`, `results` into a scratch
  copy) or, for GitHub's, read from `just --list` and the workflows.
- [x] **Step 3: Run** → `just check local links libraries spelling` and
  `//tests/docs:test_commands` pass; `just build local docs` passes; `just fmt
  local all` changes nothing after it ran.
- [x] **Step 4: Commit**: `docs: the architecture pages after the cut-over
  (#106)`.

### Task 20: The ADRs, the specs, the plans and `CLAUDE.md`

**Files:**

- Modify (each ADR edited, not superseded: its decision stands, its file
  names change; a line under its status, "Amended at part 7 of the move to
  Bazel (2026-12-07): ..."): `docs/adr/0008-just-task-runner.md` (`just` on
  Bazel, the grammar kept), `0065-safety-rules-for-the-cpp.md` (the warnings
  in `engine/bazel/flags.bzl`, not `warnings.cmake`),
  `0071-fused-multiply-add-only-on-purpose.md` (`SQ_FP_OPTIONS` → its row in
  `flags.bzl`), `0089-the-linear-algebra-functions.md` (the drivers in the
  `profile` flavour's benchmark programs, not the preset builds'),
  `0084-the-tools-are-locked-by-pixi.md` (CMake, Ninja and ccache kept for
  DuckDB's step), `0086-no-bot-opens-update-pull-requests.md` (the pins in
  `pins.cmake` and the repository rules, not the justfile's Mull and MathJax),
  `0090-the-build-and-the-checks-move-to-bazel.md` (its consequence "until the
  cut-over the old commands run" closed with the date), `docs/adr/index.md`
  (0090's line); `docs/specs/bazel.md` (§5's "Until the cut-over" and §6.6's
  "At part 7" as built; §9's "How the module reaches `.venv`" answered;
  §8's row 7 not edited), `docs/specs/foundation.md` (each passage that
  states the old rules marked with its replacement: a line "Replaced at the
  cut-over (2026-12-07): see `docs/architecture/testing.md`" at each, the
  rest untouched), `docs/specs/justfile.md` (its status line: which
  sections the cut-over replaced), `docs/specs/native-engine-phase-1.md` and
  `docs/specs/native-engine-phase-3a.md` only where they state a rule in
  force with a CMake file (history left), `docs/specs/README.md`,
  `docs/plans/README.md` (their lists), `CLAUDE.md` (the rules: "The C++ is
  C++23, built by Bazel under `just`"; the "Checks" section for the two tiers
  as built, `just verify local` by change at the end of work and `deep` on
  Tomas's word, the "until the move cuts over" lines out; the committed
  validation results written by `just build local results` (ruling 10), the
  gate `just validate local <area>`; "Every task runs through `just`"; the
  state paragraph: the move done, the audit next on his word, then Phase 3b)
- Move (`git mv`, each status line saying why, links fixed):
  `docs/plans/2026-11-27-selection-by-group.md`,
  `docs/plans/2026-11-28-selection-strengthened.md` →
  `docs/plans/archived/`; `docs/specs/selection-by-group.md` →
  `docs/specs/archived/` (superseded by ADR 0090 and the cut-over, ruling 25)
- Test: `just check local links spelling`, `//tests/docs:test_commands`,
  `//tests/checks:test_justfile` (if `CLAUDE.md`'s commands are read there)

- [x] **Step 1: The failing check**: the grep below, one line in the shell →
  the hits to settle, each listed in the report with its fate (edited,
  history, or the step's project):

  ```sh
  git grep -nE 'CMake|cmake --|preset|ctest|CTest|scikit-build|uv sync builds' -- CLAUDE.md 'docs/adr/*.md' docs/specs/bazel.md docs/specs/foundation.md
  ```

- [x] **Step 2: Write** the edits and the moves.
- [x] **Step 3: Run** → the grep's every hit is history or the step's; `just
  check local links spelling` pass; `just fmt local all` changes nothing.
- [x] **Step 4: Commit**: `docs: the ADRs, the specs and CLAUDE.md after the
  cut-over (#106)`.

### Task 21: The measurements

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Measured", "Part 7, the pass
  mark's timings"; "Part 7, the tooling counted"; "Part 1's finding 3,
  seen"), `docs/architecture/stores.md` (the disk cache's bound as seen)

- [x] **Step 1: The two timings** on the branch's last code commit, ruling 1's
      protocol: three runs after one line of
      `engine/tests/core/test_parse_version.cpp`, three after one line of
      `engine/src/core/parse_version.cpp`, each with its wall time, the load
      before and after, the tests executed and cached, and from one run of each
      the Bazel profile's analysis and critical path. The medians beside the
      marks (45 s, raised from 30 s by Tomas on 2026-12-08, "Raise the mark to
      45 s"; and 3 minutes) and beside task 9's checkpoint. A miss is the stop
      rule's.
- [x] **Step 2: The tooling counted again** (the index plan's part 7 item;
  `HANDOFF.md`'s waiting question on its size): lines of `validation/`
  (Python, less `validation/sqlearn/` and `benchmarks/`, then with them),
  `tests/` (Python), `engine/bazel/` (Starlark, shell, Python), `engine/src/`
  (C++ alone, then with its tests, benchmarks and fuzzers), counted with
  `git ls-files | xargs wc -l` by suffix, beside the counts of 2026-12-02
  (14,980 of `validation/`, 23,681 of Python tests, 2,723 of `engine/src`).
- [x] **Step 3: The disk cache's clean-up seen to run** (part 1's finding 3:
  the stores page gives its bound as fact): in a scratch disk cache
  (`--disk_cache=<scratch>`), a build that writes past a small
  `--experimental_disk_cache_gc_max_size`, then the server idle past
  `--experimental_disk_cache_gc_idle_delay` (both read from `tools/bin/bazel
  help build` first; if Bazel 9.3.3 names them otherwise, as it names them),
  then the folder's size read: smaller, and the newest entries kept. The
  page's row says what was seen, with the date.
- [x] **Step 4: Commit**: `docs: part 7's timings and counts (#106)`.

### Task 22: The pass mark, the review, the merge

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 7d, as built"; "Part 7's
  pass mark, line by line"; "Each 'Part 7' item of 'What each later part must
  settle', settled"; "Properties retired" complete; "Waiting on Tomas":
  rulings 1 to 27, one line each, and every finding; row 7 ticked with its
  state), `HANDOFF.md` (by the main session), the four plans' ticks
- Move (on the branch, before the merge): the four plans of part 7 to
  `docs/plans/archived/`; the index plan `docs/plans/2026-12-03-bazel.md`,
  every row ticked, to `docs/plans/archived/`; `docs/specs/bazel.md` and
  `docs/specs/bazel-inventory.md` to `docs/specs/archived/`, their status
  lines saying built

- [x] **Step 1: The mark, line by line**, a table as part 8's:
  - no CMake file of ours but the step's project and OpenBLAS's build:
    `//engine/bazel/tests:cmake_files_test` passes, its list written;
  - `uv sync` compiles nothing: task 3's stand-ins' case passes on the last
    commit, the backend's mark written;
  - one command puts Bazel's module into `.venv`: `just build local module`,
    then task 3's three imports;
  - the two timings: task 21's medians;
  - every property of the inventory's §5: task 14's table, each label found
    by `bazel query` on the last commit, each retired line under "Properties
    retired".
  A line not met is the stop rule's: the branch is not merged.
- [x] **Step 2: Each "Part 7" item settled**, a table: every item of "What
  each later part must settle" that names part 7 (§9's list; from parts 2,
  3, 4, 5a, 5b, 5's final review, 6 and 8), with the task and the commit
  that settled it, or the ruling that left it (26, 21) and why. Part 2's
  item on `sql_test.bzl`'s message for an empty list (it names `test/sql`):
  settled as it stands, since the message names the package's own
  `test/sql` folder, which is where a SQL file goes under Bazel too; its
  row says so.
- [x] **Step 3: The final runs [GitHub]**: on the branch's last code commit,
  `just verify everywhere` (by change: `macos-arm64` and both Linux places)
  and `just verify windows` (both Windows places, ruling 27), then `just
  verify linux deep` and `just verify windows deep`; every run green, each
  id, minutes and entry size written. On this Mac: `just check local all`,
  `just test local python engine sql`, `just validate local gram linalg`,
  `bash engine/bazel/full.sh --place macos` → pass, each named with its time
  and load.
- [x] **Step 4: Write the pages** of steps 1 and 2, "Part 7d, as built", and
  under "Waiting on Tomas" every ruling (one line each, his to overrule),
  "Properties retired" marked as shown to him at the cut-over (spec §6.7),
  and every finding. Commit: `docs: part 7 of the move to Bazel, measured
  (#106)`.
- [x] **Step 5: The review**: a fresh reviewer over the whole branch, in
  slices (the commands, 7a; the workflows, 7b; the deletions, 7c; the docs,
  7d), each given the code and the plans, not this session's conclusions;
  its findings fixed and re-reviewed. Then `just verify local` (his word of
  2026-12-04 covers it: by change now, its time written beside the marks).
- [x] **Step 6: Close on the branch** (as part 8 did), one commit, `docs:
  the move to Bazel, done (#106)`: row 7 ticked with its state; the four
  plans, the index plan and the two specs archived as the Move line above
  says, every link to them fixed (`CLAUDE.md`, `HANDOFF.md`, the ADRs,
  `just check local links` passing); `HANDOFF.md` updated (the move to "Just
  finished" with its branch and commits; "Next up": the audit of what still
  runs twice, `docs/plans/2026-12-04-bazel-audit-by-change.md`, on his word,
  then the review of the tooling's size with task 21's counts, then Phase
  3b; `main`'s old CMake layers to be deleted after the merge; the branches
  `bazel-part-*` merged, their deletion his question). Push.
- [x] **Step 7: The merge** into `main` once the review is clean and the mark
  met (the closing commit's checks passing); push `main`.
- [x] **Step 8: After the merge [GitHub]**: `just clean local caches` from
  `main` → `main`'s old CMake layers (`build-*`, `ccache-*`, the
  `build-Windows-*` of `windows-engine`) deleted by the rule, each key
  written into `HANDOFF.md`'s "Just finished" in a follow-up commit (`docs:
  main's old cache layers, deleted (#106)`); a comment on #106 with the pass
  mark's table and the runs, and #106 closed with its milestone item; a
  comment on #89 that stages 1 and 2 are Bazel's and 3 and 4 stay paused; the
  branch's GitHub caches left to `clean.yml`.

Steps 7 and 8 come after the merge: see `HANDOFF.md`.

If a line of the mark cannot be met, and nothing found explains it, the
branch is not merged: what was found goes under "Waiting on Tomas" in the
index plan and in `HANDOFF.md`, with the ways on, and he is asked.
