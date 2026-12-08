---
type: plan
tags: [bazel, build-system, sanitizers, flavours, leaks, benchmarks, full-tier]
summary: "Plan of part 5a of the move to Bazel, the first half of the full tier's proofs: the leftovers parts 1 to 4 handed on, the runner's bookkeeping, AddressSanitizer's file and line, the eight flavours of CMake's presets, the sanitizers with their canaries and options, macOS's leaks and the benchmark programs. It holds the constraints, rulings and files both halves share; part 5b follows it on the same branch."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0086-no-bot-opens-update-pull-requests.md, docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md, docs/architecture/stores.md]
---
# The move to Bazel, part 5a: the flavours and the sanitizers

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [x]`) syntax for tracking.

**Part 5's goal:** every proof of the full tier runs under Bazel beside the
untouched CMake build, passes on today's tree and fails on a planted fault of
its kind, and one command runs the full tier, on this Mac and on both Linux
places (spec §8's row 5). Twelve tasks are past one plan's size, so part 5 is
two plans, run one after the other on the one branch `bazel-part-5`, in one
nested session: **this one, 5a** (tasks 1 to 6), then
[**5b**](2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md) (tasks 7 to
12). The tasks keep one numbering across both.

**5a's goal:** the leftovers parts 1 to 4 handed to part 5, done; the runner's
bookkeeping that every later run reads; AddressSanitizer's reports with file
and line; the flavours `debug`, `profile`, `tsan`, `lsan`, `tysan`,
`fuzzing`, `coverage` and `mutate` written and held by their flags tests; the
sanitizers' tests with their canaries and options, dev's leak check proven on
both systems, TypeSanitizer's hook; macOS's `leaks` on the release programs;
the benchmark programs, built and never run.

**Architecture:** first, on this Mac, what parts 1 to 4 left (small, and two
of them the runner's bookkeeping). Then the flavours, written once in
`engine/bazel/flags.bzl` as part 1 wrote `dev` and `release`, each held by
its flags tests; then what runs in them: the sanitizers' tests and the leak
checks, through one launcher that puts each flavour's options before the
user's. 5b then builds the heavier proofs on these flavours.

**Tech stack:** Bazel 9.3.3, rules_cc 0.2.29, rules_python 2.5.2, Xcode's
clang and the locked LLVM 23.1.6 (its `llvm-symbolizer`, `dsymutil`,
`llvm-objdump`, the sanitizers' runtimes), nanobench (its submodule, the pin
of `engine/cmake/pins.cmake`), macOS's `/usr/bin/leaks`, GitHub Actions
(`bazel.yml`).

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5, §6.3, §6.5,
§6.9, §6.10 and §8's row 5;
[the inventory](../../specs/archived/bazel-inventory.md), §1.1 (the canaries,
the tysan hook, fuzz, bench), §1.2, §1.3, §2.2, §2.3, §5 and §8.6;
[the index plan](2026-12-03-bazel.md), "What each later part must settle" (part
5, its "From part 2" and "From part 3" items, and "Part 5, from part 4"), "Found
by part 1's review" (finding 1), "Left by the part's reviews" (part 3's
`slow_only`), the rule on work built early, and "Waiting on Tomas".

The sections below up to "The files" are shared: 5b refers to them and does
not repeat them.

## Global constraints

- Work on the branch `bazel-part-5` of this checkout, cut from `main` at
  `83c98e8` or later (part 4 merged). One controller in the checkout
  (`HANDOFF.md`'s trap). The CMake build, its presets, `pyproject.toml`,
  `just/`'s recipes and the old workflows are not changed; the drivers in
  `validation/` (`_coverage.py`, `_mutate.py`, `_fuzz.py`) gain a way to read
  Bazel's programs beside CMake's, and keep CMake's until part 7 deletes it.
  `validation/` and `tests/` change only where a task names the file.
- A test file of fate R (`tests/engine/test_sanitizers.py`,
  `tests/engine/test_coverage.py`) is not edited: the old commands still run
  it. Each of its properties (inventory §5) gets a Bazel home in this part,
  named in "Properties retired" or beside the property in the index plan;
  the files are deleted with CMake at part 7. Their `not_ported` reasons in
  `tests/engine/BUILD.bazel` ("rewritten at part 6") are corrected to say
  part 5 gave the properties their homes and part 7 deletes the files.
- No benchmark is run (ADR 0072). Task 6 builds the benchmark programs; no
  target runs one, and no check does.
- A new rule set, tool, package or action needs Tomas: rules_fuzzing (task 8)
  and Mull's fetch by Bazel (task 9) are the two this plan may bring. Each is
  the agent's call, taken only on the condition its task states, and listed
  under "Waiting on Tomas". Nothing else new: no new Python package, no new
  locked tool, no new action (ADR 0001, 0084, 0086).
- Every new store (the sanitized DuckDB's ccache, Mull's download if it moves
  into the repository cache, any folder a run command writes) has its row on
  `docs/architecture/stores.md` in the commit that makes it (ADR 0082).
- Linux is built and tested on GitHub alone (ADR 0083). A step that needs a
  run says so with **[GitHub]**. Tomas has authorised, for this part, the
  pushes of `bazel-part-5` and the runs of `bazel.yml` on it that the tasks
  need, ADR edits, `just verify local` at the end, and the merge into `main`
  once the pass mark is met and a whole-branch review is clean (`HANDOFF.md`,
  his word of 2026-12-04): nothing here asks before a push. No push to `main`
  but the merge; no tag, no release, no `verify.yml`, no `run.yml`. A scratch
  commit for a break on purpose has a commitlint subject (`test: break ... on
  purpose (#106)`) and is undone by `git revert`, checked exact.
- Runs are started and watched as part 4's were (its plan, "How runs are
  started and watched"): the run's id from `gh run list --workflow bazel.yml
  --branch bazel-part-5`, never from `gh workflow run`'s answer; `gh run watch
  <id> --exit-status --interval 60` in the background; a failed run read
  before another starts; both places started together.
- macOS stays green: at every commit that touches a Bazel file,
  `tools/bin/bazel test --test_tag_filters=-full //engine/... //tests/...` on
  this Mac passes, as many as before plus the new ones; the old commands stay
  the judge (`just test local engine`, `just test local python`, and for
  task 7 `just test local sanitize`).
- Every new `select` on the place comes from `engine/bazel/platforms.bzl`
  (`sq_by_place`), whose message ends "Windows waits for #89";
  `one_home_test` holds what is written once.
- Nothing downloads after the fetch a task names: builds with
  `--lockfile_mode=error`, tests with the network off. Each new repository
  (`@nanobench`, task 6; `@sq_mull`, task 9; rules_fuzzing only if task 8
  keeps it) updates `MODULE.bazel.lock` (`tools/bin/bazel mod deps
  --lockfile_mode=update`), its diff read (that repository's entries alone),
  in the commit that adds the repository.
- At a commit: the hook, the tests of what the commit touches, `just fmt local
  all` before it. No `just verify local` until the end (the main session's).
- Commit messages `type: ... (#106)`, the subject and each body line at most
  72 characters, no attribution line. British English in prose, American
  spelling in identifiers.

## Settled before this plan (for 5a and 5b)

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong. The first four are the ones he should read first.

- **The pass mark, read for each proof.** Spec §8's row 5: "each proof passes
  on today's tree and fails on a planted fault of its kind; the full tier's
  command passes". A proof's kind and its planted fault:
  - a sanitizer flavour (`tsan`, `lsan`, `tysan`, dev's leak check under the
    locked LLVM, the sanitized SQL tests): its canary, a program holding the
    one fault, must fail with the report; and the fault planted in a group's
    source (a race, a leak, an aliasing violation, a buffer overflow reached
    from SQL) fails the group's test in that flavour, then is taken out;
  - `leaks`: a leak planted in a group's source fails its target;
  - fuzzing: a crash planted behind an input the corpus reaches in seconds
    fails the fuzz test, naming the input;
  - Mull: a test that kills a mutant, deleted, fails the run with the
    survivor named;
  - each coverage gate: a source no test reaches, added, takes the lines
    below the floor or is named unmeasured;
  - the benchmark programs and the `debug` and `profile` flavours: no
    proof runs them; their planted fault is a flag (`-ffast-math` on a
    benchmark, `-O2` in `debug`), which their flags tests fail.
  Rests on: spec §8; the canaries and must-not-compile cases of part 1, the
  same pattern. Costs: a planted fault is weak evidence where it is a stand-in;
  each task names its own.
- **Which proofs run where, as today.** On macOS: every flavour and proof
  above. On Linux (GitHub): `release`, `tsan`, `lsan`, dev's leak check (the
  locked Clang is Linux's one compiler, so it is `dev` itself there), the
  Python tests on 3.13 and 3.14, the slow twins, the wheel's checks. `tysan`,
  the sanitized SQL tests, `leaks`, fuzzing, Mull and both coverage gates stay
  macOS's alone, as `just/test.just` and `validation/_places.py` have them
  today (inventory §1.7 and §2.2: `systems=macos`). Rests on: today's places;
  spec §6.5 ("on macOS alone as today"). Costs: a fault that only Linux's
  libstdc++ shows to TypeSanitizer or Mull is unseen, as today.
- **The full tier's command is `engine/bazel/full.sh`**, a script, not a
  `just` recipe: `just` moves to Bazel at part 7, and until then the old
  `just verify local deep` keeps its meaning. The script runs, one Bazel
  command a row, every row of the place it runs on (`--place
  macos|linux`), each with `--nocache_test_results` and no tag filter, so no
  test answers from the cache while every compile and link may (spec §5);
  every row runs even when one fails, and it ends with a table of each row,
  passed or failed, and the time it took, as the old commands' closing table.
  Its rows are in one list at its top, which `full_rows_test` reads beside
  `.bazelrc` (every flavour's `--config` has its row, or is named as having
  none and why). Part 7's `just verify local deep` calls it. Costs: until
  part 7 two commands answer "the full tier"; the old one stays the judge.
- **`--config=llvm` still builds in the folder of the flavour it names**
  (part 2's finding): `dev` under the locked LLVM and under Xcode's clang share
  `darwin_arm64-fastbuild-dev`, so a switch between them recompiles our
  objects (Bazel's disk cache answers each from its own entry: the compiler's
  path is in each action's key, so nothing wrong is served). The flavours that
  need the locked LLVM on macOS (`lsan`, `tysan`, `fuzzing`, `coverage`,
  `mutate`) fail under Xcode's clang with `Fix: --config=llvm
  --config=<flavour>`, by one `select` in `flags.bzl`, never silently with
  another compiler; `.bazelrc`'s `--config=<flavour>` keeps to the suffix
  alone (spec §6.3). The alternative, a folder of its own for the locked
  LLVM's `dev` (a flavour `llvm_dev`), is not taken: spec §6.3 names the
  flavours, and the recompile costs about 40 s cold, seconds from the disk
  cache. **Flagged for Tomas.**
- **The flavours are written from `hardening.cmake`, line by line** (lines
  156 to 291; the inventory §1.3), as part 1 wrote `dev` and `release`:
  `debug` (`-O0 -g -ftrivial-auto-var-init=pattern`), `profile` (release with
  `-g -fno-omit-frame-pointer`), `tsan`, `lsan`, `tysan` (CMake's
  `SQ_DEBUG_OPTIONS`, `-O1 -g -fno-omit-frame-pointer
  -ftrivial-auto-var-init=pattern`, the `_DEBUG_OPTIONS` that `dev` takes in
  `flags.bzl`, not the `debug` flavour's `-O0`, with their sanitizer and
  `-fno-sanitize-recover=all`), `fuzzing` (dev's
  sanitizers with `fuzzer-no-link`), `coverage` (`-O0 -g
  -ftrivial-auto-var-init=pattern -fprofile-instr-generate
  -fcoverage-mapping`, the link `-fprofile-instr-generate`), `mutate` (`-O0 -g
  -grecord-command-line -ftrivial-auto-var-init=pattern` with Mull's plugin
  and `mull.yml`'s digest). Third-party code gets each flavour's sanitizers and
  the hardening define (`sq_flavor_everywhere`), and its build type's
  defaults, Debug's for every flavour but `release` and `profile`.
  `-fno-sanitize=type` on cpptrace under `tysan` (`cmake/cpptrace`, lines
  57-59). On Linux: `tsan`, `lsan`, `debug`, `profile` and `release` alone, the
  others failing there with the place's message. Rests on: spec §6.3; part
  1's `flags.bzl`.
- **The sanitizers' options go before the user's, who wins** (inventory §5,
  `test_a_flavours_options_go_before_the_users`, `..._wins_over_the_flavours`).
  Each test program of a sanitizer flavour, and each canary, runs through one
  launcher, `engine/bazel/sanitizer_env.sh`, which sets `NAME=<the flavour's
  options>:<what the environment had>` for each of the flavour's entries
  (`TSAN_OPTIONS=halt_on_error=1`, `TYSAN_OPTIONS=halt_on_error=1`,
  `ASAN_OPTIONS=detect_leaks=1` under the locked LLVM's `dev`) and then
  `exec`s the program. A user's `--test_env=TSAN_OPTIONS=...` is what the
  environment had. Task 5 first tries Bazel's own `env` attribute; it is kept
  only if a test shows the user's value appended after the flavour's, not in
  its place. Costs: one `sh_test` around each program in those flavours, so a
  test target's kind differs by flavour; `sq_group` hides it.
- **Dev's leak check, proven on both systems.** CMake's `dev` gives
  `ASAN_OPTIONS=detect_leaks=1` and the canary `lsan` wherever the compiler
  is the locked LLVM (`hardening.cmake`, lines 177-184;
  `engine/tests/CMakeLists.txt`, lines 70-77): on macOS under `llvm-dev`, on
  Linux always. On Linux the leak check is already on under Bazel:
  `dev` builds with `-fsanitize=address` (`flags.bzl`'s `_dev`), and
  AddressSanitizer's leak check is on by default on Linux x86-64 and arm64.
  What Linux lacks is `canary_lsan`, the proof that it fires. On macOS the
  locked LLVM's AddressSanitizer leaves it off unless asked, so
  `--config=llvm`'s `dev` lacks both the option and the canary. Task 5 adds
  both wherever the compiler is the locked LLVM: the option (on Linux it
  restates the default, so both systems ask the same, as CMake does) and the
  canary, in the by-change tier on Linux (it is `dev` there) and under
  `--config=llvm` on macOS. Costs: none beyond today's; no new leak finding
  is expected on Linux.
- **The sanitized DuckDB is DuckDB's step in a configuration of its own** (spec
  §6.5; part 2's item): a second target, `//engine/bazel/duckdb:step_sanitized`,
  the same rule and project, reached by a transition that sets the suffix to
  `sanitize` and the compiler to the locked LLVM, so it lands in
  `darwin_arm64-fastbuild-sanitize-ST-<hash>` (a Starlark setting changes, so
  the folder is its own: wanted here, since it is a second DuckDB, never the
  release's). CMake's preset gives it the `dev` flavour's sanitizers
  (`-fsanitize=address,undefined -fno-sanitize-recover=all`) on every object,
  DuckDB's included, with Release's levels on DuckDB
  (`engine/sqllogic/CMakeLists.txt`, lines 41-58); the step passes the same
  through `CMAKE_C_FLAGS` and `CMAKE_CXX_FLAGS`, which `step_flags_test`'s twin
  holds. **Its ccache is a store of its own**,
  `~/.cache/sqlearn/duckdb-sanitize-ccache` (2 GiB), so the release's 2 GiB
  never evicts the sanitized objects or the reverse (ccache's compiler check
  would keep them apart in one store, but not their bound). The extension, the
  registration and the runner are compiled and linked by Bazel in that
  configuration, as the release's are. macOS alone, full tier. Rests on: spec
  §6.5; part 2's step. Costs: about 11 minutes cold on this Mac (inventory §2.2,
  CMake's), 1.5 GB of disk, a new store row.
- **Each tool the spec calls unproven is tried, and the trial decides.**
  - **`bazel coverage`** (task 10) is kept for the C++ gate if, on this Mac
    with the locked LLVM, it gives one merged profile of every C++ test in
    `coverage` (`--experimental_use_llvm_covmap`,
    `--experimental_generate_llvm_lcov`, `LLVM_PROFDATA` and `LLVM_COV` the
    locked ones), whose totals for `engine/src/` outside `bindings/` equal
    today's `_coverage.py` run on the same tree to the line. Otherwise the
    driver stays: a full-tier test, `//engine:coverage_test`, runs every
    program of the `coverage` flavour with `LLVM_PROFILE_FILE` in
    `TEST_TMPDIR`, and `_coverage.py` merges and gates as today, from Bazel's
    programs. The floor (95) and the unmeasured-source rule stay in
    `_coverage.py` either way.
  - **rules_fuzzing** (task 8) is kept if, on macOS with the locked LLVM, its
    `cc_fuzz_test` links our three targets with libFuzzer and our flavour's
    sanitizers, its regression test runs the kept corpus, it brings no package
    outside `uv.lock` (if its launcher's Python dependencies come by a
    `pip.parse` of its own, as the agent recalls and the trial checks, they are
    outside it) and no flag of its own reaches our objects. Each of those is
    checked by the trial, and any one failing keeps the driver: a
    `fuzz_<target>` `cc_binary` in the `fuzzing` flavour with
    `-fsanitize=fuzzer`, a full-tier test that fuzzes a scratch copy of the
    corpus, and `_fuzz.py`'s cap. The agent expects the driver to stay (the
    inventory's §8.6: no macOS support stated). **Flagged for Tomas if kept**: a
    new rule set.
  - **Mull** (task 9) has no Bazel rules; "under Bazel" is the `mutate`
    flavour compiled by Bazel with Mull's plugin as a declared compiler input
    and `engine/mull.yml` as another, and `_mutate.py` run by a full-tier
    test on Bazel's `test_core` and `test_raw`. Kept if its verdict on
    today's tree equals the CMake run's (the same mutants, the same
    survivors). `mull.yml` being a declared input of every compile replaces
    CMake's digest define and its ccache off switch: an edit recompiles,
    Bazel's cache never serves a mutant of an older config. The define
    `SQ_MULL_CONFIG_SHA256` stays on the line until the trial shows the plugin
    reads nothing else. Two things CMake got for free must be given: Mull's
    plugin finds `mull.yml` by walking up from the compile's working folder,
    which under Bazel is the execution root, where no `mull.yml` lies (the
    declared one is `engine/mull.yml` below it), so each `mutate` compile
    gets `MULL_CONFIG` naming the declared file in its environment (a
    toolchain feature's `env_set`, or `--action_env` in `build:mutate`: task 9
    says which); and `mull.yml`'s `includePaths: ".*/engine/src/.*"` matches
    an absolute path, where Bazel names `engine/src/...` relative to the
    execution root, so task 9 reads which path the plugin matches (the
    source's as given, or the debug information's, which `-ffile-prefix-map`
    rewrites) and makes the patterns match CMake's form and Bazel's (as
    `(^|.*/)engine/src/.*`), held by a test that core's `mutate` objects hold
    mutants and the bindings' none.
- **Mull's two files are fetched by a repository rule, with the pins of
  `just/fetch.just`** (version 0.39.1, the runner's and the plugin's SHA-256),
  the same download as `just fetch local mull` and the same patch step
  (`install_name_tool` to the locked LLVM's libraries, `codesign`), into
  Bazel's repository cache, macOS alone. The pins are written in
  `engine/bazel/toolchain/mull.bzl`, and a test holds them equal to
  `just/fetch.just`'s (`mull_pins_test`, which reads that file as data):
  `just/` is not changed in this part. Rests on: inventory §2.3, fate (d) of
  `fetch mull`. Costs: a second copy of Mull until part 7 deletes
  `engine/build/mull/` and the recipe's pins. **Flagged for Tomas**: the same
  tool, fetched by a new path.
- **The benchmark programs are Bazel targets, never tests** (spec §6.12,
  ADR 0072): `bench_buffer`, `bench_hardening` and `bench_linalg`, linked in
  `release` and `profile` alone (incompatible elsewhere, as CMake builds them
  in those presets alone), with nanobench from its submodule
  (`new_local_repository`, like Catch2's, at the pin of `pins.cmake`, which
  `pins_test` gains). They are `cc_binary`s, not `manual` (a `manual` target
  is left out of `//engine/...` and `:all`): `target_compatible_with` keeps
  them to `release` and `profile`, so a build of `//engine/...` skips them as
  incompatible in `dev` and builds them in `release`. `full.sh`'s release row
  builds `//engine/bench:all` by name before its tests. `bench_hardening` is
  macOS's alone: it measures libc++'s hardening modes, as `:hardening_modes`
  does. Part 7 points the bench queue at them.
- **The canaries run in each flavour that carries their sanitizer, and a test
  says so** (part 1's review; only `parity.sh` held it): `canaries_test`, an
  analysis test of each flavour, lists which canaries are compatible there,
  so a `select` that skips one where its sanitizer is on fails.
- **A group may have no tests in one flavour, said in its `sq_group`**: the
  crash group's test is incompatible under `tysan` and its cases
  `~[signals]` under `tsan` (inventory §1.1), each by an argument of
  `sq_group` with its reason, so no group leaves one out unseen;
  `crash_out_of_tysan_test` holds that crash alone is left out of `tysan`,
  `crash_out_of_leaks_test` that it alone is left out of `leaks` (inventory
  §5).
- **The headers' `_virtual_includes` paths**: llvm-cov names a group's
  header by the path the compile read it under
  (`bazel-out/.../_virtual_includes/<group>/<group>/x.hpp`), which the
  coverage gate's filter on `engine/src/` misses. Task 10 maps them back
  (`llvm-cov -path-equivalence`, or the driver's own mapping), and a case of
  `test__coverage.py`'s Bazel twin holds that a header's lines count under
  its source path. `-Iengine/src` in place of `strip_include_prefix` is not
  taken: it changes every group's compile line, which part 1's tests hold,
  and the layering check reads the virtual folders. clang-tidy's filter is
  part 6's, with this mapping to copy.
- **Part 4's leftovers on the runner, first** (task 2): `changed` prints the
  first paths it counts, the `external` tests are tagged `no-cache` and a
  two-run probe proves `changed=false`; a check fails a run whose skipped
  (incompatible) targets on Linux are not the expected list. Each later run
  of this part leans on them. The branch's first run restores `main`'s entry
  (the default branch's; part 4's merge left `main` cold on each place,
  "Part 5, from part 4"), so it is cold: about 14 minutes of DuckDB's step on
  x64, 7 on arm64, before anything of this part.
- **Python 3.13 and 3.14 on Linux, from the hub as on macOS**: `pip.parse`
  reads `uv.lock` for the host's platform, and rules_python's 3.13 and 3.14
  toolchains are fetched only when a build resolves to them. If
  `--lockfile_mode=error` refuses (the module extension's facts for those
  interpreters on Linux), the workflow's `lock` input updates the lock on the
  runner and the agent commits it after reading the diff, which must add
  Linux's facts and change nothing of macOS's (part 4's way).
- **The Python coverage gate is a target of its own** (part 3's item), not
  `bazel coverage` over the 52 targets: each target runs from a copy of its
  files in `TEST_TMPDIR`, so coverage.py's file names differ a target, and
  the floor is of the whole suite, not of one file's tests. So
  `//tests:coverage_test` (full, 3.12, macOS) runs the whole by-change suite in
  one pytest under pytest-cov with `[tool.coverage.report]`'s floor, from one
  copy of every file the targets declare. Task 10 first tries `bazel
  coverage --combined_report=lcov` over `//tests/...` and keeps it only if its
  total for `src/sqlearn` equals today's `just test local coverage`'s
  Python gate to the line. Costs: in the full tier, every Python test runs
  twice on 3.12 (once by its target, once under coverage), about 5 minutes on
  this Mac.
- **`slow_only`'s size**: a `slow_only` target takes the `size` it is given
  (part 3's minor), `large` by default only for a slow twin, so
  `test_steady_memory_slow`'s timeout is its own.
- **The full tier on the runner** (task 11): `bazel.yml` gains an input
  `tier` (`change` by default, or `full`), which runs `engine/bazel/full.sh
  --place linux` in place of the by-change test step; the cache's prune runs
  after a whole by-change run alone, as now, since a full run reads other
  configurations' files and would prune none it needs. Costs: a full run
  about 40 to 60 minutes a place, measured in task 11 (each sanitizer
  flavour recompiles our groups and links their tests; DuckDB's step is not
  in those flavours).

## Not in this part

Each item the index plan hands to part 5 that this plan does not build, with
where it goes:

- **The crash report's deselection and the module's map at a `{cache_tag}`**
  (part 3's task 8): its subject, `owner_of_object` reading CMake's object
  paths, goes at part 7, where the deselection is lifted; the index plan
  already gives it to part 7's `tests/conftest.py` item. Listed here because
  its text sits in part 5's area; moved to part 7's list in task 12.
- **clang-tidy's filter of the `_virtual_includes` paths**: part 6, with the
  per-file checks (spec §6.8); task 10's mapping is the one to copy.
- **`_audit-groups` and the coverage wheel** (inventory §2.2, fate d): never
  run in earnest, deleted at part 7 with `_audit`.
- **The bench queue on Bazel's programs** (`_bench`, `_queue`, `_profile`):
  part 7, which cuts `just` over; part 5 builds the programs only.
- **The six `external` tests narrowed to declared filegroups**: part 7, if he
  wants part 4's mark as written.
- **`just verify local deep` on Bazel, `sweep`, `dry=`**: part 7.
- **The MSVC leak canary and Windows' flavours**: part 8 (#89).
- **A cold proof, every cache emptied first**: by hand before a release (spec
  §5), not a part's.

## What this part asks of the machine and the network

- **This Mac**: every task's macOS checks; warm runs of `//engine/...
  //tests/...` in several configurations, minutes each; one cold build of
  the sanitized DuckDB (about 11 minutes, 1.5 GB), told before it starts; the
  coverage and Mull trials (Mull's run about 1 to 2 minutes, the coverage
  build a few); fuzzing at most 60 s a target a run. The flavours add our
  objects once each (about 40 s cold each, `dev`'s measure): about 6 GB more
  in Bazel's output base and the disk cache's 10 GiB bound, watched in task
  12. No benchmark.
- **The network, from this Mac**: Mull's two files (task 9), by the pins
  already in `just/fetch.just`; rules_fuzzing and what it fetches, for its
  trial alone, deleted with the trial if it is not kept (task 8). From the
  runners: what part 4 fetched, and rules_python's 3.13 and 3.14 for Linux
  with the lock's wheels for them.
- **GitHub**: about 20 to 30 dispatches of `bazel.yml`, each of both places
  (40 to 60 runs), each ending in `clean.yml`; about 10 pushes of the branch,
  each starting `checks.yml`; 25 to 40 runner-hours, free (a public
  repository). The entry's size watched against part 4's 2 GB bound: a full
  run adds each Linux flavour's objects, so task 11 measures it, and past 2 GB
  it is brought to Tomas before the next save.

## Review focus

1. **A proof passes having run nothing**: a canary skipped where its
   sanitizer is on, a flavour whose sanitizer never reached the link, a
   fuzz test that ran no input, a coverage gate that measured no file, Mull
   that built no mutant. The canaries' test (task 1), each flavour's flags
   tests (task 4), each proof's planted fault, and each driver's "nothing
   ran" refusal (part 1's rule: a build with no test fails).
2. **Half a program sanitized**: third-party code or DuckDB without the
   flavour's sanitizer gives false reports and misses. The flags tests of
   `SQ_THIRD_PARTY_COPTS` in each flavour; `step_sanitized_flags_test`.
3. **A cached answer where the full tier asked for a fresh one**:
   `full.sh` passes `--nocache_test_results` on every row, which
   `full_rows_test` holds; the `external` tests are `no-cache`.
4. **The user's sanitizer options lost, or the flavour's**: the launcher's
   two cases.
5. **A Linux run that lost a check**: the incompatible-skip check (task 2),
   `canary_lsan` proving dev's leak check on Linux (task 5).

## The files

| Path | What it is |
|---|---|
| `engine/bazel/flags.bzl`, `engine/BUILD.bazel`, `.bazelrc` | the eight flavours, their settings and configs |
| `engine/bazel/flags_test.bzl`, `engine/bazel/tests/BUILD.bazel` | each flavour's flags tests; `canaries_test`, `full_rows_test` |
| `engine/bazel/group.bzl`, `engine/bazel/compile_test.bzl` | a flavour's tests (the launcher, the flavours a group's test leaves), the canaries of each sanitizer |
| `engine/bazel/sanitizer_env.sh` | the sanitizers' options before the user's |
| `engine/tests/canary/BUILD.bazel`, `engine/tests/tysan/BUILD.bazel` | the canaries; TypeSanitizer's hook and its two tests |
| `engine/bazel/toolchain/` (`BUILD.bazel`, `llvm.bzl`, `apple.bzl`, `repos.bzl`) | the dSYM at link time (finding 1), the LLVM tools the proofs run, Mull's repository |
| `engine/bazel/leaks.bzl`, `engine/bazel/leaks_test.sh` | macOS's `leaks` on the release programs |
| `engine/bench/BUILD.bazel`, `engine/bazel/third_party/nanobench.BUILD`, `MODULE.bazel` | the benchmark programs, nanobench |
| `engine/bazel/duckdb/` (`step.bzl`, `step.sh`, `BUILD.bazel`), `engine/sqllogic/BUILD.bazel`, `engine/bazel/sql_test.bzl`, `engine/bazel/sanitize.bzl` | the sanitized DuckDB, its runner and SQL tests |
| `engine/fuzz/BUILD.bazel`, `engine/bazel/fuzz.bzl`, `validation/_fuzz.py` | the fuzz programs, their tests, the run that merges |
| `engine/bazel/mutate.bzl`, `engine/bazel/toolchain/mull.bzl`, `validation/_mutate.py` | Mull under Bazel |
| `engine/bazel/coverage.bzl`, `validation/_coverage.py`, `tests/BUILD.bazel` | the C++ and Python coverage gates |
| `engine/bazel/full.sh` | the full tier's command |
| `validation/_bazel_runs.py`, `.github/workflows/bazel.yml` | `changed`'s paths, the skip check, the `tier` input |
| `engine/bazel/duckdb/step_records.py`, `engine/bazel/blas/` | one system tools' list a step |
| `engine/bazel/licences.bzl`, `engine/bazel/licence_facts.py` | the aspect's unconsumed absolute path |
| `engine/bazel/pytest.bzl` | `slow_only`'s size |

---

### Task 1: What parts 1 to 4 left on macOS

macOS alone, nothing new built. Each item is the index plan's, under part 5;
each is checked against the code first, and one found done already is
written as done, with its commit, in the task's report. Two commits: the
tests' leftovers, then the steps' and the licences'.

**Files:**

- Create: `engine/bazel/tests/canaries_test.bzl`
- Modify: `engine/bazel/tests/BUILD.bazel`, `engine/bazel/compile_test.bzl`,
  `engine/bazel/group.bzl` (core's args test), `engine/bazel/pytest.bzl` and
  `engine/bazel/tests/pytest/` (a case for `slow_only`'s size),
  `engine/bazel/toolchain/probe/long_link/BUILD.bazel` (the tag `full`),
  `engine/bazel/duckdb/step_records.py`, `step_paths_test.py`,
  `step_paths_cases_test.py`, `engine/bazel/blas/` (OpenBLAS's paths test's
  list), `engine/bazel/licences.bzl`, `engine/bazel/licence_facts.py`,
  `engine/bazel/licence_facts_cases_test.py`,
  `engine/bazel/tests/licences/` (the aspect's case), `tests/engine/BUILD.bazel`
  (the two `not_ported` reasons)

**Interfaces:**

- Produces: `canaries_test_<flavour>`, an analysis test a flavour (`dev`,
  and the sanitizer flavours as task 5 adds them), whose list is
  `{flavour: canaries compatible there}` from one dictionary in
  `compile_test.bzl` (`_SANITIZERS`): every canary whose sanitizer the
  flavour carries is compatible, and no other.
- Changes: a group's development copy with no test-only definition of its own
  and none reaching it from a dependency (core) allows none in its args test;
  the others keep what reaches them.
- Changes: `slow_only` honours `size`; a slow twin is `large` unless given.
- Changes: `long_link`'s 400-source fixture and its tests carry `full`.
- Changes: `step_records.SYSTEM_TOOLS` becomes one list a step: DuckDB's step's
  test no longer accepts `/usr/bin/nproc` and `/usr/sbin/sysctl`, which
  OpenBLAS's configure alone reads.
- Changes: the licence aspect refuses an absolute path no include flag
  consumed in a library's copts, as `licence_facts.py` does for the step's
  database, Bazel's own `-fmodule-name=<label>` and the layering check's
  module-map arguments excluded by name.

- [x] **Step 1: Write the failing tests of the first commit.**
  `canaries_test_dev`: `canary_asan` and `canary_ubsan` compatible in `dev`
  (passes today: break it in step 5 to see it fail). Core's args test with
  a stand-in `SQ_LINALG_VARIANTS` on its line → fails today (it allows
  both). A case in `engine/bazel/tests/pytest/` that a `slow_only` target
  given `size = "medium"` is `medium` → fails. A query test
  (`long_link_tier_test`, a `sh_test` over `bazel query` output given as data,
  or an analysis test reading the target's tags) that `long_link` and its
  tests carry `full` → fails.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/bazel/tests:all
  //engine/src/core:all //engine/bazel/tests/pytest:all
  //engine/bazel/toolchain/probe/long_link:all` → the three new cases fail,
  each for its reason.
- [x] **Step 3: Write** the dictionary and the test, core's allow-list, the
  size, the tag.
- [x] **Step 4: Run** the command of step 2 → pass; `tools/bin/bazel test
  --test_tag_filters=-full //engine/... //tests/...` → as before less
  `long_link`'s tests, which now run in the full tier alone (write the
  by-change tier's count and the cold time saved, part 1's 4.4 s).
- [x] **Step 5: Break on purpose**: `canary_ubsan`'s flavours emptied →
  `canaries_test_dev` fails naming it; `SQ_LINALG_VARIANTS` given to core →
  core's args test fails. Put both back.
- [x] **Step 6: Commit**: `test: canaries held to their flavours; small
  leftovers (#106)`.
- [x] **Step 7: Write the failing tests of the second commit.** In
  `step_paths_cases_test.py`: DuckDB's step's records naming `/usr/bin/nproc`
  fail; OpenBLAS's still pass. In the aspect's test: a library whose copts
  hold `/abs/x.h` given to no include flag fails, and one with Bazel's
  `-fmodule-name=//engine/src/core:core` passes.
- [x] **Step 8: Run** `tools/bin/bazel test //engine/bazel/duckdb:all
  //engine/bazel/blas:all //engine/bazel/tests/licences:all` → the new cases
  fail.
- [x] **Step 9: Split the list and widen the aspect.**
- [x] **Step 10: Run** step 8's command → pass;
      `//tests/validation:test__licences` → passes (the real check). Break on
      purpose: `nproc` put back into DuckDB's list → its case fails. Put it
      back.
- [x] **Step 11: Commit**: `fix: one system tools' list a step; the aspect's
  loose paths (#106)`.

### Task 2: The runner's bookkeeping, before this part's runs

Part 4's leftovers on `bazel.yml`, first so every later run is read right.
The first run of the branch is cold (`main`'s entry, the default branch's,
is cold since the merge).

**Files:**

- Modify: `validation/_bazel_runs.py`, `tests/validation/test__bazel_runs.py`,
  `.github/workflows/bazel.yml`, the BUILD files of the eight `external`
  tests (`tests/engine`, `tests/checks`, `tests/docs`, `tests/githooks`,
  `engine/bazel/tests`), `engine/bazel/pytest.bzl` (where the tag is made),
  `tests/checks/test_workflows.py` only for new cases,
  `docs/architecture/stores.md` if the entry's rule changes

**Interfaces:**

- Changes: `changed <file>` prints, before `changed=`, the first 20 paths it
  counts as added or grown (and their count), so a `true` says why.
- Changes: the eight `external` tests carry `no-cache` (their results never
  enter the disk cache); `external` stays.
- Produces: `skipped <bep> --expected <file> --row <row>`: the test targets
  the build events name as skipped (incompatible, `NO_STATUS` with a skipped
  reason), exiting 1 when one is outside the row's list or one listed was not
  skipped. The lists are one file, `engine/bazel/skipped_on_linux.txt`, a
  section a tier and row (`[change]`, then each of `full.sh`'s Linux rows),
  each target with its reason on its line; `one_home_test` holds it to be the
  only list. `[change]` holds five: part 4's six less
  `//engine/bazel/toolchain/probe/long_link:debug_map_test`, which task 1
  tags `full`, so the by-change run filters it out before it can be skipped.
  The full rows' sections (`dev`, `release`, `tsan`, `lsan`: each skips
  canaries and tests of other flavours too) are written from task 11's first
  full runs, each skip with its reason; until then `bazel.yml`'s full tier
  does not run the check, and says so in its summary.

- [x] **Step 1: Write the failing tests**: in `test__bazel_runs.py`,
  `changed` on two listings, a file added, prints its path; `skipped` on a
  build-event fixture with one unexpected incompatible target exits 1 naming
  it, and on one where a listed target ran exits 1 naming it.
- [x] **Step 2: Run** `tools/bin/bazel test //tests/validation:test__bazel_runs`
  → fails.
- [x] **Step 3: Write** the two changes, the tags, the file with its
  `[change]` section and the workflow's step.
- [x] **Step 4: Run** step 2's command → passes; the by-change tier on this
  Mac → as before.
- [x] **Step 5: Commit**: `ci: say what changed; external tests out of the
  cache (#106)`.
- [x] **Step 6 [GitHub]: The two-run probe.** Push the branch; dispatch both
  places with the default inputs (cold, about 15 to 20 minutes); when both
  pass and save, dispatch both again. The second's `changed=false` on both,
  its `tested` lists the eight run and nothing else, its skip check passes.
  If `changed=true`, read the printed paths: a path of the disk cache's `ac/`
  or `cas/` written by a test that is not one of the eight is a finding to
  bring under "Waiting on Tomas"; nothing is ignored by name. Write both
  runs' ids, minutes and the entry's size.
- [x] **Step 7 [GitHub]: Break on purpose**: `skipped_on_linux.txt`'s `[change]`
      without `module_shape_test` on a scratch commit → the skip check fails
      naming it. Revert, checked exact.
- [x] **Step 8 [GitHub]: The 51 ccache misses** of DuckDB's warm rerun on
  Linux (part 4, task 5): one dispatch on a scratch commit that adds a comment
  line to the step's CMake project and sets `CCACHE_DEBUG=1` for the step's
  action (`CCACHE_LOGFILE` into the uploaded logs). Name the cause of the
  misses (an absolute path, a time, a generated file), fix it in `step.sh` or
  the project if it is a key that should not move, else write it in the
  task's report for the index plan. Revert the scratch commit.

### Task 3: AddressSanitizer's reports name file and line (finding 1)

macOS alone, first in the by-change tier's `dev`; every sanitizer flavour
after it relies on it.

**Files:**

- Modify: the toolchains' link of a program on macOS
  (`engine/bazel/toolchain/BUILD.bazel`, `apple.bzl`, `llvm.bzl`) or a rule of
  its own around each test program (`engine/bazel/group.bzl`,
  `compile_test.bzl`), as step 3 decides;
  `engine/tests/canary/expect_finding.sh`;
  `engine/bazel/toolchain/probe/allowed.bzl` if the link's line changes
- Create: `engine/bazel/tests/report_lines_test` (its script)

**Interfaces:**

- Produces: on macOS, each test program and canary of ours ships its debug
  information where the symbolizer finds it at the test's run: a `.dSYM`
  beside the program in its runfiles, made by `dsymutil` at link time in the
  execution root, where the debug map's relative paths (`-oso_prefix`) lead.
  The link's own line and its repeatable-build settings do not change
  (`debug_map_test`, the long link's test, still pass).
- Changes: `canary_asan`'s test asks for `asan.cpp:` in the report as well
  as the report's first line, on both systems.

- [x] **Step 1: Write the failing test**: `expect_finding.sh` takes an
  optional `WHERE` (`asan.cpp:`), and `canary_asan` and `canary_ubsan` give
  theirs. On this Mac `canary_asan` fails (`in main+0x2dc`), `canary_ubsan`
  passes (UBSan prints file and line from the program itself).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/canary:all` →
  `asan` fails, naming what the report held.
- [x] **Step 3: Make the dSYM.** Try, in order: (a) a `dsymutil` step in the
  toolchain's link of an executable on macOS, its output declared as the
  program's runfile; (b) a rule `sq_dsym` beside each `cc_test`, whose action
  runs `dsymutil` in the execution root and whose output the test's runfiles
  place beside the program. Keep the first that passes; say why the other
  was not taken. `ASAN_SYMBOLIZER_PATH` is the locked
  `llvm-symbolizer` under `--config=llvm` and Xcode's `atos` under Apple's
  clang, each a declared tool.
- [x] **Step 4: Run** step 2's command → pass; then `--config=release`,
  `--config=llvm`, and `tools/bin/bazel test
  //engine/bazel/toolchain/probe/...` → pass, the debug map's test among
  them. Write the cost in the by-change tier (link time a program, from a
  profile).
- [x] **Step 5: Break on purpose**: the dSYM left out of one canary's
  runfiles → `asan` fails naming the address form. Put it back.
- [x] **Step 6: Commit**: `fix: AddressSanitizer names file and line under
  Bazel (#106)`.
- [x] **Step 7 [GitHub]:** in the next dispatch of both places (with task 5's
  or on its own), `canary_asan` passes with `asan.cpp:` on Linux, where the
  ELF program holds its own debug lines.

### Task 4: The eight flavours, their flags and their tests

macOS and the Linux branches written; Linux's proven in task 11. Nothing
runs in the new flavours yet but their analysis tests.

**Files:**

- Modify: `engine/bazel/flags.bzl`, `engine/BUILD.bazel` (each flavour's
  `<flavour>_on_<place>` group), `.bazelrc` (`build:<flavour>
  --platform_suffix=<flavour>`, eight lines), `engine/bazel/flags_test.bzl`,
  `engine/bazel/tests/BUILD.bazel` (each flavour's `<flavour>_flavour_*`
  tests, as part 1's `dev_flavour_*` and `release_flavour_*`),
  `engine/bazel/third_party/cpptrace.BUILD` (`-fno-sanitize=type` under
  `tysan`), the args tests' allow-lists where a flavour adds a link argument
  (`allowed.bzl`)

**Interfaces:**

- Produces, in `flags.bzl`'s `_FLAVORS`: on `macos_arm64` all ten flavours;
  on `linux_x86_64` and `linux_aarch64` `dev`, `release`, `debug`, `profile`,
  `tsan`, `lsan`. `lsan`, `tysan`, `fuzzing`, `coverage`, `mutate` on macOS
  are keyed on `//engine/bazel/platforms:llvm_on_macos` too; under Xcode's
  clang each fails with `Fix: --config=llvm --config=<flavour>`. `mutate`'s
  plugin and `mull.yml` are filled in by task 9 (here the flavour's other
  options, and its `-fpass-plugin` a `select` that fails with "task 9" until
  then: the one placeholder of this plan, gone in task 9).
- Produces: each flavour's sanitizer and hardening define on third-party
  code (`SQ_THIRD_PARTY_COPTS`), Debug's build type defaults for every
  flavour but `release` and `profile`.
- Changes: `_NOT_BUILT` names what is still not built: the exec
  configuration's flavour, and the places.

- [x] **Step 1: Write the failing tests**: for each new flavour,
  `<flavour>_flavour_must_test` and `_must_not_test` on core's development
  copy and on cpptrace (the flags of `hardening.cmake`'s line for it, its
  sanitizer on the link of `test_core`, never `-ffast-math` or
  `-ffp-contract=fast`, never another flavour's sanitizer); a case that
  `--config=lsan` without `--config=llvm` fails analysis with its `Fix:`
  line (a `build_failure` analysis test, as part 1's `no_other_toolchain`).
- [x] **Step 2: Run** `tools/bin/bazel test --config=tsan
  //engine/bazel/tests:all` (Xcode's clang, as CMake's tsan preset), and each
  other flavour, with `--config=llvm` for those that need it → fails: "not
  built yet: part 5".
- [x] **Step 3: Write the flavours.**
- [x] **Step 4: Run**, for each flavour (Xcode's clang for `debug`,
  `profile`, `tsan`; `--config=llvm` for the others): `tools/bin/bazel build
  --config=<flavour> //engine/src/...` → builds; `tools/bin/bazel test
  --config=<flavour> //engine/bazel/tests:all $(tools/bin/bazel query
  'attr(name, "_args_test$", //engine/...)')` (the flags tests and every
  args test) → pass. Then `dev` and `release` → as before.
  `tools/bin/bazel aquery 'mnemonic("SqDuckdbStep", //engine/...)'` in each
  flavour → one action, the release's, or none where the step is
  incompatible (under `--config=llvm`). Write each flavour's cold build time
  of `//engine/src/...` and its load.
- [x] **Step 5: Break on purpose**: `-fsanitize=thread` taken off `tsan`'s
  link → `tsan_flavour_must_test` fails; `-ffp-contract=fast` added to
  `coverage` → its must-not test fails; `-O2` added to `debug` → fails. Put
  them back.
- [x] **Step 6: Commit**: `build: the eight flavours of CMake's presets under
  Bazel (#106)`.

### Task 5: The sanitizers' tests, their canaries and their options

**Files:**

- Create: `engine/bazel/sanitizer_env.sh`,
  `engine/bazel/tests/sanitizer_env_test.sh`, `engine/tests/tysan/BUILD.bazel`,
  `engine/tests/tysan/expect_gap.sh`
- Modify: `engine/bazel/group.bzl` (the launcher in sanitizer flavours;
  `skip_flavors` and `test_args_by_flavor`), `engine/bazel/compile_test.bzl`
  (`_SANITIZERS`: `leak`, `thread`, `type`; dev's leak canary where the
  compiler is the locked LLVM), `engine/tests/canary/BUILD.bazel`,
  `engine/src/crash/BUILD.bazel`, `engine/bazel/tests/canaries_test.bzl`'s
  flavours, `engine/bazel/tests/BUILD.bazel`

**Interfaces:**

- Produces: `sanitizer_env.sh <program> <args...>`, which for each
  `NAME=options` in `SQ_SANITIZER_ENV` (set by the target, from the
  flavour's entries in `flags.bzl`, `SQ_TEST_ENVIRONMENT`) exports
  `NAME=options:$NAME` (just `options` when unset) and `exec`s the program.
- Produces, in `flags.bzl`: `SQ_TEST_ENVIRONMENT`, a `select`:
  `ASAN_OPTIONS=detect_leaks=1` in `dev` under the locked LLVM (macOS's
  `--config=llvm` and Linux always), `TSAN_OPTIONS=halt_on_error=1` in
  `tsan`, `TYSAN_OPTIONS=halt_on_error=1` in `tysan`, nothing elsewhere.
- Produces: the canaries `lsan` (in `lsan`, and in `dev` where the leak check
  is on), `tsan`, `tysan`, with CMake's reports (`ERROR: LeakSanitizer:
  detected memory leaks`, `WARNING: ThreadSanitizer: data race`, `ERROR:
  TypeSanitizer: type-aliasing-violation`).
- Produces, on macOS under `tysan`: `//engine/tests/tysan:aligned_alloc_hook`
  (a shared library, as CMake's `SQ_TYSAN_HOOK`), linked into every program
  of the flavour but `tysan_exception_reuse_unhooked`; the tests
  `tysan_hook_exceptions` (the hooked program passes) and `tysan_hook_needed`
  (the unhooked one fails with TypeSanitizer's report; the day it does not,
  its message says to delete the hook), and `hook_loaded_test` (every
  program of the flavour but the unhooked one names the hook among its
  libraries, the locked `llvm-objdump --macho --dylibs-used`).
- Changes: `sq_group(skip_flavors = {"tysan": "<why>"})` and
  `test_args_by_flavor = {"tsan": ["~[signals]"]}` for crash, with the
  reasons of `engine/CMakeLists.txt`, lines 357-390; `crash_out_of_tysan_test`
  holds that crash alone leaves a flavour.

- [x] **Step 1: Write the failing tests**: `sanitizer_env_test` (a stand-in
  program that prints its environment: with `SQ_SANITIZER_ENV` holding
  `TSAN_OPTIONS=halt_on_error=1` and `TSAN_OPTIONS=verbosity=1` already set,
  it prints `halt_on_error=1:verbosity=1`; unset, `halt_on_error=1`); the
  canaries' tests and `canaries_test_<flavour>` for `tsan`, `lsan`, `tysan`
  and the locked LLVM's `dev`; the tysan hook's three;
  `crash_out_of_tysan_test`.
- [x] **Step 2: Run** each new test in its flavour → fails (no launcher, no
  canary target).
- [x] **Step 3: Try Bazel's own `env`** on one canary with
  `--test_env=TSAN_OPTIONS=verbosity=1`: if the program sees both options,
  flavour's first, the launcher is not written and the test above holds
  `env` instead; else write the launcher. Write which, with the output.
- [x] **Step 4: Write** the launcher, the environment, the canaries, the
  hook and its tests, the crash group's two arguments.
- [x] **Step 5: Run**, on this Mac: `tools/bin/bazel test --config=tsan
  //engine/...`, `--config=llvm --config=lsan`, `--config=llvm
  --config=tysan`, `--config=llvm` (dev with the leak check) → every group's
  test and each flavour's canaries pass, crash's left out of `tysan` and run
  with `~[signals]` under `tsan`. Set beside `just test local sanitize`'s
  CTest list for `tsan`, `lsan`, `tysan`: every CTest test of those presets
  has its twin (`parity.sh` gains the three presets and `llvm-dev`). Write
  each flavour's time, warm and cold.
- [x] **Step 6: Break on purpose**, each in its flavour, each put back:
  - a canary's sanitizer taken off its flavour → its canary fails, "exit 0";
  - a data race planted in `engine/src/raw/buffer.cpp`'s test (two threads
    writing one `int`) → `test_raw` fails under `tsan` with the report;
  - `delete` taken out of `Buffer`'s destructor (`mull.yml`'s survivor
    `src/raw/buffer.cpp:16:5`) → `test_raw` fails under `lsan` and under
    `--config=llvm`'s dev, with LeakSanitizer's report;
  - the hook left out of `tysan_exception_reuse` → `tysan_hook_exceptions`
    fails;
  - `TSAN_OPTIONS`'s entry taken out of `SQ_TEST_ENVIRONMENT` →
    `sanitizer_env_test`'s flavour case fails.
- [x] **Step 7: Commit**: `test: the sanitizer flavours, their canaries and
  options (#106)`.
- [x] **Step 8 [GitHub]:** first, on a scratch commit, `canary_lsan` run on
  Linux with no `ASAN_OPTIONS` set (its entry taken out of
  `SQ_TEST_ENVIRONMENT` for that commit alone) → it passes, showing the leak
  check fires by default there; revert, checked exact. Then one dispatch of
  both places with the default inputs: `canary_lsan` runs on Linux in the
  by-change tier; both green, no new leak finding expected. A leak that shows
  in a group anyway is a finding: stop, write it under "Waiting on Tomas",
  and fix it in its own commit only if the fix is the group's code and small
  (RAII, ADR 0065).

### Task 6: macOS's `leaks`, and the benchmark programs

**Files:**

- Create: `engine/bazel/leaks.bzl`, `engine/bazel/leaks_test.sh`,
  `engine/bazel/third_party/nanobench.BUILD`
- Modify: `engine/bazel/group.bzl` (each group's `leaks_<group>` in release,
  macOS, full), `engine/src/crash/BUILD.bazel` (`leaks` skipped, with its
  reason), `MODULE.bazel` (`@nanobench`, `new_local_repository` of
  `engine/third_party/nanobench`), `engine/bazel/tests/pins_test.sh` (its pin),
  `MODULE.bazel.lock`, `engine/bench/BUILD.bazel`, `THIRD_PARTY.md` only if the
  licence check asks (nanobench is a benchmark's dependency, never in the
  module)

**Interfaces:**

- Produces: `leaks_<group>`, an `sh_test` (`full`, `target_compatible_with`
  macOS and release), which runs `test_<group>` alone first, then
  `/usr/bin/leaks --atExit -- test_<group>`, failing with the report and a
  `Fix:` line, as `just/slow.just`'s `_leaks-run`; crash's is not made
  (`crash_out_of_leaks_test`). If the sandbox refuses `leaks` its task port,
  the target is tagged `no-sandbox` with the reason, and the test that holds
  every other test sandboxed lists it.
- Produces: `//engine/bench:bench_buffer`, `:bench_hardening`, `:bench_linalg`,
  `cc_binary`s in `release` and `profile` alone (by `target_compatible_with`,
  never `manual`; `bench_hardening` on macOS alone, libc++'s), with `@nanobench`
  and the groups' development copies (as CMake's), and each its flags test in
  both flavours.

- [x] **Step 1: Write the failing tests**: `leaks_core` and its siblings;
  `crash_out_of_leaks_test`; the benchmarks' flags tests in `release` and
  `profile` (`-O2`, the release hardening; `profile`'s `-g
  -fno-omit-frame-pointer`; never `-ffast-math`); `pins_test`'s nanobench
  row.
- [x] **Step 2: Run** `tools/bin/bazel test --config=release
  --test_tag_filters= //engine/src/...` and the bench's tests → fail.
- [x] **Step 3: Write** them; `MODULE.bazel.lock` updated for `@nanobench`,
  its diff read.
- [x] **Step 4: Run** step 2's command → every `leaks_*` passes (set beside
  `just test local leaks`'s list: the same groups); `tools/bin/bazel build
  --config=release //engine/bench:all` and `--config=profile` → link; no
  program is run.
- [x] **Step 5: Break on purpose**: the `Buffer` leak of task 5 →
  `leaks_raw` fails with `leaks`' report; `-ffast-math` on `bench_linalg` →
  its flags test fails. Put both back.
- [x] **Step 6: Commit**: `test: leaks on the release programs; the
  benchmark programs (#106)`.

### The checkpoint: part 5a done

- [x] **Step 1: The old commands still judge**: `just check local all`,
  `just test local engine`, `just test local python`, `just test local
  sanitize`, and `tools/bin/bazel test --test_tag_filters=-full //engine/...
  //tests/...` → pass. Name each in the report.
- [x] **Step 2: Write the index plan**: part 5's row names both plans, its
  state "5a built on `bazel-part-5`" with tasks 1 to 6's commits; "Measured"
  gains each flavour's cold and warm times, the two-run probe's runs and the
  51 misses' cause; "Waiting on Tomas" gains the rulings of tasks 1 to 6 below
  and every finding. Part 5's tick waits for 5b.
- [x] **Step 3: Write `HANDOFF.md`** (the main session): what 5a built and
  measured, and that 5b starts from task 7 on the same branch.
- [x] **Step 4: Commit**: `docs: part 5a of the move to Bazel, measured
  (#106)`.

Then 5b, in the same nested session. If a proof of 5a cannot pass on the
tree, or a planted fault passes, and no declared input, flag or listed skip
explains it, part 5's pass mark is missed: stop, and write what was found
under "Waiting on Tomas" in the index plan.

## Waiting on Tomas (both plans' rulings, the agent's)

Written into the index plan's "Waiting on Tomas" at 5a's checkpoint (those
of tasks 1 to 6) and in task 12 (the rest), each with what the part found:

- The pass mark's reading for each proof, above all the stand-in faults.
- `--config=llvm` sharing the flavour's folder with Xcode's clang (no
  `llvm_dev` flavour).
- The sanitized DuckDB's ccache, a store of its own (2 GiB more on disk).
- rules_fuzzing, if task 8 keeps it: a new rule set.
- Mull fetched by a Bazel repository rule, beside `just fetch local mull`
  until part 7.
- The Python coverage gate as a target of its own (every Python test run
  twice in the full tier), unless `bazel coverage` matched.
- The full tier's command as a script until part 7; the full tier's proofs
  kept to the places they run on today.
- `no-cache` on the eight `external` tests (part 4's remedy, as he was told
  it would be tried).
