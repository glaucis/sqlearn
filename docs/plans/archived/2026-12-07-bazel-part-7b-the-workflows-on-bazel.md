---
type: plan
tags: [bazel, build-system, cut-over, github-actions, workflows, release]
summary: "Plan of part 7b of the move to Bazel, the second quarter of the cut-over: just's commands for GitHub's places start bazel.yml with type names its runner resolves, macOS joins it as a place, site.yml, scan.yml and weekly.yml run on Bazel, the release builds its wheels with Bazel stamped with setuptools-scm's version, and run.yml, verify.yml, wheels.yml, the old cache actions and the today job go together once each replacement has passed on GitHub. It depends on part 7a's commands."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/plans/archived/2026-12-07-bazel-part-7a-the-commands-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7c-the-deletions.md, docs/specs/archived/github-actions.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0086-no-bot-opens-update-pull-requests.md, docs/architecture/stores.md]
---
# The move to Bazel, part 7b: the workflows on Bazel

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every workflow runs Bazel through `just` (spec §6.11: "The
workflows keep calling `just`"), and the old ones go once their replacements
have passed on GitHub: `just <task> linux | windows | macos | everywhere`
starts `bazel.yml`; macOS is one of its places; `site.yml`, `scan.yml` and
`weekly.yml` call the new commands (`checks.yml` already does, task 2); the
release's wheels are Bazel's, stamped with the release's version; `run.yml`,
`verify.yml`, `wheels.yml`, `validation/_runner.py`, the `cache-restore` and
`cache-save` actions, the two ccache layers and `bazel.yml`'s `today` job are
deleted together in task 13.

**Depends on [part 7a](2026-12-07-bazel-part-7a-the-commands-on-bazel.md)**,
done first on the same branch `bazel-part-7` in the same nested session, its
checkpoint (task 9) met. 7a's shared sections hold for this plan as written
there: "Global constraints" (the stop rule, the order of deletions and the
skip lists among them), "Settled before this plan" (rulings 15 to 20 and 27
are this plan's), "Not in this part", "What this part asks of the machine and
the network", "Review focus" and "The files". The tasks keep 7a's numbering.

**Why the old workflows go last, together.** `release.yml` calls
`verify.yml`, which calls `run.yml`; `release.yml` also calls `wheels.yml`,
which calls `just runner row` (`_runner.py`). None of them can go before
`release.yml` is rewritten onto `bazel.yml` (task 13), so tasks 10 to 12 add
the new paths beside them and task 13 removes the whole chain in one commit,
after its runs.

**Architecture:** `validation/_remote.py` keeps its job (start runs, wait,
print their table) but starts `bazel.yml` with `place`, `tier` and `types`:
type names (`test:python`), never label lists, which the runner resolves on
its own checkout with 7a's `_bazel.SELECTIONS` (`just runner bazel select`),
or `//...` for `verify` by change. `bazel.yml` becomes callable
(`workflow_call`) as well as dispatched, gains `macos-arm64`, `cold` and
`version`, and is the one workflow that builds and tests.

**Tech stack:** GitHub Actions (`workflow_dispatch`, `workflow_call`,
`actions/cache`, `actions/upload-artifact`, CodeQL's `init` and `analyze`
already pinned), `gh`, Bazel on `xcode-27`, `ubuntu-24.04`,
`ubuntu-24.04-arm`, `windows-2025`, `windows-11-arm`.

**Spec:** spec §6.11 (stores and GitHub), §6.6 (the release's version),
§6.12 (the commands that start runs on GitHub stay outside Bazel); the
archived GitHub Actions spec, §3 and §6 (what each workflow was for); the
index plan's "Part 7, from part 4" and "from part 8".

## Review focus (7b's own, beside 7a's)

1. **A run green for doing nothing**: a dispatched `bazel.yml` whose types
   resolved to nothing on the runner, a `workflow_call` whose inputs default
   to a narrower run. Each task's run is read for its tests' count beside the
   by-change count of parts 6 and 8; `just runner bazel select` fails on an
   empty selection, as `_bazel.labels` does.
2. **The release's wheel unstamped or of the wrong commit**: `--//engine:
   version` lost on the way, the wheel's name `0+unknown`, a wheel from a
   cache of another commit when `cold` is asked. Task 13's run reads the
   wheel's name and `METADATA`.
3. **A cache entry that no rule cleans**: the `macos-arm64` entries, a
   `cold` run saving after all. `clean.yml`'s plan read after each new kind
   of run.

---

### Task 10: GitHub's commands start `bazel.yml`

**Files:**

- Modify: `validation/_remote.py` (`start(words) -> list[Run]`: one dispatch
  of `bazel.yml` a place, its inputs from the words; the table read from the
  run's `bazel-<place>-tested` artifact), `validation/_places.py` (the places
  `bazel.yml` has, each runner's label once, Windows `staged` as today,
  ruling 27; the stages, `Stage` and `Machine` kept until task 13, since
  `verify.yml` and `run.yml` still read them), `validation/_words.py`,
  `validation/_bazel_runs.py` (`select <types ...>`: the labels of the named
  types from `_bazel.SELECTIONS`, written for `--target_pattern_file`; an
  empty answer fails with `Fix:`), `just/runner.just`, `just/run.just`
  (`just runner bazel select`), `.github/workflows/bazel.yml`
  (`workflow_call` with the same inputs; an input `types`, resolved by `just
  runner bazel select` when not `//...`; an artifact of the tested rows a
  run; its header comment within 80 columns, part 4's item),
  `tests/validation/test__remote.py`, `test__places.py`, `test__words.py`,
  `test__bazel_runs.py`, `tests/checks/test_actions.py` (rewritten, fate R:
  `bazel.yml`'s jobs, inputs, cache entry's three paths, its clean, its
  places held to `_places`; "nothing else starts by itself"),
  `tests/checks/BUILD.bazel` (`test_actions.py` ported)
- Test: `//tests/validation:test__remote`, `:test__places`, `:test__words`,
  `:test__bazel_runs`, `//tests/checks:test_actions`,
  `//tests/checks:test_workflows`

**Interfaces:**

- Consumes: `_bazel.SELECTIONS` and `_bazel.ROWS` (7a): a type is sent by
  name (`task:type`); a row type sends `tier=full`.
- Produces: `bazel.yml`'s inputs `types` (space-separated `task:type`, or
  `//...`), and its `workflow_call` inputs equal to its dispatch inputs plus
  `cold` and `version` (task 13 fills them); `just runner bazel select
  <file> <task:type ...>`.

- [x] **Step 1: Write the failing tests**: `just test linux x64 python` (a
  stand-in `gh` recording its arguments) dispatches `bazel.yml` with
  `place=linux-x64`, `tier=change` and `types=test:python`, no label in its
  arguments; `verify linux` sends `types=//...`; `verify linux deep` sends
  `tier=full` on both Linux places; `everywhere` dispatches each unstaged
  place (`linux-x64`, `linux-arm64`; `macos-arm64` after task 11), never a
  Windows one (ruling 27); a benchmark never starts elsewhere
  (`test__remote.py`'s case, kept); `just runner bazel select` writes the
  labels of `test:python` and fails on an unknown or empty type;
  `test_actions.py`'s cases on `bazel.yml` (the jobs, the inputs, the
  runners' labels equal to `_places`', every action pinned, "nothing else
  starts by itself": no `schedule` but `weekly.yml`'s, no `push` but
  `checks.yml`'s and `site.yml`'s).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Write** them.
- [x] **Step 4: Runs [GitHub]**: push; `just test linux python engine` → two
  runs (x64, arm64), green, its table printed with each type's rows; `just
  verify windows` → two Windows runs by change, green. Each run's tests'
  count beside part 6's and part 8's by-change counts.
- [x] **Step 5: Commit**: `ci: just's GitHub places start bazel.yml (#106)`.

### Task 11: macOS among `bazel.yml`'s places

**Files:**

- Modify: `.github/workflows/bazel.yml` (`macos-arm64` on `xcode-27`: the
  prepare action's macOS tools, `DEVELOPER_DIR` from `tools/expected.toml` as
  `just runner tools` sets it, the by-change tier, the full tier's macOS rows,
  the wheel's tests and the wheel copied out; no sandbox setting, no
  AppArmor step), `validation/_places.py` (`macos-arm64`, unstaged),
  `engine/bazel/skipped_on_macos.txt` (new: the targets incompatible on
  macOS, the MSVC-only ones among them (`engine/tests/msvc`, the MSVC flags
  rows, `:step_msvc`), each in its section as the Linux and Windows lists
  have them; the skip check reads it for `macos-*`),
  `validation/_bazel_runs.py` (the list a place reads),
  `validation/_github_caches.py` (`bazel-macos-arm64-` entries under the
  same rule), `tests/validation/test__github_caches.py`,
  `tests/validation/test__bazel_runs.py`, `tests/checks/test_actions.py`,
  `docs/architecture/stores.md` (the macOS entry's size, measured)
- Test: `//tests/checks:test_actions`, `//tests/validation:test__github_caches`,
  `:test__bazel_runs`

- [x] **Step 1: Write the failing tests**: `test_actions.py`'s places include
  `macos-arm64` on `xcode-27`; `_bazel_runs` reads `skipped_on_macos.txt` for
  `macos-arm64`; `_github_caches.plan` keeps the newest `bazel-macos-arm64-`
  of a ref and deletes one unread 7 days.
- [x] **Step 2: Run** → fail; **Step 3: Write** them, the skip list from
  `tools/bin/bazel cquery` of the incompatible tests on this Mac.
- [x] **Step 4: Runs [GitHub]**: `gh workflow run bazel.yml --ref
  bazel-part-7 -f place=macos-arm64` (cold: DuckDB's step's time written),
  then again (warm); then `-f tier=full`. Green, the skip lists exact, or the
  stop rule: a failure that three fixes do not mend is brought to Tomas with
  ruling 16's alternative (the release's macOS wheel built on this Mac and
  attached by hand), and 7b goes on without the place.
- [x] **Step 5: Commit**: `ci: macOS among bazel.yml's places (#106)`.

### Task 12: `site.yml`, `scan.yml` and `weekly.yml` on Bazel

**Files:**

- Modify: `.github/workflows/site.yml` (`just build local docs`, `just check
  local links`, `just build local site`; its two cache actions out),
  `.github/workflows/scan.yml` (ruling 18: `tools/bin/bazel shutdown`, then
  `tools/bin/bazel --batch build --config=release --spawn_strategy=local
  --noremote_accept_cached --disk_cache= --nouse_action_cache
  //engine/src/...` between CodeQL's `init` and `analyze`; OpenBLAS's
  sources filtered as the submodules are), `.github/workflows/weekly.yml`
  (unchanged command; its tools step as `checks.yml`'s),
  `.github/actions/prepare/action.yml` (the MSVC step out, once step 4's
  Windows run proves it unneeded), `just/runner.just` (`msvc` out with it;
  the comment's command list with `skipped`, part 5a's item),
  `tests/checks/test_actions.py`, `tests/checks/test_workflows.py`
- Test: `//tests/checks:test_actions`, `//tests/checks:test_workflows`

- [x] **Step 1: Write the failing tests**: each of the three workflows' run
  steps names `just` commands that exist (`test_workflows.py`'s reader of
  the justfile); none names `cache-restore`, `cache-save` or `runner msvc`;
  `scan.yml`'s build runs with `--batch` after a shutdown.
- [x] **Step 2: Run** → fail; **Step 3: Write** them.
- [x] **Step 4: Runs [GitHub]**: `gh workflow run site.yml --ref
  bazel-part-7` → its build green (its Pages deployment is `main`'s alone:
  read before the run that the deploying job is skipped off `main`, else the
  dispatch waits for the merge); `gh workflow run scan.yml --ref
  bazel-part-7` → CodeQL lists our sources among those it read, its minutes
  written; `bazel.yml` on `windows-x64` and `windows-arm64` by change
  without the MSVC step → green, so the step goes.
- [x] **Step 5: Commit**: `ci: the site and the scan on Bazel (#106)`.

### Task 13: The release's wheels by Bazel; the old workflows go

**Files:**

- Modify: `.github/workflows/bazel.yml` (`cold`: nothing restored or saved,
  `CCACHE_DISABLE=1`, `--disk_cache=`; `version`: given, the wheel built with
  `--//engine:version=<version>`, its name and `METADATA` read back; the
  `today` job and its Linux and Windows steps out, with the second uv pin),
  `.github/workflows/release.yml` (ruling 19: its verification and its
  wheels as `bazel.yml` called with `tier: full`, `cold: true` and the
  version from `just release version` on `macos-arm64`, `linux-x64` and
  `linux-arm64`, Windows not among them (ruling 27); the assets from the
  `wheel-<place>-<run>` artifacts), `just/release.just` (`_release-version`:
  setuptools-scm's version from `.venv`'s build group, `python -m
  setuptools_scm`; `_release-assets` reading Bazel's map,
  `//engine/module:_duckdb.map`), `validation/_wheel.py` (`--assets` on
  Bazel's map), `validation/_bazel_runs.py` (`today` out),
  `validation/_places.py` (the stages, `Stage` and `Machine` out),
  `validation/_github_caches.py` (the two ccache layers' keys out of its
  rules, as kinds it deletes), `tests/checks/test_actions.py`,
  `tests/checks/test_workflows.py` (the 12 cache-hash tests out with their
  subject; the release checks kept), `tests/validation/test__wheel.py`,
  `test__bazel_runs.py`, `test__github_caches.py`, `test__places.py`
- Delete: `.github/workflows/run.yml`, `.github/workflows/verify.yml`,
  `.github/workflows/wheels.yml`, `.github/actions/cache-restore/`,
  `.github/actions/cache-save/`, `validation/_runner.py`,
  `tests/validation/test__runner.py`, `just runner run | matrix | row`,
  `validation/_build_cache.py`, `tests/validation/test__build_cache.py`,
  `just runner cache-hash` and `just runner stores` (`just/runner.just`,
  `just/run.just`), and with cache-hash its one remaining caller's step,
  `_compiler-stamp` (`just/setup.just`), and `engine/.compiler-stamp`'s
  `.gitignore` line
- Test: `//tests/checks:test_actions`, `:test_workflows`,
  `//tests/validation:test__wheel`, `:test__bazel_runs`,
  `:test__github_caches`, `:test__places`

- [x] **Step 1: Write the failing tests**: `release.yml` calls `bazel.yml`
  for `macos-arm64`, `linux-x64` and `linux-arm64` with `cold: true` and the
  version, and no Windows place; no workflow calls `verify.yml`, `run.yml` or
  `wheels.yml`, nor names `just runner row | run | matrix | cache-hash |
  stores`; `just release version` prints a PEP 440 version equal to `uv run
  python -m setuptools_scm`'s; `just release assets` takes Bazel's map;
  `bazel.yml` has no `today` job and one uv pin; `_github_caches` deletes the
  old layers' keys.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: The replacements' proof [GitHub]**: `bazel.yml` on
  `linux-x64` and `macos-arm64` with `-f cold=true -f version=0.0.0.dev0`
  → green; the wheels' names carry `0.0.0.dev0`, `METADATA` says it, the run
  restored and saved no entry, DuckDB's step compiled with ccache off; and
  `bazel.yml -f tier=full` on both Linux places → green. `release.yml` is not
  run (no tag, ruling 19). The Linux module's `.comment`,
  `.gnu.build.attributes` and ten extra libstdc++ exports (part 4's finding)
  named from the map in that run's artifact, each with the object it comes
  from; a fault is written, not fixed here, unless it is the wheel's.
- [x] **Step 4: Write** the rewrite and the deletions, then run the tests →
  pass; the grep below, one line in the shell → only history in comments,
  each rewritten:

  ```sh
  git grep -nE 'run\.yml|verify\.yml|wheels\.yml|_runner\b|cache-restore|cache-save|cache-hash|_build_cache|compiler-stamp' -- .github just justfile validation tests engine
  ```

- [x] **Step 5: This branch's old layers [GitHub]**: `just clean local
  caches` after the push → `bazel-part-7`'s and the merged branches' CMake
  layers (`build-*`, `ccache-*`) listed and deleted by the rule, `main`'s
  left until task 22 (the old workflows on `main` still read them until the
  merge); `clean.yml`'s 8 GB check green; each key deleted written in "Part
  7b, as built".
- [x] **Step 6: Commit**: `ci: the release's wheels by Bazel; the old
  workflows go (#106)`.

Then the main session writes "Part 7b, as built" (the runs, their minutes,
the macOS entry's size, each departure) into the index plan, and starts
[7c](2026-12-07-bazel-part-7c-the-deletions.md) on the same branch.
