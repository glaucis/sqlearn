---
type: task
tags: [github-actions, ci, bazel, workflows, caching, build-loop, windows, cleaner]
summary: "Implementation plan for part 7 of the build loop: a new push.yml runs bazel.yml on five places per push, the weekly full tier, one cleaning per caller, a size-bound trim of the disk cache, and new cache-cleaner rules."
related: [docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-10-build-loop.md, validation/_github_caches.py, tests/validation/test__github_caches.py, docs/architecture/stores.md, ".github/workflows/clean.yml", ".github/workflows/bazel.yml", ".github/workflows/release.yml", ".github/workflows/push.yml", ".github/workflows/weekly.yml", ".github/workflows/checks.yml", tests/checks/test_workflows.py]
mdindex: [type=0ebb42, tags=f286c1, summary=5f3d75, related=2e5339, qmd=6bd84f]
qmd: {metadata: {type: task, tags: [github-actions, ci, bazel, workflows, caching, build-loop, windows, cleaner], archived: true}}
---

# Part 7: GitHub on each push, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every push runs `bazel.yml` by change on macOS arm64, Linux arm64
and x64, Windows arm64 and x64 at once; the full tier, the wheel and the
manylinux image run each week; the Actions caches keep `main`'s entries and
stay warm across tiers.

**Architecture:** a new caller workflow, `push.yml`, starts on every branch
push and calls `bazel.yml` once a place (a matrix, as `release.yml` does),
tier `change`, `//...`, no wheel; then one cleaning. `weekly.yml` gains the
same five calls in tier `full`, warm. `bazel.yml` learns not to clean when its
caller will, and its prune of what a run did not read becomes a size bound on
the disk cache, least recently used first. `validation/_github_caches.py` takes
the spec's new rules.

**Tech Stack:** GitHub Actions (reusable workflows, `workflow_call`, matrix,
`concurrency`), `actions/cache` save and restore, Bazel 9.3.3's disk cache,
Python 3.12 under uv, pytest, actionlint (`just check local workflows`).

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md),
"Six bounds and rules" (items 2, 3 and 4) and "GitHub on each push, by change,
all five places in parallel". **Index:**
[the index plan](2026-12-10-build-loop.md), part 7.

## Decided (the spec, Tomas, 2026-12-10)

1. `bazel.yml` runs on every push, all five places, each its own job, at the
   same time; by change only: no full tier, no wheel ("yes, github on each
   push").
2. The full tier, the wheel, auditwheel and the manylinux image run before a
   release and on a weekly schedule.
3. The cleaning: `main`'s entries never go for age; a branch's after 30 days
   unread (from 7); `LIMIT_GB` 45 (from 8) ("Yes, all six").
4. The prune after a by-change run goes, so a full-tier run after it stays
   warm.
5. The organisation's Actions budget raised to about $5 a month: Tomas's step,
   in GitHub's billing settings. Task 6 waits on it; tasks 1 to 5 do not.

## The builder's calls (Tomas may overrule any)

- **A caller of its own, `push.yml`**, not a `push:` trigger on `bazel.yml`:
  `bazel.yml` stays one place a run, as `just <task> <where>` and `release.yml`
  use it; `push.yml` holds the matrix and the concurrency.
- **`push.yml` on branches alone** (`branches: ["**"]`), never on tags; a newer
  push to a branch cancels its older run, never on `main` (as `checks.yml`).
- **Windows on each push, both processors**, by change, its filter as today
  (`-full,-check`): the spec names five places, and Windows' known gaps stay
  #89's (the spec's rule 1 of three). Windows is `staged` in `_places.py` (out
  of `everywhere` and the release); on a push it gates like the others, never
  `continue-on-error`, which hides a failure (`HANDOFF.md`'s trap).
- **One cleaning a caller**: `bazel.yml` takes an input `clean` (default
  `true`, so `just <task> <where>` runs as today); `push.yml`, `weekly.yml` and
  `release.yml` pass `false` and run `clean.yml` once after every place, so five
  cleanings never race over one cache list.
- **The prune becomes a size bound**: after a run, the disk cache is trimmed,
  least recently used first (Bazel's disk cache touches a file it reads), to
  `DISK_BOUND_GB` 6 a place; a full-tier entry is trimmed the same way. Five
  `main` entries at 6 GB stay under the 45 GB limit with room for branches.
  Without a bound an entry would grow with every change, since no Bazel
  server lives long enough on a runner to run its own collection.
- **The weekly full tier is warm** (it restores and saves as a by-change run
  does) and runs on all five places: macOS and Linux build the wheel, show it
  to auditwheel and try it in the manylinux image as a full run already does;
  Windows runs its full rows, which find what by change misses (`HANDOFF.md`'s
  trap of 2026-12-08). The release stays three places, cold, as it is.
- **`checks.yml` stays as it is**: the overlap between it and Linux x64's
  by-change checks is the audit's
  (`docs/plans/2026-12-04-bazel-audit-by-change.md`), not this part's.
- **ADR 0095** records the runs on each push; ADR 0083's "workflows started by
  hand" is superseded in that part, its status line saying so.

## Global constraints

The index plan's: one task at a time on a branch `build-loop-part-7` from
`main`, the failing test first, a fresh reviewer a task, timings on the
standing go-ahead with the load recorded; **pushes and GitHub runs only on
Tomas's word**, asked once with what they start and cost. And these:

- Every action pinned to a commit with its version in a comment
  (`test_every_action_is_pinned_to_a_commit`); every run step one line
  (`test_every_run_step_is_one_line`); actionlint clean
  (`just check local workflows`).
- A job asks only the permissions it needs; only `clean.yml` holds
  `actions: write` (a called workflow is refused when it asks more than its
  caller has).
- Every store on `docs/architecture/stores.md` with owner, bound and cleaner,
  changed in the commit that changes it (ADR 0082).
- Windows held to what GitHub's Windows runs today (engine and python; its
  skip list), no wheel.
- `just verify local` and `just loop` keep their meaning; a push still needs
  `just loop` on all three first (ADR 0094).
- Errors end with a `Fix:` line, never a traceback (ADR 0065).

## Review focus

1. **Two pushes to one branch in a row**: the older run is cancelled; a
   cancelled or failed run saving a half-made entry that a later run then
   trusts (`HANDOFF.md`'s trap: a failed run still saves its entry). Task 3,
   `test_a_cancelled_run_saves_no_entry`.
2. **Five places cleaning at once** deleting each other's fresh entries. Task
   2, `test_a_caller_cleans_once_after_every_place`.
3. **An entry past its bound** after weeks of changes: the trim keeps what the
   newest runs read and the saved entry fits. Task 3,
   `test_the_trim_keeps_the_newest_read_under_the_bound`.
4. **A full-tier run after a by-change one, and the reverse**: neither
   deletes the other's files below the bound. Task 3,
   `test_a_by_change_run_keeps_the_full_tiers_files`.
5. **A tag push, or a push of a branch whose ref has no entry yet**: no
   `push.yml` run for a tag; a new branch restores `main`'s entry
   (GitHub's rule). Task 4, `test_push_runs_on_branches_alone`.

---

### Task 1: The cleaner's new rules

**Files:**
- Modify: `validation/_github_caches.py` (`LIMIT_GB`, `UNREAD`, `plan`),
  `tests/validation/test__github_caches.py`, `docs/architecture/stores.md`
  (the Actions row), `.github/workflows/clean.yml` (its header's "fails above
  8 GB")

**Interfaces:**
- Produces: `LIMIT_GB = 45`; `UNREAD_BRANCH = timedelta(days=30)` (the name
  `UNREAD` goes); `plan(...)` keeps a `bazel-<place>-…` entry on `MAIN`
  whatever its age.

- [x] **Step 1: Write the failing tests**:
  `test_a_main_entry_never_goes_for_age` (an entry on `MAIN` unread 400 days
  stays), `test_a_branch_entry_unread_for_30_days_goes` (and one of 29 days
  stays), `test_45_gb_passes_and_one_byte_more_fails` (replacing
  `test_exactly_the_limit_passes_and_one_byte_more_fails`'s 8),
  `test_the_newest_bazel_entry_of_a_place_and_ref_stays` unchanged; rewrite
  `test_a_bazel_entry_unread_for_a_week_goes` as the branch case.
- [x] **Step 2: Run them** (`tools/bin/bazel test --test_tag_filters=-full
  //tests/validation:test__github_caches`), see them fail on the old 7 days
  and 8 GB.
- [x] **Step 3: Implement**; the old layers' rule (an old layer stays on
  `main` until `main` has the place's Bazel entry) unchanged.
- [x] **Step 4: See them pass**; the stores page's Actions row says the new
  bounds and that `main`'s entries go only when replaced.
- [x] **Step 5: Commit**: `feat: the actions cleaner keeps main's entries`.

### Task 2: One cleaning a caller

**Files:**
- Modify: `.github/workflows/bazel.yml` (input `clean`, the `clean` job's
  `if`), `.github/workflows/release.yml` (`clean: false`, its own last
  cleaning kept), `tests/checks/test_workflows.py`

**Interfaces:**
- Produces: `bazel.yml` input `clean` (boolean, default `true`, in both
  `workflow_dispatch` and `workflow_call`); its `clean` job runs only when
  `inputs.clean`.

- [x] **Step 1: Write the failing tests** reading the workflows as YAML:
  `test_bazel_cleans_unless_told_not_to` (the input exists in both triggers,
  default `true`; the `clean` job's `if` reads it),
  `test_a_caller_cleans_once_after_every_place` (for each workflow that calls
  `bazel.yml`: every call passes `clean: false`, and one job uses `clean.yml`
  with `needs` naming the `bazel` job and `if: always()`).
- [x] **Step 2: Run them, see them fail** (no input; `release.yml` lets each
  place clean).
- [x] **Step 3: Implement.**
- [x] **Step 4: See them pass**; `just check local workflows`.
- [x] **Step 5: Commit**: `feat: a caller of bazel.yml cleans once`.

### Task 3: The prune becomes a size bound

**Files:**
- Modify: `validation/_bazel_runs.py` (`prune` gives way to `trim`; the
  `runner bazel` command's verb), `just/runner.just` (`prune` becomes `trim`),
  `.github/workflows/bazel.yml` (the prune step becomes the trim, for every
  tier; the save skipped for a cancelled run),
  `tests/validation/test__bazel_runs.py`, `tests/checks/test_workflows.py`,
  `docs/architecture/stores.md` (the Actions row's bound),
  `docs/architecture/testing.md` (wherever the prune is named)

**Interfaces:**
- Produces: `DISK_BOUND_GB = 6`; `trim(store: Path, bound: int) -> tuple[int,
  int]` (files and bytes deleted, oldest `st_mtime` first, only under
  `PRUNED`'s folders, empty folders after, never the entries' folders);
  `just runner bazel trim` (no listing argument: it reads the store from the
  cache root as `prune` did).

- [x] **Step 1: Write the failing tests**:
  `test_the_trim_keeps_the_newest_read_under_the_bound` (files with set
  mtimes, a bound below their sum: the oldest go until the rest fit, the
  newest stay), `test_a_store_under_its_bound_is_left_whole`,
  `test_a_by_change_run_keeps_the_full_tiers_files` (files not read by the
  last run but within the bound stay: the old prune deleted them),
  `test_the_trim_leaves_the_entries_folders`, and in `test_workflows.py`
  `test_every_tier_trims_before_saving` (the trim step runs for `change` and
  `full`, before the save) and `test_a_cancelled_run_saves_no_entry` (the
  save's `if` holds `!cancelled()`).
- [x] **Step 2: Run them, see them fail.**
- [x] **Step 3: Implement**; delete `prune`, its marker step if nothing else
  reads it, and their tests; `changed` (whether a run added a file) stays.
- [x] **Step 4: See them pass**; `just check local workflows`.
- [x] **Step 5: Commit**: `feat: bazel's disk cache on github keeps a size
  bound, not a prune`.

### Task 4: `push.yml`, five places on each push

**Files:**
- Create: `.github/workflows/push.yml`
- Modify: `tests/checks/test_workflows.py`, `tests/checks/test_actions.py` if
  it lists the workflows, `docs/architecture/testing.md` ("When each tier
  runs", the push row; "On GitHub's places")

**Interfaces:**
- Consumes: `bazel.yml`'s inputs (`place`, `tier`, `types`, `wheel`, `clean`).
- Produces: `push.yml`, `on: push: branches: ["**"]`; `concurrency:
  {group: push-${{ github.ref }}, cancel-in-progress: ${{ github.ref !=
  'refs/heads/main' }}}`; a `bazel` job with `strategy: {fail-fast: false,
  matrix: {place: [macos-arm64, linux-x64, linux-arm64, windows-x64,
  windows-arm64]}}` calling `bazel.yml` with `tier: change`, `types: //...`,
  `wheel: false`, `clean: false`; a `clean` job (`needs: bazel`,
  `if: always()`, `uses: ./.github/workflows/clean.yml`).

- [x] **Step 1: Write the failing tests**: `test_push_runs_on_branches_alone`
  (the trigger is `push` with `branches`, no `tags`, no other trigger),
  `test_push_runs_every_place_by_change` (the matrix is `_places.BAZEL`'s five
  places, read from that table, not copied; tier `change`; types `//...`;
  `wheel: false`), `test_a_newer_push_cancels_a_branch_run_not_main`,
  `test_push_asks_only_what_its_calls_need` (permissions).
- [x] **Step 2: Run them, see them fail** (no file).
- [x] **Step 3: Write `push.yml`**, its header comment in the house style
  (what starts it, what it runs, the spec and ADR 0095).
- [x] **Step 4: See them pass**; `just check local workflows`.
- [x] **Step 5: Commit**: `feat: every push runs bazel on the five places`.

### Task 5: The weekly full tier

**Files:**
- Modify: `.github/workflows/weekly.yml` (a `bazel` matrix job beside
  `vulnerabilities`, then one cleaning), `tests/checks/test_workflows.py`,
  `docs/architecture/testing.md` (a weekly row in "When each tier runs")

**Interfaces:**
- Produces: `weekly.yml`'s `bazel` job: the five places, `tier: full`,
  `cold: false`, `wheel: true` (read as false on Windows by `bazel.yml`),
  `clean: false`; `clean` job after it, `if: always()`; permissions as
  `release.yml`'s calls.

- [x] **Step 1: Write the failing tests**:
  `test_weekly_runs_the_full_tier_on_every_place_warm` (the five places of
  `_places.BAZEL`, `tier: full`, `cold` false or absent),
  `test_weekly_builds_and_tries_the_wheel` (macOS and Linux reach
  `bazel.yml`'s wheel, auditwheel and manylinux steps in tier `full`: assert
  those steps' `if` do not exclude `full`), `test_weekly_cleans_once`.
- [x] **Step 2: Run them, see them fail.**
- [x] **Step 3: Implement.**
- [x] **Step 4: See them pass**; `just check local workflows`.
- [x] **Step 5: Commit**: `feat: the weekly run takes the full tier on the
  five places`.

### Task 6: ADR 0095, the docs, and the pass mark (on Tomas's word)

**Files:**
- Create: `docs/adr/0095-github-runs-bazel-on-each-push.md` (listed in
  `docs/adr/index.md`)
- Modify: `docs/adr/0083-linux-and-windows-on-github-alone.md` (status line
  only: superseded in its "started by hand" by 0095),
  `docs/architecture/testing.md`, `docs/architecture/stores.md`,
  `docs/specs/archived/build-loop.md` (status, if every part is built),
  `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 7; its row),
  `CLAUDE.md` (the Checks bullets naming GitHub's runs)

- [x] **Step 1: ADR 0095 and the docs**; `just fmt local all`,
  `just check local all`, `just verify local`. Commit: `docs: github runs
  bazel on each push`.
- [x] **Step 2: Ask Tomas** (once, with what it starts and costs): the budget
  raised; `just loop` on the branch's tip; a push of `build-loop-part-7` (five
  places by change, then one cleaning; free runners, cache storage within the
  budget). Nothing below runs before his word.
- [x] **Step 3: The pass mark, on GitHub**: the push starts `push.yml`, five
  places in parallel; each place's warm time against 2026-12-08's (Linux x64
  warm 10 minutes), measured on a second push with one line changed (the first
  restores `main`'s entry made before part 7); then `weekly.yml` by hand
  (`gh workflow run weekly.yml --ref build-loop-part-7`) and a by-change push
  after it: the full run restores the by-change entry and the by-change run
  after it the full one, each reporting cached results, not a rebuild
  (`bazel-<place>-tested`'s cached counts); the cleaner's table, `main`'s
  entries kept. Each run's id, time and load on the Mac recorded under
  "Measured", part 7.
- [x] **Step 4: Commit**: `docs: github on each push, measured`, the index
  plan's part 7 row ticked.
