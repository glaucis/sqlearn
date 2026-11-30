# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-11-30 · Branch: `justfile-rewrite` (#92), cut from `main` at
`4e16954`, pushed · Last commit: `4183ebc`, pushed; this handoff update
follows it · Checks on `main`: passing (`just done` on `2b2580d`, tree
`8ccd06a…`); on this branch only docs have changed, and the Markdown checks
pass · #89, Windows, paused after stage 2 (below)

Verify with: `just done` (`just verify` is the release tier)

## Start here

**Where things stand.** Tomas chose #92 before the rest of #89, and on
2026-11-30 he and the agent settled two specs in one long talk. Nothing is
built: the justfile and the workflows are as they were.

- `docs/specs/justfile.md`: the justfile as small files by kind of work, and
  one grammar for every task, `just [options] <task> <where> <what ...> [fast
  | deep | sweep]`. Every point is agreed.
- `docs/specs/github-actions.md`: the workflows as small pieces named as the
  commands they run. Its decisions are agreed; six facts are still to find
  out (its §9), two of them by a run on GitHub.

Each point in both carries Tomas's words and the date, or says it is the
agent's. Tomas did not read the specs back ("i will not read, i trust in
you"): where a quote does not sound like what he meant, that is a
misunderstanding to raise, not a ruling to follow.

**Read first, in this order:**

1. `docs/specs/justfile.md`, whole.
2. `docs/specs/github-actions.md`, whole; its §10 is the order of what comes
   next and the advice on the old caches.
3. This file's "Waiting on the user".

**What the next session does**, in the order agreed (the actions' spec, §10):

1. The facts that need no runner: which pieces share a machine, from the
   minutes in `docs/questions/caches-what-works-and-what-fails.md`; GitHub's
   present rules for a workflow that calls another; what the tests hold the
   workflows to.
2. A plan for the justfile in `docs/plans/`, a test for each step, then the
   build on this branch. Its first step bumps tornado to 6.6.1
   (`uv lock --upgrade-package tornado`: one known vulnerability, in the `docs`
   group alone, found by `uv audit` on 2026-11-30). Everything `local` is built
   and tested on the Mac. What the repository holds the justfile to is the
   justfile spec's §9: read it before the first edit.
3. The facts that need a runner (ccache reading from two stores; `docstrings`
   and `typing` with no build): each a run on GitHub, with Tomas's go-ahead.
4. A plan for the actions, then the build on a second branch cut from this
   one.
5. One whole `verify everywhere` before the merge, with Tomas's go-ahead.

Tomas, 2026-11-30, on a fresh session for the building: the agent advised
it, since everything a session needs is in the two specs and here.

**The earlier state, still true.** #89, Windows, is paused after stage 2
(2026-11-30, "stop for now with windows"); it resumes after this work
merges, and its remaining recipes and jobs then take the new names. #90
(Actions and caches) was built and closed on 2026-11-29; its numbers are in
`docs/questions/caches-what-works-and-what-fails.md` (a whole run 23 to 26
minutes warm, about 65 cold; storage 2.3 GB before the Windows caches, about
9 GB with them). `docs/architecture/stores.md` is the reference for every
cache and build folder.

## In progress

- [verified] **#92, the justfile and GitHub Actions: both specs settled,
  nothing built** (2026-11-30), on the branch `justfile-rewrite`, pushed.
  `docs/specs/justfile.md` and `docs/specs/github-actions.md`; "Start here"
  has the order of what comes next. Today's 96 recipes become eight tasks
  (`test`, `check`, `validate`, `build`, `fmt`, `fetch`, `bench`, `clean`),
  eight plain commands and the few a workflow calls; `done` and the
  `verify-*` recipes become `verify <where>`; old names are deleted with no
  alias, each in the commit that fixes its callers.
- [verified] **#89, Windows, in four stages: paused by Tomas after stage 2**
  (2026-11-30, "stop for now with windows"). Spec `docs/specs/windows.md`,
  plan `docs/plans/2026-11-30-windows.md`, findings
  `docs/questions/windows-what-works-and-what-fails.md` (Tomas will go
  through it item by item; its §1 and each "For Tomas" line are his).
  - **Stage 1 green:** `windows-engine` builds and tests sqlearn's C++ with
    MSVC on x64 and arm64 (release, debug with the leak check, dev with
    AddressSanitizer); warm 2 to 3 minutes, ccache 629 of 629.
  - **Stage 2 green:** `windows` builds DuckDB and the module with MSVC
    (Ninja, the static C runtime) and runs sqlearn's Python tests, 50 pass;
    the Mac's and Linux's tooling tests are skipped there
    (`tests/conftest.py`, `WINDOWS_SKIPPED`). Run 46355408635.
  - **Why paused:** the `windows` caches were 2 GB each (DuckDB's Release built
    with debug information, fixed in `45b36a8`), and a cancelled wheels run left
    partial ones: storage is about 9 GB, so the cleaning job fails its 8 GB
    check on any run, and past 10 GB the cache turns read-only. The four caches
    (6.4 GB) were deleted on 2026-11-30, after the caches' review
    (`docs/specs/github-actions.md`, §6.5), so storage no longer stops a Windows
    run; Windows stays paused for #92. The `windows` key does not change with
    the fix, so the first run after the review must start from a fresh cache of
    that slot, or it rebuilds DuckDB every run.
  - **Left:** stage 3, the `windows-wheels` job (written, `f96ebfe`; its one
    run was cancelled) and `just crash-report` reading a Windows report with
    MSVC's map; stage 4, Windows into `all` and the release (`STAGED` in
    `tests/checks/test_workflows.py` emptied), the docs, #89 closed. The
    plan's ledger: `.superpowers/sdd/2026-11-30-windows/progress.md`
    (git-ignored; Tasks 1 to 10 complete).
- [verified] **Step 3's minor review findings** left: the tag is checked only in
  the last job; `brew install llvm` itself is unpinned (`llvm@23`; its version
  is now in the build cache's key); on Linux `dev` and `tsan` build with GCC,
  not LLVM as the recipe says; `--map` names other images from the reader's own
  files; `_platform_ok` refuses a legacy manylinux alias, `asset_stem` takes the
  last tag part; `check-wheel` neither installs the official `duckdb` beside it
  nor cuts the network; an empty `SQ_LLVM_ROOT` gives `/bin`; apt.llvm.org's key
  has no pinned fingerprint.

Nothing else is in progress.

## Waiting on the user

### From #92, 2026-11-30

- **The old GitHub caches: the Windows clutter is deleted** (2026-11-30,
  Tomas: "remove what is not needed... as you said = windows"). Deleted by
  hand, six caches: the four made with debug information (`windows` and
  `windows-wheels`, both processors, 6.4 GB) and the two empty partial caches
  of the Linux wheels' dead slot (#95). Storage went from 8.94 GB to 2.67 GB
  in nine caches. Kept, until the new workflows have saved their own
  (`docs/specs/github-actions.md`, §10): macOS's four, Linux's two, the
  site's, and the two good `windows-engine` ones (about 275 MB each).
- **A go-ahead for each run on GitHub** that the research needs (ccache with
  two stores; `docstrings` and `typing` with no build; the Linux wheels'
  ccache).
- **Xcode's last three steps, yours** (it is installed, 27.2): accept its
  licence (`sudo xcodebuild -license`), make it the active developer folder
  (`sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`), then
  see whether `xcrun metal --version` answers. Not needed until the first GPU
  kernel; the switch makes everything build once from nothing.
- **Four decisions of the brief never put to you**
  (`docs/specs/github-actions.md`, §9, point 11): that Bazel is not adopted
  now, on which both specs rest; DuckDB's version as a list; how tool
  versions are pinned; update pull requests by a bot.
- **pyright for the agent: on or off here?** It is installed and answers.
  Your note of 2026-11-27 says to turn it off in this project once it is
  installed. The agent would keep it for finding things alone, with ty and
  mypy still the only word on types. No setting was changed.
- **The inventory of 2026-11-30** (`docs/specs/github-actions.md`, §6.7):
  nothing the two specs need is missing on this Mac. clangd answers the
  agent, and so does pyright.
  Yours to say when you like: whether bazelisk and Docker still have a use.

### From #90: the decisions of the findings document (§8)

Rows 1 and 2 of its table are answered (both ran on 2026-11-29 with Tomas's
"Yes to both"). The other eight wait. The recommendation is the agent's.

| Decision | The agent would | Issue |
| --- | --- | --- |
| A cache that refreshes itself when it has gone stale | not yet: watch each run's ccache misses through the rewrite's first group, design it if they grow | #94 |
| The two empty caches of dead slots, and a rule for dead slots | delete the two by hand (`gh cache delete <id>`); add the rule with #89, which adds and renames jobs | #95 |
| The Linux wheels: a pinned newer ccache, or cold on purpose | answered by Tomas on 2026-11-30: a pinned newer ccache ("if linux needs one more tool: get it"); `docs/specs/github-actions.md`, §6.6 | #96 |
| The 50 GB cache limit with a $0 Actions budget | leave both: 2.3 GB is far from 10 GB, and the cleaning job fails above 8 GB | none |
| The shared DuckDB build: when | after the rewrite's first group; it helps cold runs only | #91 |
| The review of the two tooling proposals: before or after #89 | before: it decides how #89's recipes and jobs are named. Tomas said after (2026-11-29) | #92 |
| Should anything run by itself (a push, a schedule) | not decided here; the proposals of #92 ask it, and a 23-minute warm run makes it cheaper than it was | #92 |
| uv's cached sqlearn builds, 7.9 GB and growing with every commit built: who cleans them | to discuss: `uv cache prune` (untested; it works on the whole shared cache, which is Tomas's), the recipe deleting old builds itself, fewer builds, or leave it | #93 |

- **The caches' handling, reviewed later as one piece** (Tomas,
  2026-11-30): "Leave cache and cleaning separately" for now; #93 or one of
  #91, #94 to #96 will review and improve all of it, with ideas he will
  bring. No scheduled cleaning until then.

### From this session, small

- **`.DS_Store`:** Finder wrote 19 of them into the checkout while Tomas
  browsed it; they were deleted at his word, and `.DS_Store` was added to
  `.git/info/exclude`, which ignores them in this clone only. `.gitignore`
  was not touched: he asked for the removal alone. Add the line to
  `.gitignore` (one commit) if it should travel with the repository; a
  global ignore is his git configuration.
- **Not verified, for when it matters:** whether a GitHub cache here really
  lives 365 days (one GitHub page gives 90 as the most a public repository
  can set; the API took 365); whether `uv cache prune` removes the cached
  sqlearn builds; the partial cache's whole path was seen on real runners,
  but only for the `linux` job.

### Older, still open

- **Asked on 2026-11-29 (morning), not answered yet:**
  - Six tests still read `build/<this Python's tag>` and skip without it
    on 3.13 and 3.14 (`tests/engine/test_presets.py`, `test_sanitizers.py`,
    `tests/validation/test__crash_report.py`). Switch them to
    `validation._groups.installed_build`, as the manifest tests were? They
    compare build paths, so a switch may bring new failures.
  - ~~This Mac's stale `build/cpython-313` and `build/cpython-314`, parked in
    an earlier session's scratchpad~~: deleted on 2026-11-30, with the rest
    of the local clean-up ("In progress", #92).
  - A scheduled "Release tier" run would change the rule that nothing runs
    by itself before `1.0.0` (the same question as the table's row above).
  - An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS
    (#87): first find which LLVM release has it.
- **Yours to set, only if storage is ever wanted past 10 GB:** the
  organisation's Actions budget above $0 (about $3 a month covers the
  50 GB limit you set). With the budget at $0, the cache turns read-only
  once storage passes 10 GB.
- **A ruling, with step 4's measurement of the hardened library** (ADR
  0065): Linux's libstdc++ builds define `_GLIBCXX_ASSERTIONS` in every
  flavour, release included (the agent's call, 2026-11-28; libc++ gets
  `fast` there).
- ~~Optional: `brew install actionlint`~~: installed on 2026-11-30 with
  zizmor and hyperfine, on Tomas's word ("get it now"); what they found on
  today's workflows is in `docs/specs/github-actions.md`, §6.7.
- The first `just bench-queue` (ADR 0081): today it runs `bench_buffer` and
  its profile, seconds each, one core; it measures only on an idle machine.
  Awaits your go-ahead. It replaces running `just bench <name>` one at a
  time.

## Next up

- **Move the tools out of `validation/`** (Tomas, 2026-11-30, "A then C"):
  the folder holds two things under one word, the validation runners'
  framework and about 25 tooling scripts (the selection, the test helpers,
  the cache cleaning, the crash report reader). The tools go to a folder of
  their own (`tools/` was the working name), with their tests and every place
  that names them, so that "validation" means only checking the numbers.
  After the justfile work (`docs/specs/justfile.md`, §8), which for now puts
  its new module in `validation/` too.
- **Phase 1 step 4: the review and the measurements** (spec §3.7 of
  `docs/specs/native-engine-phase-1.md`), the last piece of the preparation
  before the rewrite. Three parts, with their own plan first: the libraries
  sqlearn and its tools use, each kept or replaced with its reason; sqlearn's
  DuckDB build measured against the official one on sqlearn's benchmarks;
  the hardened standard library's cost measured, for Tomas's ruling (ADR
  0065, and the `_GLIBCXX_ASSERTIONS` ruling above). The second and third
  are benchmarks: each needs Tomas's go-ahead (ADR 0072).
- **The review of the complete-setup brief and the justfile guide: #92**
  (Tomas, 2026-11-29: after #89; blocked by #89 on GitHub). The two files
  are `docs/questions/sqlearn-complete-setup.md` (1,913 lines) and
  `docs/questions/justfile-restructuring-guide.md` (1,054 lines), proposals
  by an assistant that read the repository and ran nothing in it; Tomas has
  ruled on none of their decisions. The agent read both whole before they
  went into the repository. What has moved since they were written is on the
  issue: #90 built the brief's step 3 (the cache's gaps) and the
  `build-cache` actions of its A9; the cache's rules changed (365 days,
  50 GB); Docker and Parallels left the plan (ADR 0083), which replaces the
  brief's step 7; the justfile has new recipes (`stores`, `stores-stale`,
  `clean-stale`, `clean-github-caches`, `cache-hash`); and the brief's
  research item 7 is answered (ccache through `/host` fails with EPEL's
  ccache, #96). The agent's note: reading it before #89 would save renaming
  #89's recipes and jobs afterwards.
- **Windows: #89** (ADR 0069, ADR 0083): its own crash handler, the raw
  layer's Windows side, the MSVC build, two runner jobs, the wheels.
  Developed and proven on GitHub's runners alone; Tomas has nothing to
  install. The agent's proposals on the issue, not ruled on: its first task
  is a fast job on each runner that builds and tests sqlearn's own C++
  groups without DuckDB (the CodeQL job builds them in under 2 minutes on
  Linux), so a round is minutes; the Windows jobs live on `main`, started by
  hand and outside `all`, while they are red, since only `main` saves
  caches. Not established: a cold DuckDB build's time with MSVC, how well
  ccache works with MSVC, which recipes need a Windows form (the justfile's
  shell is bash). Its place after the rewrite's preparation is unchanged.
- **A short hand-started workflow for GCC** (Tomas asked for faster CI
  rounds, 2026-11-28): building and testing the engine alone with GCC on
  Linux x86_64 and arm64, in minutes; it would have found the GCC batch at
  once. Not in #90's design; it is the same job as #89's proposed first
  task, for Linux. Today `-f jobs=linux` runs the whole Linux job, 6 to 7
  minutes warm, 22 cold.
- **What #90 left unsolved, each with its issue:** #91 (one DuckDB build
  shared by the wheel and the SQL tests' program: it saves 13 to 17 minutes
  on a cold run only, and needs a build folder moved or DuckDB built as a
  library; ccache alone gave 13 hits of 1,642), #93 (uv's cached sqlearn
  builds have no cleaner), #94 (a build cache is saved once and never
  refreshed, so sqlearn's own sources compile again each run), #95 (the
  cleaning job keeps the last cache of a slot whose job is gone), #96 (the
  Linux release wheels build cold every run).
- **Where each platform is developed and proven** (Tomas, 2026-11-29, ADR
  0083): this Mac builds and tests macOS only; Linux and Windows, x64 and
  arm64, on GitHub's runners alone, started by hand, one job where one is
  enough (`-f jobs=<job>`), the whole tier before a release. Docker and
  Parallels left the plan: a fallback for a bug that needs a debugger. For
  a public repository the standard runners are free with no cap on minutes
  (GitHub's runner and billing pages, read 2026-11-29).
- **The preparation before the rewrite, in this order** (Tomas, 2026-11-28:
  he prepares everything before starting, for a clear path):
  1. ~~The small tooling fixes~~: done
     (`docs/plans/archived/2026-11-28-tooling-fixes.md`; #85 stays open for
     steps 3 and 4).
  2. ~~The benchmark and profiling queue~~: merged
     (`docs/plans/archived/2026-11-28-benchmark-queue.md`, #88).
  3. ~~Phase 1 step 3~~: done (2026-11-29, "Just finished"). **Now:** step 4
     (below).
  4. ~~The audit's first run here~~: ran and passed inside
     `just verify-checks` (2026-11-29, below). Nothing claims Python tests
     or runners since ADR 0073, so the first group that claims
     `PYTHON_TESTS` or `VALIDATION` runs it again; that plan carries the
     step.
  5. Then the rewrite's first group, its plan first.
- `validate` is in neither `just affected` nor `just sweep`: add it when the
  first runner lands.
- When `pyright-lsp` is installed globally (not yet), turn it off here in
  `.claude/settings.json`: `"enabledPlugins":
  {"pyright-lsp@claude-plugins-official": false}`; ty and mypy are this
  project's type checkers (Tomas, 2026-11-27).
- #86's item 13 (a runner's claims match a module's last name part) waits for
  the first runner, beside `validate` joining `affected` and `sweep`.
- Phase 1 step 4, after step 3 merges: the review and the measurements
  (spec §3.7).
- The dependencies the old Python used: numpy (runtime, ADR 0057) and the
  test group's scikit-learn, pandas, polars, optuna, catboost, lightgbm,
  hypothesis, mpmath. Trim them when nothing active uses them
  (`validation/_cases.py` still imports numpy, pandas, mpmath). numpy leaves
  the runtime once XᵀX and `eigh` are C++ on Accelerate and OpenBLAS (ADR
  0063), with an ADR replacing 0057; Eigen stays out (MPL-2.0, ADR 0066).
- The published validation pages (ADR 0016) are still to be built;
  `docs/validation/index.md` is a placeholder.
- Windows needs its own crash handler, raw layer and MSVC build before it
  joins the release workflow: #89 (ADR 0069; Tomas, 2026-11-26 and
  2026-11-28). Tomas, 2026-11-29: Windows is developed and proven on
  GitHub's runners alone (ADR 0083, #89's note); its first task there is a
  fast job that builds and tests sqlearn's own C++ groups without DuckDB
  (the agent's proposal). The work's place after the rewrite's preparation
  is unchanged.
- Open question: free-threaded Python,
  `docs/questions/free-threaded-python.md` (nanobind's stable ABI excludes
  it).
- After the rebuild: the rest of exploration (spec §8: target panel,
  outliers, normality, Kendall, sampling, time series), then the
  application; sqlearn's own models are Phase 5 (spec §3.9).
- #75 (Spearman's first scan reads every chosen column) is fixed in the
  C++, not in Python (Tomas, 2026-11-21): the scan carries each row's
  position, so the copy goes a column group at a time.


## The release tier and its caches, as they work now

A reference for the next session. The whole account is
`docs/architecture/stores.md` and the findings document.

**Starting and reading a run.**

- The whole tier: `gh workflow run release-tier.yml --ref main`. One job:
  `-f jobs=<job>` (`macos-checks`, `macos-engine`, `macos-mutate`, `linux`,
  `codeql`, `wheels`). Runs of different `jobs` values go side by side.
- To be told when it ends, start `gh run watch <id> --interval 120
  --exit-status` as a background command: it exits with the run. Never a
  hand-written wait loop.
- Each job's minutes: `gh run view <id> --json jobs`. A finished job's log:
  `gh api --allow-escape-sequences
  repos/glaucis/sqlearn/actions/jobs/<job id>/logs`. Right after a run ends
  it can come back empty: ask again.
- Each push to `main` runs the site workflow: about 2 minutes warm, 15 to
  21 cold (when the cache key changed).
- A warm whole run is 23 to 26 minutes; a cold one about 65, `macos-checks`
  being the longest either way.

**The cache.**

- One cache for each system, processor and job (the slot), named
  `build-<os>-<arch>-<job>-<hash>`. It holds ccache's directory, `build/`
  and `engine/build/`.
- The hash is `just cache-hash`: the compiler stamp (the compiler's and the
  macOS SDK's versions), LLVM's `clang++ --version`, the
  `[tool.scikit-build*]` tables of `pyproject.toml`, `engine/CMakePresets.json`,
  `.gitmodules` and each submodule's commit. Editing any of those makes every
  job cold once. Nothing else does: not the rest of `pyproject.toml`, not
  sqlearn's own sources.
- Restored by the exact key, else `<key>-partial`; never another hash.
  Saved once: full by a job that passed and had none, partial by a job that
  failed with nothing restored. Only a run on `main` saves.
- `codeql` and the Linux `wheels` keep no cache, on purpose.
- The tier's last job, `clean-caches`, deletes what is not the newest hash
  of its slot, retired kinds (CodeQL's, uv's) and other refs' caches, prints
  what it does not know, and fails above 8 GB. By hand: `just
  clean-github-caches`.
- The last step of each caching job prints that run's own `ccache
  --show-stats`. On a warm run the misses are 1 to 4 (56 for the macOS
  wheel, which builds in isolation). Watch them grow through the rewrite
  (#94).
- Sizes today: `macos-checks` 470 MB, `macos-engine` 560, `macos-mutate`
  156, `wheels` macOS 116, `linux` x64 424, `linux` arm64 415, the site 151;
  2.29 GB in all.

**On this Mac.**

- `just stores` lists every store with its size. `just clean-stale` removes
  a wheel build of another Python under `build/`, and any folder under
  `engine/build/` or `.venvs/` not used for 14 days (each recipe that uses
  one marks it with `.sq-last-used`); it then says how much uv holds of
  sqlearn's builds, which nothing removes (#93). `just clean` also removes
  `build/` and `engine/build/`: one cold DuckDB build to come back from.
- `just done` prints a warning when something is stale. Today nothing is.
- Sizes after the clean-up of 2026-11-30 (Tomas: "clean up all local
  things... what we do not need in this project"): `build/` 0.3 GB,
  `engine/build/` 1.0 GB (`dev`, `llvm-dev`, `release`, `sqllogic`, Mull's
  download), `.venv/` 1.1 GB, ccache 3.2 of 5 GB, uv's whole cache 2.5 GB. 41
  GB were freed: uv's cached sqlearn builds (630 wheels, 8.2 GB), then `uv
  cache prune` (38 GiB of entries nothing used, Tomas's word that his other
  projects are safe), `.venvs/` (4.1 GB), the six preset folders the release
  tier alone uses (`tsan`, `lsan`, `tysan`, `coverage`, `mutate`, `fuzzing`)
  and the coverage wheel's build, the Bazel prototype's worktree (1.9 GB; its
  branch `claude/bazel-prototype-266e9b` is kept, local only), and the parked
  stale builds. What was removed comes back by itself: the first `just
  verify` rebuilds the presets from ccache and remakes the three Python
  environments, minutes each.

**Tomas's settings on GitHub** (2026-11-29): cache retention 365 days, size
limit 50 GB, Actions budget $0. With that budget the cache turns read-only
past 10 GB; storage is 2.3 GB.

## Dead ends and traps

- Actions and caches, GitHub's side (2026-11-29): GitHub's dependency-caching
  documentation (read 2026-11-29) says the cache prefix-matches the primary key
  when there is no exact hit, so an empty or short key would restore another
  key's cache: the setup action's empty-hash guard is for that. A cache cannot
  be overwritten, so a cache restored full is never saved again, and anything
  that rebuilds much must be in the key (a preset change cost 14.3 minutes a run
  until the presets joined it). `actions/cache/restore` and `save` must name the
  same paths in the same order, or the save is never found. A run reads the
  caches of its own ref and of `main` only. The cache usage API lags behind the
  cache list by minutes: read the list. A failed command substitution inside an
  argument (`echo "x=$(cmd)"`) does not fail a GitHub `run:` line. In a
  composite action called with `if: always()`, the inner steps do run after a
  failed job (read in the runner's source, then seen in run `46295206013`); a
  skipped step leaves its outputs empty; `job.status` is passed in by the
  caller. ccache's counters travel inside the restored cache: reset them after
  the restore, or a warm run shows half hits. A job's log can come back empty
  right after its run ends: ask again. Runner speed varies twofold between runs:
  the same cold build took 6.4, 12.5 and 14.3 minutes in one day.
- Actions and caches, the builds (2026-11-29): EPEL 8's ccache 3.7.7 fails with
  GCC 14 in `manylinux_2_28`
  (`cc1plus: error: to generate dependencies you must specify either '-M' or '-MM'`);
  cibuildwheel does mount the runner's disk at `/host`, and
  `dnf install -y ccache` does work there, so only the version is in the way.
  scikit-build-core passes every current define to CMake on each build, but a
  define that is removed stays in the restored `CMakeCache.txt`, and so does a
  changed default of an `option()`: hence the build-settings tables in the key.
  ccache does not share between two build folders of DuckDB: its unity sources
  are generated into each folder with includes relative to it, and even the
  plain sources missed (13 hits of 1,642 in a cold `macos-checks`, run
  `46300063853`); a ccache base directory would make it worse.
  `git submodule status` prints describe names that change with upstream refs:
  hash the commit and the path alone. The macOS wheel job misses 56 of 521
  compiles warm: its build is isolated, so the files reading nanobind's and
  numpy's headers compile again.
- uv's cache (2026-11-29): uv builds sqlearn once for each cache key, and
  the key holds the commit, so every commit built leaves a wheel of about
  19 MB under `~/.cache/uv/sdists-v11/editable/<project>/<key>/` and its
  unpacked copy in `archive-v0`: 584 wheels, 7.9 GB, in 15 project folders.
  `uv cache clean sqlearn` does not reach them (it removed 151 files,
  107.7 MiB). A `uv cache` command that needs the cache lock cannot run
  from under `uv run`, which holds it: it waits 300 seconds and fails.
  `uv cache dir` works there. `uv cache prune` was not tried (#93).
- Tests that pretend (2026-11-29): a test that stands for "a machine
  without a tool" must give the step a PATH with no system directory:
  `/usr/bin/ccache` exists on the Linux runner, so a test that passed here
  failed there. A test that sizes a store must be given its folders: one
  walked the real 40 GB uv cache for 15 seconds on every run. A guard that
  fails any test starting the real `uv`, `gh` or `ccache` is worth its three
  lines (`tests/validation/test__stores.py`, `test__github_caches.py`).
- Docs (2026-11-29): a link to `page.md#anchor` needs a declared target
  here (heading anchors are off), and `just links` checks paths only: the
  docs build, with warnings as errors, is what finds it, and `just check`
  and `just test` do not run it. `docs/questions/`, `docs/specs/` and
  `docs/plans/` are outside the site, so a code fence the site's
  highlighter does not know (`just`) is fine there. Finder writes
  `.DS_Store` into every folder it opens; `just done` sees an untracked file
  as an uncommitted tree. This clone ignores them through
  `.git/info/exclude`.
- Running a plan with subagents on `main` (2026-11-29): a commit made while an
  implementer's tests run rebuilds the module under them (the version holds the
  commit): wait for its report before committing anything, a handoff edit
  included. An implementer ran `cmake --preset sqllogic --fresh`, which wipes
  that folder's CMake cache: say "configure, never `--fresh`". Per-task checks
  did not build the docs until told to: a task that edits `docs/` runs
  `just docs`. The reviews earned their cost on workflow code, where a mistake
  costs a run to find: one found a hash step that swallowed its failure, one
  that the stale rule would delete Mull's download from 2026-12-11, and an
  implementer found that the plan's own key pattern matched the old keys. A
  reviewer's "out of scope, minor" note about a test's PATH was the next run's
  failure: read those notes. The controller's own numbers were twice wrong when
  written from memory (11.9 for 11.5 minutes; 1,159 wheels for 581): compute a
  number from the log before writing it down. The plan's workspace
  (`.superpowers/sdd/…`, git-ignored) held the ledger and was deleted when the
  work closed; the record is the git history, the issues and the findings
  document.

- Stale build folders (2026-11-29): the wheel is abi3, so uv builds it once
  and installs that wheel for every Python; a clean machine has
  `build/cpython-312` alone. An old `build/cpython-313` here made three
  tests pass that failed on GitHub, and made `just verify-checks` pass when
  it could not there. To see what a runner sees, move such folders out of
  `build/` altogether: the licence check reads every folder under `build/`,
  so one renamed in place fails it. A local pass of `test-python-versions`
  counts only without them.
- The mutation flake (2026-11-29): Mull ends a mutant run after ten baseline
  runs (about 0.4 s here) and counts a timeout as killed, so a stall after
  the baseline turns a survivor into a "stale" `mull.yml` entry. Steady CPU
  load does not reproduce it (the baseline slows too): start the load after
  Mull prints its baseline. GitHub keeps no Mull report, so a run's mutant
  statuses cannot be read afterwards. A load test of 64 busy processes for
  minutes took this Mac's load average to 95: keep such tests short.
- #87's diagnosis (2026-11-29): macOS strips `DYLD_INSERT_LIBRARIES` when a
  protected program (`bash`, a script) starts the test, so set it on the
  command that runs the program itself. dyld ignores an `__interpose` section
  in the main program; a library's works. macOS's allocator puts `malloc` and
  `aligned_alloc` blocks in the same bucket in about 1 process in 4, so a
  reproduction that frees `malloc` blocks reports 1 run in 4; one exception
  type thrown after another of the same size reports every run. ASan's free
  history cannot show such reuse: its allocator quarantines freed blocks.

- Step 3's first runs (2026-11-28/29): macOS 26 cannot unwind a C++
  exception through a return address signed by `-mbranch-protection`, so
  every error aborted Python there; macOS 27 can, hence the floor (ADR
  0062's amendment; the wheel is `macosx_27_0_arm64`, macOS jobs on GitHub's
  `xcode-27` image). GitHub's `macos-26` image has an earlier Apple clang 21
  (`21000101`) that refuses `-Wlifetime-safety` and its `-Wno-` form.
  Runners do not set `PYTHONDONTWRITEBYTECODE` as Tomas's shell does: a
  test running Python in a scratch repository writes `__pycache__` there.
  A `uv` started by a test under `test-python-versions` needs `UV_PYTHON`
  or it remakes the environment with `.python-version`'s 3.12 mid-run.
  `uv run` never removes a package the lock dropped; uninstalling the
  official `duckdb` removes sqlearn's `_duckdb` too (`uv sync
  --reinstall-package sqlearn`). A job cannot download another run's
  artifacts (`contents: read` only): a probe went on `main` as a hand-run
  workflow, removed after (`133465b`, `12506be`). `gh run view --log-failed`
  waits for the whole run: read a finished job with `gh api
  --allow-escape-sequences repos/glaucis/sqlearn/actions/jobs/<id>/logs`.
  DuckDB builds jemalloc into Linux by default (`ENABLE_JEMALLOC`).
- pytest's `-r` option replaces its default `fE`: `addopts` carries
  `-rfEs`, never a bare `-rs`, which hides the failures from the summary.
  commitlint's `site` is a scope: `ci(site): …`, never `site: …`. A new test
  that reads a file outside `TOOLING_INPUTS` fails
  `test_every_file_the_tooling_tests_read_is_a_tooling_input`: add the path
  there. `ruff check --fix` removes an import added before its first use:
  add the import with the code that uses it. (2026-11-28)
- The profiling queue (2026-11-28): on the first real profile, check that
  (i) a profile's wall time and cores are samply's whole run (start-up and
  symbolication included), not the program's alone: take the program's span
  from the profile if the numbers mislead; (ii) idle-thread samples may
  inflate `system`; (iii) whether samply's rusage covers the program. samply
  0.13.1 records on macOS without `samply setup`: never run `samply setup`
  (it codesigns and changes the system). A subagent that commits while its
  own `just done` runs leaves it "Not remembered": rerun it on the final
  tree before trusting "Checks: passing".
- C++ work (2026-11-28): while headers are half changed, build with
  `cmake --build --preset <p>`, not `uv run`, which rebuilds the wheel and
  fails mid-edit. Catch2 here cannot print a `string_view` comparison (it
  fails to link): compare `std::string`. A Catch2 assertion on another
  `std::thread` ends the program (`std::terminate`): collect, then check on
  the main thread. macOS refuses to disable a `sigaltstack` with a size
  below `MINSIGSTKSZ` (ENOMEM). A `constexpr const char *` to a literal
  differs by translation unit: compare a `std::to_array` object's `data()`.
  AddressSanitizer gives every thread a 512 KiB alt stack, so a sigaltstack
  test goes red only in `release`. `atos -o` names macOS's shared-cache
  libraries wrong: `atos -p <own pid>` (same boot).
- A worktree with submodules cannot be removed with plain
  `git worktree remove`: check `git -C <wt> status --porcelain -uall` and
  `git -C <wt> submodule foreach` show nothing, then `--force`. A new
  worktree needs `just setup` (submodules and the module build, minutes).
  After a fast-forward, `just done` on `main` runs nothing: the worktree's
  pass of the same tree counts. Subagents still reach for a `tail -f`
  Monitor while waiting: name it in their brief as forbidden. The docs
  tagger writes non-paths into `related:` (a branch name, "ADR 0001"):
  `just links` now refuses them. (2026-11-28)

- Bazel (the prototype, `claude/bazel-prototype-266e9b`): the registry's
  cpptrace compiles libdwarf (LGPL), so it is built from the submodule;
  rules_foreign_cc passes `--copt` into CMake's flags, so a define both set
  clashes (use `--per_file_copt`); apple_support's toolchain needs
  `--features=external_include_paths` or Catch2's headers fail our
  warnings, and `--macos_minimum_os=15.0` or libc++ refuses 10.11; rules_cc
  sets up no macOS toolchain without `BAZEL_USE_LEGACY_MACOS_TOOLCHAIN=1`;
  two toolchains need `--platform_suffix` or a switch rebuilds everything;
  a `cc_import(alwayslink)` loses to the same archive linked plainly (use
  `-force_load`). bazelisk is installed (`brew install bazelisk`, Tomas's
  yes of 2026-11-27). (2026-11-28)
- A new source in `engine/src/bindings/`, `engine/extension/src/` or
  `engine/bench/` has no compile flags in clangd until `just tidy-engine`
  reruns. The plugin starts a bare `clangd`: name the binary with `lsof`.
  `clangd --check` counts failed refactoring tweaks as errors: read the
  `E[` lines. (2026-11-27)
- Selecting by group: an edit of `validation/__main__.py`, `_cases.py` or
  `_version.py` reruns every runner (the selection modules in
  `_record.SELECTION` no longer do), so group them into one commit. The
  first `just done` after a record's key changes reruns everything once.
  sqlearn's version carries the commit hash (`build_identity.hpp`,
  `-DEXT_VERSION_SQLEARN`, `sqlearn_describe.c`): the fingerprints cut
  exactly sqlearn's installed version, so a build made outside uv (another
  version) over-runs. clang has no `-fpreprocessed`: `_groups.stripped()`
  uses `-Xclang -dump-raw-tokens`. (2026-11-28)
- sqlearn builds without isolation, so `uv lock`, `uv lock --check` and
  `uv add` need the build group installed: in an empty environment run
  `just build-tools` first (`check-lockfile` and `upgrade-dependencies` do).
  `uv build` follows `no-build-isolation-package` too: `just build-package`
  passes `--no-config` to stay isolated. A plain `uv sync --only-group`
  uninstalls the rest: `--inexact`. `[tool.uv.dependency-metadata]` for the
  project itself drops its dependency groups, and
  `extra-build-dependencies` keeps the random build path. CMake's
  `string(JSON SET)` pretty-prints: the groups manifest escapes by hand
  (`sq_json_string`). (2026-11-28)
- A session isolated in a worktree refuses compound `git` commands: run
  plain ones from the worktree. A subagent's sandbox can refuse
  `git submodule update`. A subagent's commit can be refused without its
  noticing: check `git log` and `git status` after each report.
  (2026-11-28)
- The docs tagger writes `related:` entries that are no paths (`ADR-0029`,
  `docs/adr/0070.md`, a bare page name), even into new files: `just links`
  names each, so fix them before its frontmatter commit. (2026-11-27)
- The docs tagger's frontmatter is committed on its own (`docs: refresh the
  docs index frontmatter`) after checking every `related:` path exists; it
  has written paths that do not exist and names that are not paths. Left
  uncommitted it blocks `git switch`. It keeps a stale `summary` after a
  rewrite: edit `summary` and `tags` by hand, never `mdindex:`. `just fmt`
  can pick its edits up. It rewrites frontmatter while `just done` runs, which
  then says "Not remembered": commit its edit on its own, rerun. (2026-11-28)
- commitlint takes no scope but `hooks`, `site`, `deps`; lines at most 72
  characters; a body line starting `word:` reads as a footer.
- ThreadSanitizer delivers signals late (the crash group's chaining cases
  failed, one hung 20 h); TypeSanitizer cannot see the kernel's writes of
  siginfo and ucontext. Every CTest test has a 300 s timeout. Run
  `just sanitize` and `just mutate-engine` after any new group or raw file.
  (2026-11-25)
- macOS drops `SA_RESETHAND` from what `sigaction` reports back. ccache's
  `compiler_check=mtime` serves an old compiler's objects behind `xcrun`:
  the presets check content. DuckDB 2.0.1 refuses `SELECT * FROM (t)`.
  (2026-11-24)
- Apple clang has no libFuzzer runtime and refuses `detect_leaks` on Apple
  silicon: use Homebrew LLVM with `-isysroot $(xcrun --show-sdk-path)`.
  `-std=c++26` is accepted with almost no C++26: test by `__cpp_*` macro.
  In zsh, `$flags` holding several flags is one word. (2026-11-21)
- MLX was weighed and left out: float64 only on its CPU, `exp` and `erf`
  in float32 there (`docs/questions/archived/engine-compute-libraries.md`).
  (2026-11-21)
- pytest-testmon misses code run at import, files read as data and
  compiled code: dropped for selection by group. A `-p` pytest plugin loads
  before coverage starts: import nothing of sqlearn in one. (2026-11-22)
- Subagents: they leave `tail -F`, `until` and `pgrep` wait loops unless
  told not to (check `ps -Ao command | grep "tail -F"` after each); skip
  watching a test fail unless asked for the RED output; invent reasons and
  attribute them to Tomas unless told "no reason the source does not give".
  One reporting BLOCKED while "waiting on its background work" can wake:
  stop it before dispatching another into the same worktree. One denied a
  `kill` asked the controller to do it: refuse, ask Tomas. When the network
  drops (ENOTFOUND), resume the same agent with SendMessage. (2026-11-22)
- While `just test` runs in a worktree, start no other `uv run` there: it
  reinstalls the editable sqlearn after a commit. The harness moves a long
  foreground command to the background after about 2 minutes: wait for its
  notification, never start a second copy. `just verify > log; rc=$?` keeps
  `just`'s exit. A wait loop on a log whose last line has no newline never
  ends: wait on the PID; `while pgrep -f name` matches itself. (2026-11-22)
- A failure that repeats exactly is not summation order: check the
  environment (an OS update changed Accelerate and `eigh`'s last digits;
  `environment.json` records `os_release` and `blas`). DuckDB sums doubles
  in thread-finish order: compare within a bound (ADR 0043). (2026-11-22)
- DuckDB 2.0 facts: no `log1p`; halves round away from zero (numpy: to
  even); a bare `1.0` or `-0.0` literal is DECIMAL; NaN sorts greatest;
  pandas hands NaN as NULL; `FILTER (WHERE ...)` copies inputs per
  aggregate outside `memory_limit` (write `agg(CASE ...)`); exact
  `quantile_cont` and `count(DISTINCT)` do not spill; parsing and binding
  are outside `memory_limit`; `TIMESTAMP WITH TIME ZONE` reaches Python
  only through pytz (fetch as text); a collated VARCHAR reports `VARCHAR`,
  a NULL-only column `"NULL"`; cast errors come at execution
  (`ConversionException`, `BinderException`); projecting columns by name
  loses one differing only by case; an unfinished `execute` result blocks
  the connection (`ResourceInUseException`); `profiling_output` keeps only
  the last statement. (2026-11-21)
- `sq.load` security (for its rewrite): whole-branch reviews found what
  per-task ones missed (#55, #65); values reach `Fraction` only as plain
  `int`/`float`, and the class lookup stays static. (2026-11-20)
- Medium refuses the web-fetch agent (403): ask Tomas to paste the text.
  BSD `sed -i` needs an extension and has no `\b`: use Edit or perl. macOS
  has no `timeout`. The git stash is shared by all worktrees: never a bare
  `git stash`. After `git merge`, `git branch -d` refuses when the upstream
  is behind: check `git merge-base --is-ancestor`, then `-D`. (2026-11-21)
- `gh issue create --project sqlearn` can leave an issue off the board: add
  it with `gh project item-add 6 --owner glaucis --url <url>`, then
  `gh-board status` (rerun once if it fails, then `GH_BOARD=glaucis/6
  gh-board audit`). (2026-11-21)
- Benchmarks: record `uptime` before and after; write large data as Parquet
  with `COPY`, one probe per subprocess. (2026-11-12)


## Just finished

- **#90, Actions and caches** (2026-11-29, opened, designed, built and closed
  that day; spec `docs/specs/archived/actions-and-caches.md`, plan
  `docs/plans/archived/2026-11-29-actions-and-caches.md`, ADR 0082, the page
  `docs/architecture/stores.md`, the findings
  `docs/questions/caches-what-works-and-what-fails.md`). 38 commits,
  `435619c..a920a7e`.
  - **How it ran:** Tomas chose it before step 4, approved approach A (the
    same jobs, each made fast), ruled three points (Python 3.12 tested once;
    `just clean` takes the build folders, `just clean-stale` for every day;
    the shared DuckDB build is its own issue, #91), set the repository's
    cache to 365 days and 50 GB during the design, and gave one go-ahead for
    pushes and runs. Ten tasks, each by an implementer and a reviewer, then
    a review of the whole change, one fix round and its re-review.
  - **Built:** `validation/_stores.py` and `just stores`, `stores-stale`,
    `clean-stale` (`c90b249`, `c475cd9`, `f396dbd`, `9f8286c`);
    `validation/_github_caches.py` and `just clean-github-caches`
    (`0b27763`); the `clean-caches` job, CodeQL's caches off, artifacts kept
    7 days (`aeb1f66`); `just cache-hash`, the restore by exact key and the
    `save-cache` action (`debe46b`, `a2e7fc5`, `d13517d`, `7c3a043`); uv's
    caches off (`ac4aba9`); `suite` in `validation/_pytest_sets.py`, Python
    3.12 once and each Python in three passes (`7b3c582`, `aec6541`); the
    Linux wheels' `tools` input, their compiler cache tried and removed
    (`bbb2afb`, `d13517d`); the SQL tests' deployment target (`1ab1597`).
  - **Measured:** 22 runs of the release tier in all, 9 of them for this
    work (14 to 22), every one in the findings' appendix A. Warm: 43 minutes
    to 23.2 and 25.9; `macos-checks` 41 to 22.9 and 25.5, so the 28-minute
    aim is met; pytest 29.1 to 11.5 minutes. Cold, `macos-checks`: 56.9 and
    65.1. Storage 6.88 GB in 26 caches to 2.3 GB in 9.
  - **Proven on real runners:** a cold job saves a full cache; a warm one
    restores by exact key and saves nothing; a job that fails with nothing
    restored saves a partial cache (`46295206013`, `46300063853`); the next
    run restores it, passes, saves the full one, and the cleaning job
    removes the partial one (`46305764593`); the cleaning job's token is
    enough; each job prints its own run's ccache statistics (`46313866243`).
  - **Against the spec, after the runs:** the Linux wheels keep no cache
    (EPEL 8's ccache fails with GCC 14); the presets are in the key; the
    `[tool.scikit-build*]` tables stay in the key; the deployment target
    bought no ccache hits (13 of 1,642).
  - **The two runs on this Mac, with Tomas's go-ahead:** the first real
    `just clean-stale` removed nothing (no folder was stale), and its `uv
    cache clean sqlearn`, run from inside the recipe's `uv run`, waited for
    the cache lock that `uv run` holds and failed after 300 seconds; run on
    its own, `uv cache clean sqlearn` removed 151 files (107.7 MiB) and left
    the 581 cached `sqlearn-*.whl` (7.3 GB) where they were. `clean-stale`
    now runs no `uv cache` command that changes the cache or waits for its
    lock; it only asks uv where the cache is, and says what it leaves
    (`9f8286c`, #93). The final `just done` passed on `f464135` (387
    seconds; the `sqllogic` program rebuilt, its tests passed) and on
    `7f92b5b` (121 seconds).
  - **Left unsolved, each filed:** #91, #93, #94, #95, #96 ("Next up").
- **Linux and Windows on GitHub alone** (2026-11-29, Tomas; ADR 0083,
  `60d53af`, #89's note): the Mac builds and tests macOS only. Docker and
  Parallels left the plan.
- **The two tooling proposals are in the repository** (2026-11-29, Tomas
  asked; `3f9ce4c`): `docs/questions/sqlearn-complete-setup.md` and
  `docs/questions/justfile-restructuring-guide.md`, unchanged from the files
  he gave. #92 is their review, blocked by #89.
- **Issues opened on 2026-11-29:** #91 (the shared DuckDB build), #92 (the
  review of the two proposals), #93 to #96 (what #90 leaves unsolved; Tomas
  asked for one issue for the cache cleaning and for all such issues to be
  documented). All in the "Native engine" milestone, on the board.
- **The board matches the repository** (2026-11-29): `gh-board audit --fix`,
  with Tomas's yes, set five older closed issues to Done (#4, #6, #86, #87,
  #88); #90 is Done.
- **Each job checks the machine it runs on** (2026-11-29, Tomas asked; #90):
  `just check-platform`, the setup action's first step after `just`, compares
  GitHub's names for the runner (`runner.os`, `runner.arch`) with `uname`
  and refuses a process Rosetta translates. Run 11's logs and wheels already
  showed every job native (#90's note): macOS arm64 by Apple clang, Linux
  x86_64 and aarch64 by GCC 14, no emulation set up anywhere. On real
  runners (`46274312910`, `46274315845`) it printed `Linux x86_64`,
  `Linux aarch64` and `Darwin arm64`, each the runner asked for. Not yet
  run with it: `macos-checks`, `macos-engine`, `codeql`, the wheels.
- **Phase 1 step 3, the workflows and the site** (2026-11-29, #79; plan
  `docs/plans/archived/2026-11-28-workflows-and-site.md`). "Release tier"
  run 11 (`46268731862`, every job, on `54a0bba`) is green: `macos-checks`,
  `macos-engine`, `macos-mutate`, `linux` on x86_64 and arm64, `codeql`, and
  the three wheels, each kept with its `.map` and `.map.build`
  (`macosx_27_0_arm64`, `manylinux_2_28_x86_64`, `manylinux_2_28_aarch64`).
  It took 43 minutes; `macos-checks` 41, against 99 in run 10, the build
  cache found for the first time. The site is live
  (https://glaucis.github.io/sqlearn/dev/). Eleven runs in all; the last
  four fixes are `c9de20b` (#87), `6dd4d64` (the mutation timeout),
  `75d8af1` (one job alone) and `54a0bba` (the installed wheel's build).
  Runs 9 and 10 were one job each. Next: step 4.
- **One job of the release tier alone** (2026-11-29, Tomas asked): the
  workflow takes `jobs`, `all` (the default) or one job's name
  (`gh workflow run release-tier.yml -f jobs=macos-mutate`); a run of one
  job does not wait for a whole run, and the release job needs `all`.
  Used by runs 9 and 10 and by the two runs on `cf0f555`: the other jobs
  were skipped each time. `actionlint` is not installed here.
- **The mutation check's timeout** (2026-11-29): run 8's `macos-mutate`
  failed because `src/raw/demangle.cpp:21:9:cxx_remove_void_call`, kept in
  `mull.yml` as a survivor, "no longer survives". Same code, image and LLVM
  as run 7, which passed. Reproduced here with a CPU burst after Mull's
  baseline: a survivor lost in 4 of 32 runs, that mutant in 2.
  `validation/_mutate.py` now passes `--minimum-timeout 10000`: 10 burst
  runs all matched the quiet machine, and `just mutate-engine` passes in 22
  seconds. `macos-mutate` has passed on GitHub in every run since (9, 11
  and `46274315845`). Not read: that mutant's status in run 8 itself.
- **The macOS jobs' recipes, run here on `196eb83`** (2026-11-29; Tomas
  chose `verify-checks` here before another GitHub run): `just verify-engine`
  passed, and `just verify-checks` passed in 31 minutes (load 4 to 5 at the
  start): every check in full, `just audit-groups` for the first time on
  this machine, the licences, `test-all` (732 passed) and Python 3.12 to
  3.14 (675 passed each). This shows nothing about GitHub's runners or
  Linux, and the pass on 3.13 and 3.14 leaned on stale build folders (the
  trap above): on GitHub the same recipe failed until `54a0bba`.
- **#87, TypeSanitizer's false report in `test_core`** (2026-11-29, #87):
  on macOS its runtime does not hook `aligned_alloc`, which allocates every
  exception. The `tysan` flavour now links a hook into each of its programs
  (`engine/tests/tysan/`, `SQ_TYSAN_HOOK`); `test_core` gave 0 reports in 200
  runs, 40 in 250 before. `tysan_hook.needed` fails, saying to delete the
  hook, the day LLVM hooks it itself. `macos-engine` passed with it on
  GitHub in runs 8 and 11, and #87 is closed. Not done: no LLVM issue is
  filed, and
  which LLVM release hooks `aligned_alloc` on macOS is not established
  (its main branch's source reads as if it does).

- **Step 3's first runs and their fixes** (2026-11-28/29): runs 1 to 7, 23
  commits on `main` (`6581c61` to `9c5f03d`, pushed), among them jemalloc
  listed (Tomas: keep it), the macOS floor at 27 (`073f762`, ADR 0062's
  amendment), and the local map reader fixed (`8a4d3b0`). The site is live at
  https://glaucis.github.io/sqlearn/dev/ (Pages on, Task 6 step 6). The
  `workflows-and-site` branch is deleted on GitHub. #4 and #6 are closed.
