# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions; finished work lives in the archived plans and specs it names.

Updated: 2026-12-12 · Branch: `main` (every part of the build loop merged, part
7 at `e427680`; pushed on his word "Yes merge all") · Checks: on
`build-loop-part-7` at the fix wave's `3e38f2c`,
`just check local all`, `just verify local` and the Bazel tests of
`//tests/validation/...`, `//tests/checks/...` and `//tests/githooks/...`
passed; `just loop` passed on all three at `91c083b`; on GitHub at `91c083b`,
`push.yml` green on all five places (run 48976240219) and the weekly run's full
tier green on Linux and Windows (48963181428; macOS failed on its skip list,
fixed in `9ee10e7`, not yet rerun)

Verify with: `just check local all` and the test types the work touches at a
commit; `just verify local` (the by-change tier, under a minute) before work is
called done; `just verify local deep` only on Tomas's word (ADR 0090, the
testing page's table "When each tier runs")

## In progress

**The build loop and its caches: all seven parts built and merged into `main`;
nothing of it is in progress.** Part 7, merged at `e427680` (2026-12-12,
subagent-driven on his word "All good use subagents", its GitHub runs on "Do
those GitHub runs if needed"): `push.yml` runs `bazel.yml` by change on the five
places on every branch push, then one cleaning; `weekly.yml` adds the full tier
on the five, warm; the cleaner keeps `main`'s entries for good, a branch's 30
days or until the branch is deleted, within 45 GB; the prune became a 6 GB trim.
Read: ADR 0095, the archived plan
`docs/plans/archived/2026-12-12-build-loop-part-7-github.md`, the archived index
plan's "Measured", part 7 (warm by change Linux x64 6.8 to 7.0 minutes against
10; a by-change run after the full tier restored its entries, 744 of 838 tests
cached on Linux). The first runs found three gaps of parts 1 to 6, fixed: a
test's `just` creating the cache root in Bazel's sandbox, and two skip lists.
The budget is $5 a month since 2026-12-12 (his change). The spec and the index
plan are archived with it. Part 6, merged at `51de88a` on his word ("Yes")
(2026-12-12, subagent-driven on his word "6 subagent driven. start"):
`just loop` runs the Mac's nine stages, then the Linux machine's six, then
Windows' three, stops at the first failure, and records each platform that
passed the working tree's content in `.git/sqlearn-checks/passes/<tree>.json`
(`validation/_passes.py`, `validation/_loop.py`, `just/loop.just`); the
pre-commit hook trusts a macOS pass of the staged tree and runs the secrets scan
alone; the pre-push hook refuses a push unless each pushed tip passed on all
three. Read: ADR 0094, the archived plan
`docs/plans/archived/2026-12-12-build-loop-part-6-loop-and-hooks.md`, the index
plan's "Measured", part 6 (warm 92 s end to end, 267 s after one live line of
`error.cpp`, both under load 6 to 11). The pass mark met: a planted C++ test
failure stopped the loop at stage 4; the closing docs commit ran the secrets
scan alone; a push to a scratch remote was refused for an unrecorded tip and
accepted for a recorded one. Every task reviewed, the branch reviewed whole (one
Important: the loop now says whether its record is HEAD's content), the fix wave
re-reviewed clean. **A push of `main` now needs `just loop` to pass on `main`'s
tip on all three first** (the new pre-push hook). The merged branches
`build-loop-part-1` to `build-loop-part-7` were deleted on his word
(2026-12-12).

Part 5, DuckDB built by Bazel, merged at `9de02e5` (2026-12-12): Bazel compiles
DuckDB, its four extensions, duckdb-python, nanobind and the SQL runner in
DuckDB's CMake unity groups with DuckDB's own flags (`SQ_DUCKDB_*` in
`engine/bazel/flags.bzl`); the CMake step, ccache and its stores are gone;
`//tests/validation:test__duckdb_lists` names each difference from DuckDB's
CMake lists at a version bump. Read: ADR 0093, the archived plan
`docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md`, and the
index plan `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 5:
warm 2.6 s Mac, 20.6 s Linux, 25.2 s Windows; a comment edit in the pins,
`flags.bzl` or the Python packages rebuilds nothing of DuckDB).

The Windows VM today (2026-12-11): Parallels 27.1.0, Windows 11 26H2 arm64,
suspended, 6 cores, 8 GB, shared networking at `10.211.55.5`, no shared folder
(SSH only; Parallels' Shared Profile and app sharing on, as he had them). Set up
by part 4's first task: OpenSSH with the key `~/.config/sqlearn/windows_vm_key`
(as `tomas`, key only), the Dev Drive `D:` (ReFS, 128 GB, trusted, Defender's
performance mode), long paths, Visual Studio Build Tools 2026 18.13.0 (MSVC
14.52 arm64, SDK 10.0.26100), Git for Windows 2.56.1.windows.2, uv 0.13.13, just
1.59.0, then on his word the C++ CMake tools, AddressSanitizer and ccache 4.14.3
(ccache removed again on 2026-12-12, part 5); the clone `D:\src\sqlearn`; every
step, version and size in `docs/architecture/setup.md`, "The Windows machine".
`just test windows-vm engine python sql`: 155 pass, 425 skipped as incompatible
(the targets of the two Python collection errors, `test__tools.py` and
`test_linalg_benchmark.py`, and `wrapper_test` among them, so the errors never
happen), `sql` left out by `just` on Windows, as on GitHub; the probe's answers
and the pass mark in the index plan, "Measured", part 4. A session of the Claude
app now reaches the VM.

The Linux machine (part 3) as left: `sqlearn-linux` stopped, from
`sqlearn-linux:3d9e6cad13af` (88 MB), its five volumes kept
(`sqlearn-linux-cache` 60 GB bound, four overlays of this checkout labelled
`checkout`); `container`'s own builder `buildkit` stopped. Run it with
`just test linux-vm engine python sql` (about 20 to 27 s warm).

The move to Bazel (#106) is merged (`6e27a64`) and closed, the caches and
branches are cleaned up, and every session of the move is archived.

What the move left, in one paragraph: `just` runs on Bazel (one Bazel run a
command; `fast` Bazel's caches, `deep` every full-tier row afresh, `sweep`
both compared); `uv sync` compiles nothing (our own build backend,
`engine/backend/`), and `just build local module` puts Bazel's module into
`build/module/`, which `.venv`'s `sqlearn.pth` names; GitHub's commands go
through `bazel.yml` on five places (`macos-arm64`, `linux-x64`, `linux-arm64`,
and Windows x64 and arm64, staged outside `everywhere` and the release);
`checks.yml`, `site.yml`, `scan.yml`, `weekly.yml` and `release.yml` on Bazel;
CMake builds none of our code (OpenBLAS's own build alone, and since part 5
of the build loop no DuckDB step). Read: the archived index plan
`docs/plans/archived/2026-12-03-bazel.md` (every part as built, "Measured",
"Properties retired", "Waiting on Tomas"), the archived spec
`docs/specs/archived/bazel.md`, and `docs/architecture/testing.md` for the
commands as they are.

**Phase 3a (the linear algebra) is merged, all but its benchmark run**, which
he put off (2026-12-03: "no do not run benchmarks for now"): `sqlearn_eigh`,
`sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` on LAPACK, spec
`docs/specs/native-engine-phase-3a.md`, plan
`docs/plans/2026-12-03-native-engine-phase-3a.md` (every task done but Task 8's
run; both stay unarchived until it runs), ADR 0089. Phase 3b, the
distributions, is next and not started.

- [verified] **The scan and the weekly check run on Bazel**: `scan.yml`
  48014971615 and 48020425716 (with its source gate), `weekly.yml` 48137163398
  by hand (2026-12-08); no Monday run of the weekly check is on record yet.
- [assumed] **A check reruns when a Clang package is rebuilt**: never tried
  with one conda-forge really built again (the tests fake it), nor under MSVC.
- [assumed] **`just test linux ...` may take a 404** asking GitHub about a
  run it has just started; the run goes on. `_remote` was rewritten in part 7
  and not re-checked for it: look at `gh run list` before saying a run started
  or failed.

## Waiting on the user

- **Part 6's rulings and questions** (merged at `51de88a`, his to overrule):
  The plan's builder's calls, now in ADR 0094, stay his to overrule. The
  agent's rulings while building, also his to overrule: the first key taken
  right after the format stage; a key that changed during the run exits 1 with
  `Fix: just loop`; a machine runs only its platform's stages and never records
  (the Linux machine shares the Mac's `.git`); a Linux failure stops the loop
  before Windows; each machine re-keyed before its record, Windows carrying the
  key's own snapshot; the pre-commit hook never blocked by the record itself (an
  unreadable one falls through to today's checks), and no `tools/bin/bazel`
  check in it; a trusted commit still runs the secrets scan (the loop's scan
  reads the index while the record keys the working files, untracked ones too);
  an unreadable record refuses a push; the hooks run
  `.venv/bin/python -I validation/_passes.py` (`-I -m` cannot import
  `validation`). Open questions from the build: stage 2 narrows its files only
  from a passed committed ancestor, so a pass of uncommitted work never narrows
  it and the fast checks read every file each loop (also ADR 0094's limits):
  narrow from the newest recorded tree too? Windows' Python tests took 146 s
  after a C++ line and 343 s after a docs change, only 5 tests running: the test
  trees' copy (part 4's finding) again? Smaller ones, deferred by the reviews:
  the HEAD line printed twice on a full pass; the hook running the working
  tree's `_passes.py`, not the staged one; a fresh clone without the machines
  failing only after the Mac's stages. (since 2026-12-12)
- **ADR 0093's rulings, the agent's and the controller's, his to overrule**
  (part 5): a unity group's sources in alphabetical order, not CMake's listed
  order; the groups exactly CMake's, its two folders compiled file by file
  included; src/ and its third-party code in one archive (GNU ld); Windows
  proving engine and Python alone; ccache removed; duckdb-python's seven
  numpy objects reading numpy's C headers, so a numpy bump recompiles them
  (the one package of the lock besides nanobind's that reaches DuckDB's
  compiles); the version-bump check's
  scope and its gaps (nanobind, the version numbers, include folders,
  warnings and visibility, per-source properties, place conditions outside
  src/). The one that most needs his word: **the locked LLVM's per-checkout
  wrapper and run path**, so no Linux or sanitized DuckDB compile is shared
  between two checkouts (0 of 32 action keys, task 6): a property of the
  toolchain from before part 5, left as it is; a new worktree compiles
  Linux's DuckDB once (6 to 9 minutes in the machine). (since 2026-12-12)
- **`just test windows-vm` carries no uncommitted edit inside a submodule**:
  the snapshot it sends records the submodule's HEAD, so a DuckDB source
  edited and not committed in `engine/duckdb-python` is not what the VM
  tests; commit it in the submodule first, or say so with the run (the index
  plan, "Measured", part 5). Fix the snapshot, or keep it? (since
  2026-12-12)
- **The first `bazel.yml` run on each place after part 5's merge restores
  nothing**: its Actions entry's path list changed (DuckDB's step's ccache
  left it), so each place compiles everything once, DuckDB included
  (`docs/architecture/stores.md`, the Actions row). (since 2026-12-12)
- **Part 4, from the probe**: `just clean windows-vm`'s trim makes a full
  `.venv` in the clone (432 MB), bounded by `uv.lock`; uv's cache is on `D:`
  since `9dc675f`. The Windows machine copies test trees one file a process in
  Git's bash: the first run copied DuckDB's extension kit for `test_extension`
  for about 22 minutes, and any change to a Bazel file reruns the copy of
  `//tests/engine:test_raw_layer_tree`, about two minutes (part 5's
  measurement): worth a look? (since 2026-12-11)
- **Issue #107** (`@sq_msvc` misses a Visual Studio component installed
  later; part 4's follow-up), filed 2026-12-11, `ready-for-agent`: when to take
  it. (since 2026-12-11)
- **ADR 0092's rulings, the agent's, his to overrule** (part 4): SSH and no
  shared folder; the push to the VM skips the pre-push hook; the key in
  `~/.config/sqlearn` (his settings deny `~/.ssh` to agents); Parallels' Shared
  Profile left on; the VM's home `.bazelrc` owned by sqlearn; a run ends any
  `just.exe` left in the VM (a run before its carry, a clean before its
  trim); compaction only when the VM is stopped, never a suspended one; one
  machine at a time in one direction only (a Linux run does not suspend a
  Windows VM left running). (since 2026-12-11)
- **ADR 0091's choices, the agent's, his to overrule** (part 3): the machine
  runs with `--masked-path NONE --read-only-path NONE` (Bazel's sandbox mounts
  `/proc`); `safe.directory '*'` in it (virtiofs flips owners); the image's
  first apt fetch with TLS peer checking off (apt's signatures still checked,
  ca-certificates reinstalled over checked TLS); `unzip` and `build-essential`
  in the image, as GitHub's runner has; the cache volume at the Mac's cache root
  path instead of the spec's `/opt/sqlearn_cache`; `just build linux-vm` only
  for `engine`, `module` and `docs`. (since 2026-12-11)
- **Spotlight and the cache root**: add `sqlearn_cache` to System Settings,
  Spotlight, Search Privacy; indexing about 32 GB drove the load to 17 to 31
  on 2026-12-10. (since 2026-12-10)
- **The move to Bazel's rulings and findings, built, his to overrule**: every
  part's, one line each, in the archived index plan
  `docs/plans/archived/2026-12-03-bazel.md`, "Waiting on Tomas". The ones that
  most need his word:
  - **The 45 s mark's floor**: task 21 met it at a median 37.7 s, one run
    49.9 s under load; the floor is `//tests/githooks:test_commit_msg` (27 to
    38 s, always rerun). Split or shard it, and narrow the `external` tests to
    their declared inputs?
  - **Bazel's numpy is OpenBLAS's wheel** where `.venv` has Accelerate's
    (rules_python takes the lowest macOS tag), so `validate_linalg_test` gives
    one case fewer than `just validate local linalg`: patch rules_python, a
    numpy repository of our own, or keep it?
  - **CodeQL's open alerts**: OpenBLAS (7), the locked libstdc++'s
    `charconv.h` (1), and cpptrace's `elf.cpp` lines 94 and 289 (2, open on
    his word); the old `release-tier.yml:codeql` results still sit beside the
    new. Filter by SARIF, or dismiss?
  - **`release.yml` has never run on GitHub**: not now (2026-12-08: "we do not
    have release yet !"); before the first release, `gh workflow run
    release.yml --ref <branch> -f tag=v0.0.0`, which stops at `check-ref` and
    releases nothing.
  - **`just verify local` now runs at the end of work**, his word only for
    `deep`; "by hand before `1.0.0`" is gone: keep it so?
  - **Smaller**: shellcheck is not locked, so actionlint runs without it;
    `validation/gram.results.json` changes on every `just build local results`
    (pin the runner's threads?); the shared disk cache runs past its 10 GiB
    bound until Bazel's 5 idle minutes; the Windows Bazel checksums come from
    GitHub's digests, not a local `shasum`; no clang-tidy unit for the five
    Windows sources (try the image's?); `wrapper_test`'s TERM race on Windows
    (47700385230), undiagnosed; Windows' two Python collection errors
    (`test__tools.py`, `test_linalg_benchmark.py`) no longer happen, their
    targets skipped as incompatible there (found by part 4); the docs tagger
    flips `docs/architecture/testing.md`'s `type` and wrote into a test
    fixture. (since 2026-12-04 to 2026-12-08)
- **`sqlearn_eigh` now sorts the eigenpairs LAPACK leaves unsorted**
  (`f924519`, ADR 0089's clause in `92ff4c9`), sort chosen over refusal;
  untried on OpenBLAS beyond the green Linux runs. (since 2026-12-07)
- **Phase 3a's benchmark run** (`just bench local linalg deep` and
  `just bench local bench_linalg deep`, about 20 to 25 minutes, 1 to 8 cores,
  about 1.5 GB, up to 4 GB of temporary disk, the machine idle): not for now.
  It decides Accelerate's threads for one large matrix and the cost of
  `dgesvx`; `docs/benchmarks/linalg.md` stays "not yet run" until then.
  (since 2026-12-03)
- **Phase 3a's rulings** (ADR 0089, the agent's): a NULL `b` gives NULL;
  `inv` refuses an inverse with a subnormal entry, so macOS and Linux agree;
  `cholesky` answers a rank-deficient matrix that rounding left positive
  definite, as LAPACK and numpy do: a pivot threshold instead? (since
  2026-12-03)
- **numpy's place (ADR 0057)**, the agent's proposal in ADR 0089: no library
  computation uses numpy; it stays only for what the bindings hand to outside
  models, decided again in Phase 4's hand-over group. (since 2026-12-03)
- **Reference LAPACK's licence name**: recorded as `BSD-3-Clause`; SPDX's exact
  name is `BSD-3-Clause-Open-MPI`, which ADR 0066's allowed list (`ALLOWED_FOR`
  in `validation/_licences.py`) would need amending to take. (since 2026-12-03)
- **The benchmarks still due** (ADR 0081): `bench_buffer` and its profile have
  never run (seconds each); `duckdb_builds`, `bench_hardening` and its profile
  are published but marked loaded (2.1 against the idle bound of 2.0, the
  Claude app's own load); the gram benchmark ran under load 5 to 9.5. Run
  `just bench local all` some time with the app closed? (since 2026-11-29)
- **C++26 and `std::mdspan`/`std::flat_map`**: the C++23 rule's condition was
  an agent's, not his; four options are in `docs/questions/cpp-26.md`. The
  rule against mdspan and flat_map came of GCC 14, gone since 2026-12-01
  (spec §3.8 of `docs/specs/archived/native-engine-phase-1.md`). `just
  compilers` fails on Apple clang under `-std=c++26` ("'cstdio' file not
  found"). Wanted before G1's spec. (since 2026-12-01)
- **The disk**: three caches that are not sqlearn's build caches could go,
  about 5 GB: Homebrew's downloads (`brew cleanup`, 2.5 GB), rattler (the
  locked tools' download cache, 2 GB; only a later `bash tools/fetch.sh`
  downloads again), pre-commit (554 MB, another project's). And 924 Actions
  artifacts (old run logs), left to GitHub's 90 days. (since 2026-12-08)
- **Small, this Mac and the pins**: `~/.local/bin/clangd` still leads to
  Homebrew's, not the locked one (relink?); uv is held to 0.13 or later and
  just to none (tighten?); pixi 0.85.0 from Homebrew, installed by no command
  of ours (his?); bazelisk and Docker still of use? (ADR 0083 took Docker
  out); `.DS_Store` into `.gitignore`?; an LLVM issue for TypeSanitizer's
  missing `aligned_alloc` hook on macOS (#87 is closed with a hook of ours);
  this file past the handoff skill's 20,000 characters, as he allowed: write
  that into `CLAUDE.md`? (since 2026-11-29 to 2026-12-01)

## Next up

The order recommended. Each task: tests seen failing first, deliberate
breakages, a fresh reviewer before the commit, and the checks of `CLAUDE.md`.
Pushes and GitHub runs only on Tomas's word, asked once with what they start
and cost (the runners are free: the repository is public).

1. **Look at `main`'s cache entries after a week** (the first Monday weekly
   run by schedule): the cleaner keeps them past 7 days (ADR 0095). Every part
   of the build loop is merged (spec and index plan archived).
2. **Phase 3b (#81), the distribution functions**: the normal, t, chi² and F
   distributions, Boost.Math tried first, each validated against mpmath; they
   unlock the p-value selectors. Its own spec first (brainstorming, then the
   spec, then the plan), with the first exact references in C++ (#102).
   Follow-ups filed: #104 (the review's later items), #105 (a check that
   `mull.yml` parses). Recommended next on 2026-12-08, now after item 1.
3. **The audit of what still runs twice**
   (`docs/plans/2026-12-04-bazel-audit-by-change.md`; its §4.5, DuckDB's
   step, is moot since part 5 removed the step), and **the review of the
   tooling's size**, piece by piece, what each saves and costs (71,776 lines of
   tooling against 5,231 of C++ in `engine/src`; the archived index plan,
   "Part 7, the tooling counted"). Between phases, on his word.
4. **Phase 4 (#82), G1 to G12, one spec each**, in the inventory's order: G3
   brings `scale.standard`, `impute` and `encode.onehot` with it (the agent's
   call, left to it by Tomas, 2026-12-03). Before G1's spec, his word on C++26
   and `std::mdspan` (above). The seams for G2's and G3's specs are on #82,
   #99 and #100.

Later, in no order: #89 Windows (stage 3, then 4, paused; stages 1 and 2 are
under Bazel since part 8; `docs/plans/2026-11-30-windows.md`; the comment on
#89 saying so is not written); #91 (a cold run compiles DuckDB twice); the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (the archived ADR
0080: not to be started until he says so); the first GPU kernel (#84) needs
Metal on the runner. Ideas filed 2026-12-03: #99 (exact and fast aggregates of
sqlearn's own, `sqlearn_sum`, `sqlearn_avg`, on the CPU and GPU; his ruling:
"if gpu does not support that data type = auto fallback to cpu"; benchmarks
first, on his go-ahead); #100 (a whole pipeline in two passes, learn then
apply); #101 (NVIDIA as an optional add-on, `sqlearn[cuda]`); #102 (validation
in two layers, exact references in C++ first). DuckDB stays built from source
("then lets compile it"), by Bazel since part 5 (ADR 0093).

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. Do not reopen what he has ruled.

- **A root lookup on the shared folder breaks git in the Linux machine** for
  about a second (virtiofs flips the files' owner): every command there runs as
  uid 501; root only in the one-off volume step, which mounts no share.
  (2026-12-11)
- **Ubuntu's snapshot service is slow** (about 100 kB/s to the machine, 500s
  and a 25-minute hang seen): an image build can take up to an hour; its apt
  steps retry. (2026-12-11)
- **`container image delete` does not refuse the image a machine was made
  from** (1.7.1; `volume delete` of a mounted volume does): the clean keeps the
  machine's image itself, and deletes none when it cannot learn it.
  (2026-12-11)
- **A subagent's `git stash` touches the stash every session shares**: tell
  implementers never to use it. (2026-12-11)
- **`_bazel.py` ignores `SQ_TOOLS`**: it uses `SQ_BAZEL` or the checkout's
  `tools/bin/bazel`, and crashes with a traceback when that is missing (a
  worktree before `bash tools/fetch.sh`); ADR 0065 says no crash reaches the
  user. (2026-12-10)
- **A loop variable named `path` in zsh overwrites `PATH`**: name it
  otherwise. (2026-12-10)
- **A cloned `tools/.pixi` is refused by `just`'s guard** (its paths name the
  other checkout): run `bash tools/fetch.sh` in the worktree, 2 s from pixi's
  shared cache. (2026-12-10)
- **`pins_test` fails on Finder's `.DS_Store` files in a submodule**
  (`engine/third_party/openblas`, 2026-12-10): remove them.
- **Another checkout must run `just clean local stale` once after pulling part
  7**: its `engine/build`, `.venvs`, `docs/_static/mathjax` and old records
  otherwise stay, untracked. (2026-12-08)
- **Windows' full tier finds what by change does not** (two tests past their
  60 s timeouts and a collection race, in part 7): run `just verify windows
  deep` when a change touches what Windows runs. (2026-12-08)
- **The site's Sphinx makes no heading anchors**: a link to
  `testing.md#when-each-tier-runs` failed `//:docs_test` on Linux (`0ef417c`);
  name the section in text. Run `just build local docs` before pushing a docs
  change with links. (2026-12-08)
- **Windows' tar reads `D:\...` as `host:path`** (`41c57ce`): `cd` into the
  folder first. (2026-12-08)
- **The locked LLVM's clang adds `xcode-select`'s SDK after our
  `-isysroot`** when `xcode-select` and `DEVELOPER_DIR` differ: `SDKROOT` is
  set on both toolchains for it. (2026-12-08)
- **A line dead-stripped from the module measures nothing of its
  dependents**: the module links with `-Wl,-dead_strip`, so a changed line of
  `parse_version.cpp` left `_duckdb.abi3.so` byte-identical. Check the map
  (`build/module/_duckdb.map`) before timing a change, and the module's digest
  after. (2026-12-07)
- **Bazel 9.3.3's `--check_tests_up_to_date` exits 1 for a test out of date
  and for a broken BUILD file alike**: run `bazel build --nobuild` over the
  same labels first (`28d200f`). It also has no `analyze-profile`: read
  `command.profile.gz` as a Chrome trace. (2026-12-07)
- **The hook checks the index, not the tree**: stage the work before proving a
  hook on it (`43bd01f`, never pushed). (2026-12-07)
- **A `continue-on-error` hides a failure on one place**: read every place's
  log, and make a step a gate as soon as it can be. (2026-12-07)
- **Each place keeps one Actions entry a ref**: since part 7 of the build loop
  no prune, a 6 GB trim, least recently used first, so both tiers' files stay;
  a failed `bazel.yml` run still saves its entry (safe: the disk cache holds
  only successful actions), a cancelled one saves nothing (ADR 0095).
  (2026-12-07, 2026-12-12)
- **A test that runs `just` passes on the Mac and fails on a fresh runner**
  when it writes where the Mac already has the folder: Bazel's sandbox makes
  the checkout's parent read-only (part 7's first push; `312d085` gives each
  test its own `SQ_CACHE`). And a skip list is checked on GitHub's runners
  alone: a new test skipped on a place must join that place's list in the
  same commit (`8f5b321`, `9ee10e7`). (2026-12-12)
- **Windows' actions run unsandboxed**, so a tool looks above its folder up to
  the execroot: give such a tool its own config (`03cdbdd`). Git's bash turns
  `/W4`-style arguments into paths: `MSYS2_ARG_CONV_EXCL` (`b8c7f73`). A
  cached MSVC link comes without its `.pdb` unless it declares one and
  `.bazelrc`'s `--remote_download_regex` fetches it. (2026-12-07)
- **A session linked to Remote Control cannot be archived** ("still has live
  work"): turn its Remote Control off first. (2026-12-08)

## Just finished

- **The weekly run on `main`, by hand** (2026-12-12, on his word, run
  49000026533): green on every job: the vulnerabilities, the full tier on
  Linux x64 (19.8 minutes), Linux arm64 (16.2), Windows x64 (15.3), Windows
  arm64 (28.2) and macOS (2 hours 25 minutes, its skip list fixed by
  `9ee10e7` now passing). The cleaning left `main`'s five entries alone (0.66
  to 1.24 GB), the deleted branch's gone.

- **Part 7 of the build loop, GitHub on each push** (2026-12-12, merged at
  `e427680`, plan archived, ADR 0095): `push.yml` on the five places on every
  branch push, the weekly full tier on the five, one cleaning a caller, the
  cleaner's new rules, the prune become a 6 GB trim; run on GitHub (warm Linux
  x64 about 7 to 8 minutes against 10; a by-change run after the full tier
  warm); three gaps of parts 1 to 6 found and fixed. With it the build loop is
  done: spec and index plan archived. Subagent-driven; every task reviewed, the
  branch reviewed whole, its fix wave re-reviewed.

- **Part 6 of the build loop, `just loop` and the hooks** (2026-12-12, on
  `build-loop-part-6`, merged at `51de88a`, plan archived, ADR
  0094): the record of passes, the Mac's stages, the key and its record, the
  machines' entries, the loop driving Linux then Windows, the pre-commit hook
  trusting a macOS pass, the pre-push hook checking each pushed tip on all
  three, the docs. Subagent-driven; every task reviewed (fix rounds on tasks 2
  and 6), the branch reviewed whole and its fix wave re-reviewed clean. The
  first real run found `_loop` importing `fcntl` on Windows, fixed with a test.

- **Part 5 of the build loop, DuckDB built by Bazel** (2026-12-11 to 2026-12-12,
  merged at `9de02e5`, plan archived, ADR 0093): DuckDB, its four extensions,
  duckdb-python, nanobind and the SQL runner compiled by Bazel in CMake's unity
  groups with DuckDB's own flags; the CMake step, ccache and its stores gone;
  the version-bump check. A comment edit in the pins, `flags.bzl` or the Python
  packages rebuilds nothing of DuckDB; warm 2.6 s (Mac), 21 s (Linux), 25 s
  (Windows). Every task reviewed, the branch reviewed in four slices, its fixes
  re-reviewed.

- **Part 4 of the build loop, Windows arm64 in Parallels** (2026-12-11, merged
  at `f3edcf0`, plan archived): `just <task> windows-vm <types>` over SSH (the
  snapshot pushed into `refs/sqlearn/run`, Bazel on the Dev Drive `D:`, the VM
  suspended after), `just clean windows-vm` and `just clean linux-vm`, the
  weekly compaction of a stopped VM, ADR 0092. Pass mark met: `just test
  windows-vm engine python sql`, 155 passed, 0 failed, 43 s warm. The setup,
  the probe and the first runs were done partly by a terminal session he ran;
  audited, its leftovers cleaned on his word. Subagent-driven; every task
  reviewed, the whole branch reviewed and its fixes re-reviewed.

- **Part 3 of the build loop, Linux arm64 on the Mac** (2026-12-10 to
  2026-12-11, merged at `a463de8`, plan archived `5d708bd`): Apple's `container`
  1.7.1 (Lima not needed), the machine `sqlearn-linux` (Ubuntu 24.04 by digest,
  6 cores, 8 GB) sharing the checkout at its own path with four overlay volumes
  and a cache volume at the Mac's cache root path; `just <task> linux-vm
  <types>` (the lock `~/Library/Caches/sqlearn-linux.lock`, the machine stopped
  whatever ends the run, exit 125 for a dead machine, 130 and 128+n for
  signals, `dry=yes` starts nothing, `fetch.sh` before every command, `build`
  only for `engine`, `module`, `docs`); the daily clean of its volumes and old
  images; ADR 0091. Pass mark met: `just test linux-vm engine python sql` 27 s,
  19 s warm; one line of `error.cpp` 21 s; up to 6 GB while building, none once
  stopped. Downloaded and installed on his word ("can you do all for me?"):
  `container`'s package (he ran the install), its kernel, Ubuntu's image, its
  packages, uv and just, the locked tools for linux-aarch64.
- **Part 2 of the build loop, the never-cached tests** (2026-12-10, merged at
  `91c384c`, plan archived): the external tests declare what they read
  (`//:checked_paths`, the hooks' mode check in `checks_cover_test`,
  `test__bazel` split), `pins_test` at push time (`.githooks/pre-push`, tag
  `push`), `test__command` in 2 shards, the commit messages linted in parallel.
  `just verify local` with nothing changed a median 9.4 s (from 41.6 s); the
  sweep passed in 29 minutes with no missed rerun (`d61065b`).
- **Part 1 of the build loop, the cache folder** (2026-12-10, `a2ba035` to
  this merge): `sqlearn_cache` beside the main checkout (`SQ_CACHE`), with
  Bazel's three stores, uv's and pixi's caches and DuckDB's ccaches; the Bazel
  wrapper and `.bazelrc.cache`; the workflows' `SQ_CACHE`; the daily clean to
  its bounds; the tools kept in each checkout (pixi allows no other place). Each
  task reviewed, then the whole branch, its fixes re-reviewed. `just verify
  local` 32.3 s against 31.9 s before (under more load); a new worktree's
  engine tests 37 s with no compile. The old `~/.cache/sqlearn` removed on his
  word.
- **The docs after the move** (2026-12-08): four specs (`foundation`,
  `justfile`, `native-engine-phase-1`, `library-exploration`) and three
  questions (`justfile-restructuring-guide`, `sqlearn-complete-setup`,
  `caches-what-works-and-what-fails`) archived, each with a line saying why,
  their links fixed; this file cut to what is open, its older traps moved to
  `docs/agents/traps.md`.
- **The clean-up after the move** (2026-12-08, on his word): here,
  `just clean local stale`, `uv cache prune` (20.6 GiB), the Bazel
  prototype's output base `~/Library/Caches/bazel` (2.8 GB) and the old CMake
  build's ccache `~/Library/Caches/ccache` (4.4 GB) removed, 94 to 121 GiB
  free; the stores of the stores page kept. On GitHub, `bazel-part-7`'s five
  cache entries (3.4 GB) deleted, and `main`'s 13 old layers by `bazel.yml`'s
  cleaning at the merge. Every branch but `main` deleted, here and on GitHub:
  the merged ones once each was proved an ancestor of `main`, then the four
  unmerged (`locked-linux`, `pixi-probe`, `tools-in-records`,
  `claude/bazel-prototype-266e9b`), whose work landed by other commits or, for
  the prototype, whose report is in `docs/questions/archived/` (Tomas: "ok,
  clean up"). The part sessions archived.
- **The move to Bazel (#106, ADR 0090), done** (2026-12-03 to 2026-12-08,
  parts 0 to 8, merged at `6e27a64`, #106 closed). Part 7, the cut-over, on
  his word of 2026-12-05 by a nested session with Opus subagents, 22 tasks,
  each reviewed and fixed; task 9's checkpoint missed 30 s (41.2 s) and
  stopped the part until he raised the mark to 45 s (2026-12-08). The pass
  mark, met every line: no CMake file of ours but DuckDB's step's project and
  OpenBLAS's build; `uv sync` compiles nothing; `just build local module`
  puts Bazel's module into `.venv`; `just verify local` a median 37.7 s
  against 45 s after one line of a C++ test file, 98.8 s against 3 minutes
  after one live line of core's `error.cpp` (17.4 minutes before the move);
  every inventory §5 property a label or a line under "Properties retired".
  The whole branch reviewed in four slices (0 Critical, 1 Important, uv's
  wheels never trimmed; 13 items fixed, the re-review clean). No `sqlearn_*`
  function's answer changed in part 7; part 8 found and fixed eigh's unsorted
  eigenvalues (above). Everything else, part by part: the archived index
  plan.
