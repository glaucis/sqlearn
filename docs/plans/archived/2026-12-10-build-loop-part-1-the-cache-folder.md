---
type: task
tags: [cache, bazel, uv, pixi, worktrees, justfile, implementation-plan, tooling]
summary: "Implementation plan, part 1 of the build loop: one shared sqlearn_cache folder beside the main checkout for Bazel, uv and pixi caches, with a Bazel wrapper, a daily cleaner and workflow updates, split into seven tasks."
related: [docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-10-build-loop.md, tools/cache_root.sh, tools/fetch.sh, justfile, ".bazelrc", validation/_stores.py, validation/_command.py, engine/bazel/toolchain/repos.bzl, docs/architecture/stores.md, docs/architecture/setup.md]
mdindex: [type=0ebb42, tags=18fd43, summary=80d3cd, related=ff346c, qmd=0a7709]
qmd: {metadata: {type: task, tags: [cache, bazel, uv, pixi, worktrees, justfile, implementation-plan, tooling], archived: true}}
---

# Part 1: the cache folder, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every checkout and worktree on a machine shares one cache folder,
`sqlearn_cache`, beside the main checkout, holding Bazel's three stores, uv's
and pixi's caches, kept to its bounds by `just` itself.

**Architecture:** one script, `tools/cache_root.sh`, names the folder: the
variable `SQ_CACHE` when set, else `<the main checkout's parent>/sqlearn_cache`
found from git's common directory, so every worktree gets the same.
`tools/bin/bazel` becomes a small wrapper that writes the folder's three Bazel
paths into a generated, git-ignored `.bazelrc.cache`, which `.bazelrc`
imports; the justfile exports `SQ_CACHE` and `UV_CACHE_DIR`; `tools/fetch.sh`
gives pixi its cache there. The cleaner extends `validation/_stores.py` and
runs at the end of a `just` command at most once a day.

**Tech Stack:** bash (the wrapper, the root, `fetch.sh`), just, Bazel 9.3.3's
rc files, Python 3.12 under uv (the cleaner, the tests), pytest.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md):
"A local cache folder of sqlearn's own", "Where each cache goes", "Six bounds
and rules" (1), "The agent's calls" (the cache folder's path). **Index:**
[the index plan](2026-12-10-build-loop.md), part 1.

## Global constraints

The index plan's, and these from the spec, verbatim where they are values:

- The folder: `sqlearn_cache` beside the main checkout, its subfolders
  `bazel/` (the output root), `bazel-disk/`, `bazel-repo/`, `uv/`, `pixi/`,
  Never written as one person's path. The locked tools stay in each checkout
  (task 4: pixi 0.85.0 cannot share them).
- The variable: `SQ_CACHE`, absolute. On GitHub's runners `~/.cache/sqlearn`,
  as today, so the Actions cache's paths do not change. In the Linux VM
  `/opt/sqlearn_cache` and on Windows `D:\sqlearn_cache` (parts 3 and 4 set
  them; this part only reads the variable).
- The bounds: the disk cache 40 GB and 30 days unused; all of
  `sqlearn_cache` under about 60 GB; `just` cleans it at most once a day.
- Stays in the checkout: `.venv/`, the linters' caches, `.cache/clangd/`,
  `compile_commands.json`, `build/`, `dist/`; `.git/sqlearn-checks/` stays.
- DuckDB's two ccache stores move with the rest for now; part 5 deletes them.

## Review focus

The inputs the spec implies and no test below would otherwise meet, most
likely first; each has its test in the task named:

1. A worktree inside the main checkout (`.claude/worktrees/<name>`): it must
   resolve to the main checkout's sibling, not its own (task 1,
   `test_a_nested_worktree_gets_the_main_checkouts_root`).
2. A path with a space in it, as a folder under `~/Library` has: every script
   quotes it (task 1, `test_a_root_with_a_space_works`; task 2,
   `test_wrapper_quotes_a_root_with_a_space`).
3. The cleaner running while a build reads the cache: nothing read in the last
   hour is removed (task 6, `test_trim_keeps_what_was_read_within_an_hour`).
4. A checkout deleted or moved: its output base is orphaned and goes at the
   next daily clean (task 6, `test_trim_removes_an_orphaned_output_base`).
5. `SQ_CACHE` given relative, or the command run outside a git checkout:
   refused with a `Fix:` line, never a folder made in the wrong place (task 1,
   `test_a_relative_root_is_refused`, `test_outside_git_is_refused`).

---

### Task 1: The cache root, named once

**Files:**
- Create: `tools/cache_root.sh`
- Modify: `justfile` (export `SQ_CACHE` beside `SQ_TOOLS`, about line 91)
- Test: `tests/checks/test_cache_root.py`

**Interfaces:**
- Produces: `bash tools/cache_root.sh` prints the absolute root, creating it
  if missing, exit 0; exit 1 with a message and a `Fix:` line when
  `SQ_CACHE` is relative or no git checkout is found. The justfile's
  `SQ_CACHE` is exported to every recipe.

- [x] **Step 1: Write the failing tests** in `tests/checks/test_cache_root.py`,
  each in a scratch git repository under `tmp_path`, running the script by
  `subprocess` with a clean environment:
  - `test_sq_cache_names_the_root`: `SQ_CACHE=<tmp>/elsewhere` prints that
    path and creates it.
  - `test_the_default_is_beside_the_main_checkout`: in `<tmp>/work/sqlearn`
    it prints `<tmp>/work/sqlearn_cache`.
  - `test_a_worktree_gets_the_main_checkouts_root`: from
    `git worktree add <tmp>/other/wt` it prints `<tmp>/work/sqlearn_cache`.
  - `test_a_nested_worktree_gets_the_main_checkouts_root`: the same from
    `<tmp>/work/sqlearn/.claude/worktrees/x`.
  - `test_a_root_with_a_space_works`: `SQ_CACHE="<tmp>/a b/c"`.
  - `test_a_relative_root_is_refused`: `SQ_CACHE=cache` exits 1, its output
    holds `Fix:`, nothing is created.
  - `test_outside_git_is_refused`: run in a folder with no repository, exits
    1 with `Fix:`.
- [x] **Step 2: Run them and see each fail** for the script's absence:
  `uv run --locked pytest tests/checks/test_cache_root.py -q`.
- [x] **Step 3: Write `tools/cache_root.sh`**: the main checkout is the
  parent of `git rev-parse --path-format=absolute --git-common-dir`; the
  root is its parent plus `/sqlearn_cache`.
- [x] **Step 4: Export it from the justfile**:
  `export SQ_CACHE := env("SQ_CACHE", "") || \`bash tools/cache_root.sh\``
  in just's own form, run once a command.
- [x] **Step 5: Run the tests and see them pass**; then
  `just check local all` and
  `tools/bin/bazel test --test_tag_filters=-full //tests/checks/...`.
- [x] **Step 6: Commit**: `feat: one cache root a machine, SQ_CACHE`.

### Task 2: Bazel's three stores in the root

**Files:**
- Modify: `tools/fetch.sh` (about line 371, the `bazel` link becomes a
  written script on macOS and Linux; Windows keeps its copied `bazel.exe`
  until part 4)
- Modify: `.bazelrc` (lines 4 to 13)
- Modify: `.gitignore` (`/.bazelrc.cache`)
- Test: `tests/checks/test_bazel_wrapper.py`;
  `tests/checks/test_tools_fetch.py` (one case)

**Interfaces:**
- Consumes: `tools/cache_root.sh` (task 1).
- Produces: `tools/bin/bazel`, which writes `<checkout>/.bazelrc.cache`
  holding exactly these three lines, `<root>` the cache root, then execs
  `tools/.pixi-bin/bazel` with its own arguments untouched:
  `startup --output_user_root=<root>/bazel`,
  `common --disk_cache=<root>/bazel-disk`,
  `common --repository_cache=<root>/bazel-repo`.

- [x] **Step 1: Write the failing tests** in
  `tests/checks/test_bazel_wrapper.py`, the real Bazel replaced by a fake that
  prints its arguments:
  - `test_wrapper_writes_the_three_paths`: the file's three lines, as above.
  - `test_wrapper_leaves_an_unchanged_file_alone`: a second run keeps the
    file's modification time, so Bazel does not restart its server.
  - `test_wrapper_passes_arguments_through`: `test //a:b --config=dev`
    reaches the fake as given.
  - `test_wrapper_quotes_a_root_with_a_space`.
  - In `tests/checks/test_tools_fetch.py`:
    `test_fetch_writes_the_bazel_wrapper`, `tools/bin/bazel` a script that
    names `cache_root.sh`, not a link.
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Write the wrapper from `fetch.sh`**; in `.bazelrc` replace
  the three paths with `try-import %workspace%/.bazelrc.cache`, and the
  disk cache's bounds with `--experimental_disk_cache_gc_max_size=40G` and
  `--experimental_disk_cache_gc_max_age=30d`.
- [x] **Step 4: Run the tests and see them pass**; run
  `bash tools/fetch.sh`, then `tools/bin/bazel info output_base`: it must
  begin with the root's `bazel/`. If an imported rc's `startup` line is not
  honoured, the wrapper passes `--output_user_root` before the command
  instead, and the test of step 1 says so.
- [x] **Step 5: Run `just check local all` and
  `tools/bin/bazel test --test_tag_filters=-full //tests/checks/...`.**
- [x] **Step 6: Commit**: `feat: Bazel's stores in the cache root`.

### Task 3: uv's and pixi's caches in the root

**Files:**
- Modify: `justfile` (export `UV_CACHE_DIR := SQ_CACHE + "/uv"`)
- Modify: `tools/fetch.sh` (`PIXI_CACHE_DIR` and `RATTLER_CACHE_DIR` set to
  `<root>/pixi`, beside its existing handling of those two, about line 106)
- Modify: `validation/_stores.py` (`_uv_cache`, `_pixi_cache`: the root's
  folders when `SQ_CACHE` is set)
- Test: `tests/checks/test_tools_fetch.py`, `tests/validation/test__stores.py`

**Interfaces:**
- Consumes: `SQ_CACHE` (task 1).
- Produces: `_stores._uv_cache() -> Path`, `_stores._pixi_cache() -> Path`,
  read from the root.

- [x] **Step 1: Write the failing tests**:
  `test_fetch_caches_packages_under_the_root` (a fake pixi records the two
  variables: both `<root>/pixi`); `test_stores_finds_uv_and_pixi_in_the_root`
  (`SQ_CACHE` set: the store rows name `<root>/uv` and `<root>/pixi`).
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Set the variables** in the justfile and `fetch.sh`; read them
  in `_stores.py`.
- [x] **Step 4: Run the tests and see them pass**; `uv cache dir` under
  `just` prints `<root>/uv`.
- [x] **Step 5: Run `just check local all` and the tests of
  `tests/checks` and `tests/validation`.**
- [x] **Step 6: Commit**: `feat: uv's and pixi's caches in the cache root`.

### Task 4: The locked tools outside the checkout, if pixi allows

**Files:**
- Modify: `tools/fetch.sh`, `justfile` (`tools` path, about line 87)
- Test: `tests/checks/test_tools_fetch.py`

**Interfaces:**
- Produces, if it works: `<root>/tools/<the lock's hash>/` holding what
  `tools/.pixi` and `tools/.pixi-bin` hold today, and `tools/bin/` linking
  there, so worktrees share one copy.

- [x] **Step 1: Find out** whether pixi 0.85.0 installs a lock's environment
  outside the project folder (its detached environments) by a setting
  `fetch.sh` controls without a `config.toml` in `tools/.pixi`, which
  `fetch.sh` refuses (about line 93). Read pixi's docs with context7.
- [ ] **Step 2: If it does**, write the failing test
  `test_fetch_installs_the_tools_under_the_root` (a fake pixi records where
  it was asked to install), then the change, then the test passing, then
  `just doctor` and `just check local all`, then commit
  `feat: the locked tools shared by every checkout`.
- [x] **Step 2, if it does not**: write what was found under "Measured" in
  the index plan, keep the tools in the checkout, and change the spec's row
  for them to say so, in a commit `docs: the locked tools stay in each
  checkout`.

### Task 5: GitHub's runners and every reader of the old path

**Files:**
- Modify: `.github/workflows/bazel.yml`, `.github/workflows/site.yml`
  (`SQ_CACHE: ~/.cache/sqlearn` in the job's environment, expanded to the
  home's path; the Actions cache's paths keep their names)
- Modify: `engine/bazel/toolchain/repos.bzl` (DuckDB's ccache stores under
  `<root>/duckdb-ccache` and `<root>/duckdb-sanitize-ccache`, the root read
  through `repository_ctx.getenv("SQ_CACHE")`, named in the rule's
  `environ` so a change refetches)
- Modify: `engine/bazel/duckdb/step_records.py`, `validation/_bazel_runs.py`,
  `engine/bazel/toolchain/probe/windows/shell_test.sh`, and the test cases in
  `engine/bazel/duckdb/step_paths_cases_test.py`,
  `engine/bazel/licence_facts_cases_test.py`
- Test: `tests/checks/test_workflows.py`

**Interfaces:**
- Consumes: `SQ_CACHE`.

- [x] **Step 1: Write the failing test**
  `test_every_bazel_job_names_the_cache_root` in
  `tests/checks/test_workflows.py`: each job of `bazel.yml` and `site.yml`
  that runs Bazel sets `SQ_CACHE`, and its `actions/cache` paths lie under
  it.
- [x] **Step 2: Run it and see it fail.**
- [x] **Step 3: Change the workflows and each reader**; every remaining
  `.cache/sqlearn` in the tree is then on the runners alone
  (`git grep -n '\.cache/sqlearn'` names only the workflows, the stores page
  and archived files).
- [x] **Step 4: Run the tests and see them pass**; run
      `tools/bin/bazel test --test_tag_filters=-full //engine/bazel/... //tests/checks/...`
      and `just check local all`.
- [x] **Step 5: Commit**: `feat: every reader of the caches takes the root`.

### Task 6: The cleaner, once a day

**Files:**
- Modify: `validation/_stores.py` (beside `trim`, about line 669)
- Modify: `validation/_command.py` (calls it at the end of a command)
- Test: `tests/validation/test__stores.py`, `tests/validation/test__command.py`

**Interfaces:**
- Consumes: the root's subfolders (tasks 2 and 3).
- Produces: `BOUNDS: dict[str, int]` in `_stores.py`, bytes: `bazel-disk` 40 GB,
  `bazel-repo` 10 GB, `uv` 10 GB, `pixi` 4 GB; `TOTAL = 60 * 10**9`;
  `due(root: Path, now: float) -> bool`, true when `<root>/.trimmed` is missing
  or older than a day;
  `trim_root(root: Path, now: float, bounds: Mapping[str, int] = BOUNDS) -> list[Path]`,
  which removes, oldest first by last access, what lies past each bound
  (`bazel-repo` its `content_addressable/` alone; `contents/` is Bazel's), every
  output base whose checkout no longer exists, every install base but the pinned
  Bazel version's, and never a file read in the last hour; it then writes
  `<root>/.trimmed`. Past `TOTAL` after trimming it warns with a `Fix:` line
  (ADR 0046) and removes nothing more.

- [x] **Step 1: Write the failing tests**, on folders of small files under
  `tmp_path`, `now` given:
  - `test_trim_removes_the_oldest_past_a_bound`.
  - `test_trim_keeps_what_was_read_within_an_hour`.
  - `test_trim_removes_an_orphaned_output_base`.
  - `test_trim_keeps_the_pinned_install_base`.
  - `test_trim_warns_past_the_total`.
  - `test_due_once_a_day`: due with no stamp, not due an hour after, due a
    day after.
  - In `test__command.py`: `test_a_command_trims_when_due` (the cleaner
    called once, and not again the same day).
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Write `due` and `trim_root`, and the call in
  `_command.py`**; a removal that fails is left for the next day, as `trim`
  does.
- [x] **Step 4: Run the tests and see them pass**, then the tests of
  `tests/validation` and `just check local all`.
- [x] **Step 5: Commit**: `feat: the cache root kept to its bounds daily`.

### Task 7: The move on this Mac, timed, and the docs

**Files:**
- Modify: `docs/architecture/stores.md` (each row of the root: where, owner,
  bound, cleaner), `docs/architecture/setup.md`, `CLAUDE.md` (the
  "Checks" lines that name the stores, if any), `HANDOFF.md`,
  `docs/plans/archived/2026-12-10-build-loop.md` (part 1's row and "Measured")

- [x] **Step 1: Time before** (run before task 2, not after it: task 2 made the
      wrapper, so "before" had to be taken first, on `main`'s tree; ruling R1 of
      the ledger; steps 1 and 2 ran before task 2), on the tree of task 6's
      commit, before `bash tools/fetch.sh` makes the wrapper:
      `just verify local` three times with nothing changed, the median and the
      load (`uptime`) written down.
- [x] **Step 2: Fill the root from the old stores**, as copies, so nothing
  compiles again: `cp -c -R` (APFS clones) of
  `~/.cache/sqlearn/bazel-disk-cache` to `<root>/bazel-disk` and of
  `~/.cache/sqlearn/bazel-repository-cache` to `<root>/bazel-repo`; then
  `just setup`.
- [x] **Step 3: Time after**: `just verify local` three times, nothing
  changed, the median and the load; then in a new worktree
  `just test local engine`, whose Bazel summary must show no compile, only
  disk-cache hits. A median slower than step 1's stops the part (the index
  plan's rule).
- [x] **Step 4: Ask Tomas** (he said yes on 2026-12-10; its server had already
      exited, and the folder is gone) before removing
      `~/.cache/sqlearn` alone (22 GB by `du`, less freed: APFS clones), its
      old Bazel server shut down first: what, how big, that it cannot be
      undone. Remove it only on his word. `~/.cache/uv` and
      `~/Library/Caches/rattler` are every project's, and stay (the final
      review's ruling).
- [x] **Step 5: The docs**: the stores page's rows, `setup.md`'s description
  of where the caches are, `HANDOFF.md`, the index plan's part 1 row and
  "Measured"; `just fmt local all`, `just check local all`,
  `just verify local`.
- [x] **Step 6: Commit**: `docs: the cache root on the stores page`, the
  index plan's row ticked in it.
