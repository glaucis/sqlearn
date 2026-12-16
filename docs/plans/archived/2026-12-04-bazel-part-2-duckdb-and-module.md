---
type: task
tags: [bazel, duckdb, build-system, cmake, python-module, sql-tests, nanobind, ccache]
summary: "Implementation plan for part 2 of the move to Bazel: building DuckDB once via a CMake step, compiling sqlearn's extension and bindings, linking the one Python module binary, and running each SQL test file as its own Bazel target."
related: [docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, engine/bazel/group.bzl, engine/bazel/flags.bzl, engine/bazel/release.bzl, engine/bazel/module.bzl, engine/bazel/sql_test.bzl, engine/bazel/sql_test.sh]
mdindex: [type=0ebb42, tags=fac468, summary=f41a71, related=f40a44, qmd=226aef]
qmd: {metadata: {type: task, tags: [bazel, duckdb, build-system, cmake, python-module, sql-tests, nanobind, ccache], archived: true}}
---
# The move to Bazel, part 2: DuckDB's step, the module and the SQL tests

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** on macOS, Bazel builds DuckDB once, compiles sqlearn's extension and
bindings file by file, links the one binary `_duckdb.abi3.so` and DuckDB's test
runner, and runs each SQL test file as a target of its own, beside the
untouched CMake build.

**Architecture:** one rule of our own runs a small CMake project over the
submodules and hands Bazel DuckDB's archives; ccache under it keeps a rerun to
minutes. Everything of ours (the groups' module copies, the extension, the
bindings) is compiled by Bazel against the submodules' headers and linked
twice: into the module and into the SQL tests' program. Both are built in the
`release` flavour whatever the command names, by a transition that changes the
output folder's suffix alone, so DuckDB is compiled once.

**Tech stack:** Bazel 9.3.3, rules_cc, rules_python (its pinned interpreter,
the packages of `uv.lock`), CMake, Ninja and ccache from the tools' lock,
DuckDB 2.0.1, duckdb-python, nanobind 3.1.0.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5, §6.3, §6.5,
§6.6 and §8's row 2; [the inventory](../../specs/archived/bazel-inventory.md),
§1.1, §1.4, §1.5, §5 and §8.3; [the index plan](2026-12-03-bazel.md), "What each
later part must settle", part 2. The prototype's step is the starting point, not
the answer:
`git show claude/bazel-prototype-266e9b:engine/bazel/duckdb/CMakeLists.txt`.

## Global constraints

- Work on the branch `bazel-part-2` of this checkout, cut from `main`. The
  CMake build, its presets and `pyproject.toml` are not edited; `validation/`
  and the tests are edited only where a task names a file.
- Bazel is `tools/bin/bazel`. No `just` recipe calls it yet (part 7). CMake,
  Ninja and ccache inside the step are `tools/bin`'s, never another on the
  `PATH`.
- No optimisation, warning, hardening, language-standard or sanitizer flag
  reaches a compile of ours from anywhere but `engine/bazel/flags.bzl`. The
  toolchains gain no flag in this part.
- DuckDB, duckdb-python and nanobind get what the wheel's CMake build gives
  them today, none of ours: CMake's Release defaults and their own flags
  (`-O3 -DNDEBUG -std=c++17`, `-mcpu=apple-m1`, the deployment target 27.0).
  No submodule file is edited.
- The module carries nothing of the test builds: no `SQ_CRASH_TEST_HOOKS`, no
  `SQ_LINALG_VARIANTS`, no development copy of a group.
- Nothing is read from `.venv`, `build/`, `engine/build/`, Homebrew or uv's
  cache: Python's headers, numpy's headers and nanobind come from Bazel's
  Python and `uv.lock` (spec §6.5).
- An unstamped build says the version `0+unknown`, in the build identity, the
  extension's version and the package's metadata alike (spec §6.6).
- macOS arm64 alone. Linux is part 4: every new `select` on the system fails
  elsewhere with a `Fix:` line that says so, as `//engine/bazel/blas` does.
- Nothing downloads after the fetch the setup page names: every new rule set
  and package is pinned in `MODULE.bazel.lock`, and a build runs with
  `--lockfile_mode=error`.
- Every new store has its row on `docs/architecture/stores.md` in the commit
  that creates it (ADR 0082), and every new rule set or tool its row on
  `docs/architecture/libraries.md` (`just check local libraries`).
- At a commit: the hook, and the tests of what the commit touches
  (`tools/bin/bazel test //engine/...` for a Bazel file, `just test local
  python` for a file under `validation/` or `tests/`). No `just verify local`,
  no push, no benchmark.
- British English in prose, American spelling in identifiers; no attribution
  line in a commit.

## Settled before this plan

Each is the agent's call, his to overrule, with what it rests on.

- **The flavour is carried by `--platform_suffix`, and no longer by the
  setting `//engine:flavor`.** Measured on 2026-12-04 with `cquery` (the index
  plan's "Measured" has the table): a transition that changes
  `--platform_suffix` alone lands in `darwin_arm64-fastbuild-release`, the
  folder `--config=release` builds in; one that also changes a Starlark
  setting lands in `darwin_arm64-fastbuild-release-ST-eb34df45cc35`, a second
  folder, so DuckDB would be compiled twice. A `config_setting` can read the
  suffix. This departs from the spec's §6.3 sentence "a flavour is a build
  setting"; task 2 amends it.
- **DuckDB's step is a rule of our own, not rules_foreign_cc**: that rule set
  deletes its build folder at each run, hands the toolchain's flags to CMake,
  and has no supported way to ccache (inventory §8.3).
- **The step runs outside the sandbox**: ccache writes to a store outside the
  action's folders, a sandbox of 18,255 linked files has a new path at each
  run, which ccache would miss on, and on macOS a sandbox does not stop a read
  by an absolute path anyway. A test of the step's own records holds what the
  sandbox would not (review focus 1).
- **The headers come from the submodules, not from the step** (the spec's
  §6.5 says the step hands them over): they are source files, so a compile of
  the bindings or the extension waits for no CMake build.
- **The module and the SQL tests are built by the release's compiler alone**:
  under `--config=llvm` on macOS they are skipped as incompatible. Without
  that, `bazel test --config=llvm //engine/...`, which part 1's pages name,
  would build DuckDB a second time, 17 minutes. The sanitized DuckDB is part
  5's, a configuration of its own.
- **Today's link of the module, read from `build/cpython-312/build.ninja`**:
  41 objects of duckdb-python, the two of the registration (the generated
  loader and DuckDB's `static_extension_autoregister.cpp`), every object of
  our five groups and the bindings, then `libduckdb_httplib.a`,
  `libduckdb_loadable_extensions.a`, the four official extensions' archives
  and sqlearn's, `libcpptrace.a`, `libnanobind-static-abi3.a`,
  `libduckdb_zstd.a`, `libduckdb_static.a`, `-framework Accelerate`; with
  `-bundle -Wl,-headerpad_max_install_names
  -Wl,@<nanobind>/cmake/darwin-ld-cpython.sym -Wl,-dead_strip -Wl,-x -Wl,-S`
  and the linker's map. The binary is a Mach-O bundle, 54 MB, built for macOS
  27.0, and loads Accelerate, `libc++.1` and `libSystem.B` alone.
- **DuckDB's static-extension contract is what lets our extension stay out of
  the step**: an extension archive defines `duckdb_extension_<name>_describe`
  (DuckDB's template `extension/loader/extension_describe.c.in`), and a
  program compiles a loader that names its extensions (the template
  `static_extension_loader.c.in`) beside `static_extension_autoregister.cpp`.
  Bazel renders both templates.

## What this part asks of the machine and the network

- **One cold build of DuckDB**, about 17 minutes on every core, in task 4.
  It is the build itself and the pass mark's cold measure at once. The main
  session tells Tomas when it dispatches that task.
- **Three warm rebuilds of the step**, under 5 minutes each, in task 4 (one
  measured, two broken on purpose).
- **One fetch from the network**, in task 3: rules_python, its Python 3.12
  interpreter for macOS arm64, and the wheels of nanobind and numpy that
  `uv.lock` names, each pinned by checksum in `MODULE.bazel.lock`.
- No push, no run on GitHub, no benchmark of the library.

## Review focus

1. **The step reads what it does not declare** (`.venv`'s Python, Homebrew's
   ccache, uv's cache): it runs outside the sandbox. Task 4's
   `step_paths_test` reads the step's own `CMakeCache.txt` and compile
   database and fails on any path outside the execution root, Bazel's output
   base, `tools/.pixi` and Xcode.
2. **DuckDB is compiled more than once**: a second output folder, or a second
   compiler. Task 2's `release_folder_test`, task 4's count of the step's
   action under two top-level flavours, and the skip under `--config=llvm`.
3. **A test build reaches the module**: a test-only definition, or the
   development copy of a group. Task 1's copies tests, task 6's
   `module_copies_test` and `module_shape_test`.
4. **A SQL test passes having run nothing**: a file no target names, a
   `require sqlearn` the runner skips quietly, a pattern that matches no file.
   Task 7's rule fails on each, and each is broken on purpose once.
5. **A moved pin, tool or flag does not rerun the step, or ccache serves
   another compiler's object.** Task 4 names the step's inputs (the pins, the
   tools' identity, the toolchain's files, the CMake project) and keeps
   `engine/cmake/ccache.cmake`'s compiler check.

## The files

| Path | What it is |
|---|---|
| `.bazelversion` | 9.3.3, held to `tools/checksums.txt` |
| `engine/bazel/actions.bzl` | the helpers that read a target's actions, shared by every analysis test |
| `engine/bazel/group.bzl` | `sq_group`: two copies, and the tests it makes itself |
| `engine/bazel/release.bzl` | the transition to `release`, and the rule that forwards files built in it |
| `engine/bazel/python/BUILD.bazel` | Python's headers, nanobind's and numpy's files, from Bazel's Python and `uv.lock` |
| `engine/bazel/third_party/duckdb_python.BUILD` | the two submodules as one repository: the step's sources, the headers, the templates, the Python packages |
| `engine/bazel/duckdb/CMakeLists.txt` | the small CMake project the step runs: the one that stays after part 7 |
| `engine/bazel/duckdb/step.bzl`, `step.sh` | the rule `sq_duckdb_step` and its action |
| `engine/bazel/duckdb/static_extensions.bzl` | the describe file and the loader, rendered from DuckDB's templates |
| `engine/bazel/duckdb/BUILD.bazel` | the step, and one library an archive it hands over |
| `engine/extension/BUILD.bazel` | sqlearn's extension, and one test a SQL test file |
| `engine/src/bindings/BUILD.bazel` | the bindings |
| `engine/bazel/module.bzl` | `sq_module`, the rule that links the one binary with its map |
| `engine/module/BUILD.bazel` | the module, the tree a Python imports it from, their tests |
| `engine/bazel/sql_test.bzl`, `sql_test.sh` | `sq_sql_tests`, one test target a file |
| `engine/sqllogic/BUILD.bazel` | the SQL tests' program |

---

### Task 1: The review's findings, and `sq_group`'s two copies

Part 1's review left these for part 2's first task (the index plan). Two
commits: the helpers and the small findings, then the copies.

**Files:**

- Create: `.bazelversion`, `engine/bazel/actions.bzl`
- Modify: `engine/bazel/group.bzl`, `engine/bazel/copies_test.bzl`,
  `engine/bazel/flags_test.bzl`, `engine/bazel/identity_test.bzl`,
  `engine/bazel/compile_test.bzl`, `engine/bazel/toolchain/probe/args_test.bzl`,
  `engine/bazel/toolchain/probe/allowed.bzl`,
  `engine/bazel/toolchain/probe/BUILD.bazel`,
  `engine/src/{core,raw,crash,gram,linalg}/BUILD.bazel`,
  `engine/fuzz/BUILD.bazel`, `docs/architecture/setup.md`
- Test: `tests/checks/test_tools_fetch.py`

**Interfaces:**

- Produces, in `actions.bzl`: `COMPILE`, `ARCHIVE`, `LINK` (the mnemonics
  `CppCompile`, `CppArchive`, `CppLink`); `cpp_actions(env, mnemonics)`, the
  target under test's actions of those mnemonics; `arguments(action)`, its
  command line without the tool; `line(action)`, the whole line for a failure
  message. Every analysis test of `engine/bazel/` loads these and defines none
  of its own.
- Produces: `sq_args_test(name, target, compile = None, archive = None,
  link = None, defines = [])`: one allow-list a mnemonic, so an archiver's
  `-D` or `-static` is no longer allowed on a compile. A list left out is not
  looked at; a list given fails the test when the target has no action of
  its mnemonic; at least one is given. `allowed.bzl` gives `COMPILE_ALLOWED`,
  `ARCHIVE_ALLOWED`, `LINK_ALLOWED` and `FEATURES`.
- Produces: `sq_group(name, srcs, hdrs, deps = [], tests = [], test_deps = [],
  defines = [], test_args = [], data = [], isolated_srcs = {})`, with no
  `copts`: the group named `raw` takes `SQ_RAW_COPTS`, every other `SQ_COPTS`,
  as CMake chooses by name. It gives:
  - `:<name>`, the development copy: the group's test-only `defines`, against
    the other groups' development copies. Tests, replays and benchmarks link
    it, as every program of a CMake preset does.
  - `:<name>_module`, the shipped objects: no test-only definition, every
    object kept (`alwayslink`), against the other groups' `_module` copies,
    tagged `manual`, visible to `//engine/extension`, `//engine/src/bindings`,
    `//engine/module` and `//engine/sqllogic` alone.
  - `:test_<name>`, with `linkstatic = True` and no tier tag.
  - the tests it makes itself: `<name>_args_test`, `<name>_module_args_test`
    and `test_<name>_args_test` (each `sq_args_test` against the toolchain's
    allow-lists, `FEATURES` and the group's own flags and definitions), and
    `test_<name>_copies_test`.
  `:<name>_tested` no longer exists.
- Produces: `sq_copies_test(name, target, groups, copy)`, in place of
  `sq_tested_copies_test`: `copy = "dev"` fails when `target`'s link takes an
  archive or object of a `_module` copy of one of `groups`; `copy = "module"`
  fails when it takes one of a development copy. Tasks 6 and 7 use the second.

- [x] **Step 1: Write the failing tests of the first commit.** In
  `tests/checks/test_tools_fetch.py`,
  `test_bazelversion_names_the_pinned_bazel`: `.bazelversion`'s one line is
  the version in the three Bazel lines of `tools/checksums.txt`. In the
  probe's and core's BUILD files, each `sq_args_test` rewritten with one list
  a mnemonic (`compile`, `archive`, `link`).
- [x] **Step 2: Run them, see each fail**: `just test local python` for the
  missing `.bazelversion`; `tools/bin/bazel test //engine/...` fails at
  loading on `sq_args_test`'s unknown arguments.
- [x] **Step 3: Write `actions.bzl`, the per-mnemonic allow-lists, and
  `.bazelversion`**; take `tags = ["change"]` off `group.bzl` and the three
  places of `compile_test.bzl`, and give every `cc_test` `linkstatic = True`.
- [x] **Step 4: Run** `tools/bin/bazel test //engine/...`, then with
  `--config=llvm` and with `--config=release` → as many tests pass as before
  this task. `tools/bin/bazel query 'attr(tags, "change", //...)'` prints
  nothing.
- [x] **Step 5: Commit**: `test: one home for the action helpers, an allow-list
  a mnemonic (#106)`.
- [x] **Step 6: Write the failing tests of the second commit.** In each
  group's BUILD file: `variants_on_<target>_<flavour>_test` over `:<name>`
  (must carry `-DSQ_LINALG_VARIANTS`) and `:<name>_module` (must not), and no
  longer over `_tested`; `core_args_test`,
  `test_<name>_links_tested_copies_test` and raw's `copts` argument deleted,
  since `sq_group` makes or chooses them itself; core's identity tests over
  its two copies.
- [x] **Step 7: Run** `tools/bin/bazel test //engine/...` → fails at loading
  on raw's `copts` and the targets `sq_group` does not make yet.
- [x] **Step 8: Rewrite `sq_group` for two copies**, with the tests it makes;
  `compile_test.bzl`'s replays link development copies, and their
  `tested_copies` argument goes.
- [x] **Step 9: Break each new test on purpose and see it fail**: a
  `copts = ["-O3"]` added inside `sq_group` to one library
  (`<name>_args_test`); `defines` given to the `_module` copy
  (`variants_on_raw_module_*`); a test program made to depend on
  `:raw_module` (`test_raw_copies_test`). Put each back.
- [x] **Step 10: Run** the three commands of step 4 → all pass. Each group's
  program runs the cases of the index plan's table (19, 95, 23, 15, 46).
  The module copies are built by nothing yet: after one line added to
  `engine/src/core/parse_version.cpp`, `tools/bin/bazel build -s //engine/...`
  compiles that file once, where it compiled it twice before this task. Take
  the line out.
- [x] **Step 11: Commit**: `build: two copies of a group, and its own flags'
  tests (#106)`.

### Task 2: The flavour is the folder's suffix; the transition to release

**Files:**

- Create: `engine/bazel/release.bzl`
- Modify: `engine/BUILD.bazel`, `.bazelrc`, `engine/bazel/flags.bzl` (its
  header and `_NOT_BUILT`), `engine/bazel/flags_test.bzl`,
  `engine/bazel/tests/parity.sh` (a comment names the setting),
  `engine/bazel/toolchain/probe/args_test.bzl`,
  `engine/bazel/toolchain/probe/BUILD.bazel`, `engine/bazel/tests/BUILD.bazel`,
  `docs/specs/bazel.md` (§6.3), `docs/architecture/setup.md`

**Interfaces:**

- Changes: `//engine:flavor_<name>` stays, for each of the ten flavours, and
  becomes `config_setting(values = {"platform_suffix": "<name>"})`. The
  `string_flag` `//engine:flavor` is deleted. `.bazelrc`'s `build:dev` and
  `build:release` set `--platform_suffix` alone. Nothing else may set the
  suffix.
- Changes: `sq_flags_test` analyses its target under
  `//command_line_option:platform_suffix`, so it reads the folder
  `--config=<flavour>` builds in.
- Produces, in `release.bzl`: `sq_release_transition`, which sets
  `//command_line_option:platform_suffix` to `release` and nothing else; and
  `sq_in_release(name, srcs)`, a rule whose `srcs` are built under it and
  whose files and runfiles it forwards: the transition's smallest user, which
  the folder test reads, and which a later part uses for any file that must
  come from the release.
- Produces: `sq_exec_args_test(name, target, compile, link)`: `sq_args_test`'s
  check on `target` built for the exec configuration.
- The exec configuration's suffix is `exec` (measured). No flavour of
  `flags.bzl` is written for it: a target of ours built as a tool fails with
  `_NOT_BUILT`, which now names that case and its fix (write the flavour
  `exec` in `flags.bzl` when the first tool of ours needs it).

- [x] **Step 1: Write the failing tests** in `engine/bazel/tests/BUILD.bazel`
  and the probe:
  - `release_folder_test`: an analysis test of
    `release_folder_test_subject`, an `sq_in_release` over `:ours`; each
    file's root path ends in `-release` and holds no `-ST-`.
  - part 1's flags' tests stay as they are: `release_flavour_*` passes only
    when `//engine:flavor_release` reads the suffix `sq_flags_test` sets.
  - `probe:exec_args_test`: `sq_exec_args_test` on `:hello` with the
    toolchain's allow-lists; so a C++ tool built for the exec configuration
    is compiled by a toolchain of ours with no flag from elsewhere.
- [x] **Step 2: Run** → `release_folder_test` fails to load (no
  `release.bzl`).
- [x] **Step 3: Write `release.bzl`, change the settings and `.bazelrc`.**
- [x] **Step 4: Run** `tools/bin/bazel test //engine/...`, with
  `--config=release`, and with `--config=llvm` → pass. Then, by hand, the
  proof that the two ways are one folder:
  `tools/bin/bazel cquery //engine/bazel/tests:release_folder_test_subject
  --output=files` (the `sq_in_release` target) and
  `tools/bin/bazel cquery --config=release //engine/bazel/tests:ours
  --output=files` print the same paths.
- [x] **Step 5: See an unknown flavour fail**: `tools/bin/bazel build
  --platform_suffix=nonesuch //engine/src/core` → the build fails with
  `_NOT_BUILT`'s `Fix:` line.
- [x] **Step 6: Amend the spec's §6.3**: the flavour is the output folder's
  suffix, why (the measurement), and that the transition touches it alone.
- [x] **Step 7: Commit**: `build: the flavour is the output folder's suffix,
  and the transition to release (#106)`.

### Task 3: Bazel's own Python, and the lock's packages

**Files:**

- Create: `engine/bazel/python/BUILD.bazel`,
  `engine/bazel/python/lock_test.py`
- Modify: `MODULE.bazel`, `MODULE.bazel.lock`, `BUILD.bazel` (it exports
  `uv.lock`), `docs/architecture/libraries.md`, `docs/architecture/setup.md`
  (the offline fetch names the new repositories), `validation/_libraries.py`
  and `tests/validation/test__libraries.py` only if the check needs the new
  rows' source

**Interfaces:**

- Produces: rules_python at the registry's newest version (2.5.2 on
  2026-12-03), its interpreter for Python 3.12 the default toolchain, and the
  hub `@pypi` made by `pip.parse(uv_lock = "//:uv.lock")`.
- Produces, in `//engine/bazel/python`: `:headers`, Python's limited-API
  headers of that interpreter (rules_python's
  `current_py_cc_headers_abi3`); `:nanobind_headers`, a `cc_library` of
  nanobind's `include` and its `ext/robin_map/include`; `:nanobind_files`,
  every file of the package (its `cmake/`, `src/`, `include/`, `ext/`), for
  the step; `:nanobind_cpython_symbols`, `cmake/darwin-ld-cpython.sym`;
  `:numpy_include`, the files of numpy's `_core/include`; `:interpreter`, the
  interpreter's executable, for the step.

- [x] **Step 1: Write the failing test** `lock_test`, a `py_test` on Bazel's
  Python: `sys.version_info[:2] == (3, 12)`; `importlib.metadata.version` of
  `nanobind` and `numpy` equal the versions `uv.lock` names (read from the
  lock, a data file: 3.1.0 and 2.5.4 today); `sys.prefix` is not under
  `.venv`; `cmake/nanobind-config.cmake` and `cmake/darwin-ld-cpython.sym`
  exist in the package.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/bazel/python:all` → fails:
  no rules_python.
- [x] **Step 3: Add rules_python and the hub**, then
  `tools/bin/bazel mod deps --lockfile_mode=update`. This fetches the rule
  set, the interpreter and the two packages once; say so in the handoff.
- [x] **Step 4: Write the targets.**
- [x] **Step 5: Run** → `lock_test` passes; `tools/bin/bazel build
  //engine/bazel/python:all --repository_disable_download` succeeds after one
  fetch; `just check local libraries` passes with the new rows.
- [x] **Step 6: Commit**: `build: Bazel's own Python and the lock's nanobind
  and numpy (#106)`.

If `pip.parse` cannot read `uv.lock` here (nanobind is in a dependency group;
sqlearn's own entry has its version from git; rules_python's issue 4556), take
the two wheels as archives pinned by the SHA-256 `uv.lock` names, and make
`lock_test` hold each to the lock. The targets and their names stay the same.
Write which way was taken, and why, into the index plan.

### Task 4: DuckDB's step

**Files:**

- Create: `engine/bazel/third_party/duckdb_python.BUILD`,
  `engine/bazel/duckdb/CMakeLists.txt`, `engine/bazel/duckdb/step.bzl`,
  `engine/bazel/duckdb/step.sh`, `engine/bazel/duckdb/BUILD.bazel`,
  `engine/bazel/duckdb/step_flags_test.py`,
  `engine/bazel/duckdb/step_paths_test.py`
- Modify: `MODULE.bazel` (the repositories `@duckdb_python`, at
  `engine/duckdb-python`, and `@sq_build_tools`),
  `engine/bazel/toolchain/repos.bzl` (the rule behind `@sq_build_tools`),
  `engine/BUILD.bazel` (it exports `cmake/ccache.cmake` and whatever of
  `engine/cmake/` the project includes), `docs/architecture/stores.md`,
  `validation/_stores.py`
- Test: `tests/validation/test__stores.py`

**Interfaces:**

- Consumes: `sq_release_transition` (task 2); `//engine/bazel/python`'s
  `:interpreter`, `:headers`, `:nanobind_files`, `:numpy_include` (task 3).
- Produces: `@duckdb_python`, with `:sources` (every file of duckdb-python
  and of DuckDB under it, but `.git`: the step's input), `:duckdb_headers` (a
  `cc_library` with the seven include folders
  `engine/duckdb-python/cmake/duckdb_loader.cmake` names), `:binding_headers`
  (duckdb-python's `src/include`), the three files of
  `external/duckdb/extension/loader/` exported, and `:python_packages`
  (`duckdb/`, `adbc_driver_duckdb/`, `_duckdb-stubs/`).
- Produces: `@sq_build_tools`, which makes the locked `cmake`, `ninja` and
  `ccache` (`tools/.pixi/envs/default/bin`) visible to the step, each with
  the tools' identity among its inputs, as `@sq_locked_llvm` does for the
  compiler.
- Produces: the rule `sq_duckdb_step`, its own configuration
  `sq_release_transition`, its action's mnemonic `SqDuckdbStep`, outside the
  sandbox, asking for every core. The target `//engine/bazel/duckdb:step`,
  incompatible under `--config=llvm` on macOS, with these outputs, each a
  label:
  - `lib/libduckdb_static.a`, `lib/libduckdb_zstd.a`,
    `lib/libduckdb_httplib.a`, `lib/libduckdb_loadable_extensions.a`,
    `lib/libcore_functions_extension.a`, `lib/libjson_extension.a`,
    `lib/libparquet_extension.a`, `lib/libicu_extension.a`,
    `lib/libnanobind-static-abi3.a`;
  - `lib/libsq_duckdb_python.a`, the objects of duckdb-python's eleven
    object libraries (`python_src` to `python_type`);
  - `lib/libsq_duckdb_runner.a`, every object DuckDB's `unittest` target
    links (`unittest.cpp`'s, `test_sqlite`'s, the test extension's), and
    `lib/libtest_helpers.a`;
  - `report/compile_commands.json` and `report/CMakeCache.txt`, CMake's own,
    for this task's tests and for the licence check of part 3.
- Produces, in the same package, one `cc_library` or `cc_import` an archive,
  each tagged `manual`: `:duckdb` (the static library with zstd),
  `:httplib`, `:loadable_extensions`, `:core_functions`, `:json`, `:parquet`,
  `:icu` (each an extension's or a capability's archive, depending on
  `:duckdb` so it comes before it on a link), `:nanobind`,
  `:duckdb_python_objects` and `:runner_objects` (both `alwayslink`),
  `:test_helpers`. Each archive reaches a link through one target alone: the
  prototype found that an archive given twice, once plainly, loses its
  `alwayslink`.
- Produces: the store `~/.cache/sqlearn/duckdb-ccache`, ccache's, bounded at
  2 GiB by ccache itself, used by the step alone.

The CMake project, as the wheel's build configures it today
(`pyproject.toml`, `engine/CMakeLists.txt`): Release; the C and C++
compilers the resolved toolchain names; `CMAKE_OSX_DEPLOYMENT_TARGET=27.0`
and `CMAKE_OSX_SYSROOT` the SDK that toolchain names;
`BUILD_EXTENSIONS=core_functions;json;parquet;icu`; `OVERRIDE_GIT_DESCRIBE`
and `GIT_COMMIT_HASH` from `engine/cmake/pins.cmake`; `BUILD_UNITTESTS=ON`
with `ENABLE_UNITTEST_CPP_TESTS=OFF`, `BUILD_SHELL=OFF`, `BUILD_BENCHMARKS=OFF`,
`ENABLE_SANITIZER=OFF`, `ENABLE_UBSAN=OFF`; Python, numpy and nanobind given by
path (`Python_EXECUTABLE`, `Python_INCLUDE_DIR`, `Python_NumPy_INCLUDE_DIR`,
`nanobind_ROOT`), never searched for; `sq_check_pins()` and `sq_ccache()` of
`engine/cmake/`. It configures duckdb-python's whole tree and builds only the
targets behind the outputs above: never `_duckdb`, never `unittest`, never
sqlearn's extension (no `DUCKDB_EXTENSION_CONFIGS`). It writes the list of
archives CMake's own `_duckdb` target would link, and `step.sh` fails with a
`Fix:` line when that list is not the rule's (a moved DuckDB that links one
more archive).

- [x] **Step 1: Write the failing tests.**
  - `step_flags_test` (a `py_test` on `report/compile_commands.json`): every
    compile of a file under `external/duckdb` carries `-O3`, `-DNDEBUG`,
    `-std=c++17`, `-mmacosx-version-min=27.0` and `-mcpu=apple-m1`; no compile
    in the file carries `-fsanitize`, `-Werror`, `-Wconversion`,
    `-std=c++23`, `-ffast-math`, `-D_FORTIFY_SOURCE` or
    `-fstack-protector-strong`; every compile is launched through the locked
    ccache with `CCACHE_COMPILERCHECK` set, as `engine/cmake/ccache.cmake`
    sets it; no entry names a file of `engine/extension` or `engine/src`.
  - `step_paths_test` (a `py_test` on both reports): no path under `.venv`,
    `/opt/homebrew`, `/usr/local`, the checkout's `build/` or `engine/build/`,
    or uv's cache; `Python_EXECUTABLE` and `nanobind_ROOT` are under Bazel's
    output base; the compiler is the toolchain's.
  - in `tests/validation/test__stores.py`: DuckDB's ccache is a store of the
    page.
- [x] **Step 2: Run** → the two Bazel tests fail to load (no step); the store
  test fails.
- [x] **Step 3: Write the repository's BUILD file, the project, the rule and
  its script, the store's row.**
- [x] **Step 4: Build it, cold, and time it**: `uptime`, then
  `/usr/bin/time -p tools/bin/bazel build //engine/bazel/duckdb:step`. This
  is about 17 minutes on every core, once (the main session has told
  Tomas). The store is new, so ccache is empty: this run is the pass mark's cold
  measure, under 20 minutes. Write the time and the load into the index
  plan's "Measured".
- [x] **Step 5: Run the tests** → pass. `ccache --show-stats` with
  `CCACHE_DIR` on the store shows the misses of the build.
- [x] **Step 6: The warm measure, and that a change reruns the step**: add a
  comment line to `engine/bazel/duckdb/CMakeLists.txt`, time the build again
  → the step runs, ccache answers, under 5 minutes. Take the line out →
  nothing runs: the disk cache has the first build. Write both into
  "Measured".
- [x] **Step 7: One action, two flavours, no second compiler.**
  `tools/bin/bazel aquery 'mnemonic("SqDuckdbStep", //engine/...)'
  --output=summary` and the same with `--config=release` each count one
  action, in the folder `darwin_arm64-fastbuild-release`;
  `tools/bin/bazel build --config=llvm //engine/...` builds no step and names
  it skipped. The action's inputs (`aquery --output=text`) name
  `@sq_tools_identity`'s `identity`, `engine/cmake/pins.cmake`, the project,
  the toolchain's files and the three build tools.
- [x] **Step 8: Break on purpose**: give the project
      `-DCMAKE_CXX_FLAGS=-Wconversion` in a scratch edit → `step_flags_test`
      fails (warm, minutes); point `Python_EXECUTABLE` at `.venv/bin/python` →
      `step_paths_test` fails. Put both back.
- [x] **Step 9: Commit**: `build: DuckDB built once, by a CMake step under
  Bazel (#106)`.

If the cold build takes 20 minutes or more, or the warm one 5 or more, on an
idle machine, the pass mark is missed: stop, and write what was found under
"Waiting on Tomas" in the index plan. A time over the mark under load is
written with its load and measured again idle, on his word.

### Task 5: The extension and the bindings, compiled by Bazel

**Files:**

- Create: `engine/bazel/duckdb/static_extensions.bzl`,
  `engine/extension/BUILD.bazel`, `engine/src/bindings/BUILD.bazel`,
  `engine/bazel/duckdb/describe_test.sh`

**Interfaces:**

- Consumes: `@duckdb_python`'s headers and templates, `//engine/bazel/python`'s
  headers, the groups' `_module` copies.
- Produces: `sq_extension_describe(name, extension, version)`, which renders
  DuckDB's `extension_describe.c.in` to `<name>.c` for a C++ extension:
  the entry `<extension>_duckdb_cpp_init`, the field `entry_cpp`,
  `api_version` DuckDB's tag read from `engine/cmake/pins.cmake` (`v2.0.1`),
  `extension_version` `version`. And `sq_static_extension_loader(name,
  extensions)`, which renders `static_extension_loader.c.in` to `<name>.c`,
  registering `extensions` in the order given, their load order.
- Produces: `//engine/extension:sqlearn_extension`, tagged `manual`:
  `sqlearn_extension.cpp`, `gram_function.cpp`, `linalg_functions.cpp` and their
  headers, with `SQ_COPTS`, `SQ_DEFINES` and the definitions
  `DUCKDB_BUILD_LIBRARY`, `SQ_GRAM`, `SQ_LINALG`; against the `_module` copies
  of core, raw, gram and linalg, `@duckdb_python//:duckdb_headers`, and
  `//engine/bazel/duckdb:duckdb` for the link's order alone (its compiles read
  no file of the step); with it `:sqlearn_describe`, the rendered describe file,
  version `0+unknown`, compiled as third-party code is (`SQ_THIRD_PARTY_COPTS`):
  it is DuckDB's text.
- Produces: `//engine/src/bindings:bindings`, tagged `manual`, every object
  kept: `module.cpp`, `connection.cpp`, `guard.hpp`, with `SQ_COPTS`,
  `SQ_DEFINES` and `DUCKDB_STATIC_BUILD`, `NB_DOMAIN=duckdb`,
  `Py_LIMITED_API=0x030C0000`; against the `_module` copies its files
  include, DuckDB's and duckdb-python's headers, nanobind's and Python's.
- Both packages turn on `layering_check` and `parse_headers`, so the bindings'
  and the extension's headers compile alone, the home of
  `tests/engine/test_presets.py::test_headers_alone_builds_the_bindings_headers`.

- [x] **Step 1: Write the BUILD files and the failing tests**:
  `sqlearn_extension_args_test` and `bindings_args_test` (`sq_args_test`:
  the toolchain's allow-lists, `FEATURES`, `SQ_COPTS` and the definitions
  named above, nothing else; they hold in whichever flavour the command
  names, and step 4 runs them in both); `describe_test`: the rendered file names
  `duckdb_extension_sqlearn_describe`, `"sqlearn"`, `"v2.0.1"`,
  `"0+unknown"` and `sqlearn_duckdb_cpp_init`, and holds no `@NAME@`-style
  word left unfilled, so a template DuckDB changed fails here.
- [x] **Step 2: Run** → fail to load: no `static_extensions.bzl`.
- [x] **Step 3: Write the two rules.**
- [x] **Step 4: Run** `tools/bin/bazel test //engine/extension:all
  //engine/src/bindings:all`, and with `--config=release` → pass. The five
  compiles wait for no CMake build: `tools/bin/bazel aquery --config=release
  'mnemonic("CppCompile", //engine/extension:sqlearn_extension +
  //engine/src/bindings:bindings)'` lists no input under
  `engine/bazel/duckdb/lib`.
- [x] **Step 5: Break on purpose**: an include of `crash/handler.hpp` in
  `gram_function.cpp` without the dependency → the layering check fails it;
  a header of the extension that needs another → `parse_headers` fails it.
  Put both back.
- [x] **Step 6: Commit**: `build: sqlearn's extension and bindings compiled
  by Bazel (#106)`.

### Task 6: The module

**Files:**

- Create: `engine/bazel/module.bzl`, `engine/module/BUILD.bazel`,
  `engine/module/module_shape_test.sh`,
  `engine/module/module_imports_test.py`, `engine/bazel/site.bzl`

**Interfaces:**

- Consumes: the step's libraries (task 4), the extension and the bindings
  (task 5), every group's `_module` copy, `@cpptrace`,
  `//engine/bazel/python:nanobind_cpython_symbols`.
- Produces: `sq_module(name, deps, symbols, out = "_duckdb.abi3.so", map =
  "_duckdb.map")`, a rule under `sq_release_transition` that links `deps`
  statically into one loadable module with `cc_common.link` and declares the
  linker's map as an output. On macOS its link carries what today's does:
  `-bundle` in place of the toolchain's `-shared`,
  `-Wl,-headerpad_max_install_names`, `-Wl,@<symbols>`, `-Wl,-dead_strip`,
  `-Wl,-x`, `-Wl,-S`, `-Wl,-map,<map>`. Elsewhere it fails with "Linux is
  part 4".
- Produces: `//engine/module:_duckdb`, the one binary: the registration
  (`sq_static_extension_loader` over `httplib`, `loadable_extensions`,
  `core_functions`, `json`, `parquet`, `icu`, `sqlearn`, with DuckDB's
  `static_extension_autoregister.cpp`, every object kept), the bindings, the
  extension and its describe file, the five groups' `_module` copies,
  `:duckdb_python_objects`, `:nanobind`, the four official extensions and the
  two capabilities, `:duckdb`, `@cpptrace`.
- Produces: `sq_site(name, module, packages, sqlearn, version)`, in
  `site.bzl`, a rule under `sq_release_transition`, so the folder is made
  once: one folder a Python imports from, holding the binary,
  `duckdb/` with the two files `engine/cmake/duckdb_package.cmake` writes
  (`_version.py`, its one version line replaced and the build failing unless
  that line occurs exactly once; `_build_info.py` from the pins),
  `adbc_driver_duckdb/`, `_duckdb-stubs/`, `sqlearn/` from `src/sqlearn`, and
  `sqlearn-<version>.dist-info/METADATA`, since `sqlearn.__version__` reads
  the installed distribution. `//engine/module:site`, and `:site_lib`, a
  `py_library` with that folder on the import path. Part 3's wheel packs the
  same folder.

- [x] **Step 1: Write the failing tests.**
  - `module_link_test`: `sq_args_test` on the module's link, allowing
    `LINK_ALLOWED`, the seven options above, `-framework Accelerate`, and the
    form the toolchain gives an `alwayslink` archive; nothing else.
  - `module_copies_test`: `sq_copies_test`, `copy = "module"`, all five
    groups.
  - `module_shape_test` (a `sh_test`): `file` says a Mach-O bundle for arm64;
    `otool -l` says `minos 27.0`; `otool -L` names
    `Accelerate.framework`, `libc++.1.dylib` and `libSystem.B.dylib` and no
    other; `nm -gU` holds `_PyInit__duckdb` and `_PyInit__native`; no symbol
    of the binary or line of the map names a function that exists only under
    `SQ_CRASH_TEST_HOOKS` or `SQ_LINALG_VARIANTS` (take one of each from
    `crash/handler.hpp` and `raw/lapack.hpp`); the map names an object of
    each group, of the extension and of DuckDB.
  - `module_imports_test` (a `py_test` on Bazel's Python, with `:site_lib`
    and numpy): `import sqlearn, duckdb`; `sqlearn.__version__ ==
    "0+unknown"`; `duckdb.__version__ == "2.0.1"`;
    `SELECT sqlearn_version()` starts `sqlearn 0+unknown, DuckDB 2.0.1
    (8d78114e90)`; `duckdb_extensions()` gives `core_functions`, `json`,
    `parquet`, `icu` and `sqlearn` as loaded; `_duckdb.__file__` is under the
    site folder and `sys.prefix` not under `.venv`.
- [x] **Step 2: Run** → fail to load: no `module.bzl`.
- [x] **Step 3: Write `sq_module`, `sq_site` and the BUILD file.**
- [x] **Step 4: Run** `tools/bin/bazel test //engine/module:all` → pass, from
  the default flavour and with `--config=release`; the second builds
  nothing again.
- [x] **Step 5: Set the binary beside today's**, once: `nm -gU`, `otool -L`
  and the size of Bazel's `_duckdb.abi3.so` against
  `.venv/lib/python3.12/site-packages/_duckdb.abi3.so`. Write each
  difference, explained, into the index plan's "Measured".
- [x] **Step 6: Break on purpose**: `//engine/src/raw` (the development copy)
      added to the module's `deps` → `module_copies_test` and
      `module_shape_test` fail; `sqlearn` left out of the loader's list →
      `module_imports_test` fails on `sqlearn_version`; the version line
      `sq_site` looks for in `duckdb/_version.py` changed by one letter in
      `site.bzl` → the build of `:site` fails and names the line, the home of
      `tests/engine/test_build.py::test_the_version_substitution_refuses_a_changed_file`.
      Put each back.
- [x] **Step 7: Commit**: `build: the one binary linked by Bazel, and
  imported from Bazel's Python (#106)`.

If the toolchain's link cannot make a bundle (rules_cc gives `-shared` to
every dynamic link and the feature cannot be turned off for one rule), link a
dynamic library, which Python imports as well, change `module_shape_test`'s
first line, and list it under "Waiting on Tomas" as a difference from today's
binary.

### Task 7: The SQL tests' program, and a target a file

**Files:**

- Create: `engine/bazel/sql_test.bzl`, `engine/bazel/sql_test.sh`,
  `engine/sqllogic/BUILD.bazel`
- Modify: `engine/extension/BUILD.bazel`, `engine/bazel/tests/parity.sh`
  (`sqllogic`'s twins are the SQL targets)

**Interfaces:**

- Consumes: `:runner_objects`, `:test_helpers`, `:duckdb`, `:core_functions`
  (task 4); the extension and its describe file (task 5);
  `sq_static_extension_loader`, `sq_release_transition`.
- Produces: `//engine/sqllogic:unittest`, a `cc_binary` tagged `manual`:
  DuckDB's runner with a registration of `core_functions` and `sqlearn`, the
  extension, the `_module` copies of core, raw, gram and linalg.
- Produces: `sq_sql_tests(name, runner, srcs, data)`: for each file of
  `srcs` one test `sql_<file's name without its ending>`, and the
  `test_suite` `name`. A test runs `runner`, built under
  `sq_release_transition`, as `unittest --test-dir <the folder of
  engine/extension in its runfiles> --temp-dir-root $TEST_TMPDIR --require
  sqlearn test/sql/<file>`; it fails when the runner fails or prints `No
  tests ran`; `size = "small"`, `timeout = "moderate"` (CTest's 300 s), no
  tier tag. An empty `srcs` fails at loading: "No SQL test in
  engine/extension/test/sql. Fix: add a sqllogictest file there, as
  sqlearn_version.test".
- Produces, in `engine/extension/BUILD.bazel`: `sq_sql_tests(name = "sql",
  runner = "//engine/sqllogic:unittest", srcs = glob(["test/sql/**/*.test",
  "test/sql/**/*.test_slow", "test/sql/**/*.test_coverage"]), data =
  glob(["test/**"]))`: the seven targets `sql_sqlearn_cholesky`,
  `sql_sqlearn_eigh`, `sql_sqlearn_gram`, `sql_sqlearn_gram_target`,
  `sql_sqlearn_inv`, `sql_sqlearn_solve`, `sql_sqlearn_version`. The three
  endings are the ones DuckDB's runner takes
  (`engine/cmake/sql_tests.cmake`).

The properties `tests/engine/test_sqllogic.py` pins for CMake, and their home
here (the Python file stays until part 7 deletes its subject):

| Today's test | Its home under Bazel |
|---|---|
| `test_the_sql_label_runs_only_the_extensions_tests` | each target names one file of `engine/extension/test/sql` |
| `test_the_test_set_takes_every_file_the_runner_runs` | the glob's three endings; step 5's added file |
| `test_every_file_under_the_sql_tests_is_part_of_the_labels_identity`, `test_the_test_data_takes_every_file_under_the_directory` | `data = glob(["test/**"])` on every target; step 5's edited data file |
| `test_the_extension_carries_an_sql_test` | the empty glob's failure |
| `test_the_sqllogic_preset_builds_the_sql_tests_alone` | no home: its subject, the preset, goes in part 7; a line under "Properties retired" then |

- [x] **Step 1: Write the BUILD files** (they are the failing test), and in
  `engine/sqllogic/BUILD.bazel` the runner's own two: `unittest_copies_test`
  (`sq_copies_test`, `copy = "module"`, over core, raw, gram and linalg) and
  `unittest_link_test` (`sq_args_test` on its link: `LINK_ALLOWED`,
  `-framework Accelerate` and the form the toolchain gives an `alwayslink`
  archive, nothing else).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/extension:sql
  //engine/sqllogic:all` → fails to load: no `sql_test.bzl`.
- [x] **Step 3: Write the rule, its script and the runner's target.**
- [x] **Step 4: Run** → the seven pass. One log shows the runner's own count
  of assertions, not "No tests ran".
- [x] **Step 5: Break each on purpose and see it fail**, then put it back:
  - `sqlearn` out of the runner's loader → all seven fail on `require
    sqlearn`, none skipped;
  - a target's file argument changed to a name that does not exist → it
    fails on `No tests ran`;
  - one expected value changed in `sqlearn_gram.test` → `sql_sqlearn_gram`
    alone runs and fails, the other six answered from the cache;
  - a scratch `test/sql/scratch.test` added → `sql_scratch` exists and runs;
    a scratch `test/data.csv` added → all seven run again.
- [x] **Step 6: Run** `engine/bazel/tests/parity.sh` → it names no CTest
  test of `dev` or `release` without its twin, and `sqllogic`'s are the
  seven.
- [x] **Step 7: Commit**: `test: DuckDB's runner linked by Bazel, one target
  a SQL test file (#106)`.

### Task 8: The pass mark, the compile lines, and the pages

**Files:**

- Modify: `.bazelrc` (the sandbox's line, if step 2 decides one),
  `docs/plans/2026-12-03-bazel.md` ("Part 2, as built", "Measured", the
  tick, what part 3 must know), `docs/architecture/setup.md`,
  `docs/architecture/stores.md`, `docs/specs/bazel.md` (§6.5: the headers'
  source, the step outside the sandbox), `HANDOFF.md`

**Interfaces:**

- Consumes: every target of tasks 1 to 7.

- [x] **Step 1: The edit loop, the pass mark's first line.** `uptime`; then
  one line added inside a function of `engine/extension/src/gram_function.cpp`
  and `/usr/bin/time -p tools/bin/bazel test
  //engine/extension:sql_sqlearn_gram` → under 30 s, and the build's summary
  shows one compile, the runner's link, one test and no `SqDuckdbStep`. The
  same for one line of `engine/src/gram/moments.cpp` (a group's source: the
  module copy recompiles), recorded without a mark. Take the lines out.
- [x] **Step 2: The sandbox, by the measurement.** The loop of step 1 again
  with `--spawn_strategy=local`. The sandbox stays on unless it costs more
  than 5 s of the loop; if it does, `.bazelrc` takes local execution for the
  mnemonics that cost it (`--strategy=<mnemonic>=local`), each with its
  numbers in a comment. Write both times into "Measured".
- [x] **Step 3: Part 1's mark still holds.** `tools/bin/bazel test
  //engine/...` a second time with nothing changed, the server warm → under
  5 s, with the 18,255 files of `@duckdb_python` now in the graph. Then
  after `tools/bin/bazel shutdown`, once, recorded without a mark.
- [x] **Step 4: The module imports and the seven SQL files pass**: the
  commands and their lines, into "Measured", with task 4's cold and warm
  times.
- [x] **Step 5: Set the compile lines beside CMake's**, once: one source
  each of the extension, the bindings, the registration, DuckDB, duckdb-python
  and nanobind, Bazel's line (`aquery`, or the step's compile database)
  beside the same file's in `build/cpython-312/compile_commands.json`. List
  every difference, each explained. Known before the comparison: the
  extension loses DuckDB's `-ffunction-sections -fdata-sections` and
  `-Wthread-safety`, which reached it from DuckDB's directory; the describe
  file is compiled as third-party code; cpptrace in the module carries the
  hardening define, which the wheel's does not; the extension's version is
  `0+unknown` where the wheel's is git's.
- [x] **Step 6: The old commands still judge `main`**: `just check local
  all`, `just test local python`, `just test local engine`, `just test local
  sql` → pass. Name each in the report.
- [x] **Step 7: Write the pages**: the index plan's "Part 2, as built" with
  every departure from this plan's text and its reason, the tick, and under
  "What each later part must settle" what parts 3 to 5 inherit (the site
  folder and the version for the wheel; the reports for the licence check;
  the Linux branches of `sq_module` and the step; the step under the
  sanitizers); the setup page's section on Bazel; `HANDOFF.md`.
- [x] **Step 8: Commit**: `docs: part 2 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch; Tomas asked
once for `just verify local` before the merge, with its cost (17 minutes);
the merge into `main`; this plan archived in the work's last commit.

If the edit loop takes 30 s or more with the sandbox off as well, part 2's
pass mark is missed: stop, and write what was found under "Waiting on Tomas"
in the index plan.
