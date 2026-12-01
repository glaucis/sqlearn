---
type: plan
tags: [tools, pixi, llvm, pinning, implementation-plan]
summary: "Implementation plan for the locked tools (ADR 0084): Linux tried first, then the lock and its fetch, the proof, LLVM and the tools by path, the selection, the runners, Xcode, and the docs."
related: [docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/questions/tool-pinning.md, docs/architecture/setup.md, docs/architecture/stores.md]
---
# Locked tools: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every developer tool is the one its commit names, on the Mac and on
the Linux runners, and each run proves it.

**Architecture:** `tools/` holds pixi's manifest and lock, the checksums of what
pixi lacks, and one shell script that fetches. `tools/bin/` links the chosen
tools alone and comes first on `PATH`; LLVM is found through `SQ_LLVM_ROOT`'s
default. `validation/_tools.py` proves what is installed.

**Tech Stack:** pixi 0.85.0, conda-forge, bash, Python 3.12's standard library,
just, GitHub Actions.

**Spec:** [ADR 0084](../adr/0084-the-tools-are-locked-by-pixi.md), with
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

### Task 1: Linux, tried on GitHub

**Files:** create, on the branch `pixi-probe` alone,
`.github/workflows/pixi-probe.yml` and `tools/pixi.toml`, `tools/pixi.lock`.
Nothing of it merges.

A workflow a run starts by hand must be on `main`; this one starts `on: push:
branches: [pixi-probe]`, so it runs from its own branch.

- [x] **Step 1:** on both `ubuntu-24.04` and `ubuntu-24.04-arm`: fetch pixi by
  SHA-256, `pixi install --locked`, then with `SQ_LLVM_ROOT` the environment:
  configure, build and test `llvm-dev`, `tsan` and the Linux presets of
  `test sanitize`. Each step runs even when an earlier one failed, and prints
  its exit code.
- [x] **Step 2:** the same job on arm64 with each source of libc++ 23 that may
  serve: `libcxx` absent (expect the failure), apt.llvm.org's `libc++-23-dev`
  beside conda's clang, and LLVM's own 23.1.6 Linux arm64 archive by SHA-256.
- [x] **Step 3:** print whether `commitlint` from conda runs when reached by a
  link in a folder without `node`.
- [x] **Step 4:** ask Tomas before the push; push; read the run once at its end;
  put the results in `docs/questions/tool-pinning.md` and on #92.
- [ ] **Step 5: stop.** Tomas rules on Linux's LLVM, the options with their
  costs. Delete the branch on his word. If conda's clang serves neither Linux
  place, Tasks 2 to 5 go on for macOS, and Task 6 takes what he ruled.

### Task 2: The lock and the fetch

**Files:** create `tools/pixi.toml` (platforms `osx-arm64`, and the Linux ones
Task 1 allows), `tools/pixi.lock`, `tools/fetch.sh`, `tools/checksums.txt`;
modify `.gitignore`, `docs/architecture/stores.md`, `validation/_stores.py`;
test `tests/checks/test_tools_fetch.py`.

**Produces:** `bash tools/fetch.sh`, which needs no Python: puts pixi in
`tools/.pixi-bin/`, the environment in `tools/.pixi/envs/default/`, gitleaks
beside pixi, and links into `tools/bin/`: cmake, ctest, ninja, ccache,
actionlint, zizmor, gitleaks, include-what-you-use, iwyu_tool.py; and writes
`tools/bin/commitlint`, a script that calls the environment's `node` on its
`cli.js` (Task 1 found that a link to it fails).
`checksums.txt` lines: `<sha256>  <url>`.

- [ ] **Step 1: failing tests**, on a scratch folder with a fake `curl` and a
      fake `pixi`: `test_a_file_with_another_checksum_is_refused` (exit 1, a
      `Fix:` line, nothing left in place);
      `test_a_fetch_that_stopped_half_way_starts_clean`;
      `test_pixi_is_always_called_locked` (the recorded arguments are exactly
      `install --locked`); `test_the_links_hold_no_linker` (`ld`, `ar`,
      `ranlib`, `clang` and `cc` are not in `tools/bin`);
      `test_fetching_again_changes_nothing`.
- [ ] **Step 2:** run them; each fails because the script is absent.
- [ ] **Step 3:** write the script and the files; the manifest is the trial's.
- [ ] **Step 4:** run them; pass. Run the script here; `tools/bin/cmake
  --version` says 4.5.1.
- [ ] **Step 5:** the stores: rows for `tools/.pixi`, pixi's cache and
  `tools/.pixi-bin`, in the page and in `stores()`, with what removes each.
- [ ] **Step 6:** commit `build: lock the tools and fetch them (#92)`.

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
each link of `tools/bin` leads into the environment; gitleaks and pixi have the
checksums' hash.

- [ ] **Step 1: failing tests** on a small made environment:
  `test_a_whole_environment_holds`, `test_a_replaced_tool_is_named`,
  `test_a_file_rewritten_for_its_prefix_holds`,
  `test_a_package_of_another_build_is_named`,
  `test_a_package_the_lock_lacks_is_named`,
  `test_a_link_that_leads_elsewhere_is_named`,
  `test_no_environment_says_how_to_fetch_it`,
  `test_another_platforms_packages_do_not_change_the_identity`.
- [ ] **Step 2:** watch each fail. **Step 3:** implement. **Step 4:** pass.
- [ ] **Step 5:** by hand, replace `ninja` with a script as the trial did: exit
  1, `ninja` named; `bash tools/fetch.sh` repairs it (pixi's own install does
  not: the script runs `pixi reinstall --locked` when the proof fails).
- [ ] **Step 6:** time it. Above 1 second, files already hashed are skipped by
  size, modification time and inode, and `deep` hashes all.
- [ ] **Step 7:** commit `feat: prove the installed tools (#92)`.

### Task 4: The tools by path, on macOS

**Files:** modify `justfile`, `just/setup.just`, `just/check.just`,
`just/slow.just`, `just/fetch.just`, `validation/_llvm.py`, `_mutate.py`,
`_hygiene.py`, `_tidy.py`, `engine/cmake/toolchain-llvm.cmake`, `.githooks/*`;
tests `tests/validation/test__llvm.py`, `tests/engine/test_presets.py`,
`tests/githooks/*`, `tests/checks/test_tasks.py`.

**Consumes:** `tools/bin`, `problems`. **Produces:** `_llvm.root()` gives
`tools/.pixi/envs/default` unless `SQ_LLVM_ROOT` is set, and
`_llvm.libcxx_dir() -> Path` (`lib/c++` when it exists, else `lib`).

- [ ] **Step 1: failing tests:** `test_the_locked_llvm_is_the_default`,
  `test_sq_llvm_root_still_wins`, `test_libcxx_is_found_in_either_layout`,
  `test_a_recipe_finds_the_locked_cmake_before_any_other` (a fake older `cmake`
  first on `PATH`), `test_a_recipe_without_the_tools_says_how_to_fetch_them`,
  `test_a_hook_with_a_bare_path_finds_the_tools`, and for `uv run`, whose
  Python's folder goes first: `test_uv_run_does_not_put_another_cmake_first`.
- [ ] **Step 2:** watch them fail. **Step 3:** the justfile exports `PATH` with
  `tools/bin` first and proves the tools once a command; the toolchain file and
  `_mutate.py` take the layout from one rule; `doctor` prints the proof.
- [ ] **Step 4:** `_fetch-mull` rewrites the plugin's two paths to the locked
  LLVM with `install_name_tool`, signs it again (`codesign -f -s -`), and does
  so again when the LLVM moved. Test: `test_the_plugin_names_the_locked_llvm`.
- [ ] **Step 5:** the module is the same by SHA-256 before and after (the
  trial's method: no ccache, an empty uv build cache). Ask before: two cold
  builds. Then `just test local python engine sql sanitize fuzz coverage mutate`
  and `just check local all`.
- [ ] **Step 6:** commit `build: take the tools from the lock (#92)`.

### Task 5: The selection reads the tools

**Files:** modify `validation/_checks.py`, `_ctest.py`, `_groups.py`,
`just/runner.just` (`_runner-cache-hash`); tests beside each.

- [ ] **Step 1: failing tests:** `test_a_new_tool_reruns_what_it_serves`,
  `test_another_platforms_tool_reruns_nothing`,
  `test_the_cache_hash_names_the_locked_llvm` (no `brew` in it).
- [ ] **Step 2:** watch them fail; use `_tools.identity`. **Step 3:** pass, then
  `just verify local`: everything reruns once. **Step 4:** again: nothing does.
- [ ] **Step 5:** commit `test: rerun the checks when a tool changes (#92)`.

### Task 6: The runners

**Files:** modify `just/tools.just`, `.github/actions/prepare/action.yml`,
`validation/_places.py`; tests `tests/checks/test_actions.py`.

- [ ] **Step 1: failing tests:** `test_macos_and_linux_fetch_the_locked_tools`,
      `test_no_brew_install_is_left_in_the_workflows`, and the order: the fetch
      comes before the first `just` that proves the tools.
- [ ] **Step 2:** `_tools-macos` and `_tools-linux` run `tools/fetch.sh`; GCC 14
  stays apt's, and Linux's LLVM is what Task 1 ruled. The wheel containers keep
  `linux_ccache.sh` and their own CMake. Windows is untouched.
- [ ] **Step 3:** ask before the push. A branch first (its checks), then `just
  verify everywhere` (63 minutes cold). Record minutes and cache sizes on #92.
- [ ] **Step 4:** commit `ci: fetch the locked tools on the runners (#92)`.

### Task 7: Xcode and the images, written down

**Files:** create `tools/expected.toml`; modify `validation/_tools.py`,
`.github/actions/prepare/action.yml`; tests `tests/validation/test__tools.py`.

**Produces:** per place, the compilers accepted: on macOS a list of Xcode builds
(this Mac's is `27B52`; the runner's is read from Task 6's log), on Linux GCC's
full version. MSVC joins with #89. The runner's image version is printed in
every job and not compared.

- [ ] **Step 1: failing tests:** `test_another_xcode_stops_the_run` (names both
  builds and the line to change), `test_a_listed_xcode_passes`.
- [ ] **Step 2:** implement in `problems`; commit
  `feat: hold the compilers to the written ones (#92)`.

### Task 8: The docs, and the end

- [ ] `docs/architecture/setup.md`, `testing.md`, `stores.md`, `README.md`,
  `CLAUDE.md` (the toolchain's rule, and Homebrew's place in it): Homebrew
  installs just and uv alone; how to move a tool's version, step by step.
- [ ] `HANDOFF.md`, #92, this plan and `tool-pinning.md` archived.
- [ ] `just verify local deep` is Tomas's call (an hour). `just verify local`
  passes; ask before any uninstall from Homebrew, which nothing here needs.
