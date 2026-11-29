# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-11-29 · Branch: `main` · Last commit:
`docs: add the last run to the caches' findings (#90)`, pushed; everything
of #90 is on `main` · Checks: `just fmt`, `just check`, `just links`,
`just docs` and `just test` passed on the fixes' tree; the whole "Release tier"
run `46306507204` on `b858a25` is green; the whole run `46313866243` on
`44f90aa`, the review's fixes among it, is green too (25.9 minutes; the
statistics' reset and the skipped statistics step ran as written); the final
`just done` has not run on this Mac (below)

Verify with: `just done` (`just verify` is the release tier)

## In progress

- [verified] **Step 3's minor review findings** left: the tag is checked only in
  the last job; `brew install llvm` itself is unpinned (`llvm@23`; its version
  is now in the build cache's key); on Linux `dev` and `tsan` build with GCC,
  not LLVM as the recipe says; `--map` names other images from the reader's own
  files; `_platform_ok` refuses a legacy manylinux alias, `asset_stem` takes the
  last tag part; `check-wheel` neither installs the official `duckdb` beside it
  nor cuts the network; an empty `SQ_LLVM_ROOT` gives `/bin`; apt.llvm.org's key
  has no pinned fingerprint.

## Waiting on the user

- **To read and discuss (Tomas asked, 2026-11-29):**
  `docs/questions/caches-what-works-and-what-fails.md`: what #90 found
  about the caches, what works and what fails and why, on each platform,
  every run with its times, the caches' sizes, and nine decisions with the
  agent's recommendation for each.
- **Your go-ahead for the final `just done` on this Mac (#90):** the
  `sqllogic` preset's change (the wheel's deployment target) makes it
  rebuild DuckDB's test program here, which takes minutes. Every other check
  of `just done` passed locally before the pushes, and the SQL tests passed
  on GitHub in every `macos-checks` run. #90 stays open until it passes.
- **Your go-ahead for the first real `just clean-stale` on this Mac (#90):**
  it has run on scratch folders only. It will settle what `uv cache clean
  sqlearn` removes of the `sqlearn-*.whl` files under uv's
  `sdists-v11/editable/` (7.7 GB on 2026-11-29, by `just stores`), and
  whether it blocks on a cache lock under the `uv run` that starts it (the
  recipe is `uv run --locked python -m validation._stores --clean-stale`).
  The stores page's row and the recipe's message are corrected from what it
  shows.
- **Asked on 2026-11-29, not answered yet:**
  - Six tests still read `build/<this Python's tag>` and skip without it
    on 3.13 and 3.14 (`tests/engine/test_presets.py`, `test_sanitizers.py`,
    `tests/validation/test__crash_report.py`). Switch them to
    `validation._groups.installed_build`, as the manifest tests were? They
    compare build paths, so a switch may bring new failures.
  - This Mac's stale `build/cpython-313` and `build/cpython-314` are parked
    in that session's scratchpad (`stale-builds/`), which a reboot may
    clear. Delete them, or move them back? They hid the Python 3.13 failure.
  - A scheduled "Release tier" run would change the rule that nothing runs
    by itself before `1.0.0`.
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
- Optional: `brew install actionlint`, so the workflows can be linted here
  (`just doctor` lists it as optional); not installed without your yes.
- The first `just bench-queue` (ADR 0081): today it runs `bench_buffer` and
  its profile, seconds each, one core; it measures only on an idle machine.
  Awaits your go-ahead. It replaces running `just bench <name>` one at a
  time.

## Next up

- **A short hand-started workflow for GCC** (Tomas asked for faster CI
  rounds, 2026-11-28; #90 did the rest of that, "Just finished"): building
  and testing the engine alone with GCC on Linux x86_64 and arm64, in
  minutes; it would have found the GCC batch at once. Not in #90's design.
  Today `-f jobs=linux` runs the whole Linux job, 7.0 minutes warm on x64 in
  run `46306507204`.
- **What #90 left unsolved in the build caches** (on #90's last comment):
  sqlearn's own sources are not in the cache key, so each run compiles what
  changed since the cache was saved, and that grows with the engine until a
  compiler or a pin changes the key; one way out, not designed: save a
  fresh cache when a job's ccache misses pass a threshold (the statistics
  are each run's own since `7c3a043`). And a slot whose job is gone keeps
  its last cache (two empty `…-wheels-…-partial` caches today).
- **One DuckDB build shared by the wheel and the SQL tests' program: #91**
  (split from #90, Tomas's ruling of 2026-11-29): it saves about 17 minutes
  on a cold run only, and needs a build folder moved or DuckDB built as a
  library.
- **Where each platform is developed and proven** (Tomas, 2026-11-29, ADR
  0083): this Mac builds and tests macOS only; Linux and Windows, x64 and
  arm64, on GitHub's runners alone, started by hand, one job where one is
  enough (`-f jobs=<job>`), the whole tier before a release. Docker and
  Parallels left the plan: a fallback for a bug that needs a debugger. For
  a public repository the standard runners are free with no cap on minutes
  (GitHub's runner and billing pages, read 2026-11-29). A scheduled run
  would change the rule that nothing runs by itself before `1.0.0`: not
  decided.
- **The review of the complete-setup brief and the justfile guide: #92**
  (Tomas, 2026-11-29: after #89). The two files are
  `docs/questions/sqlearn-complete-setup.md` and
  `docs/questions/justfile-restructuring-guide.md`, proposals by an
  assistant that read the repository and ran nothing in it; Tomas has ruled
  on none of their decisions. The agent's note on the issue: reading it
  before #89 would save renaming #89's recipes and jobs afterwards.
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

## Dead ends and traps

- Actions and caches (2026-11-29): GitHub's dependency-caching documentation
  (read 2026-11-29) says the cache prefix-matches the primary key when there is
  no exact hit, so an empty or short key would restore another key's cache: the
  setup action's empty-hash guard is for that. A cache restored full is never
  saved again, so anything that rebuilds much must be in the key. EPEL 8's
  ccache 3.7.7 fails with GCC 14 in `manylinux_2_28`
  (`cc1plus: error: to generate dependencies you must specify either '-M' or '-MM'`).
  A failed command substitution inside an argument does not fail a GitHub `run:`
  line. `git submodule status` prints describe names that change with upstream
  refs. A test that stands for "a machine without a tool" must give the step a
  PATH with no system directory (`/usr/bin/ccache` exists on the Linux runner).
  A link to `page.md#anchor` needs a declared target here, and `just links`
  checks paths only. The cache usage API lags behind the cache list by minutes.
  Runner speed varies twofold between runs.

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

- **#90, Actions and caches** (2026-11-29; spec
  `docs/specs/archived/actions-and-caches.md`, plan
  `docs/plans/archived/2026-11-29-actions-and-caches.md`, ADRs 0082 and 0083,
  the page `docs/architecture/stores.md`): `git log --oneline 435619c..HEAD`,
  from `3262558` (the design) to `b858a25`, among them the cleaning recipes
  (`c475cd9`), the cleaning job (`aeb1f66`), the cache key and its save after
  a failure (`debe46b`), Python 3.12 once (`7b3c582`), uv's caches off
  (`ac4aba9`) and the presets in the key (`d13517d`). The last whole run,
  warm, every job green: `46306507204` on `b858a25`, 23 minutes (run 11: 43);
  `macos-checks` 41 to 22.9 minutes, so the 28-minute aim is met, and the
  Python tests 29 to 11.5. Cold, on the final key (`46300063853`):
  `macos-checks` 65.1. Storage 6.88 GB in 26 caches to 2.3 GB in 9. Proven on
  real runners: a cold job saves a full cache, a warm one saves nothing, a
  failed job with nothing restored saves a partial one, the next run restores
  it and the cleaning job removes it (`46305764593`). Against the spec: the
  Linux wheels keep no cache (EPEL 8's ccache fails with GCC 14); the presets
  are in the key; the `[tool.scikit-build*]` tables stay in the key; the
  deployment target bought no ccache hits (13 of 1,642, #91). Not solved:
  sqlearn's own sources are not in the key; a slot whose job is gone keeps
  its last cache until GitHub's retention; a cold `macos-checks` is still
  about an hour (#91). Not done: the final `just done` on this Mac, the
  first real `just clean-stale` here ("Waiting on the user"), and closing
  #90.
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
