# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-03 · Branch: `phase-2-gram` (pushed; not merged: `main` on
GitHub at `49cd11d`, ahead of it here by the Phase 2 spec and plan) · Checks:
passing (`just verify local` on `770750b`, every type passed; on GitHub the
Linux engine, SQL and package runs on `486094f` and the Linux validation on
`3760571`, x64 and arm64)

Verify with: `just verify local` (`just verify local deep` is the release tier)

## In progress

**Phase 2 is finished on its branch and waits for the merge.** Branch
`phase-2-gram`, built subagent-driven with every task reviewed, then a
whole-branch review (no code defect; its findings fixed and re-reviewed), then
`just verify local` passing on `770750b`. What it holds: Tasks 1 to 9 of the
plan, a task for the extension under the sanitizers (it found a real
use-after-scope, `fab0ac4`), 8b (each block's cross-products summed apart; a
one-thread memory check at bind: Tomas's choice B), 8c (a shift per state: on
mean-1e9 data the error fell from millions of ULPs to under 10), OpenBLAS on
Linux, ADRs 0087 (sqlearn chooses how by itself when the answer is the same)
and 0088 (the function's form), ADR 0058 archived. The benchmark ran once,
under load (`docs/benchmarks/gram.md`): level with DuckDB's SQL at 1 column,
1.7× faster at 2, 64× at 200, DuckDB not finishing within 60 s at 500 and
running out of memory over Parquet under 1 GB where `sqlearn_gram` took 1.0 s.
**Tomas's review list**: `docs/questions/phase-2-review.md` (17 rulings, 13
limits, deferred findings, ideas). The git-ignored ledger
`.superpowers/sdd/2026-12-02-native-engine-phase-2/progress.md` holds the
per-task trail until the merge; `git log main..phase-2-gram` has it all.
Phase 1's four steps are merged (#79 closed 2026-12-02); open in the
milestone: #80 (this), #85 (step 2's review follow-ups), #89 (Windows).

What Phase 2 is, in one paragraph: `sqlearn_gram(x1, ..., xp)`, a DuckDB
aggregate in C++ in the sqlearn extension, returning a STRUCT of `n`, `mean` and
`xtx` (XᵀX of the centred columns, not divided), in one pass with the centring
inside (Chan's merge, as DuckDB's own `covar_pop` merges its states);
`sqlearn_gram_target(y, x1, ...)` adds `y_mean`, `xty`, `yty`. One argument per
column, as DuckDB's aggregates take them. BLAS does the arithmetic: Accelerate
on macOS (single-threaded per DuckDB thread), OpenBLAS on Linux (static,
single-threaded, picking its code per processor: answers within the validation's
bound, not bit for bit). Measured against DuckDB's own `covar_pop` SQL from 1 to
500 columns, numpy reported for context. NULL, NaN or infinite values stop the
query with `Why:`/`Fix:`; no rows give NULL; at most 4,096 columns. As built:
the matrix lives in memory DuckDB counts against `memory_limit` (the query's
arena, or its buffer allocator after a merge); moving windows are refused; more
than 512 threads is refused. No `sq.` API: PCA returns with its group (G7), its
`eigh` with Phase 3. Windows waits for #89.

The locked tools before it are done and #92 is closed (ADRs 0084, 0085, 0086).

What the locked tools are, in one paragraph: `tools/pixi.lock` names CMake,
Ninja, ccache, LLVM and the linters, each with its checksum; `bash
tools/fetch.sh` installs them into `tools/.pixi`, with links to the chosen ones
in `tools/bin`; every `just` command puts `tools/bin` first on the `PATH` and
proves the tools before it runs (`validation/_tools.py`, 0.37 s), Xcode's build
among them (`tools/expected.toml`, 27B52). On Linux the locked Clang compiles
everything, the wheel users install included. How a tool's version moves:
`docs/architecture/setup.md`. No bot moves one (ADR 0086).

- [verified] **The scan (`scan.yml`) last ran on 2026-12-01 at 05:26, before
  the compilers changed, and the weekly check (Mondays) has no run on record.**
  The weekly one fetches the tools now (Task 5), untried.
- [assumed] **A check reruns when a Clang package is rebuilt** (Task 7): never
  tried with one conda-forge really built again (the tests fake it), nor under
  MSVC.
- [verified] **A small old fault, left:** `just test linux ...` asks GitHub
  about a run it has just started and may take a 404 for the answer; the run
  goes on. Look at `gh run list` before saying a run started or failed.

## Waiting on the user

- **Phase 2's review list** (`docs/questions/phase-2-review.md`): keep or
  change each of the agent's 17 rulings, above all the benchmark's tie at one
  column (spec §7: "shown and ruled on by Tomas") and ADR 0064's bit-for-bit
  rule for the GPU, which the agent kept. He reads it at home. (since
  2026-12-03)
- **Merge `phase-2-gram` into `main`?** Its plan's last step (Task 9 Step 3):
  the plan and the spec archived, #80 closed with its summary, `CLAUDE.md`'s
  "Done" paragraph and this file updated, in the work's last commit; the
  merge, the push of `main` and the branch's deletion on his word. Use
  superpowers:finishing-a-development-branch. (since 2026-12-03)
- **An idle rerun of the gram benchmark**, the Claude app closed: the first
  run was under load 5 to 9.5. (since 2026-12-03)

- **Branches to delete?** Merged into `main` (checked 2026-12-02):
  `actions-redesign`, `justfile-rewrite` and `main_python` (here and on
  GitHub), `balanced-scores`, `linux-wheel`, `remove-datasets` and
  `workflows-and-site` (here only). Not merged: `locked-linux` and `pixi-probe`
  (here and on GitHub), `tools-in-records` and `claude/bazel-prototype-266e9b`
  (here only; the prototype is ADR 0080's evidence). `actions-redesign` and
  `justfile-rewrite` hold `.idea/` in their history. (since 2026-12-01)
- **`std::mdspan` and `std::flat_map`**: the rule against them came of GCC 14,
  which built the Linux wheels until 2026-12-01. May the C++ use them? Spec §3.8
  of `docs/specs/native-engine-phase-1.md`. (since 2026-12-02)
- **C++26**: the C++23 rule's condition was an agent's, not his; four options
  are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **The tooling is about fourteen times the engine's size and growing**: 14,980
  lines in `validation/` and 23,681 of Python tests, against 2,723 of C++ in
  `engine/src` (6,336 with its tests, benchmarks and fuzzers), counted
  2026-12-02.
  Offered: a review, piece by piece, of what each saves and costs, before more
  is built. (since 2026-12-01)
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
- **Tests that read `build/<this Python's tag>`** (`_groups.WHEEL_BUILD`) skip
  on 3.13 and 3.14: `tests/engine/test_presets.py:134` and
  `tests/engine/test_sanitizers.py:372` still do. Switch them to
  `validation._groups.installed_build`? (since 2026-11-29)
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
breakages, a fresh reviewer before the commit, `just check local all` and
`just test local python engine sql`, then `just verify local`. Pushes and
GitHub runs only on Tomas's word, asked once with what they start and cost
(the runners are free: the repository is public).

1. **Finish Phase 2** (#80): his review list first, then the merge as above;
   the deferred findings are on #80, the ways past 4,096 columns and the
   planner (ADR 0087) on #97, to be built with G7.
2. **Phase 3 (#81), the numeric functions**, its own spec when its turn comes.
3. **Before Phase 4 starts: two check-ins.** Bazel, as ADR 0080 asks ("Phase 4
   is about to start": cheapest to move before it); and the review of the
   tooling's size (below). Then Phase 4, G1 to G12, one spec each.

Later, in no order: #89 Windows (stage 3, then 4;
`docs/plans/2026-11-30-windows.md`);
#91 (a cold run compiles DuckDB twice); a sweep, the first since the justfile
rewrite (`just verify local sweep`, up to an hour on every core, on his word);
the module's fingerprint taken once a command (6 to 13 s each type); the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (ADR 0080: not to be
started until he says so); the first GPU kernel (#84) needs Metal on the runner.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. He decided Clang for Linux and was asked again: do not
reopen what he has ruled.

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
- **A dry run of ninja is blind in a build with CMake globs**: it predicts
  CMake running again and stops. `validation/_bench.py` settles the build
  files, then dry-runs a copy of `build.ninja` (`2824eb9`). (2026-12-02)
- **A test that builds a subprocess's environment from scratch drops
  `DEVELOPER_DIR`**, and on the runner the default Xcode (27.1) is refused:
  pass it on (`2edcac4`). A failed job saves no cache. (2026-12-02)
- **A subagent "waiting on its own background work" resends its report**: once
  its work is committed and reviewed, stop it. (2026-12-02)
- **`just test linux ...` refuses while `validation/tests.json` is refreshed
  and uncommitted**, though it is the checks' own output: look that the run has
  started (`gh run list`) before saying so. (2026-12-01)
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

- **Phase 2 built, reviewed and verified on its branch** (2026-12-02 to
  2026-12-03, `431f682` to `770750b`, pushed). His rulings: subagent-driven;
  option B, per-block sums with a memory check at bind ("Yes"); the planner
  chooses by itself ("By itself", ADR 0087); "maximum performance, but not
  sacrifice accuracy" (the shift per state); the pushes, the Linux runs and
  the benchmark ("Yes", "Yes to all"). Issues filed: #97 (past 4,096 columns,
  the planner, integer and double-double kernels), #98 (fresh datasets in
  validation); the Ozaki idea on #84.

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
