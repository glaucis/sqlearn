---
type: spec
tags: [github-actions, caching, ci, ccache, cleanup, performance, release-tier, build-stores]
summary: "Archived spec for speeding up GitHub Actions and local builds without extra cost, and for giving every cache, build folder and artifact a named owner, bound and cleaning rule (stores page, clean-stale recipe, cleaning job, cache key redesign)."
related: [docs/architecture/stores.md, docs/specs/archived/native-engine-phase-1.md, pyproject.toml, ".github/workflows/site.yml", docs/architecture/testing.md, docs/architecture/setup.md, docs/architecture/workflow.md]
mdindex: [type=d4f02e, tags=050757, summary=374c96, related=b79129, qmd=3218be]
qmd: {metadata: {type: spec, tags: [github-actions, caching, ci, ccache, cleanup, performance, release-tier, build-stores], archived: true}}
---
# Actions and caches: speed at no cost, and who cleans what

Status: built (2026-11-29,
[issue #90](https://github.com/glaucis/sqlearn/issues/90)), approved by Tomas on
2026-11-29, from the design talk of that day. Four points differ from it as
built; `docs/architecture/stores.md` has the truth: the Linux wheels keep no
cache (EPEL 8's ccache fails with the image's GCC 14);
`engine/CMakePresets.json` is in the cache key; the `[tool.scikit-build*]`
tables stay in the key; and building the SQL tests' program for the wheel's
deployment target bought no ccache hits. The first real `just clean-stale` ran
on 2026-11-29 and showed that `uv cache clean sqlearn` neither runs under
`uv run` nor reaches the cached sqlearn builds (#93). Where this spec makes a
call of its own, it says "(spec's call)".

## 1. Why

Tomas, on the issue: a proper investigation of what to set up in Actions and
how, caching included; speed everything up, on GitHub and, if possible,
locally; the most performance without spending extra money; who manages all
that cache, and how; "nothing is stored just to be stored; we clean as we
go".

Tomas, 2026-11-29, in the talk:

- During the rewrite the release tier runs rarer than weekly.
- He raised the repository's cache settings to 365 days and 50 GB, so a
  cache stays warm past 7 days: "we will try to maintain under 10gb", and
  he is ready to pay up to $2.80 a month (40 GB at $0.07) "if it helps in
  long run and all actions are faster", though he doubts it will be needed.

So the usual run is warm, and a cold run happens when a compiler or a
submodule's pin changes. This spec designs for the warm run first.

What was measured (2026-11-29, runs 10 and 11, the issue's comments):

- A warm `macos-checks` takes 41 minutes. 29 of them run the Python tests
  five times: `full test` 4.2, `test-all` with coverage 5.9, then Python
  3.12, 3.13 and 3.14 at 5.6, 5.8 and 7.5. Three of the five are Python
  3.12, and `test-all` and the three Pythons run on one core. The three
  DuckDB builds together take under a minute.
- The two Linux wheels take 16 and 20 minutes every run, warm or cold:
  cibuildwheel builds in a container and nothing of it is cached. Every
  other job ends within 7 minutes.
- A cold `macos-checks` takes 99 minutes, 49 of them building DuckDB three
  times.
- `actions/cache` saves only when a job succeeds, so a failed cold run
  leaves the next run cold too. `restore-keys` can restore build folders of
  another compiler (step 3's review). The key holds all of
  `pyproject.toml`, so an edit of a ruff or pytest setting makes every
  build cache cold.
- Cache storage is 6.88 GB in 26 caches, about 3.1 GB of it stale: build
  caches of earlier keys, CodeQL's cache of each commit scanned, and uv's
  own caches of an earlier `uv.lock`. With 365 days, none of it expires by
  itself within a year.
- GitHub's rule (its docs, read 2026-11-29): 10 GB a repository is
  included; with a limit set above it and a $0 budget, the cache turns
  read-only as soon as storage passes 10 GB, until it is back under.
- On the Mac, uv's shared cache holds 549 sqlearn wheels, 6.7 GB, one for
  each commit built; `engine/build/` 2.0 GB, `build/` 0.66 GB, `.venvs/`
  4.1 GB. Nothing removes a build folder no build uses any more, and two
  such folders hid a failure on 2026-11-29 (`54a0bba`).

## 2. Goals, non-goals, anti-goals

**Goals**

- Every store (a cache, a build folder, an environment, an artifact) has a
  named owner, a bound and a rule that removes it, on GitHub and on the
  Mac, written on one page.
- The cleaning runs by a recipe or a workflow step, not by memory, and
  keeps the cache storage under 10 GB.
- A warm `macos-checks` drops from 41 minutes to about 25, and a warm Linux
  wheel from 16 to 20 minutes to a few (estimates from run 11's log, to be
  measured).
- A failed run leaves the next run its cache, and an edit of a lint or
  test setting does not make the caches cold.
- Each job's time is recorded cold and warm, before and after.

**Non-goals**

- One DuckDB build shared by the wheel and the SQL tests' program, beyond
  the one flag of §4.6: it needs a build folder moved or DuckDB built as a
  library, and now pays off only on a cold run. It is
  [issue #91](https://github.com/glaucis/sqlearn/issues/91), with what
  §4.6 records (ruling 3).
- A light workflow that runs only what changed (the issue's item 4): it
  needs its own design, since the checks' records are tied to the place
  they ran in. Left for a later issue.
- A larger runner: billed by the minute, public repository or not.
- Windows (#89): its rows join the page when its jobs exist.
- A scheduled run: nothing runs by itself before `1.0.0`.

**Anti-goals**

- The workflow and `just verify` drifting apart: the macOS jobs stay the
  three parts of `just verify`, the same recipes here and on GitHub.
- A cache that can serve objects or build folders of another compiler,
  another DuckDB or another flavour.
- A cleaning step that removes something a build still needs, or anything
  that is not rebuilt by a recipe.
- The release tier checking less than spec §3.5 of
  [the Phase 1 spec](native-engine-phase-1.md) asks: the whole suite on
  Python 3.12, 3.13 and 3.14 on macOS. Every test that runs today still
  runs, the hooks' tests included.
- The cache storage passing 10 GB by neglect: with the $0 budget that
  turns every cache read-only.

## 3. Approaches

- **A. Same jobs, each made fast (chosen, Tomas, 2026-11-29).** The
  workflow keeps its shape; the tests run fewer times and in parallel, the
  cache survives a failed job, the Linux wheels get a cache. Small pieces,
  each measured and merged on `main`.
- **B. Build once, then fan out.** A first job per platform builds the
  wheel; test jobs download it. Not chosen: the workflow would stop
  mirroring `just verify`, and the checks read the build folder of the
  machine they run on, which a downloaded wheel has not (the kind of
  difference behind `54a0bba`). Its "one Python per job" can be added
  later if A's measured times are not enough.
- **C. Keep the caches alive with a weekly run.** Dropped: nothing runs by
  itself before `1.0.0`. Tomas's 365 days does what it was for.

## 4. The design

Six pieces, in this order, each its own commit or few on `main`, each with
its measurement. Both workflows use the setup action
(`.github/actions/setup`), the release tier and the site
(`.github/workflows/site.yml`, on every push to `main`): what changes there
changes for both, and the site's runs are measurements that cost no extra
run.

### 4.1 The stores page and the cleaning here

- A page, `docs/architecture/stores.md` (spec's call on the name), with one
  row per store: where it is, what creates it, its key, its bound, what
  removes it. GitHub's stores and the Mac's, each platform on its own line.
  §5 is its first content.
- `just stores` prints the Mac's rows with today's sizes and ages.
- `just clean-stale` removes what is stale and rebuilt by a recipe:
  - a wheel's build folder under `build/` (`cpython-*`,
    `coverage-cpython-*`) that is not this Python's: the folders that hid
    `54a0bba`'s failure. The audit's own folders (`build/audit`,
    `build/audit-self`) and the profiles stay;
  - a preset folder under `engine/build/` nothing has built for 14 days
    (spec's call on the number);
  - an environment under `.venvs/` unused for 14 days;
  - uv's cached sqlearn wheels of earlier commits. The builder first
    establishes what `uv cache clean sqlearn` removes (the wheels are under
    `sdists-v11/editable/`); if it does not reach them, the recipe names
    the folder and what does. The next `uv sync` relinks the module from
    `build/`, which stays.
- `just clean` also removes `build/` and `engine/build/`: its comment says
  "build output" and it leaves both today (ruling 2; it costs one cold
  DuckDB build, so `clean-stale` is the everyday one).
- `just done` prints a warning with a `Fix:` line when a stale folder is
  there, as `sweep-stale` does for an old sweep. It removes nothing by
  itself (spec's call: a recipe deletes, a check only says).
- uv's shared cache as a whole (43 GB, every project's, the buckets of
  earlier uv versions among it) is Tomas's: the page names
  `uv cache prune`, and no recipe of sqlearn's runs it.

### 4.2 The cleaning on GitHub

- **CodeQL's caches off** (`trap-caching: false`): the job builds sqlearn's
  own C++ alone in under 2 minutes, and each scan leaves 219 MB.
- **uv's caches**: measure a job with `setup-uv`'s cache off. Restoring
  288 MB took 26 seconds in run 11, about what the downloads take. If the
  job is no slower, the cache goes (spec's call: off unless the measurement
  says otherwise).
- **Artifacts kept 7 days**, not 90 (`retention-days`): a release's wheels
  and maps are attached to the GitHub Release, which keeps them; a run
  without a tag is read within days or never.
- **A cleaning job**, last in the release tier, the only one with
  `actions: write`, run when the other jobs have ended, passed or not. Its
  rule, `just clean-github-caches`, runnable here too with `gh`:
  - on `main`, for each platform and job, it keeps the caches of today's
    hash (§4.3) and deletes those of every other;
  - it deletes every cache of another ref: a tag's or a branch's run reads
    `main`'s caches and saves none (§4.3);
  - it prints the storage left, and fails above 8 GB (spec's call), so
    the 10 GB is never met by surprise.
- The site workflow gets no cleaning job and no new permission: its one
  cache of an earlier hash waits for the next release tier or for the
  recipe run here.
- Runs and their logs stay GitHub's, at its 90 days: named on the page.

After it, the live caches are the seven build caches, about 2.4 GB. Windows
adds its own with #89. Storage past 10 GB is then a measured need, put to
Tomas with its number, and it needs his Actions budget above $0 (§7).

### 4.3 The cache: saved after a failure, never across a compiler

- **The hash** holds what the build tools cannot see change: each
  compiler's identity and the submodules' pins. That is today's compiler
  stamp, `.gitmodules` and the submodules' commits, and LLVM's version
  beside them, since Homebrew's LLVM and apt.llvm.org's move without the
  stamp noticing. `pyproject.toml` leaves the hash: CMake and ninja see a
  changed flag or define themselves, and ccache keys on the command
  (spec's call). The builder checks that claim on the build settings in
  `[tool.scikit-build]` before relying on it, and keeps in the hash
  whatever the tools do not see.
- **Two caches at most for a platform, job and hash**: `…-<hash>`, saved
  by a job that passed, and `…-<hash>-partial`, saved by one that failed
  when neither exists yet. A job restores the first, else the second, and
  nothing of another hash: no `restore-keys` prefix. A job that passes
  after restoring a partial one saves the full one; the cleaning job
  removes the partial.
- The setup action restores; a second action, called last in each job with
  `if: always()`, saves. Both workflows call it.
- Only a run on `main` saves. A release is started on its tag, whose
  caches no run on `main` could read; it restores `main`'s.
- Considered: a run id in the key, so each run saves anew. Not chosen: the
  site runs on every push and would add a cache each time.

### 4.4 The Python tests: 3.12 once, and in parallel

Today `verify-checks` runs, on Python 3.12: `full test` (the C++ groups,
then every Python set: fast tests in parallel, serial ones, the slow tier;
4.2 minutes), `test-all` (every test with coverage and the 95 % gate, on
one core; 5.9), and the 3.12 leg of `test-python-versions` (a fresh
environment exactly as the lock, every test but the hooks', one core;
5.6). Then 3.13 (5.8) and 3.14 (7.5).

- `test-python-versions` runs its passes as `full test` does: the fast
  tests in parallel, the serial ones alone, the slow tier.
- On the release tier one Python 3.12 run carries everything the two do
  today: every test, the hooks' included, the coverage and its gate, in an
  environment exactly as the lock. `test-all` stays a recipe for use here.
- `verify-checks` stops running the Python sets inside `full test` and
  keeps its C++ part: that was the third 3.12 run (Tomas, 2026-11-29,
  ruling 1 of §7). The cost he accepted: a test that passes by luck has
  one run on 3.12 to show itself, not three.

### 4.5 The Linux wheels

- ccache inside cibuildwheel's container, its directory mounted from the
  runner and saved with the job's cache, under the same key rule as §4.3
  and with the compiler check `engine/cmake/ccache.cmake` sets. The
  container's GCC is the compiler in that job's hash.
- The job skips the LLVM install it does not use (a `tools` input of the
  setup action).
- Measured warm and cold; dropped if warm shows no gain.

### 4.6 The SQL tests' program takes the wheel's deployment target

- The `sqllogic` preset gets `CMAKE_OSX_DEPLOYMENT_TARGET=27.0`: it should
  test what ships. 281 of the 285 files the two builds share differ by
  that flag alone, so the sources compiled from DuckDB's tree as they are
  (about 120) can then be served by ccache.
- The rest is not in this spec. DuckDB's unity sources (165 of the 285)
  are generated into each build folder with includes relative to it
  (`../../../../../../engine/duckdb-python/…` in the wheel's,
  `../../../../../../duckdb-python/…` in the SQL tests'), so their text
  differs, and a ccache base directory would make paths relative to two
  different working directories. A hit needs both build folders at the
  same depth from `engine/`, which moves one of them (the licence check,
  `validation/_ctest.py`, `validation/_groups.py`, `pyproject.toml` and
  the workflow name those paths), or DuckDB built once as a library both
  link. Either is its own decision, in #91.
- `ccache --show-stats` after each build goes into the job's summary, and
  stays: it is how the hit rate is known, here and for that later issue.
- The coverage wheel stays a build of its own: Homebrew's clang with its
  own libc++, another compiler.

## 5. Each store's owner, bound and cleaner

The page's first content. "Today" is what removes it now; "After" is this
spec.

| Store | Created by | Bound | Today | After |
| --- | --- | --- | --- | --- |
| GitHub: build caches | the setup action | two per platform, job and hash | GitHub: 365 days unused, or 50 GB | the cleaning job keeps today's hash |
| GitHub: CodeQL's caches | `codeql-action` | none | GitHub: 365 days | not created |
| GitHub: uv's caches | `setup-uv` | one per `uv.lock` | GitHub: 365 days | not created, if no slower |
| GitHub: artifacts | the `wheels` job | three a run | GitHub: 90 days | GitHub: 7 days |
| GitHub: runs and logs | each run | none | GitHub: 90 days | the same |
| Mac: `build/` | `uv sync`, `audit-groups` | this Python's two folders, the audit's | nothing | `clean-stale`, `clean` |
| Mac: `engine/build/` | `build-engine`, the presets | one folder a preset | nothing | `clean-stale` (14 days), `clean` |
| Mac: `.venvs/` | `test-python-versions`, `audit-groups` | one a Python, one for coverage | `clean` | `clean-stale` (14 days), `clean` |
| Mac: `.venv/` | `uv sync` | one | nothing | `uv sync` remakes it; named, not cleaned |
| Mac: ccache (shared) | every build | 5 GiB | ccache, at its limit | the same |
| Mac: uv's sqlearn wheels (shared) | `uv sync`, one a commit | none | nothing | `clean-stale` |
| Mac: uv's cache, the rest (shared) | every project | none | nothing | Tomas: `uv cache prune` |
| Mac: the checks' records, in `.git` | each check | each keeps its newest few | the checks | the same |

## 6. Constraints

- No benchmark runs for this (ADR 0072). A cold DuckDB build on the Mac
  loads every core for minutes: the builder asks Tomas before one. The
  measurements are runs on GitHub's free runners, started by hand, one job
  at a time where one job is enough (`-f jobs=<job>`), and the site's own
  runs.
- A workflow change is tried on GitHub before it is called done: `just
  done` cannot see it. `actionlint` is not installed here.
- The submodules are never edited. DuckDB's and duckdb-python's options
  are set from our CMake files.
- The workflows' permissions stay `contents: read`, the cleaning job's
  `actions: write`, CodeQL's `security-events: write` and the site's Pages
  permissions aside.
- ccache must never serve one compiler's objects to another: the compiler
  check by `--version` stays (`engine/cmake/ccache.cmake`), and the mutate
  flavour stays without ccache.
- A rule that every store has an owner and a clean-up rule is a decision
  that shapes the system: it gets an ADR (spec's call).
- Behaviour changes update the docs that describe them
  (`docs/architecture/testing.md`, `setup.md`, `workflow.md`), and
  `HANDOFF.md` and the issue in the same commits.

## 7. Tomas's rulings

1. **The third Python 3.12 run** (§4.4): drop the Python sets from
   `verify-checks`' `full test`, or keep them. Dropping saves about 4
   minutes a run. Nothing stops running: the one 3.12 run has every test
   and the same three passes. **Ruled: drop (Tomas, 2026-11-29).**
2. **`just clean` taking `build/` and `engine/build/`** (§4.1), with
   `clean-stale` as the everyday recipe. **Ruled: yes (Tomas,
   2026-11-29).**
3. **The shared DuckDB build left out** (§4.6, the non-goals). With caches
   kept a year it saves about 17 minutes only on a cold run, and it needs
   a build folder moved or DuckDB built as a library. **Ruled: its own
   issue, #91, not this work (Tomas, 2026-11-29).**

Yours to set, only if storage is ever wanted past 10 GB: the organisation's
Actions budget above $0 (about $3 a month covers the 50 GB). Until then a
limit of 50 GB with a $0 budget means read-only past 10 GB, which the
cleaning job's 8 GB check guards.

## 8. Left to the builder

- The recipes' names and output, the page's wording, the ADR's text.
- How the cleaning job lists and deletes caches (`gh cache`, or the API).
- The order of commits inside a piece, and which GitHub run proves each.
- How the hash gets LLVM's version, and how `test-python-versions` reuses
  the sets' passes and carries the coverage.
- How ccache's directory reaches cibuildwheel's container.

## 9. Done when

- The page names every store, its owner, its bound and what cleans it, on
  GitHub and here, and `just stores` prints the Mac's.
- The cleaning runs by `just clean-stale` and the workflow's cleaning job,
  and after a whole release tier the storage is under 8 GB.
- The issue holds each job's time, cold and warm, before and after.
- A warm `macos-checks` is measured at or under 28 minutes, or the issue
  says why not and what was tried.
- `just done` passes, and one whole "Release tier" run is green.
