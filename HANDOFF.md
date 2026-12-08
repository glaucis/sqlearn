# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-08 · Branch: `main` (the move to Bazel merged at `6e27a64`,
#106 closed; `main`'s old cache layers deleted) ·
Checks on the branch's final tree: `just verify local` passed on `92501c0`
(70.5 s, load 3.45 to 13.35), and `just check local all` on this closing
commit; the fix wave's runs on `92501c0`'s code green on all five places by
change (linux-x64 48137128394, linux-arm64 48137136028, macos-arm64
48137141987, windows-x64 48137148460, windows-arm64 48137156665), `weekly.yml`
48137163398 and `checks.yml` 48137128894; the full tier green on the four
GitHub places on `34b795d` (Linux x64 48124978826, arm64 48124986075; Windows
x64 48124540621, arm64 48124545301) and on this Mac (`full.sh --place macos`,
21m04s)

Verify with: `just check local all` and the test types the work touches at a
commit; `just verify local` (the by-change tier, under a minute) before work is
called done; `just verify local deep` only on Tomas's word (ADR 0090, the
testing page's table "When each tier runs")

## In progress

**The move to Bazel is merged into `main` (`6e27a64`) and #106 closed
(2026-12-08); nothing is in progress.**

What the move left, in one paragraph: `just` runs on Bazel (one Bazel run a
command; `fast` Bazel's caches, `deep` every full-tier row afresh, `sweep`
both compared); `uv sync` compiles nothing (our own build backend,
`engine/backend/`), and `just build local module` puts Bazel's module into
`build/module/`, which `.venv`'s `sqlearn.pth` names; GitHub's commands go
through `bazel.yml` on five places (`macos-arm64`, `linux-x64`, `linux-arm64`,
and Windows x64 and arm64, staged outside `everywhere` and the release);
`checks.yml`, `site.yml`, `scan.yml`, `weekly.yml` and `release.yml` on Bazel;
CMake builds none of our code (DuckDB's step's project and OpenBLAS's own
build alone). Read: the archived index plan
`docs/plans/archived/2026-12-03-bazel.md` (every part as built, "Measured",
"Inventory §5, line by line", "Properties retired", "Waiting on Tomas"), the
archived spec `docs/specs/archived/bazel.md`, and the testing page
`docs/architecture/testing.md` for the commands as they are.

**Phase 3a (the linear algebra) is merged into `main` (Tomas, 2026-12-03: "merge
all to main"), all but its benchmark run, which he put off ("no do not run
benchmarks for now"); Phase 3b is next, not started ("Not now", 2026-12-03).**
Phase 3 is split
(Tomas, 2026-12-03: "Split as you want"): 3a is `sqlearn_eigh`,
`sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` on LAPACK, spec
`docs/specs/native-engine-phase-3a.md`, plan
`docs/plans/2026-12-03-native-engine-phase-3a.md` (every task done but Task 8's
run; the spec and plan stay unarchived until it runs), ADR 0089; 3b, the
distributions on Boost.Math, gets its own spec after; Spearman's ranks moved to
G8. His brief: "squeeze maximum performance. But accuracy is priority." Open in
the milestone: #81 (3b still on it), #84 (GPU kernels; the Ozaki idea is on
it), #85, #89 (Windows).

The locked tools before it are done and #92 is closed (ADRs 0084, 0085, 0086).

What the locked tools are, in one paragraph: `tools/pixi.lock` names CMake,
Ninja, ccache, LLVM and the linters, each with its checksum; `bash
tools/fetch.sh` installs them into `tools/.pixi`, with links to the chosen ones
in `tools/bin`; every `just` command puts `tools/bin` first on the `PATH` and
proves the tools before it runs (`validation/_tools.py`, 0.37 s), Xcode's build
among them (`tools/expected.toml`, 27B52). On Linux the locked Clang compiles
everything, the wheel users install included. How a tool's version moves:
`docs/architecture/setup.md`. No bot moves one (ADR 0086).

- [verified] **The scan (`scan.yml`) ran on Bazel in part 7** (48014971615,
  and 48020425716 with its source gate), and **the weekly check ran once by
  hand** (`weekly.yml` 48137163398, green, 2026-12-08); no Monday run of it is
  on record yet.
- [assumed] **A check reruns when a Clang package is rebuilt** (Task 7): never
  tried with one conda-forge really built again (the tests fake it), nor under
  MSVC.
- [assumed] **A small old fault, left:** `just test linux ...` asked GitHub
  about a run it had just started and could take a 404 for the answer; the run
  went on. `_remote` was rewritten in part 7 (task 10) and not re-checked for
  it: look at `gh run list` before saying a run started or failed.

## Waiting on the user

- **Part 7's rulings and findings, built, his to overrule** (the archived
  index plan `docs/plans/archived/2026-12-03-bazel.md`, "Waiting on Tomas":
  the twenty-seven settled rulings one line each, every task's rulings, the
  controller's, the findings of 7a to 7d, the deferred minors). Above all:
  **the 45 s mark as raised** ("Raise the mark to 45 s", 2026-12-08): task 21
  met it at a median 37.7 s, but one of the three runs took 49.9 s under load,
  and the floor is the `external` tests (`//tests/githooks:test_commit_msg`,
  27 to 38 s, the critical path whatever changed): split or shard it, and
  narrow the `external` tests to their declared inputs (the open follow-up);
  **ruling 24's premise was false**: the Linux wheel keeps DuckDB's own
  `-march=x86-64-v3` (an AVX2 floor on x64, `-march=armv8-a` on arm64), held
  by `engine/bazel/duckdb/step_flags_test.py`; only sqlearn's own code has no
  `-march` (ADR 0062's part-7 line). AVX2 floor or the safe CPU build of ADR
  0062: which?; **`release.yml` has never run on GitHub** (its graph unparsed,
  `bazel.yml` never called by `workflow_call`): not now (Tomas, 2026-12-08:
  "we do not have release yet !"); before the first release, dispatch `gh
  workflow run release.yml --ref <branch> -f tag=v0.0.0`, which fails at
  `check-ref` and so proves the graph without releasing anything; **the
  CodeQL alerts of OpenBLAS (7) and of the locked libstdc++'s `charconv.h`
  under `tools/.pixi` (1)** stay open beside cpptrace's 2, no SARIF filter
  built: filter or dismiss?; **Bazel's numpy is OpenBLAS's wheel** where
  `.venv` has Accelerate's (ruling 26, left); **`just verify local` now runs
  routinely at the end of work**, his word now for `deep` alone, and "by hand
  before `1.0.0`" is gone: keep it so, or restore the line?;
  **`validation/gram.results.json` changes on every `just build local
  results`** (the reference sums and the worst entry move, every verdict the
  same): pin the runner's threads, or accept a refresh?; **the shared disk
  cache past its bound** (10.4 GiB against 10 GiB: Bazel cleans only after 5
  idle minutes): a shorter delay, room in the bound, or a clean-up by `just
  clean local caches`?; **`just compilers` fails on Apple clang under
  `-std=c++26`** ("'cstdio' file not found"), older than part 7. Also there:
  the four frozen CMake files' stale comments (an edit reruns DuckDB's step
  cold), the `related:` entries removed from archived docs, the tests deleted
  with nothing left to hold, the CodeQL source gate's "at least 1", the
  merged `bazel-part-8`'s four Actions entries deleted at task 5 (3.66 GB),
  and three items the final re-review parked (`_stores._ours`'s `.decode()`
  on a non-UTF-8 `sqlearn.pth`; `dry=yes` at `deep` or `sweep` no longer
  catching an empty selection; two `bazel.yml` uploads sharing
  `wheel-<place>-<run_id>` if Windows gains the wheel). (since 2026-12-08)
- **The four unmerged branches**: every merged branch was deleted here and
  on GitHub on 2026-12-08 (Tomas: "leave only what we need"), each proved an
  ancestor of `main` first. Left, not merged: `locked-linux` and `pixi-probe`
  (here and on GitHub), `tools-in-records` and
  `claude/bazel-prototype-266e9b` (here only; the prototype is the archived
  ADR 0080's evidence), all from 2026-11-28 to 2026-12-01. Delete them, or
  keep the prototype? (since 2026-12-01)
- **The Actions artifacts**: 924 on GitHub (logs and test tables of past
  runs), kept until GitHub's 90 days unless he says otherwise; the Actions
  caches are now `main`'s five `bazel-*` entries alone (3.0 GB). (since
  2026-12-08)

- **Part 8's rulings and findings, built, his to overrule** (each in the index
  plan, "Waiting on Tomas", its first item). Above all:
  **ruling 9's departure**, the five Windows sources get no clang-tidy unit (no
  check runs on Windows; a clang-tidy of the image's Visual Studio untried: try
  it?); **the Windows Bazel checksums** taken from GitHub's digests and the
  release's `.sha256` files, not a local `shasum` (a compromised source would
  fool both); **the merged branches' cache entries deleted**, `bazel-part-4`'s
  (`bazel-linux-arm64-47471504003-1`, `bazel-linux-x64-47471501207-1`),
  `bazel-part-5`'s (`bazel-linux-x64-47550128448-1`,
  `bazel-linux-arm64-47550131789-1`) and, past the ruling's names,
  `bazel-part-6`'s (`bazel-linux-arm64-47614714787-1`,
  `bazel-linux-x64-47614712512-1`);
  **`sqlearn_eigh` now sorts eigenpairs LAPACK left unsorted** (`f924519`, ADR
  0089's clause in `92ff4c9`), sort chosen over refusal, untried on OpenBLAS
  beyond the green Linux runs; **the `.pdb` fetch regex** in `.bazelrc` (every
  cached `.pdb` downloaded); **a loss: Windows keeps no folder read-only**
  (`pytest_main_test`'s two read-only cases skipped there);
  **the module linked in `release` alone**; **`python3.lib`'s one source**
  rules_python's abi3 headers; **`DUCKDB_STATIC_BUILD` on every place**;
  **`_SILENCE_ALL_MS_EXT_DEPRECATION_WARNINGS` not given** to the extension,
  where CMake's DuckDB directory gives it;
  **ccache knows `cl` by its content alone** (`CCACHE_COMPILERCHECK=content`: a
  changed compiler DLL could be served stale objects);
  **`wrapper_test`'s TERM race** (47700385230), undiagnosed (a follow-up
  issue?); **today's Windows Python tests stop at collection errors**
  (`test__tools.py`, `test_linalg_benchmark.py`), written, not fixed;
  **the pre-commit hook runs no buildifier**; **the docs tagger** flips
  `docs/architecture/testing.md`'s `type` and wrote into a test fixture (exclude
  fixtures, pin the type?). The rest, briefly: the twenty rulings settled before
  the plans; MSVC's tools as `bin/`, the minimal environment, `/Brepro`, the
  identity `MSVC 19.52.37029.0`; `:step_msvc` in `<output base>/_duckdb` with no
  lock, `CMAKE_OBJECT_PATH_MAX 240`; `/Gw` on the extension;
  `MSYS2_ARG_CONV_EXCL`; the wheel package not Windows' until stage 3; Windows'
  three full rows, the Python tests run twice there; a broken crash handler
  passes by change on Windows; `msvc_profile_lines` never run; the stable ABI
  held by the DLL names alone; the reference run's count (821 skipped, not 816);
  task 11's review folded into the whole-branch review. (since 2026-12-07)

- **Part 6's rulings and findings, built, his to overrule** (each in the
  index plan, "Waiting on Tomas", its first two items, part 6a's and 6b's).
  Above all: **Bazel's numpy is OpenBLAS's wheel where `.venv` has
  Accelerate's** (rules_python 2.5.2 takes the lowest macOS tag), so
  `validate_linalg_test` gives one case fewer than `just validate local linalg`
  and every Python test under Bazel runs on the other numpy: patch
  rules_python, a numpy repository of our own, or keep it?; **shellcheck is
  not locked**, so actionlint runs without it under Bazel (lock it?); **a
  header that defines macros alone can lose its `#pragma once` unseen** under
  both builds (a check for it?); **`.claude/settings.json` and
  `.mdindex/config.json` are not spell-checked under Bazel** (a loss at part 7);
  **the validation runners run by change**, about 42 s at every engine commit
  (keep, or `full`?). The rest, briefly: buildifier 10.2.0, a pinned release
  binary (Apache-2.0); the grain (a test a kind a directory, +0.3 to 0.5 s to a
  warm no-op run); clang-tidy's line on macOS is the flavour's (Xcode's clang),
  not the locked LLVM's; a ninth `external` test (`//:checks_cover_test`);
  include-what-you-use's 102 lines in the skip list (886 in all); clang-tidy's
  old Linux faults fixed in the tree (glibc's `bits/`, `time.h`, `stdlib.h` in
  `IgnoreHeaders`, macOS-only includes under `__APPLE__`, `<csignal>` kept by an
  IWYU pragma); a package without `sq_checks()` fails at analysis; layering's
  rule 7 stricter in the old command too; MathJax fetched by a new path
  (`@sq_mathjax`); the runners' `environment.json` under Bazel (version `0`,
  Python 3.12.16); `:results` reads the `dev` configuration; the committed
  results still come from `just validate`; clangd's database on macOS's
  default toolchain alone; Mull's survivors keyed by line (a follow-up?); the
  first symbolic macro (a finalizer guarding `:check_tests`); the planted
  faults that differ from the plans (lint and spelling not seen failing on
  Linux: the hook refuses them). (since 2026-12-06)

- **Part 5's rulings and findings, built, his to overrule** (each in the
  index plan, "Waiting on Tomas", its first two items). Above all, **macOS's
  leak checks need `MallocNanoZone=0`**: Bazel sets it (CMake's presets,
  which passed only because the agent's shell exported it, went in part 7). The
  rest, briefly: rules_fuzzing tried and not kept, our own driver kept; Mull
  fetched by a repository rule `@sq_mull` beside `just fetch local mull`, and
  its rule run in the Mac's by-change analysis (10.6 MB once a fresh cache);
  `test --build_tests_only` in `.bazelrc` (`bazel test` builds no non-test
  target); Linux's skip list at 133 lines in `[change]`, 774 in all: keep it,
  or a pattern for macOS-only packages?; group test labels renamed
  `//engine/src/<g>:<g>_test`; `tests/engine/test_package.py` and
  `tests/test_environment.py` edited outside the plan; the full tier's rows
  narrowed (release `//engine/...` alone, the sanitizer rows our C++ alone),
  no `debug` or `profile` row; a by-change run after a full one prunes the
  full rows' files, so the next full run recompiles minutes of them; the
  Python coverage gate runs every Python test a second time on 3.12 in the
  full tier (about 4 minutes); `no-cache` on the eight `external` tests;
  `--config=llvm` sharing the flavour's folder; the dSYM at link time. No new
  package: the new repositories are `@sq_mull` (Mull 0.39.1, the pins of
  `just/fetch.just`) and `@nanobench`, a local repository of its submodule.
  (since 2026-12-05)

- **Phase 3a's benchmark run** (`just bench local linalg deep` and
  `just bench local bench_linalg deep`, about 20 to 25 minutes in all, 1 to 8
  cores, about 1.5 GB, up to 4 GB of temporary disk, the machine idle): his
  go-ahead? Not for now (Tomas, 2026-12-03: "no do not run benchmarks for
  now"). It decides Accelerate's threads for one large matrix and the cost
  of `dgesvx`; `docs/benchmarks/linalg.md` stays "not yet run" until then.
  After it, the spec and plan are archived.
  (since 2026-12-03)
- **Phase 3a's rulings for his review** (ADR 0089, the agent's): a NULL `b`
  gives NULL; `inv` refuses an inverse with a subnormal entry, so macOS and
  Linux agree; `cholesky` answers a rank-deficient matrix that rounding left
  positive definite, as LAPACK and numpy do: a pivot threshold instead?
  (since 2026-12-03)
- **numpy's place (ADR 0057)**, the agent's proposal in ADR 0089: no library
  computation uses numpy; it stays only for what the bindings hand to outside
  models, decided again in Phase 4's hand-over group. His word? (since
  2026-12-03)
- **Reference LAPACK's licence name**: recorded as `BSD-3-Clause`; SPDX's exact
  name is `BSD-3-Clause-Open-MPI`, which ADR 0066's allowed list (`ALLOWED_FOR`
  in `validation/_licences.py`) would need amending to take. (since 2026-12-03)
- **An idle rerun of the gram benchmark** (`just bench local gram`), the
  Claude app closed: the first run was under load 5 to 9.5. (since 2026-12-03)
- **Two findings of part 1's compile-line comparison, kept by the agent**:
  Bazel compiles the tests for macOS 27.0, as the wheel does, where CMake's
  test presets build for the SDK's 27.2; and the layering check's three extra
  arguments are on Bazel's line alone. His to overrule (the index plan,
  "Measured"). (since 2026-12-04)
- **Part 4's rulings, built, his to overrule** (the index plan, "Waiting on
  Tomas"): the pass mark read as changed (a second run reruns the eight
  `external` tests: the plan's six, `pins_test` and `sandbox_test`); that
  second run still saves its entry (`changed=true`; a remedy for part 5); the
  Linux wheel not repaired by auditwheel, and `--tried` taking auditwheel's
  tag for manylinux 2_n with n ≤ 28; the clean at the end of every run, with
  Bazel's newest entry kept on a branch; the AppArmor setting on the throwaway
  runner; uv pinned at 0.13.13 in `bazel.yml`; the six Linux `skips_on`
  entries; the stub `bazel.yml` put on `main` (`26e9a2e`), replaced at the
  merge. (since 2026-12-05)
- **Part 2's rulings, built, his to overrule** (the index plan, "Part 2, as
  built" and "Waiting on Tomas"): Bazel's exec configuration's own `-g0` and
  `-Wl,-S` allowed in the exec test alone; the nanobind and numpy wheels'
  checksums held by `uv.lock`, not `MODULE.bazel.lock`; the hub named
  `@sqlearn_pypi`; the SQL tests' runner built in `release` alone; the tests of
  what ships reading `release` from any command. (since 2026-12-04)
- **Part 2's differences from today's wheel, left as built** (the index plan,
  "The compile lines beside CMake's, part 2"): no `-O3` on the module's link, so
  the module is 1.6 MB (3 %) larger, and Bazel's wheel carries it; cpptrace and
  the autoregister file compiled at the compiler's default, C++14, where CMake's
  wheel build gives C++17; DuckDB's three small files (the loader, the
  registration, the describe file) without `-mcpu=apple-m1`, two of them at
  `-O3` where CMake ends at `-Os`; the hardening define on cpptrace, which the
  wheel's lacks. (since 2026-12-04)
- **Part 3's rulings, built, his to overrule** (the index plan, "Part 3, as
  built" and "Waiting on Tomas"): the version flag `//engine:version` and its
  readers built now, ahead of part 7 (if deferred, `f1b5dc9` is dropped); `just`
  and `uv` in a test identity of their own (`@sq_test_tools`), so a moved uv
  reruns the Python tests and recompiles nothing; the wheel's smoke test
  installs it with an installer of our own (`validation/_wheel.py
  --site-packages`), not uv's; DuckDB's `third_party/catch` and `imdb` headers
  left undeclared in `duckdb_headers`; the generated `build_identity.hpp`
  counted as ours in `_licences.OURS`; the lock's scikit-learn and pytest-xdist
  fetched into the hub. (since 2026-12-04)
- **`//engine/wheel:wheel_test` and `installed_test` take seconds** (2.3 to
  2.5 s and 1.6 to 1.7 s, at load 6): keep them `full`, or run them by change?
  (since 2026-12-04)
- **`48244be`, another session's plan**
  (`docs/plans/2026-12-04-bazel-audit-by-change.md`), merged into `main` with
  part 2, as the index plan said it would unless he said otherwise: keep it?
  (since 2026-12-04)

- **`std::mdspan` and `std::flat_map`**: the rule against them came of GCC 14,
  which built the Linux wheels until 2026-12-01. May the C++ use them? Spec §3.8
  of `docs/specs/native-engine-phase-1.md`. (since 2026-12-02)
- **C++26**: the C++23 rule's condition was an agent's, not his; four options
  are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **clangd**: `docs/architecture/setup.md` now links `~/.local/bin/clangd` to
  the locked one; this Mac's link still leads to Homebrew's. Relink it? (since
  2026-12-01)
- **uv is held to 0.13 or later, not to one version**, and just to none on the
  Mac: both start everything else, so they are outside the lock. Tighten?
  (since 2026-12-01)
- **This file's size**: he allowed it past the handoff skill's 20,000
  characters. Write that into `CLAUDE.md`? (since 2026-12-01)
- **pixi 0.85.0 from Homebrew**, installed 2026-12-01 at 06:17 by no command of
  ours: his, or an update? Nothing of ours uses it. (since 2026-12-01)
- **The old workflow's scan results** (`release-tier.yml:codeql`) are still on
  GitHub beside the new ones. Two CodeQL alerts stay open on his word:
  cpptrace's `elf.cpp`, lines 94 and 289. (since 2026-12-01)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` is proposed. (since 2026-11-30)
- **bazelisk and Docker on this Mac**: still of use? ADR 0083 took Docker out of
  the plan. (since 2026-11-30)
- **`.DS_Store` in `.gitignore`?** It is ignored in this clone alone. (since
  2026-11-30)
- **An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS**:
  #87 is closed (`c9de20b`, a hook of our own with a test that fails once LLVM
  has one), but no issue is filed with LLVM. File one? First find which LLVM
  release, if any, has it. (since 2026-11-29)
- **The benchmarks still due** (ADR 0081): `bench_buffer` and its profile
  have never run (seconds each); `duckdb_builds`, `bench_hardening` and its
  profile ran on 2026-12-02 and are published, but each record is marked
  loaded (2.1 against the idle bound of 2.0, the Claude app's own load), so the
  queue keeps them due. Run `just bench local all` some time with the app
  closed? (since 2026-11-29)

## Next up

The order recommended. Each task: tests seen failing first, deliberate
breakages, a fresh reviewer before the commit, and the checks of `CLAUDE.md`
(at a commit, the tests of what it touches; before work is called done `just
check local all` and `just verify local`; `just verify local deep` only on
Tomas's word, ADR 0090). Pushes and
GitHub runs only on Tomas's word, asked once with what they start and cost
(the runners are free: the repository is public).

1. **The audit of what still runs twice**
   (`docs/plans/2026-12-04-bazel-audit-by-change.md`), on his word.
2. **The review of the tooling's size**, piece by piece, what each saves and
   costs, with task 21's counts: 71,776 lines of tooling against 5,231 of C++
   in `engine/src`, about fourteen times (`validation/` 13,750, was 14,980;
   Python tests 21,834, was 23,681; the archived index plan, "Measured",
   "Part 7, the tooling counted").
3. **Phase 3b (#81), the distribution functions**: the normal, t, chi² and F
   distributions, Boost.Math tried first, each validated against mpmath; they
   unlock the p-value selectors. Its own spec first (brainstorming, then the
   spec, then the plan), with the first exact references in C++ (#102). Phase
   3a's benchmark run, the spec's and plan's archive moves after it, on his
   word. Follow-ups filed: #104 (the review's later items, a constant `a`
   factorised once), #105 (a check that `mull.yml` parses).
5. **Phase 4 (#82), G1 to G12, one spec each**, in the inventory's order: G3
   brings `scale.standard`, `impute` and `encode.onehot` with it (the agent's
   call, left to it by Tomas, 2026-12-03). Before G1's spec, his word on C++26
   and `std::mdspan` (below). The seams for G2's and G3's specs are on #82,
   #99 and #100.

Later, in no order: #89 Windows (stage 3, then 4, paused; stages 1 and 2 are
under Bazel since part 8; `docs/plans/2026-11-30-windows.md`);
#91 (a cold run compiles DuckDB twice); a sweep, the first since the justfile
rewrite (`just verify local sweep`, up to an hour on every core, on his word);
the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (the archived ADR
0080: not to be started until he says so); the first GPU kernel (#84) needs
Metal on the runner. Ideas filed 2026-12-03 from a side chat: #99 (exact and
fast aggregates of sqlearn's own, `sqlearn_sum`, `sqlearn_avg`, on the CPU and
GPU, plain `SUM` rewritten by an optimizer rule, default or opt-in his ruling
later; his ruling: "if gpu does not support that data type = auto fallback to
cpu"; benchmarks first, on his go-ahead); #100 (a whole pipeline in two passes,
learn then apply, the apply pass "the boost"); #101 (NVIDIA as an optional
add-on, `sqlearn[cuda]`, its seam put in with #84's first Metal kernel; cuBLAS's
licence his ruling then); #102 (validation in two layers, exact references in
C++ first; test-only libraries under the conditions listed there). From the same
chat: DuckDB stays built from source with ccache ("then lets compile it"), and
the Bazel check-in stands.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. He decided Clang for Linux and was asked again: do not
reopen what he has ruled.

- **Another checkout must run `just clean local stale` once after pulling part
  7**: its `engine/build`, `.venvs`, `docs/_static/mathjax` (no longer
  ignored, so carried into `//:docs_files`) and old records otherwise stay,
  untracked. (2026-12-08)
- **A comment edit in an input of DuckDB's step reruns the step cold** (14 to
  30 minutes a place): `engine/bazel/duckdb/CMakeLists.txt`,
  `engine/cmake/*.cmake` and `engine/bazel/third_party/duckdb_python.BUILD`
  are its inputs, so their stale comments are left frozen until a change
  reruns the step anyway (task 17 caught one and reverted it). (2026-12-08)
- **Windows' full tier finds what by change does not**: part 7's first
  Windows full runs (task 22) found two tests past their 60 s timeouts and a
  collection race, none seen by change; run `just verify windows deep` when a
  change touches what Windows runs. (2026-12-08)
- **The site's Sphinx makes no heading anchors**: a link to
  `testing.md#when-each-tier-runs` failed `//:docs_test` on Linux (`0ef417c`);
  name the section in text. Run `just build local docs` before pushing a docs
  change with links. (2026-12-08)
- **Windows' tar reads `D:\...` as `host:path`**: a log copy by `tar` broke on
  both Windows places (`41c57ce`); `cd` into the folder first. (2026-12-08)
- **The locked LLVM's clang adds `xcode-select`'s SDK after our
  `-isysroot`** when `xcode-select` and `DEVELOPER_DIR` differ (seen on the
  `xcode-27` runner): `SDKROOT` is set on both toolchains for it.
  (2026-12-08)
- **A line dead-stripped from the module measures nothing of its
  dependents**: the module links with `-Wl,-dead_strip`, so a changed line of
  `parse_version.cpp` (every symbol of its own, `sq::core::*`, `<<dead>>` in
  `build/module/_duckdb.map`)
  left `_duckdb.abi3.so` byte-identical, and part 7's first "group source"
  timing paid nothing of the module's tests. Check the map before timing a
  change, and the module's digest after. (2026-12-07)
- **Bazel 9.3.3's `--check_tests_up_to_date` exits 1 for a test out of date
  and for a broken BUILD file alike**, with or without `--keep_going`, and
  its events tell them apart in neither: run `bazel build --nobuild` over the
  same labels first, which exits 0 clean and 1 on a broken package
  (`28d200f`). `bazel test --nobuild` exits 1 even when clean. (2026-12-07)
- **Bazel 9.3.3 has no `analyze-profile`**: read `command.profile.gz`
  (written by default) as a Chrome trace with a script. (2026-12-07)
- **The hook checks the index, not the tree**: a planted fault staged while
  the real work sat unstaged was committed (`43bd01f`, never pushed), since
  the hook's export held `HEAD`'s justfile without the new check. Stage the
  work before proving a hook on it. (2026-12-07)
- **A `continue-on-error` hides a failure on one place**: the analysis step's
  hid an arm64-only failure (rumdl and typos have no win_arm64 wheel) for four
  tasks, while x64's log was read as the answer. Read both places' logs, and
  make a step a gate as soon as it can be. (2026-12-07)
- **A full run after a by-change run restores a pruned entry**: each place
  keeps one Actions entry, and a by-change run prunes the full rows' files
  from it, so the next full run recompiles them. (2026-12-07)
- **A failed `bazel.yml` run still saves its cache entry** (`always()`): a
  later run's "cached" results may come from a failed run that executed them.
  (2026-12-07)
- **Windows' actions run unsandboxed**, so a tool looks above its folder up to
  the execroot: a child pytest with no config of its own took the execroot as
  its root (`03cdbdd`). Give such a tool its own config. (2026-12-07)
- **Git's bash turns `/W4`-style arguments into paths** (MSYS2's conversion):
  an MSVC flag passed through a shell script needs `MSYS2_ARG_CONV_EXCL`
  (`b8c7f73`). (2026-12-07)
- **A cached MSVC link comes without its `.pdb`** unless the link declares it
  (`generate_pdb_file`) and the command fetches it (`.bazelrc`'s
  `--remote_download_regex`); only the full tier's fresh runs see it.
  (2026-12-07)
- **`bazel test --test_tag_filters=-full` still builds a filtered test's
  data**, and every non-test target the patterns name: it built the sanitized
  DuckDB in the by-change tier until `.bazelrc` gained `test
  --build_tests_only`. A target that must still be built under `bazel test`
  needs a `build_test` (the fuzz objects have one). (2026-12-05)
- **A `uv run` outside `just` reconfigured `build/cpython-*` with Homebrew's
  CMake** (before part 7): one bare `uv run python`, meant only to read a
  file, pointed `build/cpython-312/CMakeCache.txt` at Homebrew's cmake and
  ninja. Since part 7 `uv sync` builds sqlearn by our own backend, which
  compiles nothing (`b9d33d6`), so it cannot recur; if `.venv`'s module is
  stale or missing, the cure is `just build local module`, not `just test
  local python` (now Bazel's). For a throwaway script use `/usr/bin/python3`,
  or go through `just`. (2026-12-04, again 2026-12-07)
- **`start_session` is refused on an automated turn**: the app starts a nested
  session only on a turn of Tomas's own, not on a turn a nested session's note
  or a subagent's report began, even within his own coordinating conversation.
  Part 3 ran in the coordinating session for that reason; parts 8 and 7 waited
  for his reply "start part N". Ask him in one line, with the plans committed
  first. (2026-12-04, again 2026-12-07)
- **Two controllers must never run in one checkout**: when part 2 started, the
  session that started the work and the one it started each ran a task-1
  implementer, and both wrote the same files. One checkout, one controller: a
  session that hands work over stops its own first. (2026-12-04)
- **An analysis test made with skylib's `config_settings` reads its target in
  a configuration of its own** (`…-ST-<hash>`, "evaluating for analysis
  test"), not the one that is built: it analysed DuckDB's step a second time.
  A test that must read the built target reaches it through the transition
  itself (`engine/bazel/actions.bzl`'s aspect). (2026-12-04)
- **DuckDB's test runner exits 0 for a file with no assertion, and for one
  wholly skipped** ("All tests were skipped"): Bazel's SQL tests ask for "All
  tests passed" with at least one assertion; CTest's of today do not, until
  part 7. (2026-12-04)
- **`just verify macos` (any `<where>` but local) refuses an uncommitted
  tree, and the docs tagger edits frontmatter in the background**, so the tree
  can turn dirty between two commands. Commit the tagger's edits first (check
  every `related:` path exists: it writes paths of files a plan only names, and
  names like "ADR 0002"), or `git stash` just before the command. Never leave a
  `git stash pop` waiting behind a long command: it pops on whatever branch is
  out then. (2026-12-02)
- **The bench queue's idle bound is a quarter of the cores (2.0 here), and the
  Claude app alone holds the load near 2.1**, so every run in a session is
  recorded as loaded. Run benchmarks with the app closed, or publish with the
  load stated, as the step 4 pages do. (2026-12-02)
- **A test that builds a subprocess's environment from scratch drops
  `DEVELOPER_DIR`**, and on the runner the default Xcode (27.1) is refused:
  pass it on (`2edcac4`). A failed job saves no cache. (2026-12-02)
- **A subagent "waiting on its own background work" resends its report**: once
  its work is committed and reviewed, stop it. (2026-12-02)
- **A failing command chained with `;` lets the next one run**: join dependent
  steps with `&&`. A broken script was pushed so, and once a commit was tried
  after a failed check. (2026-12-01)
- **`just build local all` builds the site into `_site/`**, which git does not
  ignore: the spelling and files checks then fail, and `git add -A` takes it.
  (2026-12-01)
- **A pipeline's `grep` can hide pytest's collection error**: filter for
  `ERROR` too, or read the exit code. A broken test file looked green so.
  (2026-12-01)
- **A reviewer's `until ! pgrep -f <name>` loop matches itself** and never ends.
  Look for alive tasks before handing over. (2026-12-02)
- **The locked `clang` is a 190 KB starter of a 72 MB library**: its version and
  bytes need not move when its package is rebuilt; its packages are what names
  it (`sq_compiler_packages`, `engine/cmake/ccache.cmake`). (2026-12-01)
- **ccache gives a program named `clang++` Clang's options**: a test that puts
  GCC behind that name fails on Linux alone. (2026-12-01)
- **A version's uncommitted date** (`0.1.dev5+g1234.d20261201`) once moved the
  module's fingerprint, and the checks write files themselves: `_groups` cuts
  it now. (2026-12-01)
- **CMake remembers the tools it once found**, and `--fresh` alone does not
  change the objects' commands: look into `build.ninja`, not at the exit code.
  (2026-12-01)
- **uv hands back the wheel it built before**: for a byte comparison, an empty
  `UV_CACHE_DIR` each, `CCACHE_DISABLE=1` and `SETUPTOOLS_SCM_PRETEND_VERSION`.
  (2026-12-01)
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

## Just finished

- **The clean-up after the move** (2026-12-08, on his word): here,
  `just clean local stale`, `uv cache prune` (20.6 GiB), the Bazel
  prototype's output base `~/Library/Caches/bazel` (2.8 GB) and the old CMake
  build's ccache `~/Library/Caches/ccache` (4.4 GB) removed, 94 to 121 GiB
  free; the stores of the stores page kept. On GitHub, `bazel-part-7`'s five
  cache entries (3.4 GB) deleted and every merged branch. The part sessions
  archived, all but part 8's, which still had live work.

- **Merged and cleaned up after the move to Bazel** (2026-12-08):
  `bazel-part-7` merged into `main` (`6e27a64`) and pushed; `bazel.yml` green
  on `main` for every place (macos-arm64 48143281667, linux-x64 48143287787,
  linux-arm64 48143295277, windows-x64 48143300463, windows-arm64
  48143308449), whose cleaning deleted `main`'s 13 old cache layers:
  `build-Windows-ARM64-windows-engine-99a2e7c3edf337987a0cf30f1d143f4ee67748e5`,
  `build-Windows-X64-windows-engine-7a6e70fd1697c53b06a3b69899a0d01d321c9420`,
  `duckdb-linux-arm64-22668098c81684fe68f02ff1fa3912e543809854`,
  `duckdb-linux-x64-3ed5ab28e5284b91f16524dcd5bf9f7ecf07f5aa`,
  `duckdb-macos-arm64-d5025de8de74c6da039886f80d8c1e16492ae595`,
  `sqlearn-linux-arm64-proof-46779747772-1`,
  `sqlearn-linux-arm64-wheel-46779747772-1`,
  `sqlearn-linux-x64-proof-46779747772-1`,
  `sqlearn-linux-x64-site-47732500773-1`,
  `sqlearn-linux-x64-wheel-46779747772-1`,
  `sqlearn-macos-arm64-proof-46861386859-1`,
  `sqlearn-macos-arm64-slow-46861386859-1` and
  `sqlearn-macos-arm64-wheel-46861386859-1` (6.7 GB of 8 GB left); #106
  commented and closed. Not done, for him: the comment on #89 (stages 1 and 2
  on Bazel, 3 and 4 paused), outside what was authorised.

- **The move to Bazel (#106, ADR 0090), done: part 7, the cut-over, closed on
  `bazel-part-7`** (2026-12-07 to 2026-12-08, `23999c2..` this commit; plans
  archived:
  `docs/plans/archived/2026-12-07-bazel-part-7a-the-commands-on-bazel.md`,
  `docs/plans/archived/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md`,
  `docs/plans/archived/2026-12-07-bazel-part-7c-the-deletions.md`,
  `docs/plans/archived/2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md`;
  the index plan `docs/plans/archived/2026-12-03-bazel.md`, every row ticked;
  the specs `docs/specs/archived/bazel.md` and
  `docs/specs/archived/bazel-inventory.md`), run on his word of 2026-12-05 by a
  nested session with Opus subagents, 22 tasks, each reviewed and fixed. 7a
  (tasks 1 to 9): every type of `just` on Bazel, `checks.yml`, the module into
  `.venv` by our own backend, `verify`'s tiers, the bench queue, buildifier,
  clangd; task 9's checkpoint missed 30 s (41.2 s) and stopped the part until he
  raised the mark to 45 s. 7b (10 to 13): GitHub's commands through `bazel.yml`,
  macOS among its places, the site, scan, weekly and release on Bazel, the old
  workflows gone. 7c (14 to 18): every §5 property homed or retired, then the
  selection, CMake's build of our code and the old stores deleted. 7d (19 to
  22): the pages, the ADRs, `CLAUDE.md`, the timings, the mark, the review.
  **The pass mark, met every line**: `cmake_files_test` passes (DuckDB's step's
  project and its three includes alone); `uv sync` compiles nothing;
  `just build local module` puts Bazel's module into `.venv`;
  `just verify local` a median **37.7 s** against 45 s after one line of a C++
  test file, **98.8 s** against 3 minutes after one live line of core's
  `error.cpp`; every §5 property a label or a line under "Properties retired".
  The final runs on `34b795d` green on all five places by change and the four
  GitHub places in full (the index plan, "The final runs"); the whole branch
  reviewed in four slices by fresh reviewers (0 Critical, 1 Important, uv's
  wheels never trimmed; 13 items fixed in `63bb917` to `92501c0`, the re-review
  clean), the fix wave's runs green on all five places (48137128394,
  48137136028, 48137141987, 48137148460, 48137156665); `just verify local`
  passed on `92501c0` (70.5 s). Faults found and fixed on the way, none in
  library code: METADATA in CRLF on Windows (`b44a2f9`), the Actions caches over
  8 GB, `--check_tests_up_to_date` exiting alike for stale and broken
  (`28d200f`), a fresh check copy judged stale (`b06c4c6`), macOS's SDK order
  (`SDKROOT`), Windows' tar (`41c57ce`), an empty fuzz `seconds` (`89c86a2`),
  the anchor links (`0ef417c`), and three Windows full-tier faults (`3dc17be`,
  `5132f6d`, `34b795d`). No `sqlearn_*` function's answer changed.

- **Part 8 of the move to Bazel, Windows (#89's stages 1 and 2), merged into
  `main`** (2026-12-07, branch `bazel-part-8`, `3dc15d1` to `342b0e6`; plans
  archived,
  `docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md`
  and
  `docs/plans/archived/2026-12-06-bazel-part-8b-duckdb-the-module-and-the-python-tests.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in four slices (0 Critical, 2
  Important: no Linux full run on the branch, then run on `7f94c8e`; row 8 stale
  and a commit misnamed, fixed in `e4e4a25`; the re-review clean). Faults found
  and fixed on the way: the analysis of `//...` failing on `windows-11-arm` from
  task 7 to 11 behind `continue-on-error` (`0b8bdcc`); a cached MSVC link
  without its `.pdb` (`1d15798`, `fdc4ce3`); Git's bash turning `/W4` into a
  path (`b8c7f73`); LNK4217 on every module link, `DUCKDB_STATIC_BUILD` missing
  since part 2 (`7398f8f`); today's Linux `today` job running no Python test
  since part 6 (`89dcfac`); the child pytest's root rising to the execroot on
  Windows (`03cdbdd`). `just verify local` failed on `e4e4a25`: fuzzing found
  `sqlearn_eigh` passing on eigenvalues Accelerate's `dsyevd` left unsorted, a
  Phase 3a fault, fixed in `f924519` and `92ff4c9`; it then passed on `92ff4c9`.

- **Part 6 of the move to Bazel, merged into `main`** (2026-12-06, branch
  `bazel-part-6`, `cd7749a` to `c36530c`; plans archived,
  `docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md` and
  `docs/plans/archived/2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in three slices (0 Critical, 2
  Important, both docs that had turned false, fixed in `36700be`; the re-review
  clean). Faults found and fixed on the way: eight clang-tidy units failing on
  Linux, old faults of the tree today's analysis never ran there (`17dd55b`);
  the cover test refused on a fresh checkout with nothing excluded (`f1e873b`);
  `just test local python` broken by the database's stores rows (`98b1341`);
  Mull's survivors moved by a line (`67b04e3`); a plan premise wrong (clang-tidy
  reads the unit's own settings for every header, so raw's relaxation is proved
  by raw's units, not by a raw header). `just verify local` passed on
  `c36530c`'s tree.

- **Part 5 of the move to Bazel, merged into `main`** (2026-12-05, branch
  `bazel-part-5`, `2bca056` to `197234b`, merge `4ad560f`; plans archived,
  `docs/plans/archived/2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md`
  and
  `docs/plans/archived/2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in two halves (0 Critical, 2
  Important, fixed in `f88a2df` and `144d644`, the re-review clean). Faults
  found and fixed on the way: DuckDB's 51 ccache misses on Linux (nanobind read
  through the repository cache's random folder; copied into the step's build
  folder, 535 of 535 hits); AddressSanitizer's reports without file and line on
  macOS (a dSYM at link time); the sanitized step's ccache keyed by the
  compiler's `--version` (now by the lock's packages); Catch2's exit-file race
  under mull-runner; a Mull run with no mutant passing (now refused); the Mac's
  by-change command building the sanitized DuckDB (`test --build_tests_only`).
  `just verify local` passed on `144d644`'s tree.

- **Part 4 of the move to Bazel, merged into `main`** (2026-12-05, branch
  `bazel-part-4`, `2ed80f7` to `8e4e2fa`; plan
  `docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md`), run on
  his word of 2026-12-04 ("I want you to manage all of it ... Just do it") by
  a nested session with subagents, each task reviewed and fixed. Linux x64
  and arm64 green under Bazel on GitHub; the mark met as changed; faults
  found and fixed on the way: a race in `tools/fetch.sh` (a signal before
  pixi started left it running, then a `set -u` abort; `acd8060`,
  `b15ee82`), the commits check refusing git's own reverts (`f97b3f9`), the
  prune after a narrow run emptying the cache (`a183a4f`), the map checks
  lost on Linux (`e603903`). `just verify local` passed on `8e4e2fa`.

- **Parts 2 and 3 of the move to Bazel, merged into `main`** (2026-12-04,
  `9b3291e` and `2f694b1`, on his word: "when part 3 is done. merge all to
  main... spawn agents to write part 4 plan and update handoff update handoff.
  commit all and push."; plans
  `docs/plans/archived/2026-12-04-bazel-part-2-duckdb-and-module.md` and
  `docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md`).
  Part 2 (`0d87127` to `c0e7076`): DuckDB's step, the extension and the
  bindings, the module, the seven SQL files, 147 targets; its full run passed
  on `ab68e69`. Part 3 (`bc4e6ce` to `e74735f`): the Python tests one target a
  file on 3.12, 3.13 and 3.14, the wheel and its checks, the licence check from
  Bazel's graph, the flake of the shared pytest folders fixed (`faf4ee0`), the
  whole-branch review's fixes (`27602ba`); `just verify local` passed on
  `e74735f` after one failure on a docs anchor link. Both branches pushed. What
  they settled, measured and left to later parts: the index plan.

- **Part 1 of the move to Bazel, merged into `main`** (2026-12-04, `61c38c8`
  to `393c033` and the commit that archived its plan; plan
  `docs/plans/archived/2026-12-03-bazel-part-1-foundations.md`). Bazel 9.3.3
  in the pinned tools, two toolchains with no flag of their own, the flags in
  one file, the five groups and their tests, the must-not-compile cases, the
  canaries and the replays; 108 tests, every CTest test of `dev` and
  `release` with its twin. What it settled, measured and left to later parts:
  the index plan.

- **Phase 3a, merged into `main`** (2026-12-03, `02b77dc` onwards; spec
  `docs/specs/native-engine-phase-3a.md`, plan
  `docs/plans/2026-12-03-native-engine-phase-3a.md`, ADR 0089). His words:
  "Split as you want", the spec "Yes", subagent-driven, "yes use lapack on
  linux finish this phase", "no do not run benchmarks for now", "merge all to
  main". The final review found and fixed cholesky's NaN pivot on Linux, the
  infinite rcond of Linux's dgecon and the missing thread bound; dsyevr was
  measured not eligible (`a42268f`). Follow-ups #104, #105.

- **Phase 2, merged into `main`, #80 closed** (2026-12-02 to 2026-12-03,
  `431f682` onwards). His answers on 2026-12-03: every ruling kept, the
  one-column tie accepted, bit for bit on the GPU, "Merge to main". His rulings:
  subagent-driven; option B, per-block sums with a memory check at bind ("Yes");
  the planner chooses by itself ("By itself", ADR 0087); "maximum performance,
  but not sacrifice accuracy" (the shift per state); the pushes, the Linux runs
  and the benchmark ("Yes", "Yes to all"). Issues filed: #97 (past 4,096
  columns, the planner, integer and double-double kernels), #98 (fresh datasets
  in validation); the Ozaki idea on #84.

- **Phase 2's spec and plan** (2026-12-02, `7afe276`, `7bb0abd`). His rulings:
  the function alone first ("Kernel first"), the centring inside in one pass
  ("b"), the bar DuckDB's SQL ("fine, agreed"), one argument per column
  ("ok b"), OpenBLAS picking its code per processor ("a"), the spec approved
  ("Approve it"). The agent's calls are listed in the spec.

- **Phase 1 step 4, done** (2026-12-02, `4db6e2d` to this commit; plan
  `docs/plans/archived/2026-12-02-phase-1-review-and-measurements.md`). The
  libraries' review (`docs/architecture/libraries.md`, `just check local
  libraries`); sqlearn's DuckDB level with the official 2.0.1
  (`docs/benchmarks/duckdb-builds.md`); the hardened library's cost, 4 to 6 %
  on a kept check's tight loop (`docs/benchmarks/hardened-library.md`), and
  his ruling "Keep it as is" (ADR 0065). The bench queue now sees a program's
  real work in a build with CMake globs (`2824eb9`).

- **DuckDB's macOS layer for Xcode 27.2, saved** (2026-12-02, `2edcac4`, run
  46861386859, 58 minutes, every piece passed). The proof of `bf187bb` (run
  46837428121) had failed in a test whose `_prove` dropped `DEVELOPER_DIR`;
  fixed with a test of its own.

- **The locked tools, issue #92 closed** (2026-12-02, `4edb6f3` to `48eeb91`).
  Every developer tool comes from `tools/pixi.lock`, proved before each command;
  macOS takes them by path (Task 4); Clang alone compiles on Linux (Task 5) and
  builds the Linux wheel (Task 6, `7a55eff` to `972d9f3`, ADR 0085); a check
  reruns when a locked tool moves (Task 7); the runners' tools cache was built,
  measured slower by 1 to 14 s a job, and taken out (Task 8, `766c670` then
  `aba1e84`; that run refilled DuckDB's Linux layers); Xcode is held to 27B52 on
  the Mac and the runner (Task 9, `393c710`, run 46803443194); the docs say how
  a version moves (Task 10, `2bb311b`), and `just verify local deep` passed on
  it in 17 minutes. No bot opens update pull requests (ADR 0086, `48eeb91`).
  Every run and number is on #92.
