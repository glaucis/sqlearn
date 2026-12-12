---
type: adr
tags: [build-system, bazel, duckdb, unity, caches, ccache, msvc, build-loop, architecture-decision]
summary: "DuckDB, its extensions, duckdb-python and nanobind are built by Bazel's own rules, in DuckDB's unity groups with DuckDB's own flags, instead of one CMake step that Bazel started; ccache and its two stores go, and a check compares the BUILD lists with DuckDB's CMake files at each version bump."
related: [docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md, docs/plans/archived/2026-12-10-build-loop.md, docs/architecture/stores.md]
---
# 0093: DuckDB is built by Bazel

Status: accepted (2026-12-12). Amends
[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md), which left DuckDB a
CMake build that Bazel starts. Decided by Tomas on 2026-12-09 ("add to that
plan... later we will implement"), unity per folder on 2026-12-10 ("b"),
DuckDB's own flags on 2026-12-10 ("if we can keep duckdb own flags and etc -
lets use them. as it is tested by duckdb devs"), and the proof, Windows' scope
and ccache's removal on 2026-12-11 ("all recommended"). The design is
[the build loop's spec](../specs/archived/build-loop.md), "DuckDB is built by
Bazel's own rules, and ccache goes"; the work is
[part 5's plan](../plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md).
The rulings below are the agent's and the controller's, for his review.

## Context

Until part 5 of the build loop, Bazel built DuckDB by starting DuckDB's CMake
as one action (`sq_duckdb_step`, `engine/bazel/duckdb/step.bzl`): DuckDB, its
four extensions, duckdb-python's binding and nanobind, handed to the module as
archives. Bazel keys an action on all its inputs, so a comment edit in any of
them (the pins, the step's CMake project, its flags, Bazel's Python with numpy
and nanobind, the toolchain) reran the whole step: 14 to 30 minutes a place,
which ccache inside the step (`duckdb-ccache`, and on macOS the sanitized
DuckDB's `duckdb-sanitize-ccache`) kept from being longer. Bazel could not
cache DuckDB file by file as it caches `engine/src`.

## Decision

- **Bazel compiles DuckDB itself**
  (`engine/bazel/third_party/duckdb_targets.bzl`, loaded by `@duckdb_python`'s
  BUILD file): DuckDB's `src/` as one library, its third-party libraries, the
  four in-tree extensions (core_functions, parquet, json, icu), httplib and the
  loadable-extension objects, DuckDB's SQL test runner, duckdb-python's 41
  binding sources and nanobind. The targets keep the names the module, the
  extension and the SQL runner used (`engine/bazel/duckdb/BUILD.bazel`), behind
  the same release and sanitize transitions (`sq_duckdb_library`), so the
  module's registration order and its extensions' static initialisers did not
  change.
- **Unity per folder**: a small rule (`sq_duckdb_unity`,
  `engine/bazel/duckdb/unity.bzl`) writes one wrapper a group,
  `ub_<folder>.cpp`, as CMake's `add_library_unity` groups them (141 for `src/`
  at the pin), and Bazel compiles each as its own cache entry. Our own C++ stays
  a compile a file.
- **DuckDB's own flags**, the ones its CMake gives it on each place, kept apart
  from ours in `engine/bazel/flags.bzl` as their own family (`SQ_DUCKDB_*`):
  `-O3 -DNDEBUG -std=c++17 -ffunction-sections -fdata-sections -fPIC`, the
  architecture profile of each place, `-fvisibility=hidden` on the extensions,
  `-w` on third-party code, MSVC's `/Gy /Gw /bigobj /utf-8 /O2 /Ob2 /MT` and
  its warning switches on Windows; jemalloc on Linux alone. DuckDB compiles in
  release alone, and in sanitize on macOS; any other flavour reaching it fails
  with a `Fix:` line, so it is never compiled a second time.
- **Sources found by pattern** under `src/` and each extension, so a moved or
  new file needs no edit; third-party code and parquet's `third_party` by
  explicit lists, since some of their files are included as text.
- **The versions** come from the pins through small actions that read
  `engine/cmake/pins.cmake` and write headers, byte-identical after a comment
  edit, so no DuckDB compile has the pins among its inputs.
- **A check at each DuckDB version bump** (`validation/_duckdb_lists.py`,
  `//tests/validation:test__duckdb_lists`, by change, so a bump of the pins
  reruns it): it reads DuckDB's and duckdb-python's CMake files and the lists
  Bazel builds from (`//engine/bazel/duckdb/tests:duckdb_lists`), and names
  each difference: a source, a group's kind, a platform-chosen source, a
  definition, an architecture flag, an extension.
- **ccache goes**: from the locked tools, the Windows runner's pin and every
  store; the daily clean removes the two retired folders once
  (`RETIRED_STORES`). DuckDB's objects are in Bazel's caches as ours are.
- **What proves it**: the module passes the SQL tests, the Python tests and the
  validations; DuckDB's own test suite is not run. On Windows arm64 the engine
  and Python tests alone, as GitHub's Windows runs; the SQL runner under MSVC
  stays #89's.

## The rulings

Each with its reason, and what it costs if it is wrong.

- **A unity group's sources in alphabetical order**, from the glob, not in the
  order its `CMakeLists.txt` lists them (101 groups differ in order at the
  pin; the version check reports it as information). Sources found by pattern
  are the spec's rule, and order matters only where two files of a group
  clash, which a compile shows. If wrong: a group that compiles differently,
  or not at all, at a later DuckDB; every group compiled and the SQL and
  Python tests passed on three places at the pin.
- **The groups are exactly CMake's**, the folders CMake compiles file by file
  included (`src/common/vector_operations` and `src/main/extension`, a plain
  `add_library(... OBJECT ...)` each): each of their sources is compiled alone,
  through a one-source wrapper, inside src/'s one library. The review of task 2
  found them unity-built first. If wrong: nothing that this rule protects;
  grouping them would differ from what DuckDB builds and tests.
- **src/ and its third-party libraries in one archive**, as CMake's
  `duckdb_static`: GNU ld reads an archive once, and mbedtls calls back into
  src/ (`duckdb::MD5Context`); the Linux machine's module failed to load while
  they were archives of their own. If wrong: none on macOS and Windows, whose
  linkers search archives again.
- **No Linux or sanitized DuckDB compile is shared between two checkouts**: the
  locked LLVM's `clang++` is a wrapper that each checkout's lock writes, an
  input of every compile, and its links carry
  `-Wl,-rpath,<checkout>/tools/.pixi/...` (0 of 32 action keys shared between
  two checkouts, measured in task 6). It is a property of the toolchain that
  predates part 5 (the spec keeps the locked tools in each checkout), left as it
  is for Tomas. Apple clang's DuckDB on macOS names no checkout
  (`runner_paths_test`); Windows' was not measured. If wrong: a new worktree
  compiles Linux's DuckDB once, 6 to 9 minutes in the Linux machine, and its
  objects take space a checkout.
- **Windows proves the engine and Python tests alone** (Tomas's decision 1),
  the SQL runner under MSVC staying #89's. If wrong: a fault of DuckDB under
  MSVC that only the SQL tests would catch shows later.
- **ccache is removed, not kept beside Bazel** (decision 3): Bazel's caches hold
  every compile, and ccache would only serve an action Bazel already missed.
  Every C++ action rebuilt once (8 min 12 s on the Mac). If wrong: a cold
  machine compiles DuckDB without a second cache.
- **The version-bump check's scope**: it compares sources, groups and their
  kind, platform-chosen sources, per-folder definitions, architecture flags,
  extensions and linked third-party libraries; it fails on a CMake condition
  it does not know. It does not compare nanobind's sources (they move with the
  lock's wheel, not DuckDB's pin), DuckDB's version numbers, the include
  folders, `NO_WARNINGS` and visibility, or per-source properties (such as
  core_functions' `/Ob1` on Windows arm64); place conditions outside `src/`
  and the runner are compared as if built everywhere, and MSVC's branch is
  read as `WIN32`. If wrong: a bump that moves one of those compiles without a
  named difference, and the SQL and Python tests are the net.
- **duckdb-python's numpy objects read numpy's C headers**, as CMake's
  `src/numpy` did, so a numpy bump recompiles those seven objects;
  `test_an_unrelated_edit_rebuilds_nothing_of_duckdb` allows that one package
  of the lock beside nanobind's, and nothing else of the Python packages, the
  pins or our flags.

## Consequences

- An edit outside DuckDB rebuilds nothing of it: a comment in the pins, in
  `flags.bzl` and in sqlearn's Python package ran 12 small actions and no
  DuckDB compile, archive or link (3.1 s), where the step took 14 to 30
  minutes a place; `test_an_unrelated_edit_rebuilds_nothing_of_duckdb` guards
  it on every place.
- A line of DuckDB recompiles its group: 10.9 s to build the module on the Mac,
  52 s for `just test linux-vm engine python sql`, 46.5 s for the module in the
  Windows machine.
- Cold, Bazel's build is no slower than the step's on the Mac: the module
  228 s under load 24 against 6.5 minutes. Windows' two runs differ in what
  they ran (20 min 12 s for `engine python` after a change of the tools,
  against 29 min 7 s for the first `engine python sql` ever, which also
  copied DuckDB's extension kit), so they are no like-for-like measure; Linux
  arm64 about the same. Every figure, with its load: the index plan,
  "Measured", part 5.
- Two stores fewer (`duckdb-ccache`, `duckdb-sanitize-ccache`); the stores page
  says so.
- CMake stays installed: `test_extension` builds an extension with it, and
  OpenBLAS's build is CMake's.
- A DuckDB version bump means reading the check's differences and the lists in
  `duckdb_targets.bzl`, where before CMake followed DuckDB by itself.
