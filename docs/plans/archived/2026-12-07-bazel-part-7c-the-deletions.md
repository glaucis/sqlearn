---
type: task
tags: [bazel, cmake, deletions, migration, testing, build-system, cleanup]
summary: "Implementation plan for part 7c of the Bazel migration: tasks 14-18 give every inventory property a Bazel home or retire it, then delete the selection's modules, CMake-era tests, the CMake build of our code, and the old Windows path and stores."
related: [docs/plans/archived/2026-12-07-bazel-part-7a-the-commands-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md, docs/architecture/stores.md, engine/tests/tysan/BUILD.bazel, engine/bazel/skipped_on_linux.txt, engine/bazel/skipped_on_windows.txt, engine/bazel/skipped_on_macos.txt, validation/_layering.py, validation/_coverage.py]
mdindex: [type=0ebb42, tags=e54cb0, summary=f4b361, related=49d5a9, qmd=4eb100]
qmd: {metadata: {type: task, tags: [bazel, cmake, deletions, migration, testing, build-system, cleanup], archived: true}}
---
# The move to Bazel, part 7c: the deletions

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** what Bazel replaced goes (spec §7): every property the inventory's
§5 lists is first given its Bazel home or retired with its reason; then the
selection's modules and their tests, the tests of fate R, the CMake build of
our code and the old Windows path are deleted, each after its replacement's
proof is run on the commit before it; at the end the pass mark's first line
holds, a test holding it.

**Depends on [part 7a](2026-12-07-bazel-part-7a-the-commands-on-bazel.md)
and [part 7b](2026-12-07-bazel-part-7b-the-workflows-on-bazel.md)**, done
first on the same branch `bazel-part-7`. 7a's shared sections hold here as
written (the order of deletions and the skip lists in "Global constraints";
rulings 1, 22, 23 and 26 among "Settled before this plan"). The tasks keep
7a's numbering.

**Why this order keeps every commit green.** Since task 1 the Python tests run
under Bazel alone, which never ran the files of fate D and R (`not_ported`),
and since task 6 no command calls the selection's modules (7b removed the old
workflows' callers in task 13): so they go first (task 15), touching nothing
that runs. The tests of fate E change with the modules they test (task 16).
The CMake build goes last of the code (task 17), once nothing that runs reads
it: the Bazel tests that name CMake files are rewritten in the same task,
before the `git rm`.

**Architecture:** no new machinery. `validation/_groups.py` is split before
it goes: the manifest's reader moves into `_layering.py` (which reads Bazel's
manifest of the groups), `other_platform` into `_coverage.py`; `_hygiene.py`
takes `_listed` and `_root` from `_checks.py`.

**Spec:** spec §7 (what is deleted, changed and kept); the inventory's §3
(each module's fate), §4 (each test file's), §5 (the properties), §6 (the
stores); the index plan's "Properties retired" and every "Part 7" item that
names a deletion.

## Review focus (7c's own, beside 7a's)

1. **A property lost with its file**: a test case of a deleted file whose
   subject still exists and whose property has neither a Bazel label nor a
   retired line. Task 14's table, checked against each deleted file's case
   list (`grep -n '^def test_'`) in tasks 15 to 17.
2. **A deleted path still named**: a comment, a doc, a `Fix:` line, a
   `data =` attribute or a `.gitignore` line naming a deleted file, which no
   link check sees in code. Tasks 15's and 17's greps.
3. **The step's project broken by a moved include**: `pins.cmake`,
   `ccache.cmake` or `tools.cmake` moved or edited so DuckDB's step reruns
   cold, or the pins' reader (`SQ_PIN_READER`) read from a path that is gone.
   Task 17's step: DuckDB's step not rerun by the deletion (its action from
   the cache).

---

### Task 14: Every property of the inventory's §5, its home or its retirement

**Files:**

- Create: `engine/tests/tysan/expect_gap_test.sh` and its targets in
  `engine/tests/tysan/BUILD.bazel` (part 5b's item: `expect_gap.sh`'s two
  untested branches, before `test_sanitizers.py` goes)
- Modify: `docs/plans/2026-12-03-bazel.md` (a section "Inventory §5, line by
  line": one row a property, its Bazel labels or "retired" with the line
  under "Properties retired"), any Bazel test the table finds missing,
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (the new
  targets' lines: TypeSanitizer is macOS's)
- Test: `//engine/tests/tysan:expect_gap_closed_test`,
  `:expect_gap_without_report_test`

- [x] **Step 1: The two branches' failing tests**: `expect_gap.sh` run on a
  stand-in program that passes (the gap closed) must fail with "delete the
  hook" in its output; on one that fails without TypeSanitizer's report must
  fail; each wrapped as a test that passes when `expect_gap.sh` fails so (as
  `expect_finding.sh`'s canaries are). Run → the targets do not exist; write
  them; run → pass; break `expect_gap.sh`'s closed-gap branch (exit 0) → the
  first fails; undo.
- [x] **Step 2: The table.** For each of the inventory's §5's 40 rows, its
  home: the rows parts 3 and 5 settled (the index plan's lists) as written
  there; the rest as below, each label confirmed by `tools/bin/bazel query
  <label>` and each family by a query (`attr(name, "no_fast_math_",
  tests(//engine/...))`), never by memory:
  - fast math, FMA contraction, the strict warnings, the release hardening
    and its flavours, one optimisation level and `assert`, function sections
    on Linux, link options only on linking targets, no module scanning: the
    flags tests of `//engine/bazel/tests` and the toolchain probes'
    allow-lists (`//engine/bazel/toolchain/probe:*_args_test`), each family
    named;
  - the wheel holds nothing of the test builds: `//engine/bazel/tests:
    copies_test`'s family (each group's `:<g>_module` copy);
  - the locked Clang where it should: the toolchains' identity and
    `installed_tests`, `test_tools_by_path`'s kept cases;
  - a label and a 300 s timeout on every test: **retired** (CTest's
    labels; every Bazel test has a size, and `tier_test` holds which are
    `full`);
  - a build with no test fails: `pytest_main_test` (part 3), and 7a's
    `_bazel.NoTests` case;
  - must-not-compile for the right reason: part 1's cases and their controls
    (`compile_outcome_test`); their rerun on a header change **retired**
    (Bazel's action key holds every declared header);
  - clang-tidy's three cases: `//engine/tests/must_not_pass_tidy:*`;
  - every header alone, the bindings' too: each `:<g>_headers_twice_test`;
  - analysis reads our sources alone, none skipped: `//:checks_cover_test`
    and `engine/bazel/tidy.bzl`'s aspect's tests;
  - layering on the real engine, every source directory a group:
    `//engine:layering_test`, `:layering_entry_test`;
  - the licences, the wheel, the manylinux trial, the pins, the module is
    sqlearn's DuckDB, the SQL target: the labels parts 2 to 5 gave
    (`//tests/validation:test__licences`, `//engine/wheel:*`,
    `//tests/validation:test__manylinux`, `//engine/bazel/tests:pins_test`,
    `//engine/module:*`, `//tests/engine:test_extension`,
    `//engine/extension:sql_*`);
  - no check runs a benchmark: `test__command`'s case (task 6),
    `test__remote`'s, `test__bench`'s `due`, `test_actions`' "nothing else
    starts by itself" (task 10);
  - a proof changes no committed file: `test_justfile`'s by-hand case (task
    4);
  - the hook: `//tests/githooks:*` and `test_tools_by_path`'s hook cases;
  - the tools proved once a command: `test_tools_by_path`'s case; "a pass
    with other tools is not recorded" and "a moved tool reruns every group"
    **retired** for the toolchains' identity (`identity.bzl`, part 1's
    finding 2's `installed_tests`);
  - a relink of the same objects is the same bytes: **retired** (the
    selection's own rule; Bazel's action cache serves an unchanged link, and
    the repeatable-build tests of part 1, `long_link`, hold the bytes);
  - a failing piece hides no other: `test__command`'s case and task 1's
    planted faults;
  - workflows pinned, one-line steps, the release checks:
    `test_workflows`'s cases;
  - the stubs and the public API: `//tests/engine:test_bindings`
    (`check_stubs`), `//tests/engine:test_package`.
  A row with no home and a live subject is a test to write in this task
  before the table is done. Each "retired" gets its line under "Properties
  retired" with which and why.
- [x] **Step 3: Run** `tools/bin/bazel query` over every label of the table
  (one command, the labels from the table's text) → each found.
- [x] **Step 4: Run [GitHub]**: both Linux and both Windows places by change
  → green, the skip lists exact.
- [x] **Step 5: Commit**: `test: every property of the inventory, its home
  under Bazel (#106)`.

### Task 15: The selection's modules and their tests (fate D)

**Files:**

- Modify: `validation/_layering.py` (`Group`, `read`, `closure`,
  `Unreadable` from `_groups`; the CMake build's path, `load`, out),
  `validation/_coverage.py` (`other_platform` from `_groups`; CMake's path
  out, Bazel's `--programs` kept), `validation/_mutate.py`,
  `validation/_fuzz.py` (CMake's paths out; Bazel's `--run`, `--program`
  kept), `validation/_hygiene.py` (`_listed`, `_root` from `_checks`),
  `engine/bazel/layering.bzl`, `engine/bazel/coverage.bzl`,
  `engine/bazel/check_main.py`, and the `.bzl` and `.sh` files citing
  `just/slow.just` (`engine/bazel/fuzz.sh`, `group.bzl`, `leaks.bzl`,
  `leaks_test.sh`, `engine/bazel/tests/canaries_test.bzl`: their comments),
  `tests/conftest.py` (cut to the suite's setup: the scratch CMake engine
  out), `tests/validation/conftest.py` (deleted; `scratch` moved into the
  files that use it, `test___main__.py`, `test__bench.py`,
  `test__profile.py`, or a `tests/validation/_scratch.py` they import;
  `tests/validation/BUILD.bazel`'s `data` lines that declare `conftest.py`
  changed with it), the `not_ported` entries of `tests/*/BUILD.bazel` for the
  deleted files (gone with them), `tests/checks/test_justfile.py`
  (`test_tasks.py`'s doctor and setup's submodules cases moved in),
  `tests/validation/test__fuzz.py` (`test_the_fuzz_recipe_passes_max_len_
  and_checks_the_cap` out with `_fuzz-run`: `fuzz_sh_test` holds it),
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (the lines
  of deleted targets, if any)
- Delete: `validation/_checks.py`, `_ctest.py`, `_groups.py`, `_record.py`,
  `_pytest_sets.py`, `_memory.py`, `_sweep.py`, `_tree.py`, `_tidy.py`,
  `_audit.py`, `_tests_report.py`, `validation/tests.json`;
  `tests/validation/test__checks.py`, `test__ctest.py`, `test__groups.py`,
  `test__record.py`, `test__pytest_sets.py`, `test__memory.py`,
  `test__sweep.py`, `test__tree.py`, `test__tidy.py`, `test__audit.py`,
  `test__tests_report.py`; `tests/checks/test_engine_groups.py`,
  `test_tasks.py`; `tests/engine/test_groups_manifest.py`; `just/slow.just`
  (its four recipes, which 7a's rows replaced); `pyproject.toml`'s lines
  that name `_tests_report`
- Test: `//tests/validation:test__layering`, `:test__coverage`,
  `:test__mutate`, `:test__fuzz`, `:test__hygiene`, `//engine:layering_test`,
  `//engine:coverage_test`, `//tests/checks:test_justfile`

- [x] **Step 1: The replacements' proof, on the commit before**: `just
  check local all`, `just test local python engine sql`, `just validate
  local gram linalg`; then the two greps below, each one line in the shell →
  nothing a command runs names them (each comment listed, rewritten in this
  task):

  ```sh
  git grep -nwE '_checks|_ctest|_groups|_record|_pytest_sets|_memory|_sweep|_tree|_tidy|_audit|_tests_report|_build_cache|_runner' -- just justfile .github .githooks engine validation tests
  git grep -nE 'slow\.just|run\.yml|verify\.yml|wheels\.yml|cache-restore|cache-save' -- just justfile .github .githooks engine validation tests
  ```

- [x] **Step 2: Move** the kept pieces (`_layering`, `_coverage`, `_hygiene`)
  first; run `//tests/validation:test__layering`, `:test__coverage`,
  `:test__hygiene`, `//engine:layering_test`, `//engine:coverage_test` (the
  last `full`: `--test_tag_filters=` and `--config=llvm --config=coverage`,
  as its row) → pass.
- [x] **Step 3: Delete** the files; before each test file goes, its cases
  (`grep -n '^def test_'`) read against task 14's table: a case with a live
  subject and no row is a fault of task 14, fixed there first.
- [x] **Step 4: Run** `tools/bin/bazel test --test_tag_filters=-full //...`
  → pass; `just check local all` → pass; `//:checks_cover_test` → pass (no
  file left out unnamed); the two greps of step 1 → only history.
- [x] **Step 5: Run [GitHub]**: both Linux and both Windows places by change
  → green, the skip lists exact.
- [x] **Step 6: Commit**: `refactor: the selection's own modules go (#106)`.

### Task 16: The tests of fate R and the edits of fate E

**Files:**

- Delete: `tests/engine/test_presets.py`, `test_pins.py`, `test_sqllogic.py`,
  `test_build.py`, `test_coverage.py`, `test_sanitizers.py`, `test_tidy.py`,
  `tests/checks/test_pins_check.py` (each property in task 14's table: the
  flags tests, `pins_test`, the SQL targets, part 3's wheel table, part 5's
  homes, part 6's tidy homes, `pins_test`'s two submodules' read); their
  `not_ported` entries
- Modify: `tests/checks/test_tools_by_path.py` (the cases on CMake's
  toolchain files and build folders out, with
  `test_no_build_folder_here_names_homebrews_tools`' deselection: its
  subject is gone), `tests/validation/test__layering.py` (the real engine's
  CMake case out, its deselection with it: `//engine:layering_test` holds
  it), `tests/validation/test__crash_report.py` (the real crash's
  deselection lifted: `owner_of_object` reads Bazel's object paths, the map
  placed at `build/module/_duckdb.map` in its copy, ruling 22), `validation/
  _crash_report.py` (`owner_of_object` on Bazel's paths:
  `bazel-out/<cfg>/bin/engine/src/<g>/_objs/<target>/<file>.o`, mapped to its
  group as `_coverage.equivalences` maps a source), `tests/validation/
  BUILD.bazel`, `tests/checks/BUILD.bazel`, `tests/engine/BUILD.bazel` (the
  `deselect` entries and `not_ported` lines that named part 7, each gone or
  rewritten), `tests/validation/test__coverage.py`, `test__mutate.py`
  (the CMake paths' cases out), `test__stores.py`, `test__words.py`,
  `test__places.py` (as their modules changed in 7a and 7b),
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (the
  lifted deselection's skip lines, the deleted targets' lines)
- Test: every target of `//tests/...` named above;
  `//tests/validation:test__crash_report` with no deselection

- [x] **Step 1: Write the failing test**: `test__crash_report.py`'s real-crash
  case, its deselection removed from `tests/validation/BUILD.bazel` → run →
  fails on CMake's object paths.
- [x] **Step 2: Write** `owner_of_object` on Bazel's paths and the map's
  placement → run → pass.
- [x] **Step 3: The replacements' proof, on the commit before the
  deletions**: each label of task 14's rows for these files → `tools/bin/
  bazel test <labels>` (the `full` ones with `--test_tag_filters=` and their
  row's config) → pass.
- [x] **Step 4: Delete and edit**; each deleted file's cases read against the
  table first (as task 15's step 3).
- [x] **Step 5: Run** `tools/bin/bazel test --test_tag_filters=-full //...` →
  pass, no deselection left that names part 7 (`git grep -n 'part 7' --
  '*BUILD.bazel' '*.bzl'` → none but history); `just test local python` →
  pass.
- [x] **Step 6: Run [GitHub]**: both Linux and both Windows places by change
  → green, the skip lists exact.
- [x] **Step 7: Commit**: `test: the tests of CMake's build go, their
  properties held by Bazel's (#106)`.

### Task 17: The CMake build of our code

**Files:**

- Delete: `engine/CMakeLists.txt`, `engine/CMakePresets.json`,
  `engine/cmake/` but `pins.cmake`, `ccache.cmake` and `tools.cmake` (that
  is `blas.cmake`, `cpptrace.cmake`, `duckdb_package.cmake`, `groups.cmake`,
  `hardening.cmake`, `headers_alone.cmake`, `sql_tests.cmake`,
  `toolchain-llvm.cmake`, `warnings.cmake`), `engine/bench/CMakeLists.txt`,
  `engine/extension/CMakeLists.txt`, `engine/extension/sqlearn_config.cmake`,
  `engine/fuzz/CMakeLists.txt`, `engine/sqllogic/CMakeLists.txt`,
  `engine/tests/CMakeLists.txt`, `engine/tests/canary/expect_finding.cmake`,
  `engine/tests/tysan/expect_gap.cmake`, `engine/bazel/tests/parity.sh`,
  `just/build.just`'s `_engine-build`, `just/parts.just`'s
  `_headers-alone`, `just/fetch.just`'s `mull` and `mathjax` types with
  their pins (`@sq_mull`, `@sq_mathjax` the one home), `docs/_static/mathjax`'s
  `.gitignore` lines
- Move: `engine/cmake/build_identity.hpp.in` →
  `engine/bazel/build_identity.hpp.in` (ruling 1), its readers
  (`engine/BUILD.bazel`'s `exports_files`, `engine/bazel/identity.bzl`)
- Create: `engine/bazel/tests/cmake_files_test.sh` and its target (ruling 1's
  list: `git ls-files` outside the submodules, of `CMakeLists.txt`, `*.cmake`
  and `CMakePresets.json`, is exactly the four; `external`, reading git's
  listing)
- Modify: `engine/BUILD.bazel` (`cmake_files`, `cmake_definitions`: the
  step's four), `engine/bazel/blas/openblas_records_test.py` (OpenBLAS's
  arguments held to `step.bzl`'s own list, not `blas.cmake`'s),
  `engine/bazel/tests/mull_pins_test.sh` and `mathjax_pins_test.sh` (read
  `mull.bzl` and `mathjax.bzl` alone, or deleted with nothing left to hold
  equal: the agent's call, written), `engine/bazel/duckdb/describe_test.sh`
  (DuckDB's tag read from `pins.cmake`'s `SQ_DUCKDB_TAG` through
  `SQ_PIN_READER`, not the literal `v2.0.1`: part 2's item),
  `tests/checks/test_tools_by_path.py` and `tests/docs/test_commands.py`
  (the step's four CMake files), every comment the grep below finds
  (ruling 23), `pyproject.toml` (`[tool.ruff]`'s and typos' excludes naming
  deleted folders), `engine/bazel/skipped_on_linux.txt`,
  `skipped_on_windows.txt`, `skipped_on_macos.txt` (`cmake_files_test`'s
  lines, if it is not built somewhere; the deleted pins tests' lines)
- Test: `//engine/bazel/tests:cmake_files_test`,
  `//engine/bazel/blas:openblas_records_test`,
  `//engine/extension:describe_test`, `//engine/bazel/tests:pins_test`,
  `//engine/bazel/tests:mull_pins_test`, `:mathjax_pins_test`,
  `//tests/checks:test_tools_by_path`, `//tests/docs:test_commands`,
  `//:checks_cover_test`, `//:docs_test`

- [x] **Step 1: Write the failing test**: `cmake_files_test` → fails, listing
  the files to go.
- [x] **Step 2: The replacements' proof, on the commit before**: `bash
  engine/bazel/full.sh --place macos --cached` → every row passes (the
  rows replaced every preset); `just build local engine package docs` →
  pass.
- [x] **Step 3: Delete, move and rewrite.** Then the grep below, one line in
  the shell → every hit is the step's project, history, or rewritten now (the
  docs' hits are 7d's: listed for task 19, not left unlisted):

  ```sh
  git grep -nE 'CMakeLists|CMakePresets|engine/cmake/(blas|cpptrace|duckdb_package|groups|hardening|headers_alone|sql_tests|toolchain-llvm|warnings)|expect_(finding|gap)\.cmake|sqlearn_config|parity\.sh|engine/build|build/cpython|preset' -- ':!docs/plans/archived' ':!docs/specs/archived' ':!docs/adr/archived' ':!docs/specs/bazel-inventory.md' ':!old_python' ':!docs/questions/archived'
  ```

- [x] **Step 4: Run** `cmake_files_test` → pass; `tools/bin/bazel test
  --test_tag_filters=-full //...` → pass, **DuckDB's step not rerun** (its
  action from the cache in the build events; `engine/cmake/pins.cmake`,
  `ccache.cmake` and `tools.cmake` unchanged); `just check local all` →
  pass, the format checks of the step's CMake files (gersemi, `check_format`
  of `engine/cmake` and `engine/bazel/duckdb`) among them (part 6's item:
  what is left of CMake keeps its format check); both Linux and both Windows
  places by change (**[GitHub]**) → green, the skip lists exact.
- [x] **Step 5: Planted fault**, undone: a stray `engine/cmake/extra.cmake`
  staged → `cmake_files_test` fails naming it.
- [x] **Step 6: Commit**: `build: CMake no longer builds our code (#106)`.

### Task 18: The old Windows path and the Mac's old stores

**Files:**

- Modify: `tests/conftest.py` (`WINDOWS_SKIPPED` out), `engine/bazel/
  pytest.bzl` (`SQ_WINDOWS_SKIPPED` the one list; its comment),
  `engine/bazel/tests/BUILD.bazel` (`windows_skipped_test` out),
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (its lines),
  `validation/_stores.py` (the rows of `build/` but `build/module/`,
  `engine/build/`, `.venvs/`, `sqlearn-passed`, `sqlearn-validation` and the
  checks' records out; the bench records' row; `build/module/`'s row from
  task 3; `stale` removes the retired folders once: `build/cpython-*`,
  `build/coverage-*`, `build/audit-self`, `engine/build/`, `.venvs/`,
  `sqlearn-passed`, `sqlearn-validation`, and the records in
  `sqlearn-checks/` but `bench-*`, `profile-*` and `logs/`),
  `tests/validation/test__stores.py`, `docs/architecture/stores.md` (the
  Mac's and GitHub's tables; the rows of `engine/build/` with
  `sqllogic-sanitize/` and `mull/`, part 5b's item; ccache's shared row kept
  only if something of ours still uses it, else out), `.gitignore`
  (`/engine/build/` out)
- Delete: `engine/bazel/tests/windows_skipped_test` and its file
- Test: `//tests/validation:test__stores`, `//engine/bazel/tests:all`

- [x] **Step 1: Write the failing test**: `test__stores.py`: `stale` in a
  scratch checkout with `build/cpython-312/`, `build/module/`,
  `engine/build/dev/`, `.venvs/py313/` and `sqlearn-checks/{bench-gram,docs}`
  removes `build/cpython-312/`, `engine/build/dev/`, `.venvs/py313/` and
  `sqlearn-checks/docs`, keeps `build/module/` and `bench-gram`; every store
  the page lists is listed by `stores()` (the page's test, kept).
- [x] **Step 2: Run** → fail; **Step 3: Write** them; the Windows path out.
- [x] **Step 4: Run** → pass; on this Mac `just dry=yes clean local stale`
  → lists the retired folders; then `just clean local stale` → removes them
  (sizes written into the report); `just stores` → no retired row.
  `bazel.yml` on both Windows places by change (**[GitHub]**) → green with
  `SQ_WINDOWS_SKIPPED` the one list.
- [x] **Step 5: Commit**: `build: the old Windows path and the Mac's old
  stores go (#106)`.

Then the main session writes "Part 7c, as built" (each deleted file's count of
lines and tests, each retired property, each departure) into the index plan,
and starts [7d](2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md) on
the same branch.
