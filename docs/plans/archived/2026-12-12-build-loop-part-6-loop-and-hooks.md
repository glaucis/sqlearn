---
type: task
tags: [build-loop, just-loop, git-hooks, pre-commit, pre-push, bazel, validation, implementation-plan]
summary: "Implementation plan for part 6 of the build loop: a `just loop` command running staged checks on macOS, Linux and Windows, recording passed content by git tree, and git hooks that trust those records to skip checks or refuse pushes."
related: [docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/build-loop.md, docs/workflows/16-proposed-day-to-day.drawio, validation/_loop.py, validation/_passes.py, validation/_windows_vm.py, validation/_linux_vm.py, validation/_stores.py, validation/_command.py, just/loop.just, justfile, ".githooks/pre-commit"]
mdindex: [type=0ebb42, tags=5d5e76, summary=06284f, related=4e3202, qmd=09bf73]
qmd: {metadata: {type: task, tags: [build-loop, just-loop, git-hooks, pre-commit, pre-push, bazel, validation, implementation-plan], archived: true}}
---

# Part 6: `just loop`, the record of passes and the hooks, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** one command, `just loop`, runs the spec's day-to-day stages on the
Mac, then in the Linux machine, then in Windows, stops at the first failure, and
records the content that passed on each; a commit of passed content checks
nothing again, and a push is refused until its tip passed on all three.

**Architecture:** a stage table in `validation/_loop.py` built from what `just`
already runs (`_command.types()`, `_bazel.found`, `_bazel.test`, the plain
recipes), one Bazel invocation a stage so it can stop at the first failure. The
key of a pass is the working tree's content, `git write-tree` of a temporary
index (the snapshot `_windows_vm` already makes), stored by
`validation/_passes.py` in `.git/sqlearn-checks/passes/<tree>.json` with the
platforms that passed it. The Mac writes every record; the VMs run their
platform stages through one entry each (`just loop local --platform`). The
pre-commit hook reads the staged tree's record before anything else; the
pre-push hook reads each pushed tip's.

**Tech Stack:** Python 3.12 under uv (stdlib only in the hooks' path), Bazel
9.3.3, git plumbing (`write-tree`, `rev-parse <c>^{tree}`, `rev-list`), the
part 3 and part 4 machines (`_linux_vm`, `_windows_vm`), pytest with stand-ins.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md),
"The day-to-day flow" (stages 1 to 12), "Windows arm64 in every loop, after
Linux", "The agent's calls" (`just loop` a command of its own,
`just verify local` unchanged); diagram
[16-proposed-day-to-day.drawio](../../workflows/16-proposed-day-to-day.drawio).
**Index:** [the index plan](2026-12-10-build-loop.md), part 6.

## Decided for this part (Tomas, 2026-12-12, "all recommended")

1. **The pre-push hook requires each pushed ref's tip** to have passed on
   macOS, Linux arm64 and Windows arm64; earlier commits need only the
   pre-commit hook (the spec said every commit; GitHub rechecks every push).
   The 122 unpushed commits on `main` need nothing: only their tip.
2. **A machine that cannot run fails the loop**: the loop records the
   platforms that passed, exits non-zero naming the missing one, and the push
   stays refused. No override.
3. **Every `just loop` runs all three**, macOS then Linux arm64 then Windows
   arm64; no Mac-only variant.

## The builder's calls (Tomas may overrule any)

- **A commit without a record** runs today's `just pre-commit` over the
  exported index, then is allowed, with one line saying no pass is recorded
  ("commit freely", the spec). A partial commit has its own tree, so it takes
  this path.
- **Stage 2's "changed files"**: the files that differ between the working
  tree and the newest macOS-passed tree among HEAD's first-parent ancestors;
  all files when there is none. `ty` stays project-wide.
- **A last Mac stage, "the rest of the tier"**: links, workflows, libraries,
  devdata, stubs, the docs build, the untyped tests (`-full,-push`), so a
  record covers what `just verify local` covers. Never recorded: commitlint,
  the attribution check, the vulnerabilities (the spec).
- **The VMs' stages**: Linux runs engine, the analysis and headers checks,
  the module, sql, the validations and python; Windows runs engine and python,
  as GitHub's Windows does.
- **A dirty submodule refuses the record** (the tree holds a submodule's HEAD
  alone, so an edit inside it would record a pass for content not tested), with
  a `Fix:` line; this closes part 4's carry gap for the loop.
- **The key is taken once after stage 2's formatters write, and again at the
  end**; a difference (an edit or the docs tagger during the run) records
  nothing and says why.
- **The record**: `.git/sqlearn-checks/passes/<tree>.json`, written
  atomically (`_bench.save_record`'s pattern), the 500 newest or 90 days,
  trimmed by the loop and the daily clean; `passes` joins `KEPT_RECORDS`; a
  row on the stores page.
- **`just loop` is a plain command** (no place, type or depth); `dry=yes`
  lists the stages and what would run.
- **ADR 0094** records the record's return for hook trust only: Bazel's caches
  stay the only memory of results (ruling 5 of part 7a stands for checks).

## Global constraints

The index plan's (one task at a time on `build-loop-part-6`, the failing test
first, a fresh reviewer a task, timings on the standing go-ahead with the load
recorded, pushes and GitHub runs only on Tomas's word), and these:

- `just verify local` keeps its meaning and its tests; the loop adds, it does
  not replace.
- The hooks need nothing but git, a POSIX shell and the checkout's `.venv`
  Python; they check for `just`, `.venv` and `tools/bin/bazel` first and fail
  with a `Fix:` line, never a traceback (ADR 0065).
- The hooks read the index, not the tree; never `--no-verify` on a commit;
  never `git stash` (shared by every session and worktree).
- One machine at a time, under part 3's lock; a VM's exit 125 or 255 is "not
  passed", named, never a crash.
- Windows held to what GitHub's Windows runs today (engine and python; its
  skip list).
- Every store on `docs/architecture/stores.md` with owner, bound and cleaner,
  in the commit that makes it (ADR 0082).

## Review focus

1. **A record for content that was not what was tested**: an edit, the docs
   tagger or a dirty submodule during the run (task 3,
   `test_an_edit_during_the_run_records_nothing`,
   `test_a_dirty_submodule_refuses_the_record`).
2. **Two worktrees or two loops at once** writing the same record (task 1,
   `test_two_writers_leave_one_whole_record`; the lock for the machines).
3. **A push of a branch the remote does not have, a deleted ref, a merge tip,
   a force push** (task 7, one test each).
4. **`clean local stale` or the daily clean deleting the records** (task 1,
   `test_the_cleaner_keeps_the_passes`).
5. **A loop on a machine without the VMs set up** (a fresh clone, or in the
   Linux machine itself): it must refuse with a `Fix:` line, not try to start a
   machine from inside one (task 5, `test_the_loop_inside_a_machine_refuses`).

---

### Task 1: The record of passes

**Files:**
- Create: `validation/_passes.py`, `tests/validation/test__passes.py`
- Modify: `validation/_windows_vm.py` (`snapshot` calls `working_tree`),
  `validation/_stores.py` (`KEPT_RECORDS` += `"passes"`, the trim),
  `docs/architecture/stores.md` (the row), `tests/validation/BUILD.bazel`

**Interfaces:**
- Produces: `working_tree(root: Path) -> str` (the tree of the working files by
  a temporary index; `snapshot`'s logic, moved); `index_tree(root: Path) ->
  str` (`git write-tree` of the real index, honouring `GIT_INDEX_FILE`);
  `commit_tree(root: Path, commit: str) -> str`; `dirty_submodules(root:
  Path) -> list[str]`; `record(root: Path, tree: str, platform: str) -> None`
  (platforms `"macos"`, `"linux-arm64"`, `"windows-arm64"`); `passed(root:
  Path, tree: str) -> frozenset[str]`; `trim(root: Path, keep: int = 500,
  days: int = 90) -> list[Path]`; `newest_passed_ancestor(root: Path,
  platform: str) -> str | None`.

- [x] **Step 1: Write the failing tests** on scratch repositories:
  `test_the_working_tree_holds_untracked_and_unstaged_files`,
  `test_the_index_tree_follows_git_index_file`,
  `test_a_recorded_platform_is_found_by_tree`,
  `test_two_writers_leave_one_whole_record`,
  `test_a_dirty_submodule_is_named`, `test_the_trim_keeps_the_newest`,
  `test_the_cleaner_keeps_the_passes` (in `test__stores.py`),
  `test_the_snapshot_is_unchanged` (the existing Windows snapshot tests pass
  through `working_tree`).
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the record of passes`.

### Task 2: The Mac's stages as a runner

**Files:**
- Create: `validation/_loop.py`, `just/loop.just`,
  `tests/validation/test__loop.py`
- Modify: `justfile` (the import, the header comment naming `loop`),
  `validation/_command.py` (only to share what the loop reuses)

**Interfaces:**
- Consumes: `_command.types()`, `_bazel.found`, `_bazel.test`, the plain
  recipes (`fmt`, `pre-commit`'s parts, `build local module`, `validate local`).
- Produces: `Stage` (a frozen dataclass: `name`, `run: Callable[[Path], int]`,
  `where: frozenset[str]` of platforms); `MAC_STAGES: tuple[Stage, ...]` in
  diagram 16's order: format (writes), fast checks on the changed files,
  compile (`build engine`), C++ tests (`test engine`), clang-tidy and
  include-what-you-use (`check analysis includes headers`), the module, SQL and
  validations, Python tests, the rest of the tier; `run_stages(root,
  stages, *, dry: bool) -> int` (stops at the first non-zero code, closes with
  the usual table, each stage keeping `--keep_going` inside itself).

- [x] **Step 1: Write the failing tests** with stand-in `just` and `bazel`:
  `test_the_stages_run_in_diagram_16s_order`,
  `test_a_failing_stage_stops_the_rest`,
  `test_the_fast_checks_take_the_changed_files`,
  `test_a_dry_loop_runs_nothing_and_lists_the_stages`,
  `test_the_rest_of_the_tier_covers_verify_locals_rows` (the union of the
  stages' selections equals `verify local`'s by-change rows, less those never
  recorded).
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Run** `just loop` on the Mac with the VM stages not yet
  wired, timed warm, the load recorded.
- [x] **Step 4: Commit**: `feat: just loop runs the Mac's stages`.

### Task 3: The key and the Mac's record

**Files:**
- Modify: `validation/_loop.py`, `tests/validation/test__loop.py`

**Interfaces:**
- Consumes: `working_tree`, `dirty_submodules`, `record` (task 1).

- [x] **Step 1: Write the failing tests**:
  `test_a_passing_loop_records_macos`,
  `test_an_edit_during_the_run_records_nothing`,
  `test_a_dirty_submodule_refuses_the_record` (exit non-zero, a `Fix:` line),
  `test_a_failing_loop_records_nothing`.
- [x] **Step 2: Run them, see them fail; implement** the key after stage 2,
  the second key at the end, the record; **see them pass.**
- [x] **Step 3: Commit**: `feat: just loop records the content it passed`.

### Task 4: The machines run their platform stages

**Files:**
- Modify: `validation/_linux_vm.py` and `validation/_windows_vm.py` (`run`
  takes a word list instead of `(task, types)`; `_windows_vm.run` takes a
  precomputed snapshot commit), `validation/_command.py` (`loop` in
  `IN_THE_MACHINE`, `--platform` running only `LINUX_STAGES` or
  `WINDOWS_STAGES`), `validation/_loop.py`
- Test: `tests/validation/test__linux_vm.py`, `test__windows_vm.py`,
  `test__command.py`, `test__loop.py`

**Interfaces:**
- Produces: `LINUX_STAGES`, `WINDOWS_STAGES` (subsets of the stage table);
  `_linux_vm.run(root, words, *, options, dry) -> int`,
  `_windows_vm.run(root, words, *, options, dry, snapshot: str | None) ->
  int`; every existing caller keeps working through a thin `(task, types)`
  wrapper.

- [x] **Step 1: Write the failing tests** (stand-in `container`, `prlctl`,
  `ssh`): `test_the_linux_machine_runs_the_loops_platform_stages`,
  `test_windows_runs_engine_and_python_alone`,
  `test_windows_carries_the_loops_snapshot`,
  `test_the_old_task_form_still_runs` (each VM).
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the machines run the loop's stages`.

### Task 5: The loop drives the machines

**Files:**
- Modify: `validation/_loop.py`, `tests/validation/test__loop.py`,
  `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 6)

- [x] **Step 1: Write the failing tests** with fake machines:
  `test_linux_runs_after_the_mac_and_records`,
  `test_windows_runs_after_linux_and_records`,
  `test_a_machine_down_fails_the_loop_and_names_it` (125 and 255; the Mac's
  record kept, decision 2),
  `test_a_mac_failure_starts_no_machine`,
  `test_the_loop_inside_a_machine_refuses`.
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Measure** `just loop` for real, warm with nothing changed,
  then after one line of `engine/src/core/error.cpp` (undone after), the load
  recorded; write both under "Measured", part 6.
- [x] **Step 4: Commit**: `feat: just loop runs Linux and Windows after the
  Mac`.

### Task 6: The pre-commit hook trusts a recorded pass

**Files:**
- Modify: `.githooks/pre-commit`, `tests/githooks/test_pre_commit.py`,
  `tests/githooks/BUILD.bazel` (the new module among its data)

**Interfaces:**
- Consumes: `index_tree`, `passed` (task 1), through the checkout's `.venv`
  Python (`python -I -m validation._passes check-index`, exit 0 when macOS
  passed the staged tree).

- [x] **Step 1: Write the failing tests**:
  `test_a_recorded_tree_commits_without_checks` (the stand-in `just` never
  called), `test_an_unrecorded_tree_runs_todays_checks_and_says_so`,
  `test_a_partial_commit_takes_todays_path`,
  `test_a_merge_through_pre_merge_commit_trusts_the_record`,
  `test_a_missing_venv_refuses_with_a_fix_line`.
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the pre-commit hook trusts a recorded pass`.

### Task 7: The pre-push hook checks the pushed tips

**Files:**
- Modify: `.githooks/pre-push` (read stdin's `<lref> <lsha> <rref> <rsha>`
  lines; each tip's `^{tree}` must have all three platforms; then `pins_test`
  as today), `validation/_passes.py` (`check-push`),
  `tests/githooks/test_pre_push.py`

- [x] **Step 1: Write the failing tests** (real pushes to a scratch bare
  remote): `test_a_tip_passed_on_all_three_pushes`,
  `test_a_missing_platform_refuses_and_names_it` (the commit, its tree, the
  platform, `Fix: just loop`), `test_a_new_branch_is_checked`,
  `test_a_deleted_ref_needs_nothing`, `test_a_merge_tip_is_checked`,
  `test_a_force_push_is_checked`, `test_pins_test_still_runs`,
  `test_earlier_commits_need_no_record` (decision 1).
- [x] **Step 2: Run them, see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the pre-push hook refuses an unpassed tip`.

### Task 8: ADR 0094, the docs, and the pass mark

**Files:**
- Create: `docs/adr/0094-a-recorded-pass-lets-the-hooks-skip.md` (listed in
  `docs/adr/index.md`)
- Modify: `docs/architecture/testing.md` (the tier table's commit and push rows;
  "Nothing is remembered but by Bazel" qualified), `docs/architecture/setup.md`
  (the hooks), `CLAUDE.md` (the Checks bullets: the loop, the hooks; "Bazel's
  caches are the only memory" for results), the root `justfile` header,
  `docs/plans/archived/2026-12-10-build-loop.md` (part 6's row, its pass mark),
  `HANDOFF.md`

- [x] **Step 1: The pass mark, for real**: `just loop` stops at a planted
  failure in stage 4 (undone after); a commit of passed content runs no check
  (the hook's output); a push of a tip without the Windows pass is refused,
  then passes after the loop (to a scratch remote, never GitHub).
- [x] **Step 2: ADR 0094 and the docs**; `just fmt local all`,
  `just check local all`, `just verify local`.
- [x] **Step 3: Commit**: `docs: just loop and the hooks, measured`, the index
  plan's part 6 row ticked.
