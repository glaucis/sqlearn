---
type: plan
tags: [bazel, build-system, sanitizers, fuzzing, mutation, coverage, full-tier, linux]
summary: "Plan of part 5b of the move to Bazel, the second half of the full tier's proofs: the sanitized DuckDB and the SQL tests under it, fuzzing, Mull and both coverage gates, each tool tried under Bazel before its driver is kept or dropped, then one command for the full tier, run on this Mac and on both Linux places, and the part's pass mark. It depends on part 5a's flavours, launcher and dSYM."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/architecture/stores.md, docs/architecture/testing.md]
---
# The move to Bazel, part 5b: the tools and the full tier

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** the second half of part 5 (spec §8's row 5): the sanitized DuckDB
of `sqllogic-sanitize` and the SQL tests under it; fuzzing, Mull and both
coverage gates, each tool tried under Bazel before its driver is kept or
dropped; one command for the full tier, run on this Mac and on both Linux
places; the part's pass mark.

**Depends on
[part 5a](2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md)**, done
first on the same branch `bazel-part-5` in the same nested session: its flavours
(`fuzzing`, `coverage`, `mutate`, and `dev` under the locked LLVM, task 4), its
sanitizers' launcher and options (task 5), its dSYM for AddressSanitizer's file
and line (task 3), and its skip lists' file (task 2). 5a's shared sections hold
for this plan as written there: "Global constraints", "Settled before this plan
(for 5a and 5b)", "Not in this part", "What this part asks of the machine and
the network", "Review focus" and "The files". They are not repeated here. The
tasks keep 5a's numbering.

**Architecture:** each heavier proof on 5a's flavours, one a task: the
sanitized DuckDB, a second DuckDB's step in a configuration of its own;
fuzzing, with rules_fuzzing tried; Mull, with its plugin and `mull.yml` as
declared compile inputs; coverage, with `bazel coverage` tried; then
`engine/bazel/full.sh`, the full tier's one command, which `bazel.yml` gains
as an input.

**Tech stack:** as 5a's, and the locked LLVM's `llvm-profdata`, `llvm-cov`
and libFuzzer, Mull 0.39.1 (its macOS arm64 release, the pins of
`just/fetch.just`), coverage.py and pytest-cov from `uv.lock`.

**Spec:** as 5a's, and spec §6.9 above all.

---

### Task 7: The sanitized DuckDB, and the SQL tests under it

macOS alone, the full tier. The cold build is told before it starts (about
11 minutes, 1.5 GB).

**Files:**

- Create: `engine/bazel/sanitize.bzl` (the transition, `sq_sanitize_transition`,
  and `sq_in_sanitize`)
- Modify: `engine/bazel/duckdb/step.bzl` (the flavour's flags into
  `CMAKE_C_FLAGS`/`CMAKE_CXX_FLAGS` when the suffix is `sanitize`; the ccache
  store by flavour), `step.sh`, `engine/bazel/duckdb/BUILD.bazel`
  (`:step_sanitized` and its records' tests), `engine/bazel/platforms.bzl`
  (`sq_with_the_step` lets the sanitized step and what links it build with the
  locked LLVM, in that configuration alone), `engine/sqllogic/BUILD.bazel`
  (`:unittest_sanitized`), `engine/bazel/sql_test.bzl` (a sanitized twin of
  each file's test, `full`, with the sanitized canaries), `engine/BUILD.bazel`
  (`sanitize`'s settings), `flags.bzl` (`sanitize` on macOS: `dev`'s options
  and sanitizers on ours, the step's flags), `.bazelrc` (no new config: the
  flavour is reached by the transition alone), `@sq_build_tools`
  (the second store), `docs/architecture/stores.md`

**Interfaces:**

- Produces: `//engine/bazel/duckdb:step_sanitized`, one `SqDuckdbStep` in
  `darwin_arm64-fastbuild-sanitize-ST-<hash>`, built by the locked LLVM with
  `-fsanitize=address,undefined -fno-sanitize-recover=all` on every object,
  Release's levels on DuckDB's, its ccache
  `~/.cache/sqlearn/duckdb-sanitize-ccache` (2 GiB); `step_sanitized_flags_test`
  and `_paths_test` on its records.
- Produces: `//engine/sqllogic:unittest_sanitized` and each SQL file's
  `sql_<name>_sanitized` (`full`, macOS), run through the launcher with
  `ASAN_OPTIONS=detect_leaks=1`, with the canaries `asan`, `ubsan`, `lsan`
  of that build (`engine/sqllogic/CMakeLists.txt`, lines 162-168).

- [x] **Step 1: Write the failing tests**: `step_sanitized_flags_test`
  (each DuckDB compile carries both sanitizers and `-O3 -DNDEBUG`, the
  locked LLVM's clang in `CMakeCache.txt`), a folder test that the sanitized
  step's outputs are under `-sanitize-ST-` and the release's step is still
  one action in `darwin_arm64-fastbuild-release`, the sanitized SQL tests and
  their canaries.
- [x] **Step 2: Run** `tools/bin/bazel test --test_tag_filters=full
  //engine/sqllogic/... //engine/extension/... //engine/bazel/duckdb/...` →
  the new tests fail (no target).
- [x] **Step 3: Write** the transition, the step's flavour, the store, the
  runner, the twins.
- [x] **Step 4: Run** step 2's command (cold, the time and load written; the
  store's size after it) → pass; again with one comment line added to the
  step's project → ccache warm, its time written; `tools/bin/bazel aquery
  'mnemonic("SqDuckdbStep", //engine/...)'` → two actions in a full command,
  one in a by-change command. Set beside `just test local sanitize`'s
  `sqllogic-sanitize` run: the same seven files and canaries.
- [x] **Step 5: Break on purpose**: an out-of-bounds read planted in one
  `sqlearn_*` function, reached by its SQL file → its sanitized test fails
  with AddressSanitizer's report and file and line (task 3), its plain twin
  passes; `-fsanitize=address` dropped from the step's flags → its flags
  test fails. Put both back.
- [x] **Step 6: Commit**: `test: the SQL tests under a sanitized DuckDB
  (#106)`.

### Task 8: Fuzzing, rules_fuzzing tried

macOS alone, the locked LLVM.

**Files:**

- Create: `engine/bazel/fuzz.bzl` (if the driver stays)
- Modify: `engine/fuzz/BUILD.bazel`, `engine/bazel/compile_test.bzl`
  (`sq_fuzz_target` gains its program and test), `validation/_fuzz.py` (the
  run that merges, given Bazel's program), `tests/validation/test__fuzz.py`
  only for new cases, `MODULE.bazel` only if rules_fuzzing is kept

**Interfaces:**

- Produces: `fuzz_<target>`, the program in `fuzzing` (with
  `-fsanitize=fuzzer` on its link, libFuzzer's main), incompatible elsewhere;
  `fuzz_<target>_test` (`full`), which fuzzes a copy of the kept corpus in
  `TEST_TMPDIR` for `SQ_FUZZ_SECONDS` (60 by default, `--test_env` to change),
  `-max_len=4096 -timeout=10 -detect_leaks=0`, and fails naming each input
  libFuzzer wrote, with today's `Fix:` line; it writes nothing into the tree.
- Produces: `bazel run //engine/fuzz:merge_<target>` (a run target, never a
  test), which fuzzes, then merges into `engine/fuzz/corpus/<target>/`
  (`BUILD_WORKSPACE_DIRECTORY`) and checks the cap with `_fuzz.py`, as
  `_fuzz-run` does.

- [x] **Step 1: The trial of rules_fuzzing**, on a scratch commit reverted
      after: its `bazel_dep` at its newest release, `cc_fuzz_test` for
      `parse_version` under `--config=llvm --config=fuzzing`. Record: does it
      link on macOS; which libFuzzer and which sanitizer flags reach our objects
      (`aquery`, beside `fuzzing`'s flags tests); what it fetched
      (`MODULE.bazel.lock`'s diff, the repository cache's new entries: a
      `pip.parse` outside `uv.lock` fails the trial); that no dependency we have
      moves by version resolution (`tools/bin/bazel mod graph` before and after:
      rules_python, rules_cc, platforms, bazel_skylib and every other module at
      the same version, else the trial fails); whether its regression test runs
      the kept corpus. Keep it only if every answer is the plan's (5a's "Settled
      before this plan"); else revert, and the driver stays. Write the answers
      in the task's report.
- [x] **Step 2: Write the failing tests**: `fuzz_<target>_test` for the
  three; a case of `test__fuzz.py` (or the merge's own test) that the merge
  run refuses a corpus past the cap.
- [x] **Step 3: Run** `tools/bin/bazel test --config=llvm --config=fuzzing
  --test_tag_filters=full //engine/fuzz:all` → fails (no program).
- [x] **Step 4: Write** the programs, the tests and the run target (or the
  rules_fuzzing form, if kept).
- [x] **Step 5: Run** step 3's command with `--test_env=SQ_FUZZ_SECONDS=10`
  → pass; the replays still pass in `dev` and `release`. `bazel run
  //engine/fuzz:merge_parse_version -- 10` on this Mac → the corpus is
  unchanged or grows within the cap; `git status` shows only
  `engine/fuzz/corpus/`; restore it (`git checkout -- engine/fuzz/corpus`)
  unless the merge is meant to be kept (it is not, in this part).
- [x] **Step 6: Break on purpose**: `parse_version` made to abort on an input of
      the corpus's shape (a version with a fourth dot) →
      `fuzz_parse_version_test` fails within seconds, naming the input; the
      program linked without `-fsanitize=fuzzer` → its link fails. Put both
      back.
- [x] **Step 7: Commit**: `test: the fuzz targets fuzzed under Bazel (#106)`.

### Task 9: Mull under Bazel

macOS alone, the locked LLVM.

**Files:**

- Create: `engine/bazel/toolchain/mull.bzl` (the repository rule and its
  pins), `engine/bazel/mutate.bzl`
- Modify: `MODULE.bazel` (`@sq_mull`), `engine/bazel/flags.bzl` (`mutate`'s
  plugin and `mull.yml` as compile inputs: task 4's placeholder goes),
  `engine/bazel/group.bzl` (`additional_compiler_inputs` in `mutate`),
  `validation/_mutate.py` (`--programs <path>...`, beside CMake's build),
  `tests/validation/test__mutate.py` only for new cases, `engine/mull.yml`
  (its path patterns alone), `engine/bazel/tests/BUILD.bazel`
  (`mull_pins_test`, with `just/fetch.just` as data), `MODULE.bazel.lock`,
  `docs/architecture/stores.md` (Mull's download in the repository cache)

**Interfaces:**

- Produces: `@sq_mull//:plugin` and `@sq_mull//:runner`, `:reporter`, macOS
  arm64 alone, from Mull 0.39.1's release, each SHA-256 checked, the plugin's
  libraries pointed at the locked LLVM's (`install_name_tool`) and signed
  again (`codesign`), as `_fetch-mull` does.
- Produces: `//engine:mutate_test` (`full`, macOS, `--config=llvm
  --config=mutate`), which runs `_mutate.py --programs` on `test_core` and
  `test_raw` of that flavour with `MULL_CONFIG` the declared `mull.yml`, and
  fails as `_mutate.py` fails (a survivor not listed, an entry no longer
  surviving, no mutant built).

- [x] **Step 1: Write the failing tests**: `mutate_flavour_must_test` (the
  plugin and `mull.yml` among each compile's inputs, `-fpass-plugin=` on the
  line, `-grecord-command-line`); `//engine:mutate_test`; a case of
  `test__mutate.py` for `--programs`; `mull_pins_test` (`mull.bzl`'s three
  pins equal to `just/fetch.just`'s); `mull_paths_test` (a `mutate` build of
  core holds mutants, one of the bindings none: the plugin found `mull.yml`
  through `MULL_CONFIG` and its patterns matched Bazel's paths).
- [x] **Step 2: Run** `tools/bin/bazel test --config=llvm --config=mutate
  --test_tag_filters= //engine:mutate_test //engine/bazel/tests:all` → fails.
- [x] **Step 3: Write** the repository rule (first fetch, told: two files,
  their sizes; `tools/bin/bazel mod deps --lockfile_mode=update`, the lock's
  diff read: `@sq_mull` alone), `MULL_CONFIG` in each `mutate` compile's
  environment, `mull.yml`'s patterns, the flavour's inputs, the test, the
  driver's option.
- [x] **Step 4: Run** step 2's command → passes. Set its verdict beside
  `just test local mutate deep` on the same tree: the same mutants built
  (count), the same survivors. Edit a comment of `mull.yml` → every compile
  of `mutate` reruns; Bazel's cache serves none of the old.
- [x] **Step 5: Break on purpose**: the core test that kills a `parse_version`
  mutant deleted → `mutate_test` fails naming the survivor; one `mull.yml`
  survivor entry's line moved → it fails naming the stale entry. Put both
  back.
- [x] **Step 6: Commit**: `test: Mull's mutants built and run by Bazel
  (#106)`.

### Task 10: Both coverage gates

macOS alone; the C++ gate with the locked LLVM, the Python gate on 3.12.

**Files:**

- Create: `engine/bazel/coverage.bzl` (if the driver stays)
- Modify: `validation/_coverage.py` (`--profiles <folder>` or `--lcov
  <file>` beside CMake's build; the `_virtual_includes` mapping),
  `tests/validation/test__coverage.py` only for new cases,
  `engine/BUILD.bazel` (`:coverage_test`), `tests/BUILD.bazel`
  (`:coverage_test`), `engine/bazel/pytest.bzl` (one copy of every
  by-change file for the gate), `.bazelrc` (`coverage:` lines only if
  `bazel coverage` is kept)

**Interfaces:**

- Produces: the C++ gate, `//engine:coverage_test` (`full`, macOS,
  `--config=llvm --config=coverage`), or `bazel coverage` with the gate run
  on its combined report, as the trial decides; either way `_coverage.py`'s
  floor (95) and its unmeasured-source refusal, over `engine/src/` outside
  `bindings/`, a header counted under its source path.
- Produces: the Python gate, `//tests:coverage_test` (`full`, 3.12, macOS),
  pytest-cov over every by-change test file from one copy, the floor of
  `[tool.coverage.report]`.

- [x] **Step 1: The trial of `bazel coverage`** (the C++), on a scratch
  commit reverted after: `tools/bin/bazel coverage --config=llvm
  --config=coverage --combined_report=lcov
  --experimental_use_llvm_covmap --experimental_generate_llvm_lcov
  --test_env=LLVM_PROFDATA=<locked> --test_env=LLVM_COV=<locked>
  //engine/src/...`. Record: does it run; the combined report's line totals
  for `engine/src/` less `bindings/`, beside `just test local coverage`'s C++
  gate on the same tree; the headers' paths. Then the Python's:
  `tools/bin/bazel coverage --combined_report=lcov //tests/...
  --test_tag_filters=-full`, its total for `src/sqlearn` beside today's
  Python gate. Keep each only if its total equals today's to the line; write
  both answers.
- [x] **Step 2: Write the failing tests**: the two targets; a case that a
  header of `_virtual_includes` counts under `engine/src/<group>/`; a case
  that a profile folder with no profile fails ("nothing ran").
- [x] **Step 3: Run** `tools/bin/bazel test --config=llvm --config=coverage
  --test_tag_filters= //engine:coverage_test` and `tools/bin/bazel test
  --test_tag_filters= //tests:coverage_test` → fail.
- [x] **Step 4: Write** the gates.
- [x] **Step 5: Run** step 3's commands → pass, each printing its totals,
  equal to today's gates on the same tree (the C++ to the line, the Python
  to the line; a difference is explained or the task stops).
- [x] **Step 6: Break on purpose**: a new `.cpp` in `engine/src/core/` that
  no test compiles → the C++ gate names it unmeasured; a new function of 40
  lines in `src/sqlearn/` that no test calls, enough to cross the floor or a
  `fail_under` raised by hand in the scratch copy → the Python gate fails.
  Take both out.
- [x] **Step 7: Commit**: `test: both coverage gates under Bazel (#106)`.

### Task 11: The full tier's command, on this Mac and on Linux

**Files:**

- Create: `engine/bazel/full.sh`, `engine/bazel/tests/full_rows_test.py`
- Modify: `engine/bazel/tests/BUILD.bazel`, `.github/workflows/bazel.yml`
  (the input `tier`), `tests/checks/test_workflows.py` only for new cases,
  `docs/architecture/testing.md` (the full tier under Bazel, until part 7)

**Interfaces:**

- Produces: `bash engine/bazel/full.sh --place macos|linux [--dry]`. Its rows,
  macOS: `dev` (every tier, `//engine/... //tests/...`), `release`
  (`//engine/... //tests/...`, after `bazel build //engine/bench:all`),
  `--config=llvm` (dev's leak check), `tsan`, `llvm lsan`, `llvm tysan`, the
  sanitized SQL tests, `llvm fuzzing`, `llvm mutate`, `llvm coverage` and the
  Python gate. Linux: `dev` (every tier), `release`, `tsan`, `lsan`. Each
  `tools/bin/bazel test --config=<row> --nocache_test_results`
  `--test_tag_filters= <patterns>`;
  each row runs; exit 1 if any failed; the closing table. `--dry` prints the
  rows.
- Produces: `bazel.yml`'s input `tier` (`change` default, `full`); `full`
  runs `full.sh --place linux` and saves its entry, never prunes.

- [x] **Step 1: Write the failing test**: `full_rows_test` reads `full.sh
  --dry` for each place and `.bazelrc`: every row has
  `--nocache_test_results` and no tag filter but the empty one; every
  flavour's `--config` is in a row of macOS's, and Linux's rows are its
  flavours; no row runs a benchmark (`//engine/bench` built, never a test).
- [x] **Step 2: Run** `tools/bin/bazel test
  //engine/bazel/tests:full_rows_test` → fails (no script).
- [x] **Step 3: Write** the script and the workflow's input.
- [x] **Step 4: Run** `bash engine/bazel/full.sh --place macos` on this Mac
  → every row passes. Write each row's time and load, and the whole; the
  output base's and the disk cache's sizes after it.
- [x] **Step 5: Break on purpose**: one row's `--nocache_test_results` taken
  out → `full_rows_test` fails; a failing test planted in the `tsan` row
  alone (a stand-in) → the script runs every later row and exits 1, its
  table naming `tsan`. Put both back.
- [x] **Step 6: Commit**: `test: the full tier's one command (#106)`.
- [x] **Step 7 [GitHub]: The full tier on Linux.** Dispatch both places with
      `tier=full` (the lock input first if the 3.13 and 3.14 toolchains ask,
      5a's "Settled before this plan"). Both pass: `release`'s tests, `tsan`,
      `lsan`, dev with its leak check, the Python tests on 3.13 and 3.14 and the
      slow twins, the wheel's checks. Write each row's minutes, the counts
      (`just runner bazel tested` a row's build events), the entry's size (past
      2 GB, stop and bring it to Tomas before the next save). A test failing on
      Linux alone is read before anything is changed: a real fault is a finding
      for "Waiting on Tomas"; a skip needed on Linux goes into `skips_on` with
      its reason (part 4's rule), never silently.
- [x] **Step 7a: The full rows' skip lists**: from those runs' build events,
  each full row's section of `engine/bazel/skipped_on_linux.txt` (task 2),
  each skip with its reason; `bazel.yml`'s full tier then runs the skip
  check on every row. A dispatch of both places with `tier=full` after it →
  green, the check run on each row. Commit: `ci: the full tier's skips,
  listed a row (#106)`.
- [x] **Step 8 [GitHub]:** one by-change dispatch of both places after it →
  green, `changed` as task 2 left it.

### Task 12: The pass mark, the measurements, and the pages

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 5, as built", the tick,
  "Measured", "Waiting on Tomas", "Properties retired", what parts 6 and 7
  inherit, and part 3's map item moved to part 7), `docs/specs/bazel.md`
  (§6.9: what each trial decided; §6.5: the sanitized step as built; §8's
  row 5 is not edited), `docs/specs/bazel-inventory.md` only for a fact
  found wrong, `docs/architecture/stores.md` (the new store's size,
  measured), `docs/architecture/testing.md`, `HANDOFF.md` (by the main
  session)

- [x] **Step 1: Each proof, line by line.** For each kind of the pass mark
  (5a's "Settled before this plan"), the task where it passed on the tree and
  failed on its planted fault, with the run or command. A kind with no
  planted fault seen is the mark missed: stop.
- [x] **Step 2: The full tier's command passes**: `bash engine/bazel/full.sh
  --place macos` on this Mac on the branch's last code commit, and the
  `tier=full` runs of task 11 on that commit (dispatched again if the code
  moved after them). Write the times and loads.
- [x] **Step 3: Today's commands still judge**: `just check local all`,
  `just test local engine`, `just test local python`, `just test local sql`,
  `just test local sanitize`, and `tools/bin/bazel test
  --test_tag_filters=-full //engine/... //tests/...` → pass. Name each in the
  report.
- [x] **Step 4: The properties**: each row of the inventory's §5 that
  `test_sanitizers.py` and `test_coverage.py` (and `test__mutate.py`'s,
  `test__fuzz.py`'s rows) pin, with its Bazel home, or its line under
  "Properties retired" (the CMake-only ones: the presets' existence,
  ccache's off switch in `mutate`, the rebuilt Clang's ccache check, each
  with what now holds the property).
- [x] **Step 5: Write the pages**: "Part 5, as built" with each departure
  from this plan and its reason, and the tick; "Measured" (each flavour's
  cold and warm time, the sanitized step cold and warm, the full tier on each
  place, the entry's and the stores' sizes, the 51 misses' cause); under
  "Waiting on Tomas" the rulings of 5a's list and every finding; under
  "What each later part must settle" what this part left for 6, 7 and 8.
- [x] **Step 6: Commit**: `docs: part 5 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch;
`just verify local` (his word of 2026-12-04 covers it, about 17 minutes); the
merge into `main` once the review is clean and the mark met; both plans, 5a and
5b, archived in the work's last commit; the branch's GitHub caches left to
`clean.yml`.

If a proof cannot pass on the tree, or a planted fault passes, and no
declared input, flag or listed skip explains it, part 5's pass mark is
missed: stop, and write what was found under "Waiting on Tomas" in the index
plan.
