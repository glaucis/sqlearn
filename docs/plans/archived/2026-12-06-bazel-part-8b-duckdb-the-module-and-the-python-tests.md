---
type: plan
tags: [bazel, build-system, windows, msvc, duckdb, python, github-actions]
summary: "Plan of part 8b of the move to Bazel, the second half of the Windows trial before part 7: Bazel's Python and the package hub on Windows, DuckDB's step under MSVC, the extension, the bindings and the module _duckdb.pyd, the Python tests of today's Windows scope, and the part's pass mark (today's two green Windows stages green under Bazel, or brought to Tomas). It depends on part 8a's places, toolchain and flags."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md, docs/plans/2026-11-30-windows.md, docs/specs/windows.md, docs/questions/windows-what-works-and-what-fails.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/architecture/stores.md, docs/architecture/testing.md]
---
# The move to Bazel, part 8b: DuckDB, the module and the Python tests

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the second half of part 8 (spec §8's row 8): Bazel's Python 3.12 and
the package hub on Windows; DuckDB's step under MSVC; the extension, the
bindings and the module `_duckdb.pyd`; the Python tests of today's Windows
scope; today's second stage (`windows`, run 46355408635) green under Bazel on
both Windows places, by change and in the full tier; then the part's pass
mark, the whole-branch review and the merge.

**Depends on
[part 8a](2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md)**,
done first on the same branch `bazel-part-8` in the same nested session, and
its checkpoint (task 6) met: Windows' places and `SQ_NOT_ON_WINDOWS`
(`engine/bazel/platforms.bzl`), Bazel on the runners and their probe, the
MSVC toolchain `@sq_msvc`, MSVC's flags, `skipped_on_windows.txt` and `full.sh
--place windows`. 8a's shared sections hold for this plan as written there:
"Global constraints" (the stop rule among them), "Settled before this plan
(for 8a and 8b)", "Not in this part", "What this part asks of the machine and
the network", "Review focus" and "The files". They are not repeated here.
The tasks keep 8a's numbering.

**Architecture:** the hub reads `uv.lock` for Windows once `MODULE.bazel.lock`
holds Windows' facts; DuckDB's step's rule takes a Windows branch that runs
the image's CMake and Ninja with `cl` from the toolchain and the static
runtime; the module rule links a DLL against Bazel's `python3.lib`; the
Python tests run as every place runs them, from a copy of what they declare,
the tooling's files incompatible on Windows by one list held to today's.

**Tech stack:** as 8a's, and Bazel's CPython 3.12 for Windows (rules_python
2.5.2's `x86_64-pc-windows-msvc` and `aarch64-pc-windows-msvc`), numpy and
nanobind's Windows wheels from `uv.lock`, DuckDB and duckdb-python from their
submodules, the image's CMake and Ninja, ccache 4.14.3.

**Spec:** as 8a's, and spec §6.5 (DuckDB, once), §6.6 (the module), §6.7 (the
Python tests); the Windows log's §4 (stage 2's findings, each an answer the
step and the module take over).

---

### Task 7: Bazel's Python and the hub on Windows

**Files:**

- Modify: `MODULE.bazel.lock` (Windows' facts, from the runs' artifacts),
  `engine/bazel/platforms.bzl` (`SQ_PLATFORMS` and `sq_on_our_platforms` take
  the two Windows settings), `engine/bazel/python/BUILD.bazel` and
  `engine/bazel/python/package.bzl` (the interpreter, Python's headers and
  `python3.lib` on Windows; 3.13 and 3.14 not Windows', ruling 10),
  `engine/bazel/tests/python_versions_test.py` (Windows: 3.12 alone)
- Test: `//engine/bazel/python:lock_test` (nanobind's and numpy's versions
  equal to `uv.lock`'s) and `//engine/bazel/tests:python_versions_test` on
  the runners; the Mac's by-change tier

**Interfaces:**

- Consumes: 8a's `SQ_WINDOWS`, `bazel.yml`'s `lock` input.
- Produces: `@sqlearn_pypi` resolving on Windows;
  `//engine/bazel/python:headers` and a new
  `//engine/bazel/python:stable_abi_library` (Windows' `python3.lib`, `[]`
  elsewhere, where a module leaves CPython's symbols to the interpreter) for
  task 9.

- [x] **Step 1 [GitHub]: whether the lock needs Windows' facts.** Both
  Windows places with `-f patterns=//engine/bazel/python:all`. If
  `--lockfile_mode=error` accepts the committed lock there (an extension
  that keeps no facts by platform), there is nothing to add: go to step 2.
  If it refuses, dispatch both again with `-f lock=true`: each run updates
  the lock and uploads `lock-windows-<arch>` before its build, and is then
  expected to fail (the branches of step 3 are not written yet); the upload
  is what the step needs. Download both, merge them into
  `MODULE.bazel.lock` (the second place's facts added to the first's), read
  the diff: Windows' facts alone (ruling 14). A diff that touches macOS's or
  Linux's facts is read before anything is committed.
- [x] **Step 2: Write the failing test**: `python_versions_test`'s Windows
  case (3.12's twin compatible, `_py313` and `_py314` not); on the Mac it
  reads the declared compatibilities and fails (no Windows rule yet).
- [x] **Step 3: Write** the Windows branches.
- [x] **Step 4: Run** the Mac test → passes; the Mac's by-change tier → as
  before, `MODULE.bazel.lock` read with `--lockfile_mode=error`.
- [x] **Step 5 [GitHub]**: both Windows places with `-f
  patterns=//engine/bazel/python/... //engine/bazel/tests:python_versions_test`
  → green, `lock_test` among them, with `--lockfile_mode=error` (no fetch
  outside the lock). Linux both places by change → green (`SQ_PLATFORMS`
  moved).
- [x] **Step 6: Commit**: `build: Bazel's Python and the hub on Windows
  (#106)` (the lock in the same commit).

### Task 8: DuckDB's step under MSVC

**Files:**

- Modify: `engine/bazel/toolchain/repos.bzl` (`@sq_build_tools` on Windows:
  CMake and Ninja from the Visual Studio `vswhere` finds,
  `Common7/IDE/CommonExtensions/Microsoft/CMake/{CMake/bin/cmake.exe,Ninja/ninja.exe}`;
  ccache from the `PATH`, refused with a `Fix:` line naming `just runner tools`
  unless `ccache --version` says 4.14.3; `CORES` from `NUMBER_OF_PROCESSORS`;
  the stores under `%USERPROFILE%/.cache/sqlearn`),
  `engine/bazel/duckdb/step.bzl` (the action's environment on Windows:
  `@sq_msvc`'s `MSVC_ENV`; the outputs' names, `.lib` for `.a`; no `unittest` on
  Windows), `engine/bazel/duckdb/step.sh` (a `MINGW*|MSYS*` branch: ruling 16's
  settings, paths given to CMake with `/`), `engine/bazel/duckdb/CMakeLists.txt`
  (the step's own project: the static runtime,
  `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT` empty for DuckDB's targets, the
  deprecation define on the bindings alone, each under `if(MSVC)`; the CMake
  build of `engine/` is not touched), `engine/bazel/duckdb/BUILD.bazel` (the
  step and its libraries compatible on Windows through
  `sq_with_the_step(..., on_windows = True)`; `step_paths_test` and
  `describe_test`'s Linux-and-macOS readers not Windows', listed),
  `engine/bazel/duckdb/step_flags_test.py` (Windows' expected flags: DuckDB's
  own, `/MT`, no flag of ours), `engine/bazel/duckdb/step_cores_test.sh` (the
  Windows count), `engine/bazel/skipped_on_windows.txt`,
  `docs/architecture/stores.md` (DuckDB's ccache on the Windows runner, its size
  measured)
- Test: `//engine/bazel/duckdb:step_flags_test`, `:step_cores_test`,
  `:step_key_test` on the runners; `toolchain_failures_test` on the Mac

**Interfaces:**

- Consumes: `@sq_msvc//:defs.bzl` (`MSVC_ENV`), task 7's Python headers and
  packages.
- Produces: `//engine/bazel/duckdb:step` and its libraries
  (`:duckdb_static`, the extensions', duckdb-python's objects) on Windows,
  for task 9.

- [x] **Step 1: Write the failing tests**: in `toolchain_failures_test.py`,
  `@sq_build_tools`' Windows refusals (no Visual Studio, a ccache of another
  version) each end with `Fix:`; `step_flags_test`'s Windows expectations
  (written from today's `build/cpython-312/compile_commands.json` of run
  46355408635's logs where they name a compile line, else from
  `CMakeLists.txt`'s settings).
- [x] **Step 2: Run** the Mac test → fails.
- [x] **Step 3: Write** the Windows branches.
- [x] **Step 4: Run** the Mac tests and the Mac's by-change tier → pass;
  DuckDB's step on the Mac not rerun (its action key unchanged: the BEP shows
  no `SqDuckdbStep` executed).
- [x] **Step 5 [GitHub]**: both Windows places with `-f
  patterns=//engine/bazel/duckdb/...` → the step builds cold, its tests pass.
  Write the minutes (CMake's took 26 to 31 cold), the ccache statistics, the
  longest path under the step's build folder (Review focus 5; past 240
  characters, the folder's place is changed before it fails), the entry's
  size and the cache's usage (ruling 13). Then the same again, warm: the
  step's ccache hits (CMake's warm run had 1,154 of 1,156), its minutes. A
  step that a second run with nothing changed reruns is read before going
  on (its action key holds a path or a count of this runner: part 4's
  lesson).
- [x] **Step 6 [GitHub]**: Linux both places by change → green, DuckDB's
  step there not rerun (its action key unchanged).
- [x] **Step 7: Commit**: `build: DuckDB's step under MSVC (#106)`.

### Task 9: The extension, the bindings and the module on Windows

**Files:**

- Modify: `engine/bazel/module.bzl` (`sq_module` on Windows: `out`
  `_duckdb.pyd`, a DLL linked with `/DLL`, `/MAP:<map>`, `python3.lib` from task
  7, the static runtime; `sq_site` puts it at the site's top as on the other
  places), `engine/module/BUILD.bazel` (the `out` by place; `module_shape_test`
  and `module_map_test` not Windows', ruling 17), `engine/extension/BUILD.bazel`
  (on Windows no `gram_function.cpp` or `linalg_functions.cpp` and neither
  `SQ_GRAM` nor `SQ_LINALG`, as `engine/extension/CMakeLists.txt` lines 14 to 30
  build it; `sql`'s targets and the describe test not Windows', ruling 10),
  `engine/src/bindings/BUILD.bazel` (the deprecation define on MSVC alone, from
  `flags.bzl`'s Windows branch), `engine/bazel/flags.bzl`
  (`SQ_BINDINGS_DEFINES`, the one MSVC define, `[]` elsewhere),
  `engine/wheel/BUILD.bazel` (not Windows', stage 3),
  `engine/bazel/skipped_on_windows.txt`, `.github/workflows/bazel.yml` (on
  Windows the run uploads `_duckdb.pyd`'s map, as Linux's wheel step does, under
  `wheel-<place>-<run>`), `engine/module/module_imports_test.py` and its target
  `//engine/module:module_imports_test` (part 2's import test, made compatible
  on Windows: the module's name by place, `_duckdb.pyd`; its checks of the
  functions `SQ_GRAM` and `SQ_LINALG` register made by place, absent on Windows;
  nothing new created)
- Test: the extension's and the bindings' `_args_test` on Windows;
  `//engine/module:module_imports_test` on every place; the Mac's and
  Linux's runs unchanged

**Interfaces:**

- Consumes: task 8's step libraries, task 7's `stable_abi_library`.
- Produces: `//engine/module:_duckdb` (`_duckdb.pyd` on Windows) and
  `//engine/module:site`, which every Python test declares.

- [x] **Step 1: Write the failing test**: `module_imports_test`'s Windows
  case (the module's name and the functions it must and must not have by
  place); on the Mac it passes unchanged, its Windows half seen failing in
  step 2.
- [x] **Step 2 [GitHub]**: both Windows places with `patterns` set to
  `//engine/module/...`, `//engine/extension/...` and
  `//engine/src/bindings/...` → the analysis round fails on the module's
  place selects (no Windows branch).
- [x] **Step 3: Write** the Windows branches. The bindings' and the
  extension's `_args_test` hold their lines to `flags.bzl`'s MSVC branch and
  the one define.
- [x] **Step 4: Run** the Mac's by-change tier → as before (the module's
  bytes on macOS unchanged: its digest read before and after).
- [x] **Step 5 [GitHub]**: both Windows places with the same patterns →
  the module links, imports, and answers; write the module's size and the
  map's. Linux both places by change → green.
- [x] **Step 6: Break on purpose [GitHub]**: a scratch commit (`test: break
  DuckDB's step on purpose (#106)`) giving the step one flag of ours
  (`/W4`, from `flags.bzl`, on DuckDB's compiles) → `step_flags_test` fails
  on both Windows places, naming it; reverted, checked exact, the next run
  green.
- [x] **Step 7: Commit**: `build: the module _duckdb.pyd under Bazel (#106)`.

### Task 10: The Python tests on Windows, and the second stage

**Files:**

- Modify: `engine/bazel/pytest.bzl` (`skips_on` takes `"windows"`;
  `SQ_WINDOWS_SKIPPED`, the files and folders of ruling 18, whose targets
  are incompatible on Windows through `SQ_NOT_ON_WINDOWS`; `sq_by_place`'s
  Windows values for the system's skips), the `BUILD.bazel` files of
  `tests/` (a `skips_on["windows"]` entry for each test today's tree skips
  on `win32` inside a file that runs, each with its reason: the `win32`
  skips of `tests/engine/test_gram_memory.py` and `test_linalg_memory.py`
  (no gram or linalg there), the three "POSIX signals" cases of
  `test_crash_report.py`, and `test_build.py`'s; the rest read from run
  46355408635's log and today's tree with `grep -n win32 tests`),
  `SQ_WINDOWS_NOT_BUILT` beside `SQ_WINDOWS_SKIPPED` (ruling 18's second
  list: the files whose subject ruling 10 does not build on Windows, each
  with its reason),
  `engine/bazel/tests/pytest/skips_on_test.bzl` (the Windows system),
  `engine/bazel/full.sh` (the module's and the Python tests' patterns in
  Windows' `dev` and `release` rows), `engine/bazel/skipped_on_windows.txt`,
  `.github/workflows/bazel.yml` (Windows' default patterns widened from
  `CXX_WINDOWS` to `//...`, ruling 19, the skip check with them; the
  `today` job on Windows, task 6's form, now also runs today's Python tests,
  `just runner bazel today` as on Linux),
  `engine/bazel/tests/full_rows_test.py` (Windows' `dev` and `release` rows
  hold the Python tests' patterns),
  `docs/architecture/testing.md`
- Create: `engine/bazel/tests/windows_skipped_test.py` (`SQ_WINDOWS_SKIPPED`,
  read from a file `pytest.bzl` writes, equals `tests/conftest.py`'s
  `WINDOWS_SKIPPED`, read by `ast`, both ways)
- Test: every `//tests/...` target compatible on Windows, on the runners;
  `windows_skipped_test`, `skips_on_test` and `full_rows_test` on the Mac

**Interfaces:**

- Consumes: task 9's site; 8a's skip check.
- Produces: the second stage's targets; Windows' full rows complete.

- [x] **Step 1: Write the failing tests**: `windows_skipped_test` (a
  stand-in list missing one folder fails it, and so does one that holds a
  file of `SQ_WINDOWS_NOT_BUILT`, by its cases file);
  `skips_on_test`'s Windows cases (a reason missing, a name repeated under
  `windows` and in `allowed_skips`, each refused with `Fix:`).
- [x] **Step 2: Run** them on the Mac → fail.
- [x] **Step 3: Write** the list, the system, the rows, the `today` job's
  Windows steps.
- [x] **Step 4: Run** the Mac tests and the Mac's by-change tier → pass, as
  many as before plus the new.
- [x] **Step 5 [GitHub]**: both Windows places by change, default patterns,
  with `-f today=true` → Bazel's run green; today's job gives today's counts
  on today's tree (its pass, fail and skip counts; a failure there is
  written in "Part 8b, as built", not fixed: the CMake build is not
  changed). Each Python test file's counts under Bazel beside today's job's
  and run 46355408635's (50 passed, 816 skipped that day, by file from its
  log), the differences named: a test today runs and Bazel does not is the
  stage not met, unless a line says why it is gone.
- [x] **Step 6: The two ported tests, seen.** `test_steady_memory` (the
  working set through `GetProcessMemoryInfo`, measured from round 6 on
  Windows) and `test_extension`'s user extension compiled with `cl` and
  `/wd4141` (the Windows log's §4.4 and §4.5) passed in step 5, read in the
  test log: `cl` found in the test's environment from `@sq_msvc`'s
  `MSVC_ENV`, never from a runner's `PATH` alone. If either needs a tool the
  test does not declare, it is declared, not taken from the runner.
- [x] **Step 7 [GitHub]**: both Windows places with `tier=full` → the three
  rows green, the skip check exact on each.
- [x] **Step 8: Break on purpose [GitHub]**: a scratch commit (`test: break a
  Windows test on purpose (#106)`) making the working-set probe's Windows
  branch return a growing number → `test_steady_memory` fails on both Windows
  places alone; reverted, checked exact, the next run green.
- [x] **Step 9: Commit**: `ci: the Python tests on Windows under Bazel
  (#106)`.

If stage 2 is not green on both places in both tiers, and nothing in this
plan's reach makes it so, the part stops (8a's stop rule): task 11's steps 1
and 6 are written with the stop, the branch is not merged, and he is asked.

### Task 11: The pass mark, the measurements, and the pages

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 8a, as built" completed,
  "Part 8b, as built" with its run table, the tick of row 8, "Part 8's pass
  mark, line by line", "Measured", "Waiting on Tomas", what part 7 inherits
  under "What each later part must settle"), `docs/specs/bazel.md` (§6.1's
  Windows sentence, §6.2's MSVC toolchain, as part 5's and 6's built pieces
  were written in; §8's row 8 is not edited),
  `docs/specs/bazel-inventory.md` only for a fact found wrong,
  `docs/questions/windows-what-works-and-what-fails.md` (a section "Under
  Bazel", each problem met with its run, as §3 and §4 are written),
  `docs/plans/2026-11-30-windows.md` (its status line: stages 1 and 2 under
  Bazel, its CMake steps for stages 3 and 4 to be redone on Bazel when #89
  resumes), `docs/architecture/testing.md`, `docs/architecture/stores.md`
  (sizes measured), `HANDOFF.md` (by the main session)

- [x] **Step 1: The mark, line by line.** For each stage (ruling 1): the
  runs where it was green on each place, by change and in full; the twins'
  list of task 6 and the counts of task 10, each difference with its
  reason. A test of a stage with no twin and no reason is the mark missed:
  stop (the stop rule).
- [x] **Step 2: The final runs [GitHub]**: on the branch's last code commit,
  both Windows places by change and with `tier=full`, both Linux places by
  change; dispatched again if the code moved after them. Write each run's
  id, minutes, the entry's size and the cache's usage.
- [x] **Step 3: The Mac**: `bash engine/bazel/full.sh --place macos` on that
  commit → passes; write its time and load. `just check local all`, `just
  test local python`, `just test local engine`, and `tools/bin/bazel test
  --test_tag_filters=-full //...` → pass. Name each in the report.
- [x] **Step 4: Each "Part 8" item, settled.** The index plan's items, each
  with the task and the commit that settled it: where Bazel comes from on
  Windows (task 2, ruling 2); DuckDB's step under MSVC (task 8); one helper
  for the toolchains' tool loop (task 1); every `sq_pytest` target with a
  Windows branch (tasks 7 and 10); the launcher and the guard on Windows
  (task 2's shell, task 3's guard, ruling 6); Windows' full rows (task 6,
  ruling 12); Windows' checks (task 5, ruling 9). **The five Windows
  sources' tidy units are a departure, written so**: the index plan's "Part
  8, from part 6" item asks that they "get their tidy units there", and
  this part does not build them; a clang-tidy of the image's Visual Studio
  was not tried (ruling 3's logic would accept one), and whether to try it
  is his, under "Waiting on Tomas".
- [x] **Step 5: Write the pages**: "Part 8b, as built" with each departure
  from the plans and its reason; "Measured" (each Windows run's minutes cold
  and warm, the step's ccache, the entry's size, the longest path, the
  module's size, the targets' and tests' counts on Windows); under "Waiting
  on Tomas" every ruling of 8a's list (one line each, his to overrule),
  ruling 9 marked as a departure from "Part 8, from part 6", the merged
  branches' cache entries deleted under ruling 13 (each key, or "none"),
  and
  every finding; under "What each later part must settle" what this part
  leaves to part 7 (the old Windows path deleted with CMake: `run.yml`'s
  Windows places, `just runner msvc` kept or moved, `tests/conftest.py`'s
  `WINDOWS_SKIPPED` and `windows_skipped_test` with it) and to #89's stages 3
  and 4 (the Windows wheel and its checks, `just crash-report` on Bazel's
  map, clang-tidy for the five sources, the checks on Windows).
- [x] **Step 6: Commit**: `docs: part 8 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch (in slices if
it is large, as part 6's three); its findings fixed and re-reviewed; `just
verify local` (his word of 2026-12-04 covers it, about 17 minutes); the merge
into `main` once the review is clean and the mark met; both plans, 8a and 8b,
archived in the work's last commit (`git mv` to `docs/plans/archived/`, the
index plan's links fixed, its row 8 ticked with its state); `HANDOFF.md`
updated in the same commit (part 8 to "Just finished", part 7's plan "Next
up"); a comment on #89 and on #106 with the runs and what stays paused; the
branch's GitHub caches left to `clean.yml`.

If either stage cannot pass on both places, and nothing found explains it,
part 8's pass mark is missed: the branch is not merged; what was found goes
under "Waiting on Tomas" in the index plan and in `HANDOFF.md`, with the ways
on, and he is asked before part 7's plan is written, since part 7 deletes the
CMake build Windows uses today.
