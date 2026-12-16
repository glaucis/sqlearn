---
type: question
tags: [ci, caching, github-actions, ccache, macos, build-performance, wheels]
summary: "An archived write-up for Tomas of the CI cache investigation in issue #90: what works, what fails, measured run times and storage, and open decisions, with appendices of every run."
related: [docs/architecture/stores.md, docs/specs/archived/actions-and-caches.md, validation/_github_caches.py, validation/_stores.py]
mdindex: [type=1f5087, tags=85d88b, summary=f1924c, related=12b541, qmd=fd2e61]
qmd: {metadata: {type: question, tags: [ci, caching, github-actions, ccache, macos, build-performance, wheels], archived: true}}
---
# The caches: what works, what fails, and why

Archived on 2026-12-08: answered: #90, #93 to #96 closed; the old cache layers
are gone with the move to Bazel (#106), and #91 stays open on its own.

Written on 2026-11-29, at the end of
[issue #90](https://github.com/glaucis/sqlearn/issues/90), for Tomas to read
and discuss. It says what was tried, what the runs on GitHub showed, and what
is left to decide. [The stores page](../../architecture/stores.md) is the
reference for what is stored and who cleans it; this page is the story and
the open questions.

Every number here was measured on 2026-11-29 and names its run. Where a
thing was not measured or not checked, it says so.

## 1. The short version

- **A warm run of the whole release tier takes 23 minutes, against 43
  before.** Its longest job, `macos-checks`, takes 22.9 minutes against 41.
- **Almost all of that gain is not from caching.** It is from running the
  Python tests on Python 3.12 once and not three times, and in parallel.
  The caching was already saving the builds; what it gained is that it now
  survives a failed job, is never restored for the wrong compiler, and is
  cleaned.
- **Cache storage is 2.3 GB, against 6.88 GB before.** Nothing stale is
  left but two empty caches (§5.4).
- **A cold run is still about an hour** for `macos-checks`, and the two
  Linux wheels are cold on every run. Neither was solved.
- **Three things the design expected did not work**: a compiler cache for
  the Linux wheels (§5.1), ccache sharing files between two DuckDB builds
  (§5.2), and leaving all of `pyproject.toml` out of the cache key (§5.3).
- **Both runs on the Mac are done.** The final `just done` passed on
  `f464135`. The first real `just clean-stale` found that the `uv cache
  clean sqlearn` it ran cannot run under the recipe's own `uv run`, and that
  run on its own it does not reach the cached sqlearn builds (§6, #93).
  Nothing waits but the decisions of §8.

## 2. How the cache works, in plain words

Think of a notebook the runner keeps between runs. On the first run it
builds everything and writes the results into the notebook. On the next run
it reads the notebook and skips the building.

**What is in the notebook.** Three folders, saved together as one cache:

| Folder | What it holds | What it saves |
| --- | --- | --- |
| ccache's directory | each compiled file, by what was compiled | compiling the same file twice |
| `build/` | the wheel's build: DuckDB with sqlearn inside | the wheel's 9 to 17 minutes |
| `engine/build/` | each preset's build: tests, sanitizers, the SQL tests' program | minutes for each preset |

**Which notebook a job reads: the key.** A cache has a name, its key:

```text
build-macOS-ARM64-macos-checks-10eb21c2d641d7aa7264b20ef07ef48d461f69fe
      └ system ┘└ chip┘└── job ──┘└────────────── the hash ──────────────┘
```

The first three parts are the *slot*: one notebook for each system,
processor and job. The hash is a fingerprint of everything that, if it
changed, would make the notebook wrong or useless:

| In the hash | Why |
| --- | --- |
| The C++ compiler's version, and the macOS SDK's | ninja cannot see a compiler change: it would reuse the old compiler's objects |
| LLVM's version | the same, for the sanitizer and coverage builds; Homebrew's LLVM moves without notice |
| The submodules' pinned commits and `.gitmodules` | another DuckDB is another build |
| The build settings in `pyproject.toml` (`[tool.scikit-build*]`) | a setting that is removed stays in CMake's cache (§5.3) |
| `engine/CMakePresets.json` | a preset change rebuilds much, and a notebook is written once (§5.3) |

Not in the hash, on purpose: the rest of `pyproject.toml` (ruff, pytest and
so on), and sqlearn's own sources. Before, any edit of `pyproject.toml` made
every cache cold.

**Reading and writing.**

1. At the start a job asks for the notebook with exactly its key. If there
   is none, it asks for the one named `<key>-partial`. Nothing else: never
   a notebook of another compiler.
2. At the end, whatever happened:
   - the job passed and had no full notebook: it saves one, under the key;
   - the job failed and had no notebook at all: it saves what it built so
     far, as `<key>-partial`, so the next try does not start from nothing;
   - otherwise it saves nothing. A cache on GitHub cannot be overwritten.
3. Only a run on `main` saves. A run on a tag or a branch reads `main`'s.

**Cleaning.** The last job of the tier, `clean-caches`, deletes every build
cache that is not of its slot's newest hash, the partial one once a full one
exists, the kinds no longer made (CodeQL's, uv's), and every cache of
another branch or tag. It leaves alone, and prints, any cache it does not
know. It fails if more than 8 GB is left, so the free 10 GB is never met by
surprise.

**An example.** Apple updates the compiler on GitHub's Mac image on a
Tuesday:

- The hash changes, so Tuesday's run finds no notebook: every macOS job is
  cold, about 20 minutes each and about an hour for `macos-checks`. Each
  saves a new notebook when it passes. If `macos-checks` fails halfway, it
  saves a partial one.
- The cleaning job deletes Monday's notebooks, which nothing can use again.
- Wednesday's run is warm.

## 3. Each platform

| | macOS arm64 | Linux x64 | Linux arm64 | Windows |
| --- | --- | --- | --- | --- |
| Runner | `xcode-27` (macOS 27) | `ubuntu-24.04` | `ubuntu-24.04-arm` | none yet (#89) |
| Compiler that ships | Apple clang 21 | GCC 14 | GCC 14 | MSVC, planned |
| Other compiler | Homebrew LLVM 23 | LLVM 23 (apt.llvm.org) | LLVM 23 | |
| ccache on the runner | 4.14.3 (Homebrew) | 4.9.1 (apt) | 4.9.1 (apt) | not known |
| Jobs that keep a cache | `macos-checks`, `macos-engine`, `macos-mutate`, `wheels` | `linux`, and the site's build | `linux` | |
| Jobs that keep none | | `wheels`, `codeql` | `wheels` | |
| Cache sizes | 470, 560, 156, 116 MB | 423 MB, 151 MB | 415 MB | |
| Works | everything | everything but the wheels' cache | the same | not tried |

Why two kinds of job keep no cache:

- **`codeql`** must watch the compiler compile. A restored build would make
  the build a no-op and CodeQL would see nothing. This was so before.
- **The Linux `wheels`** are built by cibuildwheel inside a container
  (`manylinux_2_28`), which cannot use the runner's cache folders, and the
  one way tried to give it a compiler cache fails (§5.1).

Windows: nothing exists yet. Not known: how long a cold DuckDB build takes
with MSVC, how well ccache works with MSVC, and which recipes need a
Windows form. Each platform added brings its own caches (two jobs' worth is
roughly 0.5 to 1 GB, by what Linux uses).

## 4. What works, and how it is known

Each line was seen on GitHub's own runners, not only in tests.

| What | Seen in |
| --- | --- |
| A cold job finds no cache, builds, and saves a full one when it passes | run `46285784652`, every job |
| A warm job restores its cache by the exact key and saves nothing | run `46291227540`, every job |
| A job that fails with nothing restored saves a partial cache | run `46295206013` (the Linux wheels), run `46300063853` (the `linux` legs) |
| The next run restores the partial cache, passes, saves the full one, and the cleaning job deletes the partial one | run `46305764593` |
| The cleaning job deletes old keys and retired kinds and leaves what it does not know | run `46285784652`: 12 build caches and CodeQL's 8 deleted, uv's 6 printed as nobody's |
| The cleaning job's token (`actions: write` on that one job) is enough | the same |
| Python 3.12 once, with coverage and the hooks' tests, in a fresh environment; the 95 % gate reached | run `46295199223`: "Total coverage: 100.00%" |
| Without uv's own cache, setup is no slower | run `46295212755`: the step 1 to 2 s, the downloads 3 to 6 s; with it the restore alone took 5 to 20 s |

Two safety rules, held by tests and by the final review:

- **A wrong cache is never restored.** GitHub also matches a key as a
  *prefix* when there is no exact hit (its documentation says so). So an
  empty hash would have matched any compiler's cache. The step that makes
  the hash now fails the job unless it printed 40 hex characters.
- **Nothing outside its stores is deleted**, on GitHub or on the Mac: a
  failed listing deletes nothing, a symlink is never followed, and only
  folders a recipe rebuilds are removed.

## 5. What fails, or does not pay, and why

### 5.1 A compiler cache for the Linux wheels: fails

- **Tried:** install ccache inside cibuildwheel's container and point it at
  a folder on the runner, which the container sees under `/host`.
- **What happened:** the only ccache `manylinux_2_28` offers is 3.7.7, from
  EPEL 8. With the image's GCC 14 every compile fails:
  `cc1plus: error: to generate dependencies you must specify either '-M' or
  '-MM'` (run `46295206013`, both processors, 2.4 minutes).
- **Why:** not established beyond that: ccache 3.7.7 is from 2020 and the
  compiler is from 2024. The `/host` folder and the install themselves
  worked.
- **Now:** the piece is removed. The Linux wheels build cold, 16 to 25
  minutes each, as before.
- **Options:** a current ccache in the container by a pinned download with
  a checked digest, as `fetch-mull` does for Mull; or leave them cold on
  purpose, since a release wheel built from nothing is a defensible rule.
  The wheels are not the tier's longest job, so the gain is small.

### 5.2 ccache sharing between two DuckDB builds: does not happen

- **The idea:** `macos-checks` builds DuckDB three times: in the wheel, in
  the SQL tests' program, and in the coverage wheel. The first two use the
  same compiler, and 281 of their 285 common files differed by one flag.
  With that flag made the same, ccache was expected to serve about 120
  files of the second build from the first.
- **What happened:** in a cold `macos-checks`, ccache hit 13 of 1,642
  compiles (run `46300063853`).
- **Why:** two reasons, the first measured, the second not.
  - DuckDB's 165 "unity" sources are generated into each build folder with
    paths relative to it, so their text differs between the two folders.
    Read in the files.
  - Why the other 120 miss too is not established. Include paths under
    each build folder are the likely cause.
- **Now:** the flag stays, because the SQL tests should test the build
  that ships (macOS 27). It buys no speed.
- **Options:** [issue #91](https://github.com/glaucis/sqlearn/issues/91):
  put both build folders at the same depth, or build DuckDB once as a
  library both link. It saves about 13 to 17 minutes, on a cold run only.
- **The third build** (the coverage wheel) uses Homebrew's clang with its
  own libc++, another compiler: it can never share with the other two as
  it is.

### 5.3 A cache is written once and never refreshed

This is the finding with the longest reach.

- **What it means:** a job saves a full cache only when it had none. After
  that, whatever the job rebuilds is thrown away at the end of the run.
- **What it cost:** when the `sqllogic` preset gained a flag,
  `macos-checks` rebuilt DuckDB's test program (14.3 minutes, run
  `46295199223`) and would have done so in every run, since the full cache
  was there and was not replaced.
- **Fixed for that case:** the presets file is in the key, so a preset
  change makes a new key and a new cache. The same reason keeps the build
  settings of `pyproject.toml` in the key: a setting removed there stays
  in CMake's own cache (`CMakeCache.txt`) in the restored folder, so the
  restored folder would be built with a setting that no longer exists.
  The design had meant to leave all of `pyproject.toml` out.
- **Not fixed:** sqlearn's own sources are not in the key. Each run
  compiles whatever changed since the cache was saved. Today that is
  seconds. It grows with the engine, all through the rewrite, until a
  compiler or a pin changes the key.
- **An option, not designed:** save a fresh cache when a job's ccache
  misses pass a number. The statistics each job prints are that run's own
  (they are reset after the restore), so the growth can be watched first.

### 5.4 A slot whose job is gone keeps its last cache

- The cleaning rule keeps the newest hash of every slot. It has no notion
  of a slot nobody writes any more.
- Two such caches exist now, both empty (0 MB): the partial caches the
  Linux wheels saved before their cache was turned off.
- A renamed or removed job would leave its last cache, of real size, until
  GitHub's retention removes it.
- **Options:** delete those two by hand once; a rule that knows the live
  slots (the workflow's own job list); or an age limit, which would also
  remove live caches after a long pause.

### 5.5 A cold run is still about an hour, and runners vary twofold

- Cold `macos-checks`: 56.9 minutes in run `46285784652`, 65.1 in run
  `46300063853`, and 99 in run 10 before this work. Nothing in this work
  makes a cold build faster: the difference is the runner.
- The same cold build of the SQL tests' program took 6.4, 12.5 and 14.3
  minutes in three runs on the same day.
- So a difference of a minute or two between two runs means nothing, and
  one run is not a measurement of a small change.
- A cold run comes when the compiler image, LLVM, a pin, the build
  settings or the presets change. With the cache kept 365 days it no
  longer comes just because a week passed.

### 5.6 Caches that were not worth keeping

| Cache | Size | Why it went |
| --- | --- | --- |
| uv's download cache (`setup-uv-…`) | 1.47 GB in 6 | restoring it took 5 to 20 s; downloading afresh takes 3 to 6 s |
| CodeQL's (`codeql-trap-…`) | 1.75 GB in 8, one a commit | that job builds sqlearn's own C++ alone in under 2 minutes |

### 5.7 Things about GitHub's cache worth knowing

| Fact | Where from | Why it matters |
| --- | --- | --- |
| A key is matched exactly, then as a prefix | GitHub's documentation, read 2026-11-29 | an empty or short key restores another key's cache: hence the guard |
| A cache cannot be overwritten | the same | hence "saved once", §5.3 |
| A run reads the caches of its own branch and of `main` only | the same | a long branch would be cold every time: hence Windows on `main` (#89) |
| 10 GB a repository is free. With the limit set higher and a $0 budget, the cache turns read-only past 10 GB | the same | your 50 GB limit gives no room until the Actions budget is above $0 |
| Retention is set to 365 days. One page gives 90 days as the most a public repository can set | the API took 365; not tested | whether a cache here outlives 90 days is not established |
| The usage figure of the API lags the list of caches by minutes | seen in run `46285784652` | read the list, not the total, right after a clean |
| A failed command inside `"$(…)"` in an argument does not fail a `run:` line | checked in bash | how the empty hash would have slipped through |

## 6. On the Mac

`just stores` prints what is stored. On 2026-11-29:

| Store | Size | Cleaned by |
| --- | --- | --- |
| `build/` | 0.7 GB | `just clean-stale` (another Python's wheel build), `just clean` |
| `engine/build/` | 2.2 GB | `just clean-stale` (unused 14 days), `just clean` |
| `.venvs/` | 4.4 GB | the same |
| `.venv/` | 1.2 GB | nothing; `uv sync` remakes it |
| ccache | 3.2 GB of 5 | ccache itself |
| uv's cached sqlearn wheels | 7.7 GB (by `just stores`, earlier that day) | nothing (#93) |
| uv's cache, the rest | 39.4 GB | yours: `uv cache prune` |

- **What works:** the listing; the stale rule on test folders; `just done`
  printing a warning with a `Fix:` line when something is stale. Today
  nothing is.
- **What the first real `just clean-stale` found** (22:18 UTC, Tomas's
  go-ahead): no folder was stale, so none was removed. The `uv cache clean
  sqlearn` it then ran, from inside the recipe's `uv run`, waited for uv's
  cache lock, which that `uv run` holds, and failed after 300 seconds; the
  recipe exited 1, and nothing was deleted. Run on its own, outside `uv
  run` (uv 0.13.10), `uv cache clean sqlearn` removed 151 files (107.7 MiB)
  in under a second, and did not reach the builds: before and after,
  `sdists-v11/` held 581 `sqlearn-*.whl`, 7.3 GB, under
  `sdists-v11/editable/<a folder for each project path>/<a folder for each
  cache key>/`, about 19 MB a wheel; 15 project folders, the largest
  4.2 GB with 279 builds. Whether `uv cache prune` removes them is not
  known: it was not run, since it works on the whole shared cache.
  `clean-stale` now runs no `uv cache` command that changes the cache or
  waits for its lock (it only asks uv where the cache is), and names the
  builds' folder, count and size; no recipe removes them (#93).
- **What the final review caught:** from 2026-12-11 the stale rule would
  have named Mull's downloaded tools and two folders clang-tidy uses, and
  `clean-stale` would have deleted and re-fetched them every two weeks.
  Fixed before it could happen.
- **A trap this work met:** two build folders of another Python
  (`build/cpython-313`, `-314`) made tests pass here that failed on
  GitHub. `clean-stale` removes such folders.

## 7. The numbers

Minutes, each job from its start to its end.

| Job | Before, warm | After, warm | After, cold |
| --- | --- | --- | --- |
| `macos-checks` | 41 | 22.9 | 65.1 |
| `macos-engine` | 7 | 4.7 | 17.9 |
| `macos-mutate` | 6 | 5.6 | 19.8 |
| `linux` x64 | 5 | 7.0 | 22.6 |
| `linux` arm64 | 6 | 6.9 | 21.8 |
| `wheels` macOS | 4 | 3.9 | 19.9 |
| `wheels` Linux x64 | 20 | 16.3 | 24.9 |
| `wheels` Linux arm64 | 16 | 16.7 | 15.9 |
| `codeql` | 5 | 5.9 | 4.9 |
| The whole run | 43 | 23 | 65 |

Before: run 11. After, warm: run `46306507204` (21). After, cold: run
`46300063853` (19). The last run, 22 (`46313866243`), warm on the final
code, took 25.9 minutes with `macos-checks` at 25.5: the same, within a
runner's spread. Remember §5.5 when reading a small difference.

Where `macos-checks` went from 41 to 23:

| Part | Before | After |
| --- | --- | --- |
| The Python tests | 29 (five runs, three of them Python 3.12) | 11.5 (three runs, each with a parallel pass) |
| Everything else | 12 | 11 |

Storage: 6.88 GB in 26 caches before; 2.3 GB in 9 after.

## 8. For you to decide

Each with what I would do, and why.

| # | Question | What I would do |
| --- | --- | --- |
| 1 | Run the final `just done` on the Mac? It rebuilds DuckDB's test program once, minutes on every core. #90 stays open until it passes | answered: it ran on 2026-11-29 and passed on `f464135` (387 seconds; the `sqllogic` program rebuilt, its tests passed) |
| 2 | Run the first real `just clean-stale`? It settles what `uv cache clean sqlearn` removes (7.7 GB at stake, all rebuilt by `uv sync`) | answered: it ran on 2026-11-29; `uv cache clean sqlearn` cannot run under the recipe's `uv run`, and on its own it does not reach the builds (§6); now #93 |
| 3 | A cache that refreshes itself when it has gone stale (§5.3, #94)? | not yet: watch the per-run misses through the rewrite's first group, then design it if they grow |
| 4 | The two empty caches of dead slots, and a rule for dead slots (§5.4, #95)? | delete the two by hand; add the rule with #89, which adds and renames jobs |
| 5 | The Linux wheels: a pinned newer ccache, or cold on purpose (§5.1, #96)? | cold on purpose, and say so as a rule: a release wheel is built from nothing |
| 6 | The 50 GB limit with a $0 budget (§5.7)? | leave both: 2.3 GB is far from 10 GB, and the cleaning job fails at 8 |
| 7 | The shared DuckDB build, #91: when? | after the rewrite's first group; it helps cold runs only |
| 8 | The review of the two tooling proposals, #92: before or after #89? | before: it decides how #89's recipes and jobs are named |
| 9 | Should anything run by itself (a push, a schedule)? The rule today is that nothing does before `1.0.0` | not decided here; the proposals of #92 ask it, and warm runs of 23 minutes make it cheaper than it was |
| 10 | uv's cached sqlearn builds, 7.3 GB with no cleaner (§6, #93): `uv cache prune` (not known to remove them; it works on the whole shared cache), the recipe deleting the old sub-folders itself (it reaches into uv's own layout, which changes with uv's versions), building fewer (the commit out of uv's cache key; the installed version would lag the commit), or leaving them (6.7 GB that morning and 7.8 GB that evening of 2026-11-29: the size of `sdists-v11`, then `just stores`)? | to discuss |

## 9. Where things are

- **What is stored and who cleans it:**
  [`docs/architecture/stores.md`](../../architecture/stores.md).
- **The design and what differs from it:**
  [`docs/specs/archived/actions-and-caches.md`](../../specs/archived/actions-and-caches.md),
  its status line.
- **The decisions:** ADR 0082 (every store has an owner and a cleaner),
  ADR 0083 (Linux and Windows on GitHub alone).
- **The code:** `.github/actions/setup/action.yml` (the key and the
  restore), `.github/actions/save-cache/action.yml` (the saves),
  `validation/_github_caches.py` (the cleaning rule),
  `validation/_stores.py` (the Mac's stores), the recipes `cache-hash`,
  `clean-github-caches`, `stores`, `clean-stale`.
- **The measurements, run by run:** issue #90's comments. The shared
  DuckDB build: #91. Windows: #89. The tooling proposals: #92.
- **What #90 leaves unsolved:** #93 (uv's cached sqlearn builds have no
  cleaner), #94 (a build cache is saved once and never refreshed, so
  sqlearn's own sources compile again each run), #95 (the cleaning job
  keeps the last cache of a slot whose job is gone), #96 (the Linux release
  wheels build cold every run; the image's ccache 3.7.7 fails with its
  GCC 14).

## Appendix A. Every run of the release tier

All 22 runs the workflow has ever had, read from GitHub on 2026-11-29. Times
are UTC. Each cell is the job's minutes from its start to its end; `F`
failed, `C` cancelled, `-` not in that run. "Whole" is the run from its
creation to its last update. The run's page is
`https://github.com/glaucis/sqlearn/actions/runs/<id>`.

<!-- markdownlint-disable MD013 -->

| # | Id | Commit | Started | Whole | `macos-checks` | `macos-engine` | `macos-mutate` | `linux` x64 | `linux` arm64 | `wheels` macOS | `wheels` Linux x64 | `wheels` Linux arm64 | `codeql` | `clean-caches` | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `46185998290` | `93d6e89` | 11-28 20:21 | 13.4 | 2.4F | 2.5F | 2.2F | 13.4C | 13.3C | (a) | 13.3C | 13.3C | 4.5F | - | cancelled |
| 2 | `46187155075` | `51a5c28` | 11-28 20:34 | 31.3 | 2.6F | 2.6F | 2.5F | 31.1F | 22.2F | (a) | 16.7F | 16.1F | 4.8 | - | failure |
| 3 | `46191062568` | `1c2f848` | 11-28 21:20 | 30.5 | 30.4F | 16.9F | 21.3 | 20.0 | 21.1 | (a) | 17.8 | 17.8 | 6.1 | - | failure |
| 4 | `46195970825` | `073f762` | 11-28 22:18 | 48.1 | 48.1F | 25.4 | 19.0 | 5.6 | 5.9 | 19.3 | 17.6 | 16.6 | 4.4 | - | failure |
| 5 | `46203043738` | `8a4d3b0` | 11-28 23:44 | 51.1 | 51.0F | 6.5 | 5.1 | 5.7 | 6.1 | 3.4 | 17.7 | 16.4 | 6.4 | - | failure |
| 6 | `46230393696` | `d15ccaa` | 11-29 05:43 | 54.1 | 54.0F | 6.1 | 4.3 | 5.5 | 6.5 | 4.6 | 24.0 | 16.6 | 5.2 | - | failure |
| 7 | `46241092931` | `9c5f03d` | 11-29 08:07 | 64.2 | 64.1C | 5.6F | 4.9 | 6.4 | 6.1 | 3.9 | 20.2 | 17.0 | 4.9 | - | cancelled |
| 8 | `46249270362` | `196eb83` | 11-29 09:49 | 89.7 | 89.6F | 5.0 | 5.2F | 5.4 | 6.0 | 6.0 | 16.7 | 16.4 | 6.3 | - | failure |
| 9 | `46254674061` | `75d8af1` | 11-29 10:55 | 4.5 | - | - | 4.5 | - | - | - | - | - | - | - | success |
| 10 | `46259918209` | `54a0bba` | 11-29 11:59 | 99.3 | 99.2 | - | - | - | - | - | - | - | - | - | success |
| 11 | `46268731862` | `54a0bba` | 11-29 13:40 | 41.3 | 41.2 | 7.1 | 5.8 | 5.1 | 6.5 | 4.0 | 19.5 | 16.4 | 5.0 | - | success |
| 12 | `46274312910` | `cf0f555` | 11-29 14:42 | 6.2 | - | - | - | 5.3 | 6.1 | - | - | - | - | - | success |
| 13 | `46274315845` | `cf0f555` | 11-29 14:42 | 4.5 | - | - | 4.4 | - | - | - | - | - | - | - | success |
| 14 | `46285784652` | `8f77c7c` | 11-29 16:45 | 57.3 | 56.9 | 24.9 | 19.7 | 22.9 | 22.2 | 18.6 | 25.1 | 17.6 | 4.5 | 0.3 | success |
| 15 | `46291227540` | `8f77c7c` | 11-29 17:43 | 38.5 | 38.2 | 4.3 | 3.5 | 5.8 | 7.0 | 5.1 | 17.7 | 17.1 | 5.1 | 0.1 | success |
| 16 | `46295199223` | `ac4aba9` | 11-29 18:26 | 41.2 | 40.8 | - | - | - | - | - | - | - | - | 0.3 | success |
| 17 | `46295206013` | `ac4aba9` | 11-29 18:26 | 5.9 | - | - | - | - | - | 5.7 | 2.4F | 2.4F | - | 0.2 | failure |
| 18 | `46295212755` | `ac4aba9` | 11-29 18:26 | 9.7 | - | - | - | 6.0 | 6.0 | - | - | - | - | 3.5 (b) | success |
| 19 | `46300063853` | `d13517d` | 11-29 19:17 | 65.5 | 65.1 | 17.9 | 19.8 | 22.6F | 21.8F | 19.9 | 24.9 | 15.9 | 4.9 | 0.3 | failure |
| 20 | `46305764593` | `b858a25` | 11-29 20:18 | 7.1 | - | - | - | 5.7 | 6.5 | - | - | - | - | 0.3 | success |
| 21 | `46306507204` | `b858a25` | 11-29 20:26 | 23.2 | 22.9 | 4.7 | 5.6 | 7.0 | 6.9 | 3.9 | 16.3 | 16.7 | 5.9 | 0.1 | success |
| 22 | `46313866243` | `44f90aa` | 11-29 21:44 | 25.9 | 25.5 | 5.0 | 4.8 | 6.2 | 6.4 | 4.2 | 16.8 | 16.6 | 4.9 | 0.3 | success |

<!-- markdownlint-enable MD013 -->

(a) Runs 1 to 3 built the macOS wheel on other images (`macos-15`, then
`macos-26`), before the floor became macOS 27. (b) Most of those 3.5 minutes
were the job waiting for a runner, not the cleaning: the recipe itself took 3
seconds.

What each run was, and what it showed:

| # | What it was | What it showed |
| --- | --- | --- |
| 1 to 8 | Phase 1 step 3's bring-up, before this work (HANDOFF, "Step 3's first runs") | `macos-checks` had no cache until it first passed, since a failed job saved nothing: 30 to 90 minutes each time |
| 9 | `macos-mutate` alone | the mutation timeout's fix |
| 10 | `macos-checks` alone, cold | the 99 minutes this work started from; its first pass, so its first cache |
| 11 | the whole tier, warm | the "before" column of every table here: 41 minutes |
| 12, 13 | `linux`, and `macos-mutate`, alone | the platform check, before this work |
| 14 | the whole tier on the plan's tasks 1 to 5; cold, since the key's form was new | every job missed, built and saved a full cache; the cleaning job deleted 12 old build caches and CodeQL's 8, and left 3.8 GB |
| 15 | the same commit, warm | every job restored by exact key and saved nothing; the cleaning job deleted nothing |
| 16 | `macos-checks` alone on tasks 6 to 9 | the Python tests 12.8 minutes against 29; but DuckDB's test program rebuilt (14.3 minutes) after the preset change, and nothing saved (§5.3) |
| 17 | `wheels` alone | the Linux wheels fail with EPEL's ccache 3.7.7 (§5.1); both saved a partial cache, the first seen |
| 18 | `linux` alone | without uv's cache the setup is no slower; the cleaning job deleted uv's 6 caches and left 2.3 GB |
| 19 | the whole tier on the fixes; cold, since the key gained the presets | `macos-checks` cold in 65.1; 13 ccache hits of 1,642 (§5.2); the `linux` legs failed on a test of this work that found the runner's own ccache, and saved partial caches |
| 20 | `linux` alone, on the test's fix | restored the partial cache, passed in 5.7 and 6.5, saved the full one; the cleaning job deleted the partial one |
| 21 | the whole tier, warm | the "after" column: 23 minutes |
| 22 | the whole tier, warm, on the final review's fixes: the last run | 26 minutes, so the same as run 21 within a runner's spread; each job's ccache statistics are now that run's own (Appendix F) |

## Appendix B. Every run of the site workflow

The site builds on each push to `main`, on `ubuntu-24.04`, with the same
setup and the same cache as the tier's jobs (its slot is
`Linux-X64-build`). Its build job is the cheapest look at cold against
warm on Linux: about 2 minutes warm, 15 to 21 cold.

| # | Id | Commit | Started | Build, minutes | Why that long |
| --- | --- | --- | --- | --- | --- |
| 1 | `46184972585` | `1ff19f0` | 11-28 20:10 | 1.6, failed | the first try |
| 2 | `46185995753` | `93d6e89` | 11-28 20:21 | 20.8 | cold: no cache yet |
| 3 to 16 | `46187148731` to `46275373334` | `51a5c28` to `435619c` | 11-28 20:34 to 11-29 14:54 | 2.0 to 3.0 | warm |
| 17 | `46285775163` | `8f77c7c` | 11-29 16:45 | 18.4 | cold: the key's form changed |
| 18 | `46295191569` | `ac4aba9` | 11-29 18:25 | 2.1 | warm |
| 19 | `46300055925` | `d13517d` | 11-29 19:17 | 15.2 | cold: the key gained the presets |
| 20 | `46305758091` | `b858a25` | 11-29 20:18 | 2.8 | warm |

## Appendix C. The caches, snapshot by snapshot

Sizes as GitHub lists them (compressed). 1 GB is 1,000 MB here.

**Before, 2026-11-29 about 14:57: 6.88 GB in 26 caches** (6.41 GB that
morning).

| Kind | Key (shortened) | Caches | MB each | Total MB |
| --- | --- | --- | --- | --- |
| Build, `macos-checks` | `build-macOS-ARM64-macos-checks-5e00dd…` | 1 | 470 | 470 |
| Build, `macos-engine` | `…-macos-engine-5e00dd…` | 1 | 560 | 560 |
| Build, `macos-mutate` | `…-macos-mutate-5e00dd…`, `…-9507e8…` | 2 | 207, 156 | 363 |
| Build, `wheels` macOS | `…-wheels-5e00dd…`, `…-9507e8…` | 2 | 167, 116 | 283 |
| Build, `linux` x64 | `build-Linux-X64-linux-6ad5ce…`, `…-07d2f6…` | 2 | 424 | 848 |
| Build, `linux` arm64 | `build-Linux-ARM64-linux-6ad5ce…`, `…-07d2f6…` | 2 | 415 | 830 |
| Build, the site | `build-Linux-X64-build-6ad5ce…`, `…-07d2f6…` | 2 | 151 | 302 |
| CodeQL's | `codeql-trap-1-2.27.6-cpp-<commit>` | 8 | 219 to 220 | 1,754 |
| uv's | `setup-uv-2-<platform>-<python>-<lock>` | 6 | 28 to 443 | 1,470 |

Of the 12 build caches, 5 were of an earlier key (1.26 GB) and no run could
read them again. Old keys held two hashes: one of the compiler stamp,
`.gitmodules` and all of `pyproject.toml` (64 characters), one of the
submodules (40).

**After run 14's cleaning, 17:42: 3.8 GB in 13.** The 7 build caches of the
new key form (2.29 GB) and uv's 6 (1.47 GB), which the rule did not yet
retire.

**After run 18's cleaning, 18:35: 2.3 GB in 9.** uv's gone.

**Now, after run 21, 20:49: 2.29 GB in 9.**

| Key | MB | Saved | By |
| --- | --- | --- | --- |
| `build-macOS-ARM64-macos-checks-10eb21c2d641d7aa7264b20ef07ef48d461f69fe` | 469.7 | 20:22 | run 19 |
| `build-macOS-ARM64-macos-engine-10eb21c2…` | 560.4 | 19:35 | run 19 |
| `build-macOS-ARM64-macos-mutate-10eb21c2…` | 156.2 | 19:37 | run 19 |
| `build-macOS-ARM64-wheels-10eb21c2…` | 116.3 | 19:37 | run 19 |
| `build-Linux-X64-linux-e4379d49bc3613330d5519b4ba279fdb7175795b` | 423.5 | 20:24 | run 20, from the partial one |
| `build-Linux-X64-build-e4379d49…` | 151.4 | 19:32 | site run 19 |
| `build-Linux-ARM64-linux-b651b68972819df7780203fafd9794aa24d0a454` | 415.4 | 20:25 | run 20, from the partial one |
| `build-Linux-X64-wheels-6acbe10c…-partial` | 0.09 | 18:28 | run 17, a dead slot (§5.4) |
| `build-Linux-ARM64-wheels-6acbe10c…-partial` | 0.06 | 18:28 | run 17, a dead slot |

Three things to read off it:

- **One hash for each system and processor**, not one for all: the hash
  holds the compiler, and each runner has its own. macOS `10eb21c2…`, Linux
  x64 `e4379d49…`, Linux arm64 `b651b689…`. The Linux wheels' `6acbe10c…`
  differs again because that job installs no GCC 14: its hash was of the
  runner's own GCC 13.
- **The sizes are the same as before this work** for each job: the same
  three folders are cached. What went is everything stale.
- **`macos-engine` is the largest** (560 MB): it holds every sanitizer
  preset's build.

The hashes each code state gave, on macOS:

| Commit range | Hash | Why it changed |
| --- | --- | --- |
| before `8f77c7c` | `5e00dd…-4f4b91…` (two hashes) | the old form |
| `8f77c7c` to `ac4aba9` | `b5c6eb18…` | the new form: compilers, pins, build settings |
| from `d13517d` | `10eb21c2…` | the presets joined the key |

## Appendix D. Inside `macos-checks`, run by run

Minutes, each computed from two timestamps of the run's own log, so the
rows of a run add up to its job (to a few seconds: the last step's upload).
A phase runs from its first command to the next phase's first command.

<!-- markdownlint-disable MD013 -->

| Phase | Run 10, cold, before | Run 11, warm, before | Run 14, cold | Run 15, warm | Run 16, warm, tasks 6 to 9 | Run 19, cold, final key | Run 21, warm, final |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Checkout and setup, up to `uv sync` | (c) | 3.2 | 1.7 | 2.2 | 2.6 | 2.3 | 2.4 |
| `uv sync`: the wheel's build | 17 | 0.6 | 8.7 | 0.5 | 0.8 | 14.0 | 0.8 |
| Format, lint, links, docstrings, types, tidy | (c) | 3.5 | 2.3 | 2.7 | 3.9 | 3.6 | 3.6 |
| The C++ tests; before task 7 also the Python sets | (c) | 6.3 | 4.5 | 4.3 | 1.1 | 2.3 | 0.8 |
| The SQL tests: their program's build, then the tests | 17 | 0.7 | 7.1 | 0.5 | 15.8 (d) | 13.7 | 0.7 |
| The runners, the docs | (c) | 0.9 | 0.8 | 0.9 | 1.6 | 1.2 | 1.2 |
| The audit: the coverage wheel's build, then the audit; the licences | 15 | 0.8 | 8.0 | 0.8 | 1.3 | 14.1 | 1.1 |
| Every test with coverage (`test-all`) | 7 | 5.9 | 5.7 | 6.1 | none (e) | none | none |
| Python 3.12, a fresh environment | (c) | 5.8 | 6.4 | 6.1 | 5.0 | 6.0 | 4.2 |
| Python 3.13 | (c) | 5.9 | 5.6 | 6.4 | 4.3 | 3.8 | 3.9 |
| Python 3.14 | (c) | 7.6 | 5.7 | 7.7 | 4.3 | 3.9 | 4.1 |
| **The job** | **99.2** | **41.2** | **56.9** | **38.2** | **40.8** | **65.1** | **22.9** |

<!-- markdownlint-enable MD013 -->

(c) Run 10's log was read for #90's first note in six rows only: the wheel
17, the SQL tests 17, the audit 15, the tests with coverage 7, the three
Pythons 26, everything else 17. (d) The one-off rebuild of DuckDB's test
program after the preset change, 14.3 minutes of it compiling: the run that
found §5.3. (e) From task 7 on, the Python 3.12 row is the one run that
carries every test, the hooks' included, the coverage and its gate, and each
Python's run is in three passes, the first in parallel.

pytest's own time in each run, added over its runs (what its summary lines
print, without the environments being made):

| Run | pytest runs | Seconds | Minutes |
| --- | --- | --- | --- |
| 11 | 6: the sets (251 + 13), with coverage (351), 3.12 (336), 3.13 (348), 3.14 (450) | 1,749 | 29.1 |
| 14 | 6: 143 + 8, 340, 331, 334, 338 | 1,495 | 24.9 |
| 15 | 6: 173 + 10, 367, 351, 378, 456 | 1,734 | 28.9 |
| 16 | 6: 3.12 (258 + 13), 3.13 (236 + 13), 3.14 (238 + 11) | 768 | 12.8 |
| 19 | 6: 225 + 12, 211 + 10, 215 + 10 | 683 | 11.4 |
| 21 | 6: 211 + 9, 218 + 11, 230 + 9 | 688 | 11.5 |

Before task 7 the same tests ran five times, three of them on Python 3.12
(the sets in two passes, then with coverage, then in a fresh environment).
After it each Python runs them once, in a parallel pass (about 3.5 minutes)
and a short serial and slow pass (about 10 seconds).

Reading across:

- **The builds are what "cold" means.** The wheel, the SQL tests' program
  and the coverage wheel together: 49 minutes in run 10, 23.8 in run 14,
  41.8 in run 19, 2.6 in run 21.
- **The same build is not the same time twice.** The wheel's cold build:
  17, 8.7 and 14.0 minutes on three runners; the audit's: 15, 8.0 and 14.1.
- **The Python tests were what "warm" was.** 29.1 minutes of pytest in run
  11, 11.5 in run 21.

## Appendix E. The setup, step by step

The final warm run (21), seconds, read from the logs.

| Step | `macos-checks` | `linux` x64 |
| --- | --- | --- |
| uv (`setup-uv`, no cache of its own) | 2 | 1 |
| `just` (`setup-just`) | 2 | 1 |
| The platform check | under 1 | under 1 |
| The C++ tools (`brew install` / `apt-get`, LLVM 23) | 52 | 25 |
| The submodules | 17 | 11 |
| DuckDB inside duckdb-python | 46 | 33 |
| The hash (`just cache-hash`) | under 1 | under 1 |
| The cache restored (448 MB / 404 MB) | 16 | 7 |
| `uv sync`: downloads | 7 | 6 |
| `uv sync`: the module relinked from the restored build | 43 | 42 |
| **Setup** | **about 3 min** | **about 2 min** |

Each job's cache, as downloaded in that run:

| Job | Download, MB | Seconds to restore |
| --- | --- | --- |
| `macos-checks` | 448 | 16 |
| `macos-engine` | 534 | 8 |
| `macos-mutate` | 149 | 10 |
| `wheels` macOS | 111 | 5 |
| `linux` x64 | 404 | 7 |
| `linux` arm64 | 396 | 4 |

So a restore costs 4 to 16 seconds and saves 9 to 40 minutes of building.
The two fixed costs that no cache removes are the tools' install (25 to 52
seconds) and the submodules' fetch (44 to 63 seconds): about half of every
job's setup.

## Appendix F. ccache's statistics, as the jobs printed them

The last step of each job that keeps a cache prints `ccache --show-stats`,
in the log and in the job's summary.

**Run 22, warm: each job's own run.** From this run on the counters are
reset right after the cache is restored, so a line is what that one run
compiled.

| Job | Cacheable calls | Hits | Misses |
| --- | --- | --- | --- |
| `macos-checks` | 1,641 | 1,637 (99.76 %) | 4 |
| `macos-engine` | 1,991 | 1,989 (99.90 %) | 2 |
| `macos-mutate` | 521 | 519 (99.62 %) | 2 |
| `wheels` macOS | 521 | 465 (89.25 %) | 56 |
| `linux` x64 | 1,344 | 1,343 (99.93 %) | 1 |
| `linux` arm64 | 1,344 | 1,343 (99.93 %) | 1 |

So on a warm run all but a handful of compiles come from the cache. The
macOS wheel misses 56: it is built in an isolated environment, whose path
is new each time, so the files that read nanobind's and numpy's headers
compile again (`pyproject.toml`'s comment on `no-build-isolation-package`
says the same of an isolated build). The misses column is the number to
watch through the rewrite: it is where §5.3's growing cost will show.

**Run 21, warm: two runs added together.** Before the reset, the counters
travelled inside the restored cache, so each line was the cold run that
saved the cache plus the warm run, in one. This is how the mistake looked.

| Job | Cacheable calls | Hits | Read as |
| --- | --- | --- | --- |
| `macos-checks` | 3,283 | 1,650 (50.3 %) | run 19's 13 of 1,642, then run 21's 1,637 of 1,641 |
| `macos-engine` | 3,982 | 1,990 (50.0 %) | all misses cold, all hits warm |
| `macos-mutate` | 1,042 | 519 (49.8 %) | the same |
| `wheels` macOS | 1,042 | 465 (44.6 %) | the same |
| `linux` x64 | 4,032 | 2,702 (67.0 %) | a failed cold run, the rerun from its partial cache, then the warm run |
| `linux` arm64 | 4,032 | 2,702 (67.0 %) | the same |

**Run 19, cold: nothing restored.** `macos-checks`: 13 hits of 1,642. That
is the number of §5.2: the three DuckDB builds of one job share almost
nothing.

The jobs that keep no cache (`codeql`, the Linux `wheels`) print no
statistics.

ccache's own versions: 4.14.3 on the macOS runner (Homebrew), 4.9.1 on the
Ubuntu runners (apt), 3.7.7 in `manylinux_2_28` (EPEL 8), which is the one
that fails.
