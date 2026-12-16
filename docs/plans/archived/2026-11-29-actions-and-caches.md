---
type: task
tags: [github-actions, caching, ci, just, build-cache, cleanup, macos, release-tier]
summary: "Archived implementation plan for issue #90: give every cache and build folder an owner and cleaning recipe, key the build cache on compilers, add Actions cache cleanup, and cut warm macos-checks from 41 to 28 minutes."
related: [docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/architecture/stores.md, docs/adr/index.md, docs/architecture/index.md, docs/architecture/setup.md, docs/architecture/testing.md, docs/architecture/workflow.md, docs/architecture/python-versions.md, validation/_stores.py, validation/_github_caches.py]
mdindex: [type=0ebb42, tags=442d57, summary=b2cb59, related=83c7b8, qmd=43f7d8]
qmd: {metadata: {type: task, tags: [github-actions, caching, ci, just, build-cache, cleanup, macos, release-tier], archived: true}}
---
# Actions and caches: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every cache and build folder has an owner and a recipe that cleans
it, on GitHub and on the Mac, and a warm `macos-checks` drops from 41
minutes to 28 or under, with the workflow still mirroring `just verify`.

**Architecture:** two new modules, each with one job: `validation/_stores.py`
(the Mac's stores: list, size, stale, remove) and
`validation/_github_caches.py` (which of the repository's Actions caches to
delete, a pure rule over the list `gh` returns). The setup action restores
the build cache by an exact hash; a new `save-cache` action saves it last in
each job, after a failure too. `validation/_pytest_sets.py` gains one
function that runs the whole suite in its three passes, which
`test-python-versions` calls. The just recipes stay thin.

**Tech Stack:** Python 3.12 under `uv run`, pytest, just, GitHub Actions
(composite actions, `actions/cache/restore` and `save`), `gh`, ccache,
cibuildwheel.

**Spec:** `docs/specs/actions-and-caches.md` (approved 2026-11-29). Issue
[#90](https://github.com/glaucis/sqlearn/issues/90).

## Global Constraints

- The work runs on `main`, a piece at a time, each its own commit or few
  (spec §4). No worktree: the caches a run saves belong to `main` alone.
- No benchmark runs (ADR 0072). A cold DuckDB build on the Mac loads every
  core for minutes: ask Tomas before one. Tasks 2 and 9 can cause one; each
  says where.
- A push to `main` and a `gh workflow run` happen only on Tomas's go-ahead,
  asked once when the plan starts and recorded in `HANDOFF.md`. Each push
  runs the site workflow. One job where one is enough: `gh workflow run
  release-tier.yml -f jobs=<job>`.
- A workflow change is called done only after its run on GitHub passed:
  `just done` cannot see it. `actionlint` is not installed here. Never poll
  a run in a loop: read it once when it has ended (`gh run view <id>`, a
  job's log with `gh api --allow-escape-sequences
  repos/glaucis/sqlearn/actions/jobs/<id>/logs`).
- Each measurement goes on #90 as a row: the job, cold or warm, minutes,
  the run's id.
- The submodules are never edited. The workflows' permissions stay
  `contents: read`, the cleaning job's `actions: write`, CodeQL's
  `security-events: write` and the site's Pages permissions aside. Every
  `uses:` is pinned to a full commit, every `run:` is one line (the tests
  of `tests/checks/test_workflows.py`).
- Numbers the spec fixes: stale after 14 days (`STALE_DAYS = 14`);
  artifacts kept 7 days; the cleaning job fails above 8 GB
  (`LIMIT_GB = 8`); a warm `macos-checks` at or under 28 minutes.
- Messages that ask the user to act carry a `Fix:` line (ADR 0046's style).
- Tests: use the `testing` skill before writing or changing one; TDD, each
  test watched failing for the right reason; names in `GLOSSARY.md` terms
  where it has them. A new file a tooling test reads joins
  `TOOLING_INPUTS` (`validation/_checks.py`).
- Before each commit: `just fmt`, `just check`, `just test`; name every
  failure. Never `--no-verify`. Commit subjects name `(#90)`. British
  English in prose, American spelling in identifiers.
- Docs change in the task that changes the behaviour:
  `docs/architecture/stores.md`, `testing.md`, `setup.md`, `workflow.md`.

## Review Focus

1. **A cache nobody here owns** (a key that is no build cache and no
   retired kind): never deleted, printed as a finding (Task 3 test).
2. **`gh` fails or returns no list**: the cleaning deletes nothing and
   exits non-zero, never "0 caches, all clean" (Task 3 test).
3. **A symlink under `build/` or `engine/build/`**: never followed out of
   the checkout, never deleted through (Task 2 test).
4. **A run on a tag or a branch**: restores `main`'s caches, saves none
   (Task 5 test on the action's `if`).
5. **The coverage gate with three passes**: the first pass alone is under
   95 % and must not fail the run; only the last pass gates (Task 7 test).

---

### Task 1: ADR 0082, the stores page, `just stores`

**Files:**

- Create: `docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md`,
  `docs/architecture/stores.md`, `validation/_stores.py`,
  `tests/validation/test__stores.py`
- Modify: `docs/adr/index.md`, `docs/architecture/index.md`, `justfile`
  (recipe `stores`, group `maintain`), `docs/architecture/setup.md` (the
  recipes' table)

**Interfaces:**

- Produces: `Store(name: str, path: Path, created_by: str, bound: str,
  cleaned_by: str)`; `stores(root: Path) -> list[Store]`, the Mac's rows of
  spec §5 in its order, the shared ones by `ccache --get-config cache_dir`
  and `uv cache dir`; `size(path: Path) -> int`, bytes on disk, 0 when
  absent, symlinks not followed; `report(root: Path, today:
  datetime.date) -> str`, one line a store: name, size, age in days,
  cleaner. CLI: `python -m validation._stores` prints `report`.

- [ ] **Step 1: The ADR.** Context: #90's measurements (3.1 GB of 6.88 GB
  stale on GitHub; two stale build folders hid `54a0bba`'s failure).
  Decision: every store has an owner, a bound and a rule that removes it,
  listed on `docs/architecture/stores.md`; a new cache or build folder
  joins the page in the commit that creates it; cleaning runs by a recipe
  or a workflow step. Status: accepted, decided by Tomas on 2026-11-29
  ("nothing is stored just to be stored; we clean as we go"). Add it to
  `docs/adr/index.md`.
- [ ] **Step 2: The page.** Spec §5's table split in two (GitHub, the Mac),
  each row with where it is, what creates it, its key, its bound and what
  removes it; the "Today" column dropped once a task has made "After"
  true, so write "planned" beside rows later tasks change. Link it from
  `docs/architecture/index.md`.
- [ ] **Step 3: Write the failing tests** in
  `tests/validation/test__stores.py`, on a `tmp_path` checkout:
  `test_every_store_of_the_page_is_listed` (the names of `stores(root)`
  are the Mac rows of the page, read from `docs/architecture/stores.md`),
  `test_a_missing_store_has_size_zero`,
  `test_a_size_does_not_follow_a_symlink_out_of_the_store`,
  `test_the_report_names_each_store_its_size_and_its_cleaner`.
- [ ] **Step 4: Run them, see them fail** (`uv run --locked pytest
  tests/validation/test__stores.py`): no module `validation._stores`.
- [ ] **Step 5: Implement** `validation/_stores.py` and the recipe
  `stores` (`@uv run --locked python -m validation._stores`).
- [ ] **Step 6: Run the tests, then `just stores`**: every row prints with
  a size.
- [ ] **Step 7: Commit**: `docs: give every store an owner and a cleaner
  (#90)`.

### Task 2: `just clean-stale`, the markers, `just clean`, the warning

**Files:**

- Modify: `validation/_stores.py`, `tests/validation/test__stores.py`,
  `validation/_ctest.py` (`_prepared` marks the preset's folder),
  `justfile` (`build-engine`, `fuzz`, `test-python-versions`,
  `audit-groups` mark what they use; new `clean-stale`, `stores-stale`;
  `clean`; `done`), `tests/checks/test_passed_tree.py` (done's stand-ins),
  `docs/architecture/stores.md`, `setup.md`

**Interfaces:**

- Consumes: `stores`, `size` (Task 1).
- Produces: `MARKER = ".sq-last-used"`; `mark_used(folder: Path) -> None`
  (creates or touches the marker; does nothing when the folder is absent);
  `last_used(folder: Path) -> float` (the marker's modification time, else
  the newest of the folder's direct children's);
  `stale(root: Path, today: datetime.date, tag: str) -> list[Path]`;
  `clean_stale(root: Path, today: datetime.date, tag: str) -> list[Path]`
  (removes and returns them); `warning(root, today, tag) -> str | None`.
  CLI flags `--stale` (print the warning, exit 0) and `--clean-stale`.
  `tag` is `sys.implementation.cache_tag` in the CLI.

The rule `stale` returns, and nothing else:

- under `build/`: a folder named `cpython-*` or `coverage-cpython-*` whose
  tag is not `tag`. `audit`, `audit-self`, `profiles` and anything else
  stay;
- under `engine/build/`: a folder whose `last_used` is more than
  `STALE_DAYS` before `today`;
- under `.venvs/`: the same.

- [ ] **Step 1: Write the failing tests**:
  `test_a_wheel_build_of_another_python_is_stale` (`build/cpython-313`
  with `tag="cpython-312"` is returned; `build/cpython-312`,
  `build/coverage-cpython-312`, `build/audit`, `build/profiles` are not),
  `test_a_preset_folder_unused_for_fifteen_days_is_stale` and
  `test_one_used_fourteen_days_ago_is_not` (marker set with `os.utime`),
  `test_a_folder_without_a_marker_is_aged_by_its_newest_child`,
  `test_an_environment_unused_for_fifteen_days_is_stale`,
  `test_a_symlink_is_never_followed_or_removed` (a symlink under `build/`
  named `cpython-313` pointing outside `tmp_path`: not returned, its
  target untouched after `clean_stale`),
  `test_clean_stale_removes_what_stale_lists_and_nothing_else`,
  `test_the_warning_names_each_stale_folder_and_its_fix` (contains
  `Fix: just clean-stale`; None when nothing is stale).
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement** the functions and the two CLI flags.
- [ ] **Step 4: Mark what is used.** `_ctest._prepared` calls
  `mark_used(build)` after a successful build; `build-engine` and `fuzz`
  end with `touch engine/build/<preset>/.sq-last-used`;
  `test-python-versions` and `audit-groups` touch
  `.venvs/<name>/.sq-last-used` after their `uv sync`. Add a test beside
  `_ctest`'s (`test_a_preset_that_was_built_is_marked_used`).
- [ ] **Step 5: uv's sqlearn wheels.** Establish what `uv cache clean
  sqlearn` removes: count and size the `sqlearn-*.whl` files under
  `$(uv cache dir)/sdists-v11/editable/` before and after one run of it
  (549 files, 6.7 GB on 2026-11-29). If it reaches them, `clean-stale`
  runs it after the folders; if not, `clean-stale` prints the folder and
  that `uv cache prune` is Tomas's, and the page's row says so. The next
  `uv sync` relinks the module from `build/`: seconds, no DuckDB build.
- [ ] **Step 6: The recipes.** `clean-stale` (`uv run --locked python -m
  validation._stores --clean-stale`, printing each folder removed and the
  space freed); `stores-stale` (`@… --stale`); `clean` adds `build
  engine/build`; `done` calls `stores-stale || true` right after
  `sweep-stale`. Update `tests/checks/test_passed_tree.py`'s stand-ins so
  `done`'s tests expect the new call.
- [ ] **Step 7: Run the tests, then `just clean-stale` here.** Before it,
  show Tomas what `just stores` marks stale: a preset folder removed is
  rebuilt by its recipe, and `engine/build/sqllogic` is a DuckDB build.
- [ ] **Step 8: Docs, commit**: `feat: clean stale build folders by a
  recipe (#90)`.

### Task 3: which Actions caches to delete

**Files:**

- Create: `validation/_github_caches.py`,
  `tests/validation/test__github_caches.py`
- Modify: `justfile` (recipe `clean-github-caches`, group `release`)

**Interfaces:**

- Produces: `Cache(id: int, key: str, ref: str, size: int, accessed:
  str)`; `KEY = re.compile(r"^build-(?P<slot>.+)-(?P<hash>[0-9a-f]{40})`
  `(?P<partial>-partial)?$")`, the build caches' form (Task 5 writes keys
  in it); `RETIRED: tuple[str, ...]`, key prefixes of kinds no longer
  created (`"codeql-trap-"`; Task 6 adds `"setup-uv-"` if its measurement
  says so); `MAIN = "refs/heads/main"`; `LIMIT_GB = 8`;
  `plan(caches: list[Cache]) -> tuple[list[Cache], list[Cache]]`, what to
  delete and what nobody owns; `run(repo: str, *, gh=…) -> int`. CLI:
  `python -m validation._github_caches` (repo from `gh repo view`). The
  module imports the standard library alone, and the recipe runs it with
  `uv run --no-project`: the cleaning job has no environment and must not
  build the module.

`plan`'s rule, on the caches of `MAIN`: in each slot the hash of the most
recently accessed cache is today's; a cache of another hash is deleted; of
today's hash the partial one is deleted when a full one exists. A `build-`
key that does not match `KEY` is deleted. A key with a `RETIRED` prefix is
deleted. Every cache of another ref is deleted. Any other key is left and
returned as unowned.

- [ ] **Step 1: Write the failing tests**:
  `test_an_earlier_hash_of_a_slot_is_deleted`,
  `test_the_partial_cache_goes_once_the_full_one_exists`,
  `test_a_partial_cache_alone_is_kept`,
  `test_a_job_name_with_dashes_is_one_slot` (`build-macOS-ARM64-`
  `macos-checks-<hash>`),
  `test_a_build_cache_of_the_old_key_form_is_deleted`,
  `test_a_retired_kind_is_deleted`,
  `test_another_refs_cache_is_deleted`,
  `test_a_cache_nobody_owns_is_left_and_reported`,
  `test_gh_failing_deletes_nothing_and_fails` (a `gh` stand-in exiting 1:
  `run` returns non-zero, no delete call),
  `test_storage_above_the_limit_after_cleaning_fails` (the total left
  above `LIMIT_GB` GB: non-zero, the message names the total and carries
  `Fix:`).
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.** `run` lists with `gh api --paginate
  repos/<repo>/actions/caches`, deletes each by id with `gh cache delete
  <id>`, prints each deletion with its size, each unowned key, and the
  storage left. `gh` is a seam the tests replace.
- [ ] **Step 4: Run the tests.** Do not run the recipe yet: today's build
  caches are of the old key form, and it would delete them all before
  Task 5 has made new ones.
- [ ] **Step 5: Commit**: `feat: choose which Actions caches to delete
  (#90)`.

### Task 4: the release tier cleans up after itself

**Files:**

- Modify: `.github/workflows/release-tier.yml`,
  `tests/checks/test_workflows.py`, `docs/architecture/stores.md`

**Interfaces:**

- Consumes: `just clean-github-caches` (Task 3).

- [ ] **Step 1: Write the failing tests** in
  `tests/checks/test_workflows.py`:
  `test_codeql_keeps_no_cache_of_its_own` (the `codeql-action/init` step's
  `with["trap-caching"]` is false),
  `test_a_runs_artifacts_are_kept_seven_days` (every `upload-artifact`
  step has `retention-days` 7),
  `test_only_the_cleaning_job_may_delete_caches` (`clean-caches` is the
  one job whose permissions hold `actions: write`; it `needs` every job
  but `release`; its `if` is `always()`; its one `run` is `just
  clean-github-caches`).
  Update `test_the_release_job_waits_for_every_other_job`,
  `test_each_job_runs_when_every_job_or_itself_is_chosen` and
  `test_every_job_checks_its_machine_before_it_builds` for the new job,
  which checks out and sets up uv and `just` alone: no setup action, no
  tools, no build.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Change the workflow**: `trap-caching: false`;
  `retention-days: 7`; the job `clean-caches` on `ubuntu-24.04` with
  `GH_TOKEN: ${{ github.token }}`.
- [ ] **Step 4: Run the tests; commit**: `ci: clean the caches at the end
  of the release tier (#90)`. Not pushed alone: it goes up with Task 5,
  whose keys the cleaning rule expects.

### Task 5: the cache key, and saving after a failed job

**Files:**

- Create: `.github/actions/save-cache/action.yml`
- Modify: `.github/actions/setup/action.yml`, `release-tier.yml`,
  `site.yml`, `justfile` (recipe `cache-hash`, group `release`),
  `tests/checks/test_workflows.py`, `docs/architecture/stores.md`,
  `testing.md`

**Interfaces:**

- Consumes: `KEY` (Task 3).
- Produces: `just cache-hash` prints 40 hex characters: `git hash-object
  --stdin` over the compiler stamp's text, LLVM's `clang++ --version`
  (`$SQ_LLVM_ROOT`, else Homebrew's prefix; the words `no llvm` when there
  is none), `.gitmodules` and `git submodule status --recursive`. Pure
  shell: it runs before the environment exists. The setup action's
  outputs: `cache-key` (`build-<runner.os>-<runner.arch>-<github.job>-`
  `<hash>`) and `cache-restored` (`full`, `partial` or `none`). The
  `save-cache` action's inputs: `key`, `restored`, `status`.

- [ ] **Step 1: Check the spec's claim before relying on it** (§4.3):
  that with `pyproject.toml` out of the hash a restored build folder never
  serves a stale object. Read how scikit-build-core passes
  `[tool.scikit-build.cmake.define]` and the overrides to CMake on a
  folder that already has a `CMakeCache.txt` (context7 for
  scikit-build-core's docs). If a setting there can change without CMake
  or ninja seeing it, that setting's text joins the hash. Write what was
  found in `docs/architecture/stores.md`, under the build caches' row.
- [ ] **Step 2: Write the failing tests**:
  `test_the_cache_hash_changes_with_the_compiler_and_the_pins` (a scratch
  repository as `_check_platform`'s tests make one: the hash is 40 hex,
  equal twice, changed by another stamp text, unchanged by an edit of
  `pyproject.toml`),
  `test_the_build_cache_is_restored_by_its_hash_alone` (the setup action
  uses `actions/cache/restore`; its `restore-keys` is exactly the key
  with `-partial`; no step uses `actions/cache@`),
  `test_the_cache_key_has_the_form_the_cleaning_knows`
  (`_github_caches.KEY` matches the action's key with the expressions
  replaced by sample values),
  `test_every_job_that_restores_the_cache_saves_it_last` (in both
  workflows, each job whose setup has `cache` on ends with
  `./.github/actions/save-cache`, `if: always()`, `status: ${{ job.status
  }}`),
  `test_only_a_run_on_main_saves` (each save step of the action is
  conditioned on `github.ref == 'refs/heads/main'`),
  `test_a_passed_job_saves_the_full_cache_and_a_failed_one_the_partial`
  (the two save steps' `if`: full when `status == 'success'` and
  `restored != 'full'`; partial when `status != 'success'` and `restored
  == 'none'`).
  Update `test_codeql_builds_without_the_build_cache` for the restore
  step.
- [ ] **Step 3: Run them, see them fail.**
- [ ] **Step 4: Implement**: the recipe; the restore in the setup action
  with its outputs; the `save-cache` action, which first appends `ccache
  --show-stats` to `$GITHUB_STEP_SUMMARY` and then saves with
  `actions/cache/save`, pinned to the commit `actions/cache` is pinned to
  today; the last step of each job in both workflows.
- [ ] **Step 5: Run the tests; commit**: `ci: key the build cache on the
  compilers and save it after a failure (#90)`.
- [ ] **Step 6: Push (Tasks 4 and 5), then one whole run**: `gh workflow
  run release-tier.yml`. Every job is cold: the key's form is new. This is
  the "after, cold" measurement. When it has ended: each job's minutes on
  #90; `clean-caches` deleted the old-form build caches and CodeQL's and
  printed the storage left.
- [ ] **Step 7: A second whole run**, warm: each job's minutes on #90;
  every job restored `full`; `clean-caches` deleted nothing.
- [ ] **Step 8: The failed-job path is not forced on GitHub.** Making a
  job fail on `main` on purpose is not wanted. The two `if`s are covered
  by `test_a_passed_job_saves_…`; note on #90 that the partial cache is
  unproven on a real run until a job first fails cold, and check it then.

### Task 6: uv's own caches

**Files:**

- Modify: `.github/actions/setup/action.yml`,
  `validation/_github_caches.py` (`RETIRED`), their tests,
  `docs/architecture/stores.md`

- [ ] **Step 1: Measure.** From Task 5's warm run: the `setup-uv` step's
  seconds and the seconds `uv sync --locked` spent before "Building
  sqlearn", per platform. Then set `enable-cache: false` on `setup-uv`,
  push, run `-f jobs=linux` and `-f jobs=macos-mutate`, and read the same
  two numbers.
- [ ] **Step 2: Decide by the numbers** (spec §4.2: off unless slower).
  The sum without the cache at most 15 seconds above the sum with it, on
  both platforms: keep it off, add `"setup-uv-"` to `RETIRED` with a test
  (`test_uvs_caches_are_retired`). Otherwise restore the setting and write
  the two numbers on the page as the reason it stays.
- [ ] **Step 3: Commit**: `ci: stop caching what uv downloads (#90)`, or
  `docs: record why uv's Actions cache stays (#90)`; the numbers on #90.

### Task 7: Python 3.12 tested once, and in parallel

**Files:**

- Modify: `validation/_pytest_sets.py`,
  `tests/validation/test__pytest_sets.py`, `justfile`
  (`test-python-versions`, `_verify-checks`), `tests/checks/`
  `test_passed_tree.py` (the parts of `verify`),
  `docs/architecture/testing.md`, `workflow.md`, `python-versions.md`

**Interfaces:**

- Produces: `suite(root: Path, *, coverage: bool = False, ignore:
  Sequence[str] = ()) -> int`: every test under `tests` in `PASSES`'
  three passes, each with `-p validation._tests_report` and an
  `--ignore=<path>` per entry of `ignore`; records nothing. With
  `coverage`, each pass adds `--cov`, the second and third
  `--cov-append`, and every pass but the last `--cov-fail-under=0`, so
  the gate of `[tool.coverage.report]` (95) judges the three together.
  Returns the first failing code; a pass that collects nothing
  (`NO_TESTS`) passes unless all do. CLI: `python -m
  validation._pytest_sets --suite [--coverage] [--ignore PATH]…`.

- [ ] **Step 1: Write the failing tests**, pytest replaced by the stand-in
  the module's tests already use:
  `test_the_suite_runs_its_three_passes_over_every_test`,
  `test_the_suite_records_nothing`,
  `test_coverage_is_gated_once_by_the_last_pass` (the argv of passes 1
  and 2 hold `--cov-fail-under=0`, pass 3 does not; passes 2 and 3 hold
  `--cov-append`),
  `test_an_ignored_path_is_ignored_in_every_pass`,
  `test_the_first_failing_pass_is_the_exit_and_every_pass_runs`.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement `suite` and the CLI flags.**
- [ ] **Step 4: Why the hooks' tests are left out today.** Find the
  commit that added `--ignore=tests/githooks` to `test-python-versions`
  (`git log -S'--ignore=tests/githooks' -- justfile`) and read its reason.
  If the hooks' tests cannot run under `UV_PROJECT_ENVIRONMENT`, the floor
  keeps the `--ignore` and `_verify-checks` runs `just test-hooks` after
  the Pythons. Either way they run once, and Step 6 counts them.
- [ ] **Step 5: The recipes.** `test-python-versions`: for the first
  Python of `matrix` (the floor), `--suite --coverage`, the hooks' tests
  included; for the others `--suite --ignore tests/githooks`, as today.
  `_verify-checks`: in its loop `test` becomes `just test-engine-changed
  dev --all` (the C++ part of `full test`); `test-all` leaves the last
  line, which is `test-python-versions` alone. `test-all` and `full test`
  stay as recipes. Update the recipes' comments, `verify`'s too, and
  `tests/checks/test_passed_tree.py`.
- [ ] **Step 6: Check nothing stopped running.** Collect the test ids of
  the old three 3.12 runs and of the new one (`pytest --collect-only -q`
  with each run's options, no test run) and compare: the new run's set
  equals the union of the old three. Put the two counts in the commit
  message.
- [ ] **Step 7: Run the tests; docs; commit**: `feat: test Python 3.12
  once in the release tier, in parallel (#90)`.
- [ ] **Step 8: Push, run `-f jobs=macos-checks`**: warm. Its minutes on
  #90 beside run 11's 41; the coverage line reads "Required test coverage
  of 95.0% reached"; the skipped tests' summary is still there. At or
  under 28 minutes meets the spec; above it, write on #90 where the time
  went, from the log.

### Task 8: the Linux wheels

**Files:**

- Modify: `.github/actions/setup/action.yml` (input `tools`, default
  `"true"`), `release-tier.yml` (the `wheels` job),
  `tests/checks/test_workflows.py`, `docs/architecture/stores.md`

- [ ] **Step 1: Write the failing tests**:
  `test_the_linux_wheels_install_no_tools_they_do_not_use` (the `wheels`
  job's setup has `tools: ${{ runner.os == 'macOS' }}` and both tools
  steps are conditioned on `inputs.tools == 'true'`),
  `test_the_linux_wheels_build_with_ccache_from_the_runner` (the
  cibuildwheel step's `env` mounts `${{ runner.temp }}/ccache` at
  `/ccache` through `CIBW_CONTAINER_ENGINE`, sets `CCACHE_DIR=/ccache` in
  `CIBW_ENVIRONMENT_LINUX` and installs ccache in
  `CIBW_BEFORE_ALL_LINUX`).
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.** The three settings live in the workflow's
  `env`, not in `pyproject.toml`: they name the runner's folder. How
  ccache is installed in `manylinux_2_28` (AlmaLinux 8) comes from
  cibuildwheel's and the image's docs (context7), not from memory.
  `engine/cmake/ccache.cmake` finds it on `PATH` and sets the compiler
  check itself.
- [ ] **Step 4: Commit, push, run `-f jobs=wheels` twice.** First: cold,
  the summary's ccache statistics show misses. Second: warm, hits, and the
  job's minutes beside run 11's 16 and 20. Both on #90. If warm is not
  faster, revert the ccache part, keep `tools`, and say so on #90 and the
  page (spec §4.5).

### Task 9: the SQL tests' program takes the wheel's deployment target

**Files:**

- Modify: `engine/CMakePresets.json` (the `sqllogic` preset),
  `tests/engine/test_presets.py`, `docs/architecture/stores.md`

- [ ] **Step 1: Write the failing test**
  `test_the_sql_tests_program_is_built_for_the_wheels_macos`: the
  preset's `CMAKE_OSX_DEPLOYMENT_TARGET` equals the one in
  `pyproject.toml`'s darwin override (`27.0`).
- [ ] **Step 2: Run it, see it fail; add the cache variable; see it
  pass.**
- [ ] **Step 3: Ask Tomas before `just done`.** The change rebuilds
  DuckDB's test program here (`engine/build/sqllogic`), minutes on every
  core.
- [ ] **Step 4: Commit, push, run `-f jobs=macos-checks`.** From the
  summary's ccache statistics, note on #90 and on #91 how many of the SQL
  tests' compiles hit: it is the number #91 starts from.

### Task 10: close

**Files:**

- Modify: `docs/architecture/stores.md`, `HANDOFF.md`, `CLAUDE.md` (its
  first section names the page and the ADR),
  `docs/specs/actions-and-caches.md` and this plan (moved to `archived/`
  with `git mv`)

- [ ] **Step 1: The page is true.** No row says "planned"; each bound and
  cleaner is what the code does; the table of each job's time, cold and
  warm, before (runs 10 and 11) and after, is on #90 and linked from the
  page.
- [ ] **Step 2: The storage.** After a whole run `clean-caches` prints
  under 8 GB; write the number on the page.
- [ ] **Step 3: `just done` passes; one whole "Release tier" run is
  green.**
- [ ] **Step 4: `HANDOFF.md`**: #90 moves to "Just finished" with its
  commits and runs; step 3's minor findings this closed (`restore-keys`,
  LLVM unpinned in the key) leave "In progress"; the next step is Phase 1
  step 4. Archive the plan and the spec in the same commit; `just links`.
- [ ] **Step 5: GitHub.** Comment the result on #90 and close it; #91
  keeps its number from Task 9; `gh-board audit`.
