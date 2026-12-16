---
type: task
tags: [bazel, duckdb, build, unity-build, cmake, ccache, cross-platform]
summary: "Archived implementation plan (part 5 of the build-loop) replacing DuckDB's CMake step with Bazel-native cc_library targets built as per-folder unity groups, removing ccache, with a version-bump check, ADR 0093 and timings."
related: [docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/build-loop.md, engine/bazel/duckdb/unity.bzl, engine/bazel/duckdb/BUILD.bazel, engine/bazel/duckdb/tests/BUILD.bazel, engine/bazel/duckdb/tests/unity_test.bzl, engine/bazel/flags.bzl, engine/bazel/third_party/duckdb_python.BUILD, engine/bazel/third_party/duckdb_targets.bzl, engine/module/BUILD.bazel, engine/bazel/licence_facts.py]
mdindex: [type=0ebb42, tags=6b4ba0, summary=521424, related=eb0a5c, qmd=e065a8]
qmd: {metadata: {type: task, tags: [bazel, duckdb, build, unity-build, cmake, ccache, cross-platform], archived: true}}
---

# Part 5: DuckDB built by Bazel, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bazel compiles DuckDB itself, one unity file per folder as DuckDB's
CMake groups them, each its own cache entry, so an edit outside DuckDB rebuilds
nothing of it and the 14 to 30 minute CMake step, ccache and its two stores go.

**Architecture:** today `sq_duckdb_step` (`engine/bazel/duckdb/step.bzl`) runs
DuckDB's CMake as one unsandboxed action under a release or sanitize transition
and hands archives to `cc_import`s. In its place: a small rule writes one
wrapper a group (`ub_<folder>.cpp`, `#include <...>` of each source, the
folder's defines as `#define` lines) and declares the included sources;
`cc_library` targets compile the wrappers with DuckDB's own flags, kept apart
from ours in `engine/bazel/flags.bzl`; the targets keep today's names in
`engine/bazel/duckdb/BUILD.bazel` behind the same release and sanitize
transitions, so the module, the SQL runner and the extension change little. A
Python check compares the targets' source lists with DuckDB's CMake files at
each version bump.

**Tech Stack:** Bazel 9.3.3 (`cc_library`, Starlark rules returning `CcInfo`,
transitions), Apple clang, the locked LLVM and Clang (pixi), MSVC on Windows
arm64; DuckDB `v2.0.1` (`8d78114e90`) inside duckdb-python `de8eed7758`;
nanobind from `@sqlearn_pypi//nanobind`; pytest under uv for the check.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md),
"DuckDB is built by Bazel's own rules, and ccache goes" and "Unity per folder".
**Index:** [the index plan](2026-12-10-build-loop.md), part 5.

## Decided for this part (Tomas, 2026-12-11, "all recommended")

1. **Windows stays as GitHub runs it today**: on Windows arm64 part 5 proves the
   engine and Python tests; the SQL runner under MSVC stays #89's.
2. **The proof that DuckDB is the same** is the index plan's pass mark: the SQL
   tests, the Python tests and the validations; DuckDB's own test suite is not
   run.
3. **ccache leaves the locked tools**, the Windows runner's pin and every store;
   every C++ action rebuilds once on macOS and Linux.

## Global constraints

The index plan's (one task at a time on `build-loop-part-5`, the failing test
first, a fresh reviewer a task, timings on the standing go-ahead with the load
recorded, pushes and GitHub runs only on Tomas's word), and these:

- DuckDB keeps its own flags on each place, as its CMake gives them today
  (spec's list; the compile database
  `bazel-out/darwin_arm64-fastbuild-release/bin/engine/bazel/duckdb/report/compile_commands.json`
  is the reference on macOS); sqlearn's own code keeps none of `-march` (ADR
  0062). DuckDB's flags live in `flags.bzl` as their own `SQ_DUCKDB_*` family,
  through `sq_by_place`/`sq_by_compiler` and the flavour selects;
  `one_home_test` holds them to one copy.
- Unity per folder: the groups are CMake's `add_library_unity` groups (167 at
  the pin); our own C++ stays a compile a file.
- DuckDB compiles once per flavour: release by default, sanitize on macOS; never
  again in the fastbuild or dev configurations that reach it.
- Sources found by pattern under `src/` and each extension, so a new or moved
  file needs no edit; `third_party/` and parquet's `third_party` sources by
  explicit lists (files included as text, like `utf8proc_data.cpp`, are never
  compiled alone).
- No absolute path of a checkout in any DuckDB action's command line or output,
  so the cache is shared by every checkout and worktree.
- The module's registration order and its extensions' static initialisers are
  unchanged (`engine/module/BUILD.bazel:72-83`, `module_map_test`).
- Windows' paths stay under 260 characters: wrappers include with `<...>`, the
  output root stays `C:/sqb` (GitHub) and `D:/sqb` (the VM).
- CMake stays installed: `test_extension` builds an extension with it.

## Review focus

1. **A comment edit in `pins.cmake`, `flags.bzl` or the Python packages
   rebuilds DuckDB**: it must not, beyond what the edit changes byte for byte
   (task 9, `test_an_unrelated_edit_rebuilds_nothing_of_duckdb`).
2. **A second DuckDB under another configuration**: dev, fastbuild or `llvm`
   reaching the libraries without the transition would compile it all again
   (task 4, `duckdb_folder_test`).
3. **A static initialiser or extension lost at link** (an `alwayslink`
   dropped): the module imports but an extension is missing (task 4,
   `test_every_builtin_extension_loads`).
4. **A path over 260 characters on Windows** in a wrapper's includes (task 1,
   `unity_paths_test`; task 6, measured in the VM).
5. **A DuckDB version bump** adding a source, a define or a platform-chosen
   file: the check must name it, not let it compile wrongly (task 7,
   `test_a_planted_difference_is_named`).

---

### Task 1: The unity wrapper rule, proved on one folder

**Files:**
- Create: `engine/bazel/duckdb/unity.bzl`,
  `engine/bazel/duckdb/tests/BUILD.bazel`,
  `engine/bazel/duckdb/tests/unity_test.bzl`
- Modify: `engine/bazel/third_party/duckdb_python.BUILD` (a probe target)

**Interfaces:**
- Produces: `sq_duckdb_unity(name, group, srcs, defines = {}, include_root)`:
  writes `ub_<group>.cpp` with one `#include <path>` a source (paths relative to
  `include_root`, sorted as CMake sorts them) after the `defines` as `#define`
  lines; returns `DefaultInfo(files = [wrapper])` and a `CcInfo` whose
  compilation context carries `srcs` as headers, so Bazel's include check
  accepts them.

- [x] **Step 1: Write the failing tests**: `unity_wrapper_test` (an analysis
  test: for `src/common/types`, the wrapper's lines equal the folder's sources
  in CMake's order, the defines first); `unity_compiles_test` (one `src/`
  folder's wrapper compiles under the release flavour with DuckDB's headers);
  `unity_paths_test` (the longest include path the wrappers write, joined to
  the VM's output root `D:/sqb/<hash>/execroot/_main/external/...`, is under 260
  characters; the measured maximum printed).
- [x] **Step 2: Run them, see them fail** (`tools/bin/bazel test
  //engine/bazel/duckdb/tests:all`): the rule does not exist.
- [x] **Step 3: Implement `sq_duckdb_unity`**. If `CcInfo` headers with a
  `.cpp` extension are refused, say so and propose the alternative before
  going on: every later task rests on this rule.
- [x] **Step 4: Run them, see them pass**; then `just test windows-vm engine`
  with the probe target added to it, the wrapper compiled by MSVC.
- [x] **Step 5: Commit**: `feat: DuckDB's unity groups as a Bazel rule`.

### Task 2: DuckDB's core and third-party libraries

**Files:**
- Create: `engine/bazel/third_party/duckdb_targets.bzl` (the groups and
  libraries, loaded by `duckdb_python.BUILD`)
- Modify: `engine/bazel/third_party/duckdb_python.BUILD`,
  `engine/bazel/flags.bzl` (`SQ_DUCKDB_COPTS`, `SQ_DUCKDB_THIRD_PARTY_COPTS`,
  `SQ_DUCKDB_DEFINES`, by place, compiler and flavour)
- Test: `engine/bazel/duckdb/tests/BUILD.bazel`

**Interfaces:**
- Consumes: `sq_duckdb_unity` (task 1).
- Produces: `@duckdb_python//:duckdb_core` (all of `src/`, one `cc_library`, as
  CMake's `duckdb_static`: GNU ld's single pass needs its cycles in one
  archive), one `cc_library` a third-party library (zstd, fmt, miniz, yyjson,
  fsst, re2, mbedtls, utf8proc, fast_float, hyperloglog, skiplist, tdigest,
  ...), the allocator chosen by place (jemalloc and `DUCKDB_ENABLE_JEMALLOC` on
  Linux only), the per-folder defines (`DUCKDB_SOURCE_ID`, `DUCKDB_VERSION` on
  `function/table/version`; `DUCKDB_EXTENSION_DIRECTORIES` on `main/extension`)
  in the wrappers. `src/main/extension/extension_install_dynamic.cpp` and
  `src/main/http/http_client_httplib.cpp` left out of core for task 3.

- [x] **Step 1: Write the failing tests**: `duckdb_flags_test` (an
  `sq_args_test` a place: the release compile of one `src/` group carries
  exactly the reference's flags: `-O3 -DNDEBUG -std=c++17 -ffunction-sections
  -fdata-sections -fPIC`, `-DDUCKDB -DDUCKDB_BUILD_LIBRARY
  -DDUCKDB_MAIN_LIBRARY`, `-mcpu=apple-m1` on macOS, `-march=armv8-a
  -mtune=generic` on Linux arm64, `-march=x86-64-v3 -mtune=generic` on Linux
  x64, MSVC's `/Gy /Gw /bigobj /utf-8 /O2 /Ob2 /MT`; `-w` on third-party code;
  none of sqlearn's own warnings); `duckdb_groups_test` (the number of `src/`
  groups is 141 and each is a folder with sources, the three split folders
  excepted).
- [x] **Step 2: Run them, see them fail.**
- [x] **Step 3: Implement** the flags in `flags.bzl` and the targets in
  `duckdb_targets.bzl`; the version values are the pins' (`pins.cmake`), read
  through an action whose output is byte-identical after a comment edit.
- [x] **Step 4: Run them, see them pass**; build `@duckdb_python//:duckdb_core`
  on macOS, time it cold, the load recorded.
- [x] **Step 5: Commit**: `feat: DuckDB's core and third-party code built by
  Bazel`.

### Task 3: The extensions, httplib and the loadable-extension objects

**Files:**
- Modify: `engine/bazel/third_party/duckdb_targets.bzl`,
  `engine/bazel/flags.bzl` (`-fvisibility=hidden` and `EXT_VERSION_<NAME>` on
  each extension)
- Test: `engine/bazel/duckdb/tests/BUILD.bazel`

**Interfaces:**
- Produces: `@duckdb_python//:core_functions`, `:parquet` (its `third_party`
  sources: thrift, snappy without `snappy-stubs-internal.cc`, lz4, brotli,
  `parquet_types.cpp`), `:json`, `:icu` (its checked-in data), `:httplib`,
  `:loadable_extensions`.

- [x] **Step 1: Write the failing test**: `extension_flags_test` (each
  extension's compile carries `-fvisibility=hidden` and its `EXT_VERSION_` from
  the pin).
- [x] **Step 2: Run it, see it fail.**
- [x] **Step 3: Implement.**
- [x] **Step 4: Run it, see it pass**; build the six targets on macOS.
- [x] **Step 5: Commit**: `feat: DuckDB's extensions built by Bazel`.

### Task 4: duckdb-python and nanobind; the module on the new libraries

**Files:**
- Modify: `engine/bazel/third_party/duckdb_targets.bzl` (duckdb-python's 41
  sources:
  `-DDUCKDB_STATIC_BUILD -DNB_DOMAIN=duckdb -DPy_LIMITED_API=0x030C0000`;
  nanobind from `@sqlearn_pypi//nanobind`:
  `-DNB_BUILD -DNB_COMPACT_ASSERTIONS -DPy_LIMITED_API=0x030C0000`,
  `-fvisibility=hidden -fno-strict-aliasing -fno-stack-protector`,
  robin_map as a system include), `engine/bazel/duckdb/BUILD.bazel` (`:duckdb`,
  `:core_functions`, `:duckdb_python_objects`, `:httplib`, `:icu`, `:json`,
  `:loadable_extensions`, `:nanobind`, `:parquet` forward the libraries under
  the release or sanitize transition, `alwayslink` where the `cc_import`s had
  it, the same `linkopts`), `engine/module/BUILD.bazel` (only if a label moves),
  `engine/bazel/licence_facts.py`, `engine/bazel/licences.bzl` (the facts from
  the module's aspect, not the step's report)
- Test: `tests/engine/test_package.py`, `engine/bazel/duckdb/tests/BUILD.bazel`

**Interfaces:**
- Consumes: tasks 2 and 3's targets.
- Produces: the same labels the module, the extension and the SQL runner use
  today; `:step`, `:step_msvc` and `sq_step_archive(s)` still present until
  task 8 for what has not moved.

- [x] **Step 1: Write the failing tests**: `duckdb_folder_test` (an analysis
  test: under `--config=dev` and fastbuild, every DuckDB compile action's
  output lies in the release configuration's folder; none in another);
  `test_every_builtin_extension_loads` in `tests/engine/test_package.py`
  (`core_functions`, `parquet`, `json`, `icu` load from the module without
  `INSTALL`, and `SELECT version()` gives the pin's `v2.0.1`).
- [x] **Step 2: Run them, see them fail** (the first on the new forwarding
  targets, the second passing today and kept as the guard: say so).
- [x] **Step 3: Implement**; `module_link_test`, `module_map_test` and
  `licence_facts_test` pass.
- [x] **Step 4: Run** `just build local module`, `just test local python
  engine`, `just validate local gram linalg`.
- [x] **Step 5: Commit**: `feat: the module links the DuckDB Bazel builds`.

### Task 5: The SQL runner and the sanitized DuckDB

**Files:**
- Modify: `engine/bazel/third_party/duckdb_targets.bzl` (`unittest.cpp`,
  `test/sqlite`, `test/helpers` with `DUCKDB_ROOT_DIRECTORY` and
  `DUCKDB_BUILD_DIRECTORY` as fixed relative values),
  `engine/sqllogic/BUILD.bazel`, `engine/bazel/duckdb/BUILD.bazel`
  (`:runner_objects`, `:unittest_sanitized` on the sanitize transition,
  `-fsanitize=address,undefined -fno-sanitize-recover=all` from `SQ_STEP_FLAGS`
  renamed into the `SQ_DUCKDB_*` family)
- Test: `engine/bazel/duckdb/tests/BUILD.bazel`, the SQL tests
  `//engine/extension:sql_*`

- [x] **Step 1: Write the failing test**: `runner_paths_test` (no DuckDB or
  runner action's arguments name the checkout's absolute path or `SQ_CACHE`).
- [x] **Step 2: Run it, see it fail.**
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local sql` and, on macOS, the sanitized SQL
  tests (`just test local sanitize`, the full tier's row run once by hand on
  the standing go-ahead); all pass.
- [x] **Step 5: Commit**: `feat: the SQL runner on Bazel's DuckDB`.

### Task 6: Linux arm64 and Windows arm64

**Files:**
- Modify: `engine/bazel/flags.bzl` (MSVC's branch, the warning switches from
  duckdb-python's `cmake/duckdb_loader.cmake:148-164`,
  `_CRT_SECURE_NO_WARNINGS`), `engine/bazel/third_party/duckdb_targets.bzl`
  (Windows' system libraries, jemalloc on Linux),
  `engine/bazel/duckdb/BUILD.bazel` (`:step_msvc`'s consumers moved)

- [x] **Step 1: Write the failing tests**: `duckdb_flags_test`'s Linux arm64,
  Linux x64 and Windows cases from task 2 now run against the real
  configurations (they fail until the branches exist).
- [x] **Step 2: Run them, see them fail.**
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test linux-vm engine python sql`, then `just test
  windows-vm engine python` (no SQL on Windows, decision 1); record cold times
  and the longest Windows include path measured.
- [x] **Step 5: Commit**: `feat: DuckDB's Bazel build on Linux and Windows`.

### Task 7: The version-bump check

**Files:**
- Create: `validation/_duckdb_lists.py`,
  `tests/validation/test__duckdb_lists.py` (fixtures of a CMake tree with one
  difference planted), a cached test target in
  `engine/bazel/duckdb/tests/BUILD.bazel`

**Interfaces:**
- Produces:
  `differences(duckdb_root: Path, targets: Mapping[str, Sequence[str]]) -> list[str]`,
  one line a difference ("src/x/y.cpp in CMake's group src/x, in no target");
  the files read: DuckDB's `CMakeLists.txt` (`add_library_unity`, the versions,
  jemalloc), every `src/**/CMakeLists.txt`, `extension/extension_config.cmake`,
  each extension's and `third_party/`'s CMakeLists, `test/CMakeLists.txt`,
  `scripts/architecture_flags.cmake`, duckdb-python's `CMakeLists.txt` and
  `cmake/duckdb_loader.cmake`, nanobind's `nanobind-config.cmake`.

- [x] **Step 1: Write the failing tests**: `test_the_pin_has_no_difference`,
  `test_a_planted_difference_is_named` (a source, a group, a define, an
  architecture flag, each named), `test_a_platform_chosen_source_is_named`.
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the check of DuckDB's lists at a version bump`.

### Task 8: The CMake step and ccache removed

**Files:**
- Delete: `engine/bazel/duckdb/step.bzl`, `step.sh`, `CMakeLists.txt`, the
  step's tests (`step_*_test`, `step_key_test.bzl`; `step_records` moves to
  `engine/bazel/blas/` for OpenBLAS's records test),
  `engine/cmake/ccache.cmake`, `engine/cmake/tools.cmake`
- Modify: `engine/bazel/toolchain/repos.bzl` (`CCACHE_STORE`,
  `CCACHE_SANITIZE_STORE`, Windows' ccache pin), `identity.bzl`,
  `tools/pixi.toml` and its lock, `tools/fetch.sh`, `just/setup.just`,
  `just/tools.just`, `validation/_stores.py`, `validation/_bazel_runs.py`,
  `validation/_github_caches.py`, `.github/workflows/bazel.yml`,
  `.github/workflows/site.yml`, `engine/BUILD.bazel`,
  `engine/bazel/tests/cmake_files_test.sh`, `engine/bazel/skipped_on_*.txt`,
  `docs/architecture/stores.md`; every test listed by the map of 2026-12-11
  (`test_tools_by_path.py`, `test__stores.py`, `test__bazel_runs.py`,
  `test_workflows.py`, `test_actions.py`, `windows_ccache_pin_test.py`,
  `toolchain_failures_test.py`, `test_tools_test.sh`, `test_tools_fetch.py`,
  `test__tools.py`, `test_backend.py`)

- [x] **Step 1: Write the failing test**: `test_no_ccache_store_is_left` (in
  `test__stores.py`: the stores page names no `*ccache` row, and the daily
  clean removes `duckdb-ccache` and `duckdb-sanitize-ccache` from a cache root
  that still has them, once).
- [x] **Step 2: Run it, see it fail; remove; see it and every changed test
  pass.**
- [x] **Step 3: Run** `just check local all`, `just verify local`; every C++
  action rebuilds once (decision 3).
- [x] **Step 4: Commit**: `refactor: DuckDB's CMake step and ccache removed`.

### Task 9: The edit proof, the timings, ADR 0093 and the docs

**Files:**
- Create: `docs/adr/0093-duckdb-is-built-by-bazel.md` (listed in
  `docs/adr/index.md`; 0090's status line names it)
- Modify: `engine/bazel/duckdb/tests/BUILD.bazel`,
  `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 5's row),
  `docs/architecture/testing.md`, `docs/architecture/stores.md`, `CLAUDE.md`
  (the rule line on DuckDB: "a CMake build that Bazel starts" becomes Bazel's
  own), `HANDOFF.md`

- [x] **Step 1: Write the failing test**:
  `test_an_unrelated_edit_rebuilds_nothing_of_duckdb` (an analysis test: no
  DuckDB compile action has `pins.cmake`'s text, `flags.bzl`'s sqlearn
  families or the Python packages among its inputs).
- [x] **Step 2: Run it, see it pass** (it guards; break it once by hand to see
  it fail); then by hand, a comment edit in each of the three and `just build
  local module`: no DuckDB action runs (Bazel's execution log), undone after.
- [x] **Step 3: Timings**, each place, the load recorded, against the CMake
  step's (14 min Linux x64, 7 Linux arm64, 15 macOS on GitHub; 23 minutes in
  the Windows VM; 6.5 minutes on the Mac without ccache): a cold build of the
  module, a warm one, and one line of a DuckDB source changed then undone. If
  slower both cold and warm, stop and bring it to Tomas (the index plan's
  rule).
- [x] **Step 4: ADR 0093 and the docs**; `just fmt local all`,
  `just check local all`, `just verify local`.
- [x] **Step 5: Commit**: `docs: DuckDB built by Bazel, measured`, the index
  plan's part 5 row ticked.
