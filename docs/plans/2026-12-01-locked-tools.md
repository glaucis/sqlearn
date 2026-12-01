---
type: plan
tags: [tools, pixi, llvm, pinning, implementation-plan]
summary: "Implementation plan for the locked tools (ADR 0084): the lock and its fetch, the proof, the tools by path, Clang alone on Linux and its wheel, the selection, the runners, Xcode, and the docs."
related: [docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/questions/tool-pinning.md, docs/architecture/setup.md, docs/architecture/stores.md]
---
# Locked tools: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every developer tool is the one its commit names, on the Mac and on
the Linux runners, each run proves it, and Clang is Linux's only compiler.

**Architecture:** `tools/` holds pixi's manifest and lock, the checksums of what
pixi lacks, and one shell script that fetches. `tools/bin/` links the chosen
tools alone and comes first on `PATH`; LLVM is found through `SQ_LLVM_ROOT`'s
default. `validation/_tools.py` proves what is installed.

**Tech Stack:** pixi 0.85.0, conda-forge, bash, Python 3.12's standard library,
just, GitHub Actions.

**Spec:** [ADR 0084](../adr/0084-the-tools-are-locked-by-pixi.md) and
[ADR 0085](../adr/0085-clang-is-linuxs-only-compiler.md), with
[the research and the trial](../questions/tool-pinning.md). Issue #92.

## Global Constraints

- A push and a workflow run happen only on Tomas's go-ahead. A cold DuckDB
  build on the Mac loads every core for 5 minutes: say so first.
- No benchmark (ADR 0072). Submodules are never edited. Each `uses:` is pinned
  to a commit, each `run:` is one line.
- Never `pixi run`, `pixi shell` or an activation in anything committed. Every
  install is `pixi install --locked`.
- Versions: cmake 4.5.1, ninja 1.13.2, ccache 4.14.3, actionlint 1.7.12, zizmor
  1.33.1, commitlint 21.3.0, include-what-you-use 0.27, LLVM 23.1.6 with
  `clang-no-conda-cfg`, gitleaks 8.30.1, Mull 0.39.1; just 1.59.0 outside.
- Messages carry a `Fix:` line. Before each commit: `just check local all` and
  `just test local python engine sql`. Before "done": `just verify local`.
- Tests follow the `testing` skill; code is found with CodeGraph.
- Windows is left out (#89): its two places keep their present tools.

## Review Focus

- A tool replaced in place, which pixi does not notice: the run stops (Task 3).
- A checkout with no tools fetched, or a worktree: a `Fix:` line, not a
  fall-back to Homebrew's tool of the same name (Tasks 3 and 4).
- A git client whose `PATH` is bare: the hooks still find the tools (Task 4).
- A fetch that stops half way: the next one starts clean (Task 2).
- Homebrew upgraded or uninstalled: nothing changes (Task 4).

---

### Task 1: Linux, tried on GitHub (done, 2026-12-01)

Seven runs of the branch `pixi-probe`, which never merges. The results are in
`docs/questions/tool-pinning.md`; the ruling is ADR 0085. The branch goes on
Tomas's word. Its `tools/pixi.toml` and `tools/clang.sh` are what Tasks 2 and 5
start from.

### Task 2: The lock and the fetch

**Files:** create `tools/pixi.toml` (platforms `osx-arm64`, `linux-64` and
`linux-aarch64`; no `libcxx` on Linux, conda's settings on there),
`tools/pixi.lock`, `tools/fetch.sh`, `tools/checksums.txt`; modify `.gitignore`,
`docs/architecture/stores.md`, `validation/_stores.py`; test
`tests/checks/test_tools_fetch.py`.

**Produces:** `bash tools/fetch.sh`, which needs no Python: puts pixi in
`tools/.pixi-bin/`, the environment in `tools/.pixi/envs/default/`, gitleaks
beside pixi, and links into `tools/bin/`: cmake, ctest, ninja, ccache,
actionlint, zizmor, gitleaks, include-what-you-use, iwyu_tool.py; and writes
`tools/bin/commitlint`, a script that calls the environment's `node` on its
`cli.js` (Task 1 found that a link to it fails).
`checksums.txt` lines: `<sha256>  <url>`.

- [x] **Step 1: failing tests**, on a scratch folder with a fake `curl` and a
      fake `pixi`: `test_a_file_with_another_checksum_is_refused` (exit 1, a
      `Fix:` line, nothing left in place);
      `test_a_fetch_that_stopped_half_way_starts_clean`;
      `test_pixi_is_always_called_locked` (the recorded arguments are exactly
      `install --locked`); `test_the_links_hold_no_linker` (`ld`, `ar`,
      `ranlib`, `clang` and `cc` are not in `tools/bin`);
      `test_fetching_again_changes_nothing`.
- [x] **Step 2:** run them; each fails because the script is absent.
- [x] **Step 3:** write the script and the files; the manifest is the trial's.
- [x] **Step 4:** run them; pass. Run the script here; `tools/bin/cmake
  --version` says 4.5.1.
- [x] **Step 5:** the stores: rows for `tools/.pixi`, pixi's cache and
  `tools/.pixi-bin`, in the page and in `stores()`, with what removes each.
- [x] **Step 6:** commit `build: lock the tools and fetch them (#92)`.

### Task 3: The proof

**Files:** create `validation/_tools.py`; test
`tests/validation/test__tools.py`.

**Produces:** `problems(root: Path) -> list[str]` (empty when all hold) and
`identity(root: Path) -> str` (SHA-256 over this place's packages, name,
version, build and hash, and over the checksums), `python -m validation._tools`
(exit 1 with each problem and one `Fix: bash tools/fetch.sh`). The standard
library alone.

What holds: each package the lock names for this place is in `conda-meta/` with
the lock's SHA-256, and no other is; each file of a package in use has its
recorded SHA-256 (`sha256_in_prefix` where pixi rewrote a path, else `sha256`);
each link of `tools/bin` leads into the environment. gitleaks and pixi: the
fetch's note beside them proves nothing (whoever replaces the one can replace
the other), and `checksums.txt` holds their archives' SHA-256, not their own, so
the programs' own join it, one line each, written when a version moves.

- [x] **Step 1: failing tests** on a small made environment:
  `test_a_whole_environment_holds`, `test_a_replaced_tool_is_named`,
  `test_a_file_rewritten_for_its_prefix_holds`,
  `test_a_package_of_another_build_is_named`,
  `test_a_package_the_lock_lacks_is_named`,
  `test_a_link_that_leads_elsewhere_is_named`,
  `test_no_environment_says_how_to_fetch_it`,
  `test_another_platforms_packages_do_not_change_the_identity`.
- [x] **Step 2:** watch each fail. **Step 3:** implement. **Step 4:** pass.
- [x] **Step 5:** by hand, replace `ninja` with a script as the trial did: exit
  1, `ninja` named; `bash tools/fetch.sh` repairs it (pixi's own install does
  not: the script runs `pixi reinstall --locked` when the proof fails).
- [x] **Step 6:** time it. Above 1 second, files already hashed are skipped by
  size, modification time and inode, and `deep` hashes all.
- [x] **Step 7:** commit `feat: prove the installed tools (#92)`.

Built differently where the real environment asked for it: the whole environment
is proved, not the packages in use; 15 links here and 31 on each Linux have no
digest that proves them in pixi's record (`clang` is one), so `tools/links.txt`
says where they lead; `tools/commitlint` is a committed script;
`tools/fetch.sh deep` installs afresh from an empty cache, where the plan said
`pixi reinstall`. When a version moves:
`pixi install --locked --platform <place>` in a copy of `tools/`, then
`python -m validation._tools links <place>` there, for each place.

### Task 4: The tools by path, on macOS

**Files:** modify `justfile`, `just/setup.just`, `just/check.just`,
`just/slow.just`, `just/fetch.just`, `validation/_llvm.py`, `_mutate.py`,
`_hygiene.py`, `_tidy.py`, `engine/cmake/toolchain-llvm.cmake`, `.githooks/*`;
tests `tests/validation/test__llvm.py`, `tests/engine/test_presets.py`,
`tests/githooks/*`, `tests/checks/test_tasks.py`.

**Consumes:** `tools/bin`, `problems`. **Produces:** `_llvm.root()` gives
`tools/.pixi/envs/default` unless `SQ_LLVM_ROOT` is set, and
`_llvm.libcxx_dir() -> Path` (`lib/c++` when it exists, else `lib`).

- [x] **Step 1: failing tests:** `test_the_locked_llvm_is_the_default`,
  `test_sq_llvm_root_still_wins`, `test_libcxx_is_found_in_either_layout`,
  `test_a_recipe_finds_the_locked_cmake_before_any_other` (a fake older `cmake`
  first on `PATH`), `test_a_recipe_without_the_tools_says_how_to_fetch_them`,
  `test_a_hook_with_a_bare_path_finds_the_tools`, and for `uv run`, whose
  Python's folder goes first: `test_uv_run_does_not_put_another_cmake_first`.
- [x] **Step 2:** watch them fail. **Step 3:** the justfile exports `PATH` with
  `tools/bin` first and proves the tools once a command; the toolchain file and
  `_mutate.py` take the layout from one rule; `doctor` prints the proof.
- [x] **Step 4:** `_fetch-mull` rewrites the plugin's two paths to the locked
  LLVM with `install_name_tool`, signs it again (`codesign -f -s -`), and does
  so again when the LLVM moved. Test: `test_the_plugin_names_the_locked_llvm`.
- [x] **Step 5:** the module is the same by SHA-256 before and after (the
  trial's method: no ccache, an empty uv build cache). Ask before: two cold
  builds. Then `just test local python engine sql sanitize fuzz coverage mutate`
  and `just check local all`.
- [x] **Step 6:** commit `build: take the tools from the lock (#92)`.

### Task 5: Clang alone on Linux (done, 2026-12-01)

**Files:** modify `engine/cmake/toolchain-llvm.cmake`,
`engine/cmake/hardening.cmake`, `engine/CMakePresets.json`, `pyproject.toml`,
`validation/_places.py`, `THIRD_PARTY.md`, `validation/_licences.py`; tests
`tests/engine/test_presets.py`, `tests/engine/test_sanitizers.py`,
`tests/validation/test__places.py`, `test__licences.py`, `test__ctest.py`.

**Consumes:** `tools/bin`, `_llvm.root()`. **Produces:** on Linux every preset
and the module configure with the toolchain file; `_places.py` sets `CC` and
`CXX` to the locked Clang, in place of `_GCC`.

Values: `-stdlib=libc++`, `-lc++abi` and libc++'s folder leave the Linux branch;
`-pthread` and `-Wl,-rpath,<root>/lib` at the link; `-static-libstdc++
-static-libgcc` for the module alone; GNU ld, which the map is read from.

- [x] **Step 1: failing tests:** `test_linux_asks_for_no_libcxx`,
      `test_linux_links_threads`,
      `test_every_preset_compiles_with_the_locked_clang`,
      `test_the_module_needs_no_libstdcxx` (the wheel's `NEEDED` holds neither
      `libstdc++` nor `libgcc_s`), `test_a_linux_place_names_one_compiler`, the
      canaries of a Clang `dev` (`asan`, `ubsan`, `lsan`), and for the licences:
      `test_the_locked_toolchains_runtime_is_in_a_row` with every path the map
      of run 46639022191 names under `tools/.pixi`, read before the rows are
      widened.
- [x] **Step 2:** watch them fail; find why
  `test_a_compiler_updated_in_place_reruns_every_group` fails with `CXX` set, by
  diagnosing-bugs, before any change to it. It may be a real hole: a compiler
  that changed and reran nothing.
- [x] **Step 3:** implement; pass. The `g++-16` cases of `test_presets.py` go.
- [x] **Step 4:** ask, push a branch, and run `just test linux x64 python engine
  sanitize` and the same on arm64. Every failure is named; none is expected.
- [x] **Step 5:** commit `build: compile with clang alone on linux (#92)`.

Done in `44c7c3e`, with these differences: the engine's CMake chooses Clang
itself (`sq_choose_compiler`), since a toolchain file named in the environment
takes the place of the compilers the tests make; the release says `SQ_LINUX_GCC`
in cibuildwheel's `config-settings`; the `g++-16` cases stay until Task 6, as
GCC still ships; Linux's half of Task 8's fetch came forward (its cache did
not).

### Task 6: The Linux wheel by Clang

Its own plan, which replaces the steps below:
[the Linux wheel by Clang](2026-12-01-linux-wheel-by-clang.md).

**Files:** modify `.github/workflows/wheels.yml`, `pyproject.toml`
(`[tool.cibuildwheel]`), `validation/_wheel.py`, `validation/linux_ccache.sh`'s
callers, `validation/_github_caches.py`; tests `tests/checks/test_actions.py`,
`tests/validation/test__wheel.py`.

The wheel is built on the runner, against conda's glibc 2.28, and checked in the
manylinux images, where no compiler is used.

- [ ] **Step 1: stop and ask** for the benchmark: GCC's wheel against Clang's,
      on the same runner, which queries, about how long. Its result is Tomas's
      to rule on. Without his yes GCC keeps building the release and this task
      waits.
- [ ] **Step 2: failing tests:** `test_the_linux_wheel_is_built_on_the_runner`,
  `test_a_wheel_above_glibc_2_28_is_refused`,
  `test_each_linux_wheel_is_tried_in_manylinux_2_28`.
- [ ] **Step 3:** implement; `auditwheel` gives the tag and refuses above the
      floor; the wheel's check runs in `manylinux_2_28` on both processors, on
      Python 3.12, 3.13 and 3.14, and runs a query, an exception and
      `import sqlearn`.
- [ ] **Step 4:** ask, then run `just build linux package`. Look inside **both**
  wheels: every piece from outside the build is in a row.
- [ ] **Step 5:** commit `build: build the linux wheels with clang (#92)`.

### Task 7: The selection reads the tools (done, 2026-12-01)

**Files:** modify `validation/_checks.py`, `_ctest.py`, `_groups.py`,
`just/runner.just` (`_runner-cache-hash`); tests beside each.

- [x] **Step 1: failing tests:** `test_a_new_tool_reruns_what_it_serves`,
  `test_another_platforms_tool_reruns_nothing`,
  `test_the_cache_hash_names_the_locked_llvm` (no `brew` in it).
- [x] **Step 2:** watch them fail; use `_tools.identity`. **Step 3:** pass, then
  `just verify local`: everything reruns once. **Step 4:** again: nothing does.
- [x] **Step 5:** commit `test: rerun the checks when a tool changes (#92)`.

Done in `542eaf5` and `84c117d`, with these differences: the word is in the
place that leads every digest (`_tools.in_use`), so any locked tool that moves
reruns everything; tools that are not the locked ones record nothing
(`_tools.trusted`); objects of a Clang package built again are not reused
(`sq_compiler_packages`), which the plan did not know; the cache's hash has
those packages by the stamp (`test_the_stamp_names_the_locked_clangs_packages`).

### Task 8: The runners

**Files:** modify `just/tools.just`, `.github/actions/prepare/action.yml`,
`validation/_places.py`; tests `tests/checks/test_actions.py`.

- [ ] **Step 1: failing tests:** `test_macos_and_linux_fetch_the_locked_tools`,
  `test_no_brew_or_apt_install_is_left_in_the_workflows`, and the order: the
  fetch comes before the first `just` that proves the tools.
- [ ] **Step 2:** `_tools-macos` and `_tools-linux` run `tools/fetch.sh`; apt's
  GCC and LLVM leave. Windows is untouched.
- [ ] **Step 3:** ask before the push. A branch first (its checks), then `just
  verify everywhere` (63 minutes cold). Record minutes and cache sizes on #92.
- [ ] **Step 4:** commit `ci: fetch the locked tools on the runners (#92)`.

### Task 9: Xcode and the images, written down

**Files:** create `tools/expected.toml`; modify `validation/_tools.py`,
`.github/actions/prepare/action.yml`; tests `tests/validation/test__tools.py`.

**Produces:** on macOS the list of Xcode builds accepted (this Mac's is `27B52`;
the runner's is read from Task 8's log). Linux's compiler is in the lock. MSVC
joins with #89. The runner's image version is printed in every job and not
compared.

- [ ] **Step 1: failing tests:** `test_another_xcode_stops_the_run` (names both
  builds and the line to change), `test_a_listed_xcode_passes`.
- [ ] **Step 2:** implement in `problems`; commit
  `feat: hold xcode to the written builds (#92)`.

### Task 10: The docs, and the end

- [ ] `docs/architecture/setup.md`, `testing.md`, `stores.md`, `README.md`,
  `CLAUDE.md` (the toolchain's rule, and Homebrew's place in it): Homebrew
  installs just and uv alone; how to move a tool's version, step by step.
- [ ] `HANDOFF.md`, #92, this plan and `tool-pinning.md` archived.
- [ ] `just verify local deep` is Tomas's call (an hour). `just verify local`
  passes; ask before any uninstall from Homebrew, which nothing here needs.
