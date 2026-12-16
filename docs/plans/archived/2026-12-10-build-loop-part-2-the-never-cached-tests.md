---
type: task
tags: [bazel, caching, tests, sharding, build-loop, githooks, pytest]
summary: "Implementation plan, part 2 of the build loop, converting never-cached external tests into cached ones with declared inputs, moving pins_test to a pre-push hook, and sharding slow tooling tests."
related: [docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/build-loop.md, engine/bazel/checks_cover.py, engine/bazel/pytest_main.py, engine/bazel/pytest.bzl, engine/bazel/paths.bzl, tests/githooks/BUILD.bazel, tests/docs/test_links.py, tests/engine/test_raw_layer.py, tests/checks/test_tools_by_path.py, tests/validation/test__bazel.py, tests/validation/BUILD.bazel]
mdindex: [type=0ebb42, tags=d8b631, summary=f72caf, related=6ad164, qmd=4f266a]
qmd: {metadata: {type: task, tags: [bazel, caching, tests, sharding, build-loop, githooks, pytest], archived: true}}
---

# Part 2: the never-cached tests, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [x]`) syntax for tracking.

**Goal:** `just verify local` with nothing changed runs under 10 s, because
the tests tagged `external` declare what they read and are cached, `pins_test`
runs at push time, and the slow tooling tests run in parallel shards.

**Architecture:** twelve test targets are tagged `external` and `no-cache`
today, so Bazel runs them on every command; five of them are about 90 per cent
of a nothing-changed run (test_commit_msg 29.9 s, test__bazel 22.1 s,
test_tools_by_path 13.6 s, test_links 12.6 s, test_pre_commit 11.5 s, measured
2026-12-10 under load). Each one that reads the checkout for files it could
name gets those files as declared data, and loses `external`. One new input
stands in for git's listing: `//:checked_paths`, a file of the checked files'
paths written at analysis time, which changes only when a file is added,
removed or renamed. The checks of the hooks' executable bit in git's index move
into `//:checks_cover_test`, which already reads git and stays `external`.
Sharding is Bazel's `shard_count` on `sq_pytest`, honoured by
`engine/bazel/pytest_main.py`.

**Tech Stack:** Bazel 9.3.3 (Starlark rules, `py_test`, sharding by
`TEST_SHARD_INDEX`, `TEST_TOTAL_SHARDS`, `TEST_SHARD_STATUS_FILE`), Python
3.12 under uv, pytest, bash for the hook.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md):
"Decided", step 8 of the day-to-day flow (the `external` tests, `pins_test` to
the pre-push hook, `sandbox_test` on Linux alone) and step 11 (the pre-push
hook), the GitHub list's item 5 (sharding), and "How fine Bazel's steps are, and
where the time goes". **Index:** [the index plan](2026-12-10-build-loop.md),
part 2. **Facts:** each target's undeclared reads, gathered 2026-12-10, are
summarised in the table below; the code's own comments say the rest.

## Global constraints

The index plan's, and these:

- Every task runs through `just`; Python through `uv` alone; British English
  in prose, American spelling in identifiers; a refusal ends with a `Fix:`
  line (ADR 0046).
- A test that reads a file must declare it (data, deps or env in its
  `BUILD.bazel`); `just verify local sweep` is the audit of that, and its fix
  line says so (`validation/_bazel.py`, `MISSED_FIX`).
- A test kept `external` keeps `no-cache` beside it (`one_home_test`).
- Windows is held to what GitHub's Windows runs today: no target's platform
  restriction changes in this part.
- The `_py313` and `_py314` copies follow their 3.12 target (they are the same
  file, in the full tier).
- No check runs a benchmark (ADR 0072). The timings here are build and test
  commands under the index plan's standing go-ahead, the load recorded.

## The twelve, and what each becomes

| Target | Reads beyond its data | Becomes |
| --- | --- | --- |
| `//:checks_cover_test` | git's listing, untracked included | stays `external` (0.9 s), and takes the hooks' mode check (task 1) |
| `//engine/bazel/tests:cmake_files_test` | git's tracked listing | stays `external` (0.15 s) |
| `//engine/bazel/tests:pins_test` | submodules' state, live | the pre-push hook, out of the local by-change tier (task 6; tagged `push` after the final review, so GitHub's by-change runs keep it) |
| `//engine/bazel/tests:sandbox_test` | how Bazel ran it | stays `external`, Linux alone, as today |
| `//engine/bazel/toolchain/probe/windows:shell_test` | the runner | stays `external`, Windows alone, as today |
| `//tests/githooks:test_commit_msg`, `test_pre_commit`, `test_pre_merge_commit` | each hook's mode in git's index; `test_pre_commit` the justfiles | cached (task 1) |
| `//tests/docs:test_links` | every tracked Markdown file, each link target's existence, `git check-ignore` | cached (task 2) |
| `//tests/engine:test_raw_layer` | every file of `engine/` | cached (task 3) |
| `//tests/checks:test_tools_by_path` | one `git grep` over the checkout; `commitlint.config.mjs` | cached (task 4) |
| `//tests/validation:test__bazel` | a nested Bazel over every package | cached, split (task 5) |

## Review focus

The inputs the spec implies and no test below would otherwise meet, most
likely first; each has its test in the task named:

1. A content edit of a file no Markdown links to (a C++ source) must not rerun
   `test_links`; adding a file must (task 2,
   `test_the_path_list_changes_only_with_the_set_of_files`; task 8's planted
   edits).
2. A hook committed without its executable bit is still caught, now by
   `checks_cover_test` (task 1, `test_a_hook_without_its_executable_bit_fails`).
3. A new test file added under `tests/` reruns the `test__bazel` cases that
   list every test (task 5, through `//:checked_paths`; task 8's planted edit).
4. `git push` with no locked Bazel (a fresh clone before `just setup`): the
   hook refuses with a `Fix:` line, never a traceback (task 6,
   `test_pre_push_without_bazel_refuses`).
5. A sharded file run whole by the coverage gate still runs every case once
   (task 7, `test_a_sharded_file_runs_whole_without_shards`).

---

### Task 1: The hooks' tests cached, their mode check in checks_cover_test

**Files:**
- Modify: `engine/bazel/checks_cover.py`, `BUILD.bazel` (the target near line
  348; its comment near 160)
- Modify: `tests/githooks/BUILD.bazel` (`_INDEX`, the data of
  `test_pre_commit`), `tests/githooks/test_commit_msg.py:432-441`,
  `test_pre_commit.py:286-294`, `test_pre_merge_commit.py:121-130`
- Test: `engine/bazel/tests/checks/checks_cover_cases_test.py`, the three
  hook tests

**Interfaces:**
- Produces: `checks_cover.py` fails, with a `Fix:` line naming
  `git update-index --chmod=+x <path>`, when a file under `.githooks/` is in
  git's index with a mode other than `100755`.

- [x] **Step 1: Write the failing test**
  `test_a_hook_without_its_executable_bit_fails`: a scratch repository whose
  index holds `.githooks/pre-commit` at `100644` makes the check fail with
  the path and the `Fix:` line; at `100755` it passes.
- [x] **Step 2: Run it and see it fail** for the missing check.
- [x] **Step 3: Add the check** to `checks_cover.py` beside its `git ls-files
  --stage` read; delete the three hook tests' own index-mode cases.
- [x] **Step 4: Make the three targets cacheable**: `_INDEX` loses `external`
  (keep `tree` only where a test needs the checkout's `tools/bin` by path, as
  `test__command` does today); `test_pre_commit`'s data gains `//:justfiles`;
  any file a hook test reads gains its declaration (`//:githooks`,
  `//:commitlint.config.mjs`). Update the comment at
  `tests/githooks/BUILD.bazel:5-17` to say why each is cached now.
- [x] **Step 5: Run** `tools/bin/bazel test --test_tag_filters=-full
  //:checks_cover_test //tests/githooks/...` twice: the second run takes all
  three hook tests from the cache.
- [x] **Step 6: Commit**: `feat: the hooks' tests cached, their mode in
  checks_cover`.

### Task 2: The path list, and test_links on declared files

**Files:**
- Create: `engine/bazel/paths.bzl` (the rule `sq_paths`, as built)
- Modify: `BUILD.bazel` (`//:checked_paths`), `tests/docs/BUILD.bazel:43-52`,
  `tests/docs/test_links.py`
- Test: `engine/bazel/tests/paths_test.py` (new, registered in
  `engine/bazel/tests/BUILD.bazel`), `tests/docs/test_links.py`

**Interfaces:**
- Produces: `sq_paths(name, srcs)`: a rule whose one output,
  `<name>.txt`, holds the sorted workspace-relative paths of `srcs`' files,
  one a line, written by `ctx.actions.write` at analysis, so no file's content
  is an input. `//:checked_paths` is `sq_paths` over `:checked_files`.

- [x] **Step 1: Write the failing tests**:
  `test_the_path_list_names_every_checked_file` (the list equals the
  rootpaths of `//:checked_files`, given both as data);
  `test_the_path_list_changes_only_with_the_set_of_files` (the rule's action
  has no input file: read through `bazel aquery` in a test of
  `engine/bazel/tests/`, or by the rule's own construction asserted on its
  provider; say which).
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Write `sq_paths` and `//:checked_paths`.**
- [x] **Step 4: Rewrite `test_links.py` to read declared files**: the
  Markdown files from its data (a filegroup of the `.md` files of
  `//:checked_files`, made beside `checked_paths` by a `filter` in
  `paths.bzl` or a glob), link targets' existence from `//:checked_paths`, no
  git; a `related:` entry not in the list is missing (as an ignored one is
  today); `SKIPPED` kept. The target loses `external` and `tree`; its four
  cases keep their names.
- [x] **Step 5: Run** `tools/bin/bazel test --test_tag_filters=-full
  //tests/docs/... //engine/bazel/tests:paths_test`; then edit a C++ comment,
  rerun: `test_links` is cached; add an empty Markdown file, rerun: it runs.
  Undo both.
- [x] **Step 6: Commit**: `feat: test_links reads the declared files`.

### Task 3: test_raw_layer on the engine's declared files

**Files:**
- Modify: `tests/engine/BUILD.bazel:56-66`, `tests/engine/test_raw_layer.py`
- Modify: `engine/bazel/paths.bzl` (a filter by prefix, if task 2 did not
  make one)

**Interfaces:**
- Consumes: `//:checked_files`; task 2's filter if it exists.

- [x] **Step 1: Write the failing test**: a case that plants a file holding
  `allocate_aligned` among the test's declared engine files (a fixture list)
  and sees the check fail, and one outside `engine/src/raw/` and
  `engine/tests/raw/` passing when clean.
- [x] **Step 2: Run it and see it fail.**
- [x] **Step 3: Read the declared engine files** (every checked file under
  `engine/` outside the submodules), no git; the target loses `external` and
  `tree`.
- [x] **Step 4: Run** the test and its `_py313` copy; edit a C++ comment:
  it reruns (0.1 s, accepted); edit a Markdown file: it is cached.
- [x] **Step 5: Commit**: `feat: test_raw_layer reads the declared engine
  files`.

### Task 4: test_tools_by_path cached, its git grep split out

**Files:**
- Modify: `tests/checks/test_tools_by_path.py:426-435`,
  `tests/checks/BUILD.bazel:17-40`
- Create: `tests/checks/test_no_linux_gcc.py` (the `SQ_LINUX_GCC` check over
  `//:checked_files`, with its own target)

- [x] **Step 1: Write the failing test** in `test_no_linux_gcc.py`: a file of
  its data naming `SQ_LINUX_GCC` outside `docs/` and Markdown fails, with the
  path; none passes. Data: `//:checked_files`.
- [x] **Step 2: Run it and see it fail** (no file yet).
- [x] **Step 3: Move the check** out of `test_tools_by_path.py`; declare
  `//:commitlint.config.mjs` in its data; the target loses `external` (keeps
  `tree`, which it needs to prove the installed tools by path); update the
  comment at `tests/checks/BUILD.bazel:17-21`.
- [x] **Step 4: Run** `tools/bin/bazel test --test_tag_filters=-full
  //tests/checks/...` twice: the second takes `test_tools_by_path` from the
  cache.
- [x] **Step 5: Commit**: `feat: test_tools_by_path cached`.

### Task 5: test__bazel split: its stand-in cases cached, its real-Bazel cases declared

**Files:**
- Modify: `tests/validation/BUILD.bazel:36-55`,
  `tests/validation/test__bazel.py`
- Create: `tests/validation/test__bazel_real.py` (the cases that take the
  `real` or `every_test` fixtures, near `test__bazel.py:899-990`)

**Interfaces:**
- Consumes: `//:checked_paths` (task 2), `//:checked_bazel_files`.

- [x] **Step 1: Move the real-Bazel cases** to `test__bazel_real.py`, names
  unchanged, with their fixtures; the rest stay.
- [x] **Step 2: Declare**: `test__bazel` loses `external`, `tree` and
  `no-sandbox` if nothing left needs them (its stand-in cases need none);
  `test__bazel_real` keeps `tree` and `no-sandbox`, loses `external`, and
  declares `//:checked_bazel_files`, `//:checked_paths` (a test file added
  changes `tests(//...)`), `//:justfiles`, `//engine/bazel:flags.bzl`,
  `//engine/bazel:full.sh`, and the root's Bazel files (`MODULE.bazel`,
  `MODULE.bazel.lock`, `REPO.bazel`, `.bazelrc`, `.bazelversion`,
  `.bazelignore`) as data.
- [x] **Step 3: Run** both twice: the second run takes both from the cache;
  add an empty `tests/validation/test_planted.py` and its entry in that
  package's BUILD options (`sq_pytest_files` refuses a file it is not told
  about), rerun:
  `test__bazel_real` runs and `test__bazel` is cached. Undo.
- [x] **Step 4: Commit**: `feat: test__bazel cached, its real Bazel declared`.

### Task 6: pins_test at push time

**Files:**
- Create: `.githooks/pre-push`
- Modify: `engine/bazel/tests/BUILD.bazel:1274-1294` (`pins_test` tagged
  `full`, still `external` and `no-cache`; the final review's fix wave tagged
  it `push` instead, which the local by-change tier leaves out and GitHub's
  by-change filter, `-full`, keeps)
- Test: `tests/githooks/test_pre_push.py` (new; registered as the other hook
  tests are, cached like them after task 1)

**Interfaces:**
- Produces: `.githooks/pre-push`, which runs
  `tools/bin/bazel test //engine/bazel/tests:pins_test` in the checkout and
  refuses the push when it fails; with no `tools/bin/bazel`, it refuses with
  `Fix: just setup`. Part 6 adds the pass records to it.

- [x] **Step 1: Write the failing tests** in `test_pre_push.py`, on scratch
  repositories with a stand-in Bazel as the other hook tests use:
  `test_pre_push_runs_pins_test` (the stand-in records the label),
  `test_a_failing_pins_test_refuses_the_push`,
  `test_pre_push_without_bazel_refuses` (exit not 0, `Fix:` in its output).
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Write the hook**, mode `100755` (task 1's check holds it);
  tag `pins_test` `full`.
- [x] **Step 4: Run** the new tests, `//:checks_cover_test`, and
  `just dry=yes verify local`: `pins_test` is no longer in the by-change tier.
- [x] **Step 5: Commit**: `feat: pins_test at push time`.

### Task 7: Sharding the slow tooling tests

**Files:**
- Modify: `engine/bazel/pytest.bzl` (a `shard_count` option, passed to
  `py_test`), `engine/bazel/pytest_main.py` (honour the shard variables),
  `tests/validation/BUILD.bazel` (the four targets)
- Test: `engine/bazel/tests/pytest/pytest_main_test.py`

**Interfaces:**
- Produces: in `pytest_main.py`, when `TEST_TOTAL_SHARDS` is set, it touches
  `TEST_SHARD_STATUS_FILE` and runs only the collected items whose index in
  collection order is `TEST_SHARD_INDEX` modulo `TEST_TOTAL_SHARDS`; unset,
  every item. `sq_pytest`'s options take `"shard_count": <int>`.

- [x] **Step 1: Time today's four** (`test__command`, `test___main__`,
  `test__bench`, `test__profile`; `test__runner` no longer exists):
  `tools/bin/bazel test --nocache_test_results` of the four, the wall time and
  `uptime` written down.
- [x] **Step 2: Write the failing tests**:
  `test_a_shard_runs_its_part_of_the_cases` (three shards of a seven-case
  file run 3, 2 and 2 distinct cases, together all seven, and each touches
  the status file); `test_a_sharded_file_runs_whole_without_shards`.
- [x] **Step 3: Run them and see them fail.**
- [x] **Step 4: Implement** the option and the selection; give each of the
  four a `shard_count` from its time (about one shard per 30 s, at most 8,
  the Mac's cores); the coverage gate keeps running whole files.
- [x] **Step 5: Time the four again** as in step 1; slower than step 1 stops
  the task and is brought to Tomas (the index plan's rule).
- [x] **Step 6: Commit**: `feat: the slow tooling tests run in shards`.

### Task 8: Measured, and the docs

**Files:**
- Modify: `docs/architecture/testing.md` (the `external` tests and the hooks,
  near lines 36, 172-180, 233-237, 624-631), `docs/specs/archived/build-loop.md`
  (its stale `test__runner`, at the GitHub list's item 5 and the measured
  section, with a line saying so),
  `docs/plans/archived/2026-12-10-build-loop.md` (part 2's row and "Measured"),
  `HANDOFF.md`

- [x] **Step 1: Nothing changed**: `just verify local` three times, the median
      and `uptime` each; the pass mark is a median under 10 s. Missed, the part
      stops: what takes the time goes to Tomas. Median 10.6 s: missed,
      `check commits` 9.8 to 11.3 s of it, one commitlint a commit in turn.
      After it linted in parallel (`85abcb1`), `check commits` 5.9 to 6.3 s and
      the median 12.2 s at load 33 to 38, Spotlight's `mds_stores` the busiest
      process: still missed under that load. On a22b40d, after the review's
      fixes, at load 19.7 to 23.5: 9.5, 9.4 and 9.3 s end to end, a median 9.4 s
      (`check commits` 3.1 to 3.3 s, Bazel's run 5.4 to 6.0 s):
      **the 10 s mark is met.**
- [x] **Step 2: A planted edit each**, then undone: a hook (the three hook
  tests rerun), `commitlint.config.mjs` (`test_commit_msg`,
  `test_tools_by_path`), a Markdown file (`test_links`), a C++ comment
  (`test_raw_layer` reruns, `test_links` does not), a new empty test file
  (`test__bazel_real`), a BUILD comment (`test__bazel_real`); and one edit
  that touches none of them (`test_links`, the hooks', `test__bazel_real`
  cached). Each result written down. A planted test file needs its entry in
  that package's BUILD options (`sq_pytest_files` refuses an unlisted file).
- [x] **Step 3: `just verify local sweep`** once (up to an hour on every core:
      ask Tomas first, with its cost); its missed-rerun check now covers the
      converted tests. `just verify local sweep` on `0785c8d`, on his word,
      2026-12-10 19:49 to 20:19: passed, 29 minutes (1,761 s) at load 3 to 17,
      every full-tier row green (dev 1,107 tests, release 528, llvm-dev 485, the
      sanitizers, fuzzing, mutation, both coverages), and no missed rerun named.
- [x] **Step 4: The docs** as listed; `just fmt local all`,
  `just check local all`, `just verify local`.
- [x] **Step 5: Commit**: `docs: the never-cached tests cached`, the index
  plan's part 2 row ticked in it.
