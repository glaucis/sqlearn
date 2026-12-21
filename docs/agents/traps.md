---
type: note
tags: [traps, dead-ends, build, ci, caches, bazel, duckdb, git]
summary: "A running log of dead ends, gotchas and lessons from earlier sessions: the release tier and its caches, C++ and tooling traps, DuckDB behaviour, git/worktree and subagent pitfalls, and the move to Bazel."
related: [docs/specs/archived/bazel.md, docs/architecture/setup.md, docs/architecture/testing.md, docs/architecture/stores.md, docs/questions/archived/bazel-prototype.md, docs/questions/archived/engine-compute-libraries.md, tests/validation/test__stores.py, tests/validation/test__github_caches.py, tests/engine/test_bound_types.py, engine/bazel/actions.bzl, HANDOFF.md]
mdindex: [type=edb465, tags=5140c4, summary=5d33bd, related=53f14b, qmd=1874bf]
qmd: {metadata: {type: note, tags: [traps, dead-ends, build, ci, caches, bazel, duckdb, git], archived: false}}
---
# Traps and dead ends

> **History before the cut-over to Bazel (2026-12-07).** The recipes, presets,
> folders and records this page names are those of the build before part 7 of
> [the move to Bazel](../specs/archived/bazel.md): most are gone. The traps that still
> hold are in `HANDOFF.md`'s "Dead ends and traps"; how the build works now is
> [setup](../architecture/setup.md) and [testing](../architecture/testing.md).
> After pulling part 7 into a checkout that built before it, run
> `just clean local stale` once: CMake's `engine/build/` and `.venvs/` are no
> longer ignored by git or Bazel, and they, the wheel builds under `build/` and
> the old records are no longer used; it removes them. A bare `uv run` no
> longer rebuilds sqlearn with another CMake: `uv sync` compiles nothing, and
> `just build local module` puts the module into `.venv`.

What earlier sessions tried that failed, what bit, and what to do instead,
moved here from `HANDOFF.md` on 2026-11-30 so that the handoff stays short
enough to load whole into every session. Nothing was cut: the text below is
as it stood there. `HANDOFF.md` keeps the newest traps and points here; a
trap that still holds after its work is done comes to this page.

Read the part for the work in hand before starting it: the builds and
caches, the C++ tools, DuckDB's own behaviour, git and worktrees, the
subagents.

## The release tier and its caches, as they worked on 2026-11-29

The workflows before the actions' redesign (#92), which deleted them:
`docs/architecture/stores.md` has today's. The whole account is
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
- Sizes after the clean-up of 2026-11-30 (Tomas: "clean up all local things...
  what we do not need in this project"): `build/` 0.3 GB, `engine/build/` 1.0 GB
  (`dev`, `llvm-dev`, `release`, `sqllogic`, Mull's download), `.venv/` 1.1 GB,
  ccache 3.2 of 5 GB, uv's whole cache 2.5 GB. 41 GB were freed: uv's cached
  sqlearn builds (630 wheels, 8.2 GB), then `uv cache prune` (38 GiB of entries
  nothing used, Tomas's word that his other projects are safe), `.venvs/` (4.1
  GB), the six preset folders the release tier alone uses (`tsan`, `lsan`,
  `tysan`, `coverage`, `mutate`, `fuzzing`) and the coverage wheel's build, the
  Bazel prototype's worktree (1.9 GB; its branch `claude/bazel-prototype-266e9b`
  was kept until 2026-12-08, then deleted; its report is
  `docs/questions/archived/bazel-prototype.md`), and the parked stale builds.
  What was removed comes back by itself: the first `just verify` rebuilds the
  presets from ccache and remakes the three Python environments, minutes each.

**Tomas's settings on GitHub** (2026-11-29): cache retention 365 days, size
limit 50 GB, Actions budget $0 (raised to $5 a month on 2026-12-12, so the
50 GB applies; ADR 0095). With the $0 budget the cache turned read-only
past 10 GB; storage is 2.3 GB. All three re-read 2026-12-08, storage 3.2 GB:
`docs/architecture/stores.md` has the commands and what each limit means.

## Dead ends and traps, to 2026-11-30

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
  silicon: use the locked LLVM with `-isysroot $(xcrun --show-sdk-path)`.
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

## Dead ends and traps, from the specs of #92 (2026-11-30)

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
- Only a run on `main` saves a
  cache: a cache design cannot be proven warm from a branch. (2026-11-30)
- macOS's `sed` has no `\\|` in a pattern: use two `-e` or `grep -E`.
  (2026-11-30)
- The docs tagger wrote non-paths into `related:` of both new specs (`ADR 0083`,
  `"#92"`); `just check local links` did not refuse them this time. Check a new
  file's frontmatter by eye. (2026-11-30)
- commitlint refuses a first line over 72 characters and warns on a
  capital after the type (`docs: Xcode...`). (2026-11-30)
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
- A bare `uv run` (or `uv run --locked`) outside `just` syncs the project,
  and its build configures `build/cpython-*` with the first CMake on the
  `PATH`, Homebrew's in an agent's shell: the next `just` command then fails
  ("was made with other tools … and remembers them"), and
  `test_no_build_folder_here_names_homebrews_tools` fails. Run a script with
  `uv run --no-sync`, or put `tools/bin` first on the `PATH`; to repair,
  remove that folder and run `just build local module`. (2026-12-04)

## Dead ends and traps, from 2026-11-30 to the move to Bazel (moved here 2026-12-08)

Moved from `HANDOFF.md` once the move to Bazel (#106) was merged. Those that
named only the CMake build are left out: it builds none of our code now.

- **`bazel test --test_tag_filters=-full` still builds a filtered test's
  data**, and every non-test target the patterns name: it built the sanitized
  DuckDB in the by-change tier until `.bazelrc` gained `test
  --build_tests_only`. A target that must still be built under `bazel test`
  needs a `build_test` (the fuzz objects have one). (2026-12-05)
- **`start_session` is refused on an automated turn**: the app starts a nested
  session only on a turn of Tomas's own, not on a turn a nested session's note
  or a subagent's report began, even within his own coordinating conversation.
  Ask him in one line, with the plans committed first. (2026-12-04, again
  2026-12-07)
- **Two controllers must never run in one checkout**: when part 2 started, the
  session that started the work and the one it started each ran a task-1
  implementer, and both wrote the same files. One checkout, one controller: a
  session that hands work over stops its own first. (2026-12-04)
- **An analysis test made with skylib's `config_settings` reads its target in
  a configuration of its own** (`…-ST-<hash>`, "evaluating for analysis
  test"), not the one that is built. A test that must read the built target
  reaches it through the transition itself (`engine/bazel/actions.bzl`'s
  aspect). (2026-12-04)
- **DuckDB's test runner exits 0 for a file with no assertion, and for one
  wholly skipped** ("All tests were skipped"): Bazel's SQL tests ask for "All
  tests passed" with at least one assertion. (2026-12-04)
- **For a throwaway script use `/usr/bin/python3`, or go through `just`**: a
  bare `uv run python` once reconfigured the old CMake build with Homebrew's
  tools. Since part 7 `uv sync` compiles nothing; a stale or missing module in
  `.venv` is cured by `just build local module`. (2026-12-04)
- **`just verify macos` (any `<where>` but local) refuses an uncommitted
  tree, and the docs tagger edits frontmatter in the background**, so the tree
  can turn dirty between two commands. Commit the tagger's edits first (check
  every `related:` path exists), or `git stash` just before the command. Never
  leave a `git stash pop` waiting behind a long command: it pops on whatever
  branch is out then. (2026-12-02)
- **The bench queue's idle bound is a quarter of the cores (2.0 here), and the
  Claude app alone holds the load near 2.1**, so every run in a session is
  recorded as loaded. Run benchmarks with the app closed, or publish with the
  load stated. (2026-12-02)
- **A test that builds a subprocess's environment from scratch drops
  `DEVELOPER_DIR`**, and on the runner the default Xcode is refused: pass it
  on (`2edcac4`). (2026-12-02)
- **A subagent "waiting on its own background work" resends its report**: once
  its work is committed and reviewed, stop it. (2026-12-02)
- **A reviewer's `until ! pgrep -f <name>` loop matches itself** and never ends.
  Look for alive tasks before handing over. (2026-12-02)
- **A failing command chained with `;` lets the next one run**: join dependent
  steps with `&&`. (2026-12-01)
- **A pipeline's `grep` can hide pytest's collection error**: filter for
  `ERROR` too, or read the exit code. (2026-12-01)
- **The locked `clang` is a 190 KB starter of a 72 MB library**: its version and
  bytes need not move when its package is rebuilt; its packages are what names
  it. (2026-12-01)
- **ccache gives a program named `clang++` Clang's options**: a test that puts
  GCC behind that name fails on Linux alone. (2026-12-01)
- **A version's uncommitted date** (`0.1.dev5+g1234.d20261201`) once moved the
  module's fingerprint, and the checks write files themselves. (2026-12-01)
- **conda's clang** reads a settings file on Linux even with
  `clang-no-conda-cfg`; release links want `-pthread`; an activated environment
  puts conda's `ld`, `ar` and `ranlib` first: never activate it. (2026-12-01)
- **`auditwheel repair` needs `patchelf`**, which the lock has not: it runs in
  the manylinux image (`validation/_manylinux.py`). (2026-12-01)
- **pixi's record of a link to another package's file holds the SHA-256 of
  nothing**, and pixi writes the folder's path into files: a copied checkout
  runs the first one's tools. (2026-12-01)
- **A mutation run rewrites the files it mutates**: run nothing else on them,
  and give a reviewer a frozen copy (`git clone --no-hardlinks` into the scratch
  folder). (2026-12-01)
- **Background work writes to `tasks/*.output`**: a command that reads "the
  newest" finds its own output. Name the file. (2026-11-30)
- **The pre-commit hook needs the built module**: a worktree without it cannot
  commit; work on a branch of this checkout. (2026-11-30)

## A binding file without nanobind's string caster (2026-12-15)

- **Every query fails with `std::bad_cast`, even `SELECT 1` without sqlearn
  imported.** A binding file called `nb::cast<std::string>` without
  `<nanobind/stl/string.h>`, so it compiled nanobind's generic caster under
  the same mangled name as the other files' and DuckDB's; the link kept that
  copy for the whole module, and DuckDB's own casts (`Connect`) went through
  it. Found in Task 9 of G1 by bisecting the bindings and `lldb` on
  `__cxa_throw` with the link map (`build/module/_duckdb.map`). Fix:
  `bindings/guard.hpp` includes the caster, so every file that includes it has
  it; `tests/engine/test_bound_types.py` refuses a binding file that reaches
  neither.

## MSVC and `nb::str` of an attribute (2026-12-18)

- **MSVC refuses `nb::str(obj.attr("name"))` that Apple clang and Linux's
  Clang accept** (error C2440): an attribute accessor converts both to
  `nb::object` and to `nb::handle`, so `nb::str`'s constructor is ambiguous
  there, and only a Windows build shows it. Bind the attribute to a named
  `const nb::object` first, then `nb::str(nb::handle(that))`. A plain
  `nb::handle` or `nb::object`, a temporary one included (`error.value()`),
  is fine. Found in G3 Part 3 (`98620d4b`) and again in Part 4's contract
  Task 1 (`identity_of`'s type names, fixed with #126's re-entry).
