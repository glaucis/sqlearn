---
type: task
tags: [bazel, build-system, cpp, toolchain, migration, cmake, testing]
summary: "Archived implementation plan for part 1 of the CMake-to-Bazel move: pinned Bazel, two C++ toolchains with no flags of their own, flags.bzl flavours, the sq_group macro, and parity of the five C++ groups with CTest on macOS."
related: [docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/questions/archived/bazel-prototype.md, docs/architecture/stores.md, docs/architecture/libraries.md, docs/architecture/setup.md, engine/cmake/pins.cmake]
mdindex: [type=0ebb42, tags=806b1e, summary=89797a, related=40e055, qmd=ec2dbf]
qmd: {metadata: {type: task, tags: [bazel, build-system, cpp, toolchain, migration, cmake, testing], archived: true}}
---
# The move to Bazel, part 1: foundations

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** on macOS, `bazel test //engine/...` builds the five C++ groups with
our flags alone and passes every test CTest passes in the `dev` and `release`
presets, beside the untouched CMake build.

**Architecture:** Bazel 9.3.3 comes from the tools' lock. Two toolchains (Apple
clang, the locked LLVM) are written with rules_cc's rule-based toolchain rules
and add no flag of their own; `engine/bazel/flags.bzl` is the one place a flag
is written, chosen by the build setting `//engine:flavor`. One macro,
`sq_group`, gives a group its library, its copy for the module and its test.
Third-party code comes from the submodules, with BUILD files of ours outside
them.

**Tech stack:** Bazel 9.3.3, rules_cc (rule-based toolchains), bazel_skylib,
rules_testing (analysis tests), rules_shell, Catch2, RapidCheck, cpptrace.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §6.1 to §6.4 and
§8's row 1; [the inventory](../../specs/archived/bazel-inventory.md), §1.1 to
§1.4, §1.8, §5 and §8. The prototype is the starting point, not the answer:
branch `claude/bazel-prototype-266e9b` (read a file with
`git show claude/bazel-prototype-266e9b:<path>`), its report
`docs/questions/archived/bazel-prototype.md`.

## Global constraints

- Work on the branch `bazel-part-1` of this checkout. The CMake build and its
  presets are not edited; `validation/` and the tests are edited only where a
  task names a file.
- Bazel is `tools/bin/bazel`, never another on the `PATH`. No `just` recipe
  calls Bazel yet (part 7).
- C++23, no extensions, hidden visibility, the include root `engine/src`.
- The flags are those of `engine/cmake/warnings.cmake` and
  `engine/cmake/hardening.cmake`, line by line (inventory §1.3): warnings as
  errors, `-ffp-contract=off`, never `-ffast-math`, the hardened standard
  library (`_LIBCPP_HARDENING_MODE_EXTENSIVE` everywhere but `release` and
  `profile`, which take `_FAST`).
- No optimisation, warning, hardening, language-standard or sanitizer flag
  reaches a compile of ours from anywhere but `flags.bzl`. A toolchain carries
  only (a) what finds the SDK and the standard library, (b) Bazel's own
  arguments for inputs, outputs and include paths (`-c`, `-o`, `-MD`, `-MF`,
  `-I`, `-iquote`, `-isystem`), and (c) the settings that make a build's bytes
  repeatable, each written down by name in the toolchain (`-frandom-seed`,
  `-ffile-prefix-map` or `-fdebug-prefix-map`, `-no-canonical-prefixes`, and
  on macOS `-oso_prefix` and `ZERO_AR_DATE=1`). Without (c) a relink of the
  same objects changes a program's bytes and a test reruns for nothing (spec
  §6.2).
- Third-party code gets what CMake gives it today: its build type's
  defaults, its own language standard, and in the sanitizer flavours the
  flavour's sanitizer flags and the hardening define, as
  `sq_flavor_everywhere` does (`engine/cmake/hardening.cmake`). They are
  `SQ_THIRD_PARTY_COPTS` in `flags.bzl` (spec §6.3).
- Third-party code is compiled from the submodules at their pins
  (`engine/cmake/pins.cmake`), never downloaded: Catch2, RapidCheck, cpptrace.
- macOS's deployment target is 27.0, as the wheel's.
- Nothing downloads after `just setup`: `MODULE.bazel.lock` is committed and
  builds run with `--lockfile_mode=error`.
- Every new store has its row on `docs/architecture/stores.md` in the commit
  that creates it (ADR 0082), and every new tool or rule set its row on
  `docs/architecture/libraries.md` (`just check local libraries`).
- At a commit: the hook, and the tests of what the commit touches. No
  `just verify local`, no push, no benchmark.
- British English in prose, American spelling in identifiers; no attribution
  line in a commit.

## Review focus

1. A toolchain default slips a flag onto our compiles (apple_support's
   `-fstack-protector`, `_FORTIFY_SOURCE=1`, `-O2`, `-std=c++17`): the
   allow-list test of task 2 names every argument, and allows only the SDK
   and standard library's, Bazel's own and the repeatable-build settings of
   the global constraints, each by name.
2. A test passes with nothing in it: a group with no test file, or a
   `bazel test` that matches no target, fails (task 4, task 7).
3. A must-not-compile case fails for another reason than its warning: its
   control, the same source with the one warning off, must compile (task 6).
4. A canary passes with its sanitizer off: it passes only when the program
   failed and the report names the sanitizer (task 6).
5. A tool that moved (an Xcode update, a new lock) reruns nothing, because
   Bazel does not track a compiler outside the workspace (task 2's identity).

## Departures, as built

Each place the build differs from this plan's text, with its reason. Each is
the agent's call, made while part 1 was built, and kept by its review.

- **Bazel is its own release binary**, pinned by SHA-256 in
  `tools/checksums.txt`, not a pixi package: conda-forge's is a wrapper that
  needs a JDK.
- **Third-party code in `release` gets `-O3 -DNDEBUG`**, and the hardening
  define in every flavour, not only the sanitizer ones: that is what CMake
  gives it.
- **Our `release` compiles carry `-DNDEBUG`**, as CMake's do.
- **The `blas` target sets no define**: CMake puts `SQ_BLAS` and `SQ_LAPACK` on
  no compile line.
- **`sq_group`'s signature**: it takes `isolated_srcs` (a source mapped to the
  libraries it alone sees), in place of a dependency of the whole group on the
  build identity, so the identity reaches `version.cpp` alone. Every group has
  a `:<name>_tested` form, an alias of the plain library for `core` alone, and
  a program links tested copies only, never a plain and a tested copy of one
  group.
- **The compile-outcome tests took three more arguments**:
  `sq_must_not_compile` takes `diagnostic` (Clang names some diagnostics by a
  member of the warning's group) and `same_fault` (other warnings of ours that
  refuse the same fault, off in the control too, as CMake's control does); the
  replays' macro takes `tested_copies` (the groups whose tested copy it links,
  held by a test).
- **`.bazelrc` gained more lines**: `--strip=never` (Bazel strips a program's
  symbols by itself otherwise, a flag no flavour asked for);
  `BAZEL_DO_NOT_DETECT_CPP_TOOLCHAIN=1` and `BAZEL_NO_APPLE_CPP_TOOLCHAIN=1`
  (no stand-in toolchain with flags of its own can be picked);
  `--process_headers_in_dependencies` (without it the `parse_headers`
  actions are made but never run); and a repository cache of its own (a store
  with its row).

---

### Task 1: Bazel in the tools' lock

**Files:**

- Modify: `tools/checksums.txt` (Bazel's release binary for each place, its
  SHA-256 from the release's own `.sha256` file; conda-forge's package is a
  wrapper that needs a JDK and reports 9.3.2, so it is not taken),
  `tools/fetch.sh` (fetch it into `tools/.pixi-bin/` and link `bazel` into
  `tools/bin`, as gitleaks), `validation/_tools.py` (prove it, as gitleaks) and
  its tests, `validation/_stores.py` (the stores' list the page is held to),
  `validation/_libraries.py` (the pinned programs, a fifth source)
- Create: `MODULE.bazel`, `MODULE.bazel.lock`, `.bazelrc`, `.bazelignore`,
  `BUILD.bazel` (empty but for a comment)
- Modify: `.gitignore` (Bazel's `bazel-*` links), `docs/architecture/stores.md`,
  `docs/architecture/libraries.md`, `docs/architecture/setup.md`
- Test: `tests/checks/test_tools_fetch.py` (its list of linked tools),
  `tests/validation/test__tools.py`, `tests/validation/test__stores.py`,
  `tests/validation/test__libraries.py`

**Interfaces:**

- Produces: `tools/bin/bazel` (9.3.3); `.bazelrc` with `startup
  --output_user_root` outside `tools/`, `common
  --lockfile_mode=error`, `common --enable_platform_specific_config`, a fixed
  `--disk_cache` and the size and age limits of its clean-up
  (`--experimental_disk_cache_gc_max_size`, `_max_age`); `.bazelignore` naming
  `build`, `engine/build`, `.venv`, `.venvs`, `tools/.pixi`, `old_python`,
  `_site`, `dist`, `engine/third_party`, `engine/duckdb-python`, `.claude`,
  `.worktrees`, `.superpowers`, `node_modules` (the submodules carry Bazel
  files of their own; they are reached as local repositories instead).

- [x] **Step 1: Write the failing tests**: in `tests/checks/test_tools_fetch.py`
  a test that `fetch.sh` links `bazel` (as it tests `cmake`); in
  `tests/validation/test__stores.py` that Bazel's output base and disk cache
  are stores of the page; in the libraries test that Bazel has a row.
- [x] **Step 2: Run them, see each fail** for the missing link, store and row.
- [x] **Step 3: Pin Bazel's release binary and link it.** Its three lines in
  `tools/checksums.txt`, then `bash tools/fetch.sh`.
- [x] **Step 4: Write `MODULE.bazel`** (`module(name = "sqlearn")`, `bazel_dep`
  on rules_cc, platforms, bazel_skylib, rules_shell and rules_testing at the
  newest versions of the registry), `.bazelrc`, `.bazelignore`, and make the
  lock: `tools/bin/bazel mod deps --lockfile_mode=update`.
- [x] **Step 5: Write the stores' rows** (owner, bound, cleaner: `just clean
  local builds` learns Bazel's output base, by `bazel clean --expunge`, in
  part 7; until then the row says the cleaner is that command typed by hand),
  the libraries' rows, and a section "Bazel, beside CMake until the cut-over"
  in the setup page.
- [x] **Step 6: Verify.** Run: `tools/bin/bazel --version` → `bazel 9.3.3`.
  Run: `tools/bin/bazel build //...` → `Build completed successfully` with no
  target. Run: `just doctor` and `just test local python` → pass.
- [x] **Step 7: Prove a build offline.** `--lockfile_mode=error` pins and does
  not fetch. Fetch everything the build needs (`tools/bin/bazel fetch //...`,
  or `bazel vendor` if fetch does not cover the registry's files), then run
  `tools/bin/bazel build //... --repository_disable_download` → succeeds.
  Write the command into the setup page; `just setup` calls it at part 7.
- [x] **Step 8: Commit**: `build: Bazel 9.3.3 among the pinned tools (#106)`.

### Task 2: Two toolchains with no flag of their own

**Files:**

- Create: `engine/bazel/toolchain/BUILD.bazel`,
  `engine/bazel/toolchain/apple.bzl`, `engine/bazel/toolchain/llvm.bzl`,
  `engine/bazel/toolchain/identity.bzl` (a repository rule),
  `engine/bazel/toolchain/repos.bzl` (repository rules that make each
  compiler outside the workspace visible to `cc_tool`),
  `engine/bazel/toolchain/probe/BUILD.bazel`,
  `engine/bazel/toolchain/probe/hello.cpp`,
  `engine/bazel/toolchain/probe/args_test.bzl`
- Modify: `MODULE.bazel` (register both), `.bazelrc` (`build:llvm`)

**Interfaces:**

- Produces: toolchain `//engine/bazel/toolchain:apple_clang` (the default on
  macOS, the compiler `xcrun` finds under `DEVELOPER_DIR`) and
  `//engine/bazel/toolchain:locked_llvm` (chosen by `--config=llvm`; the clang
  of `tools/.pixi/envs/default`, its own libc++ on macOS as
  `engine/cmake/toolchain-llvm.cmake` sets it, the SDK from `xcrun`). Both
  toolchains define the features `parse_headers` and `layering_check`
  themselves. The repositories `@sq_apple_clang` and `@sq_locked_llvm`
  (`repos.bzl`) hold each compiler for `cc_tool`. The repository
  `@sq_tools_identity` holds one file, the digest of this machine's part of
  `tools/pixi.lock`, of `tools/expected.toml` and of `xcodebuild -version`; both
  toolchains depend on it.
- Produces: `sq_args_test(name, target, allowed)`: an analysis test that fails
  when the C++ compile action of `target` carries an argument outside
  `allowed` (a list of exact arguments and of prefixes).

- [x] **Step 1: Write the failing test.** `probe:hello` is a `cc_binary` of
  one file; `probe:args_test` is `sq_args_test` on it with the allow-list,
  argument by argument: (a) `-isysroot` and its value,
  `-mmacosx-version-min=27.0`, and the include paths of the toolchain's
  standard library; (b) `-c`, `-o`, the source, the object, `-MD`, `-MF` and
  its file, `-I`, `-iquote`, `-isystem` with their paths; (c) `-frandom-seed`,
  `-ffile-prefix-map` or `-fdebug-prefix-map`, `-no-canonical-prefixes`, and
  on macOS `-oso_prefix` on the link and `ZERO_AR_DATE=1` in the archiver's
  environment. Nothing else: no argument outside (a), (b) and (c).
- [x] **Step 2: Run `tools/bin/bazel test //engine/bazel/toolchain/probe:all`**
  → fails: no toolchain of ours is registered (or apple_support's flags are
  listed).
- [x] **Step 3: Write the two toolchains** with `cc_toolchain`, `cc_tool_map`,
  `cc_tool` and `cc_args` of `@rules_cc//cc/toolchains`. No `cc_args` holds an
  optimisation, warning, hardening, `-std` or sanitizer flag; the
  repeatable-build settings are each a `cc_args` named for what it does.
  Define `parse_headers` and `layering_check` on both. Write `repos.bzl` and
  `identity.bzl`, and make each toolchain's tools depend on the identity's
  file.
- [x] **Step 4: Run the probe under both** (`bazel test ...` and
  `bazel test --config=llvm ...`) → both pass; `bazel run` of `hello` prints
  its line under each.
- [x] **Step 5: Prove the identity.** Change one byte of a copy of the
  identity's input in a scratch override (or edit `tools/expected.toml`'s
  comment), build again: `hello` recompiles. Put the file back.
- [x] **Step 6: Commit**: `build: two C++ toolchains for Bazel, no flag of
  their own (#106)`.

If the rule-based rules cannot express a need (a libc++ of the lock on macOS,
`xcrun`), the fallback is a hand-written `cc_toolchain_config` with the
feature `no_legacy_features`; the tests stay the same. If neither gives a
toolchain whose compile line passes the allow-list, stop: this is the pass
mark the index plan names.

### Task 3: The flags and the flavours

**Files:**

- Create: `engine/BUILD.bazel` (the build setting), `engine/bazel/flags.bzl`,
  `engine/bazel/flags_test.bzl`, `engine/bazel/tests/BUILD.bazel`
- Modify: `.bazelrc` (`build:dev`, `build:release`, each with its
  `--platform_suffix`)

**Interfaces:**

- Produces: `//engine:flavor`, a `string_flag` with the values `dev` (default),
  `release`, `debug`, `profile`, `tsan`, `lsan`, `tysan`, `fuzzing`, `coverage`,
  `mutate`; only `dev` and `release` are filled in this part, the others fail
  the build with "not built yet: part 5".
- Produces, in `flags.bzl`: `SQ_COPTS` (a `select` on the flavour: language,
  warnings, floating point, the flavour's own), `SQ_LINKOPTS`, `SQ_DEFINES`,
  `SQ_RAW_COPTS` (as `SQ_COPTS` without `-Wunsafe-buffer-usage`),
  `SQ_THIRD_PARTY_COPTS` (a `select` on the flavour: the build type's defaults
  as CMake's, `-O2 -DNDEBUG`-style in `release` and debug-style in `dev`; in
  the sanitizer flavours their sanitizer flags and the hardening define), and
  `sq_flags_test(name, target, flavor, must, must_not)`: an analysis test,
  under the flavour, of the target's compile arguments.

- [x] **Step 1: Write the failing tests** in `engine/bazel/tests/BUILD.bazel`,
  one `sq_flags_test` a property of the inventory's §5 that is a flag:
  - `no_fast_math`: `must_not = ["-ffast-math", "-Ofast"]`, both flavours;
  - `no_fma_contraction`: `must = ["-ffp-contract=off"]`, both;
  - `strict_warnings`: `must` = the ten warning flags and `-Werror`, plus
    `-Wdocumentation`, `-Wthread-safety`, `-Wunsafe-buffer-usage`;
  - `dev_flavour`: `must = ["-O1", "-g", "-fno-omit-frame-pointer",
    "-ftrivial-auto-var-init=pattern", "-fsanitize=address,undefined",
    "-fno-sanitize-recover=all",
    "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE"]`;
  - `release_flavour`: `must = ["-O2", "-gline-tables-only",
    "-ftrivial-auto-var-init=zero", "-mcpu=apple-m1", "-U_FORTIFY_SOURCE",
    "-D_FORTIFY_SOURCE=3", "-fstack-protector-strong",
    "-mbranch-protection=standard",
    "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST"]`,
    `must_not = ["-fsanitize=address,undefined"]`;
  - `one_optimisation_level`: exactly one `-O` argument on each compile;
  - `cxx23`: `must = ["-std=c++23", "-fvisibility=hidden"]`;
  - `third_party`: on a third-party target (`@catch2`, once task 4 has it),
    `must` = the build type's defaults of each flavour, `must_not` = our
    warning flags and `-Werror`; a sanitizer flavour's case is written with
    it in part 5.
- [x] **Step 2: Run them** → each fails: `flags.bzl` has no flag.
- [x] **Step 3: Write `flags.bzl`** from `warnings.cmake` and `hardening.cmake`
  (inventory §1.3). Where CMake asks the compiler (`-fstack-clash-protection`,
  `-Wlifetime-safety`), write what each of the two toolchains answers today
  and say so in a comment.
- [x] **Step 4: Run them** → pass, with `--config=llvm` too.
- [x] **Step 5: Commit**: `build: sqlearn's flags and flavours for Bazel
  (#106)`.

### Task 4: `sq_group`, the third-party code, and the first three groups

**Files:**

- Create: `engine/bazel/group.bzl`, `engine/bazel/identity.bzl` (the build
  identity's header), `engine/bazel/third_party/BUILD.bazel`,
  `engine/bazel/third_party/{catch2,rapidcheck,cpptrace}.BUILD`,
  `engine/src/{core,raw,crash}/BUILD.bazel`,
  `engine/tests/{core,raw,crash}/BUILD.bazel`
- Modify: `MODULE.bazel` (the three submodules as local repositories)

**Interfaces:**

- Produces: `sq_group(name, srcs, hdrs, deps = [], tests = [], test_deps = [],
  copts = SQ_COPTS, defines = [], test_args = [], data = [])`, giving
  `:<name>` (the static library), `:<name>_module` (every object kept, for
  the module of part 2) and `:test_<name>` (a `cc_test`, `size = "small"`,
  `timeout = "moderate"`, tagged `change`). With no `tests` it fails at
  loading: "a group without a test: say `tests = None` and why".
- Produces: `@catch2`, `@rapidcheck`, `@cpptrace` from
  `engine/third_party/<name>` at the commits `pins.cmake` names, compiled with
  `SQ_THIRD_PARTY_COPTS` (what CMake gives them today, none of our warnings),
  cpptrace with the back-ends of
  `engine/cmake/cpptrace.cmake` and no libdwarf or zstd.
- Produces: `:build_identity` in `engine/src/core`, the header on
  `version.cpp`'s include path alone, with the compiler's own version string.

- [x] **Step 1: Write the groups' BUILD files first** (they are the failing
  test: `bazel test //engine/src/...` fails on the missing macro), with the
  sources, the dependencies and the tests of the inventory's §1.1: `core` (no
  dependency), `raw` (on `core`; `SQ_RAW_COPTS`; without the BLAS and LAPACK
  files, which task 5 adds), `crash` (on `core`, `raw`, cpptrace;
  `SQ_CRASH_TEST_HOOKS` on the test's build of it alone).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/...` → fails: no
  `sq_group`.
- [x] **Step 3: Write `group.bzl`, `identity.bzl` and the third-party BUILD
  files.**
- [x] **Step 4: Run** `tools/bin/bazel test //engine/...` and with
  `--config=release` → `test_core`, `test_raw`, `test_crash` pass. Compare each
  program's count of cases and assertions with CMake's: after `just test local
  engine` has built them, run each program itself
  (`engine/build/dev/test_core`, which prints Catch2's totals), and read
  Bazel's from each test's log; the counts are equal but for the files task 5
  adds.
- [x] **Step 5: `layering_check` and `parse_headers` on**, per package, with
  `package(features = [...])` in our own BUILD files, never globally in
  `.bazelrc`, so they do not reach the third-party repositories; fix what they
  find by declaring the dependency, never by turning one off.
- [x] **Step 6: A pins test**: `engine/bazel/tests:pins_test` (a `sh_test`)
  fails when a submodule's HEAD is not the commit of `engine/cmake/pins.cmake`.
  It reads git's state, which is no declared input, so it is tagged
  `external`: Bazel then runs it every time (it takes a moment). See it fail
  on a scratch copy with one pin changed.
- [x] **Step 7: Commit**: `build: the core, raw and crash groups under Bazel
  (#106)`.

### Task 5: BLAS, LAPACK, and the gram and linalg groups

**Files:**

- Create: `engine/bazel/blas/BUILD.bazel`,
  `engine/src/{gram,linalg}/BUILD.bazel`,
  `engine/tests/{gram,linalg}/BUILD.bazel`, `engine/bench/BUILD.bazel` (the
  hardening-modes library alone)
- Modify: `engine/src/raw/BUILD.bazel`, `engine/tests/raw/BUILD.bazel`

**Interfaces:**

- Produces: `//engine/bazel/blas:blas`, on macOS `linkopts = ["-framework",
  "Accelerate"]` with the defines `SQ_BLAS` and `SQ_LAPACK` that CMake gives;
  on any other system it fails with "Linux is part 4".
- Produces: groups `gram` and `linalg` (each on `core`, `raw`);
  `SQ_LINALG_VARIANTS` on the tests' builds of `raw` and `linalg` alone;
  `:hardening_modes`, three files each with its own `_LIBCPP_HARDENING_MODE`
  and the flavour's define taken off.

- [x] **Step 1: Write the BUILD files** with `raw`'s `blas.cpp`, `lapack.cpp`
  and its four further tests, `gram`'s `test_moments`, `linalg`'s three tests.
- [x] **Step 2: Run** → fails on the missing `blas` target.
- [x] **Step 3: Write `blas/BUILD.bazel`** and the hardening-modes library.
- [x] **Step 4: Run** `tools/bin/bazel test //engine/...` in `dev` and
  `release` → five group tests pass; each one's cases and assertions equal
  CTest's.
- [x] **Step 5: Commit**: `build: the gram and linalg groups under Bazel, on
  Accelerate (#106)`.

### Task 6: The tests that are builds, the canaries and the replays

**Files:**

- Create: `engine/bazel/compile_test.bzl`,
  `engine/tests/must_not_compile/BUILD.bazel`,
  `engine/tests/canary/BUILD.bazel`, `engine/tests/canary/expect_finding.sh`,
  `engine/fuzz/BUILD.bazel`

**Interfaces:**

- Produces: `sq_must_not_compile(name, src, warning, deps)`: two tests,
  `<name>` (passes when the compile fails) and `<name>.control` (the same
  source with `-Wno-<warning>`, passes when the compile succeeds), both with
  our flags in full, the hardening define included.
- Produces: `sq_canary(name, src, sanitizer)`: a test that passes only when
  the program exits non-zero and its output holds the sanitizer's report.
- Produces: `:replay_<target>` for `parse_version`, `moments` and `linalg`,
  each with every file of `engine/fuzz/corpus/<target>/` as data and as an
  argument; `:fuzz_<target>_objects`, the fuzz targets' sources compiled in
  every flavour.

- [x] **Step 1: Write the BUILD files**: the four must-not-compile cases
  (conversion, fallthrough, buffer, dangling), the `asan` and `ubsan` canaries
  of `dev`, the three replays with their labels (`core`, `gram`, `linalg`).
- [x] **Step 2: Run** → fails on the missing rules.
- [x] **Step 3: Write `compile_test.bzl`** (from the prototype's, which passed
  its first version for the wrong reason: read its report's note), the canary
  rule and the replays.
- [x] **Step 4: Break each on purpose and see it fail**: a must-not-compile
  source made to compile; a control made to fail; a canary built with its
  sanitizer off (`--config=release`: the canaries exist in `dev` alone, so
  give one a copy without the flag in a scratch target); a corpus file
  removed from a replay's data.
- [x] **Step 5: Run** `tools/bin/bazel test //engine/...` → all pass.
- [x] **Step 6: Commit**: `test: must-not-compile, the canaries and the corpus
  replays under Bazel (#106)`.

### Task 7: The same tests as CTest, and the pass mark

**Files:**

- Create: `engine/bazel/tests/parity.sh` (run by hand in this part: it reads
  CMake's build, which goes in part 7)
- Modify: `docs/plans/2026-12-03-bazel.md` (the measurements, the compile
  lines' differences, the tick),
  `docs/architecture/setup.md`, `HANDOFF.md`

**Interfaces:**

- Consumes: every target of tasks 4 to 6.

- [x] **Step 1: Write `parity.sh`**: it lists CTest's tests of the `dev` and
      `release` presets
      (`ctest --test-dir engine/build/<preset> --show-only=json-v1`) and Bazel's
      (`bazel query 'tests(//engine/...)'`), and prints each CTest test with no
      Bazel twin. The twins: `test_<group>`; each must-not-compile case and
      control; `canary.<sanitizer>`; `replay_<target>`. Known and listed in the
      script as not in this part: `sqllogic` (part 2), `tysan_hook.*` and the
      `tsan`, `lsan`, `tysan` canaries (part 5).
- [x] **Step 2: Run it** → it names none but the listed ones. A test of the
  script itself: with one Bazel target renamed in a scratch copy, it names the
  missing twin and exits 1.
- [x] **Step 3: Measure the pass mark**, the machine's load noted (`uptime`):
  `time tools/bin/bazel test //engine/...` cold; a second time with nothing
  changed, the server warm (under 5 s); after one changed line of
  `engine/src/core/parse_version.cpp` (which tests ran: `test_core` and
  `replay_parse_version` alone, which rests on the repeatable-build settings
  of task 2: without them a relink changes the other programs' bytes and
  their tests rerun); the same three for `just test local engine`, for
  comparison. Write the numbers into the index plan's "Measured".
- [x] **Step 4: Set the compile lines beside CMake's**, once: one compile
  line a group, from Bazel (`dev` and `release`) beside the same file's from
  `engine/build/dev/compile_commands.json` and
  `engine/build/release/compile_commands.json`. List every difference, each
  explained, in the index plan's "Measured". The reference for the flags stays
  the must and must-not lists of task 3, taken from the CMake files.
- [x] **Step 5: Zero tests is a failure**: `tools/bin/bazel test
  //engine/src/core:none_such` and a pattern matching no test exit non-zero;
  note the exit codes in the setup page.
- [x] **Step 6: Update `HANDOFF.md` and tick part 1** in the index plan, with
  what part 2 should know (anything the toolchains or the macro could not do).
- [x] **Step 7: Commit**: `docs: part 1 of the move to Bazel, measured
  (#106)`.

If the second run with nothing changed and the server warm takes 5 s or
more, or a toolchain's compile line cannot
pass task 2's allow-list, part 1's pass mark is missed: stop, and write what
was found under "Waiting on Tomas" in the index plan.
