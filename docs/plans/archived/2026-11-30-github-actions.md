---
type: task
tags: [github-actions, ci, ccache, workflows, justfile, caching, release]
summary: "Implementation plan for redesigning GitHub Actions: a reusable run.yml, a Python places table, a gh-based remote runner, and two ccache layers (DuckDB and sqlearn), in 11 tasks with open decisions and review focus."
related: [docs/architecture/stores.md, docs/plans/2026-11-30-windows.md]
mdindex: [type=0ebb42, tags=f89944, summary=f069ac, related=48c441, qmd=07e4ae]
qmd: {metadata: {type: task, tags: [github-actions, ci, ccache, workflows, justfile, caching, release], archived: true}}
---
# GitHub Actions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** every command of the justfile runs on a GitHub runner by the same
words, `just test linux x64 python`, from a few workflow files made of small
pieces, with DuckDB's compiled files in a cache of their own.

**Architecture:** one reusable workflow, `run.yml`, runs one piece in one place
and takes the place and the words as inputs; assemblies call it and hold no
logic. What a place needs and what runs on which machine is one table in
Python, `validation/_places.py`, read by the runner, by the Mac and by the
tests. `validation/_remote.py` starts runs through `gh`, waits for them and
prints their table. The cache is two stores of ccache: DuckDB's, read-only once
made, and sqlearn's, saved again by each run that passed.

**Tech Stack:** GitHub Actions, just 1.59.0, gh 2.106, ccache 4.14.3, uv,
Python 3.12 (standard library alone in what a runner runs first), pytest.

**Spec:** `docs/specs/github-actions.md`.

## Decided here

Not in the spec, or different from it. Each is the agent's, **proposed**, and
Tomas's to change before the task that builds it.

| # | What | Why | Task |
| --- | --- | --- | --- |
| 1 | An older cache is deleted by a last job, not by the job that saved the new one | a job that runs the project's code and its dependencies' would hold the right to delete caches; the result is the same, newer saved first, older deleted after | 6 |
| 2 | The caches hold ccache's stores alone, no longer `build/` and `engine/build/` | those folders hold DuckDB's objects again, so the second layer could not be small; what it costs is every compile asked of ccache, to be measured in the first run | 5 |
| 3 | A copy of a DuckDB object is dropped from sqlearn's store before it is saved | ccache copies each hit from the second store into the first (tried on the Mac, below) | 5 |
| 4 | Only the run of a whole machine saves a cache | one piece's run would replace a good cache by a part of it | 5 |
| 5 | Linux's runners take ccache 4.14.3 too, the pinned static build, in place of Ubuntu's own | one version, and one spelling of its settings, everywhere | 4 |
| 6 | The checks on a push read every file, not the changed ones | on the Mac all of them took under 20 s, half of it commitlint; "changed since what" would be one more thing to get wrong. The commits checked are the push's own | 8 |
| 7 | The checks on a push run on the macOS runner | the same Homebrew tools as the commit hook; on Linux gitleaks, actionlint and commitlint would each need a pin of their own | 8 |
| 8 | `fmt`, `fetch`, `bench` and `clean` refuse any place but `local` | a runner's files are thrown away; no benchmark runs unasked (ADR 0072); `clean.yml` is the cleaning on GitHub | 3 |
| 9 | Windows is in the table and started by its own name, outside `everywhere`, until #89 resumes | the recommendation put to Tomas, which he has not answered; `everywhere` names it as left out, never silently. One line of the table changes it | 2 |
| 10 | Stub files reach `main` early: the by-hand trigger and nothing else | GitHub starts a file by hand only when `main` has it, and then runs the branch's version of it. Not answered by Tomas either; the push waits for his word | 1 |

## Facts this rests on

Found on 2026-11-30, with no runner:

- GitHub's contexts page: a job's `name` and `runs-on`, `if`, `strategy`,
  `concurrency`, `timeout-minutes` and `with` may all read `inputs`.
  `concurrency` of a whole workflow may too.
- GitHub's REST page: starting a run answers 200 with `workflow_run_id`,
  `run_url` and `html_url`. `gh workflow run` prints the run's address "if
  available". Seen in the pages, not yet in a run.
- ccache 4.14.3, tried here on four small files: with
  `CCACHE_REMOTE_STORAGE="file:<folder> read-only=true"` a second, empty
  store took three of three from the folder and wrote nothing to it; the
  fourth file missed and went to the first store alone. Each hit was also
  copied into the first store, under the same name (its path with the slashes
  removed). With the six copies deleted, the next run hit all four again.
- Here, in a clone with no submodules and no build: with `uv sync --only-group
  lint --only-group docs --only-group test --only-group build` and
  `UV_NO_SYNC=1`, every check of §5.2's list passes but `links`, which follows
  links into DuckDB's sources. `typing` fails: it needs the built module.
  This is the Mac's answer; the runner's is Task 8's.

Still for a runner, each with Tomas's go-ahead: the two stores on a real build
(Task 5), the push's checks (Task 8), ccache in the Linux wheels' container
(Task 7).

## Global Constraints

- Built on a branch of its own, `actions-redesign`, cut from
  `justfile-rewrite`. `main` is not touched but by Task 1's stubs.
- No run on GitHub without Tomas's go-ahead for that run. A step that needs one
  is marked **[run]**. No benchmark, anywhere.
- Every action pinned to a commit; every `run:` one line; every job names its
  permissions or takes `contents: read`; every checkout has
  `persist-credentials: false`; every tool installed has its version named.
- An input never stands in a `run:` line's text: it goes through `env` and is
  an argument.
- The builds and `verify` start by hand alone. What starts by itself: the
  site, the push's checks, the weekly `vulnerabilities`.
- Only a run on `main` saves a cache; a failed run saves none. Artifacts are
  kept 7 days. A new store joins `docs/architecture/stores.md` in its commit.
- A release builds every wheel from nothing, on every system, the cache off.
- Names: `<system>-<processor>_<task>_<type>`; places `macos-arm64`,
  `linux-x64`, `linux-arm64`, `windows-x64`, `windows-arm64`.
- Each task: the test first, seen failing for the right reason; then
  `just fmt local all`, `just check local all`, `just test local python engine
  sql`; a commit naming `#92`. The docs a task makes untrue change in it.
- Commit by explicit path: `.idea/` is not ours.
- `release-tier.yml` works until Task 10 deletes it.

## Review Focus

- The branch moves between the check that work is pushed and the start of the
  run: the run's own commit is compared with this checkout's, and a different
  one is said and fails (Task 3).
- `gh` is missing, not signed in, or the network is down: one sentence with a
  `Fix:`, exit 2, and nothing half started is left unsaid (Task 3).
- Control-C while waiting: the run goes on at GitHub, so the address and how to
  cancel it are printed (Task 3).
- A run that ends with no table (cancelled, the runner lost) is a failure with
  its address, never "passed" (Task 3).
- A slot whose name begins another's would restore the other's cache, since
  GitHub matches a key by its beginning (Tasks 5 and 6).
- A push that makes a branch or rewrites it has no usable "before" commit: the
  push's checks fall back to `origin/main`, never to no commits (Task 8).

## The files

```text
.github/workflows/
  run.yml       one piece, or one machine's stages, in one place
  verify.yml    the places' machines, then their wheels; calls run.yml, wheels.yml
  wheels.yml    one place's wheel
  scan.yml      CodeQL
  release.yml   verify and scan, then the release
  site.yml      the docs site (changed)
  checks.yml    on a push; weekly.yml  vulnerabilities
  clean.yml     the caches' cleaning, called last by each that saves
.github/actions/
  prepare/  cache-restore/  cache-save/      (setup/ and save-cache/ go)
validation/
  _places.py         the table: places, machines, stages
  _remote.py         starts a run from here, waits, prints its table
  _runner.py         runs a piece or a machine's stages there, writes its rows
  _build_cache.py    trims sqlearn's store before it is saved
  _github_caches.py  the cleaning's rule (changed)
```

`wheels.yml`, `checks.yml` and `weekly.yml` are beyond the spec's six: a wheel
has steps of its own on Linux, and what starts by itself has its own trigger.

---

### Task 1: The stubs

**Files:** Create `run.yml`, `verify.yml`, `wheels.yml`, `scan.yml`,
`release.yml`, `clean.yml` under `.github/workflows/`, each the
`workflow_dispatch` trigger, `permissions: contents: read`, and one job that
prints `not built yet`. Test: `tests/checks/test_workflows.py`.

- [ ] Test: `test_a_new_workflow_starts_by_hand_alone`: for each of the six,
  `list(_on(workflow)) == ["workflow_dispatch"]`. It fails: no file.
- [ ] Write them; `just check local workflows` passes; commit `feat: name the
  workflows to come (#92)`.
- [ ] **Waits for Tomas's word:** the same commit alone, cherry-picked to
  `main` and pushed. Until then every later **[run]** waits. The push starts
  the site's workflow, as each push to `main` does.

### Task 2: The places

**Files:** Create `validation/_places.py`, `tests/validation/test__places.py`.

**Interfaces, produced** (the standard library alone):

```python
@dataclass(frozen=True)
class Stage:
    words: tuple[str, ...]         # ("test", "engine", "sanitize"), no place or depth
    options: tuple[str, ...] = ()  # ("preset=release",)

@dataclass(frozen=True)
class Machine:
    name: str                      # "proof", "slow": one word, the cache's slot
    stages: tuple[tuple[Stage, ...], ...]   # a failed stage stops the ones after
    minutes: int                   # its timeout

@dataclass(frozen=True)
class Place:
    name: str; runner: str; env: Mapping[str, str]
    machines: tuple[Machine, ...]
    wheel: bool
    staged: bool = False           # outside `everywhere`

PLACES: dict[str, Place]
def machine(place: str, name: str) -> Machine
def chosen(places: Sequence[str]) -> tuple[list[str], list[str]]  # to run, left out
```

The values: runners by §3.1's table; `env` as `release-tier.yml` has them (Linux
`CC=gcc-14 CXX=g++-14 SQ_LLVM_ROOT=/usr/lib/llvm-23`; Windows `CC=cl CXX=cl
CMAKE_GENERATOR=Ninja`; macOS none).

| Place | Machine | Stages, in order |
| --- | --- | --- |
| `macos-arm64` | `proof` | `build module`; then `check all`, `test python engine sql`, `validate all`; then `build docs` |
| `macos-arm64` | `slow` | `build module`, which `coverage` needs; then `test sanitize leaks fuzz coverage mutate` |
| `linux-*` | `proof` | `build module`; then `check lockfile`, `test engine sanitize python` with `preset=release` |
| `windows-*`, staged | `proof` | `build module`; then `test engine` with `preset=release`, `debug` and `dev`, `test python` |

- [ ] Tests: every place of `_words.SYSTEMS` is in `PLACES` and no other; each
  stage's types exist in the justfile and on that system (`_command.types`);
  no machine's name is the beginning of another's; `chosen` of all five gives
  three to run and the two Windows ones left out, and of `("windows-x64",)`
  alone gives it to run; on macOS every type that `verify` runs is in a machine
  or is `package`, so that a type added later cannot be forgotten.
- [ ] `test_every_system_has_what_it_had`: the types of each place equal
  those of `release-tier.yml`'s jobs, written in the test as a literal.
- [ ] Commit `feat: the places and their machines (#92)`.

### Task 3: Starting a run from here

**Files:** Create `validation/_remote.py`, `tests/validation/test__remote.py`;
modify `validation/_command.py` (`_elsewhere` goes), `justfile`'s comment.

**Interfaces, consumed:** `_places.chosen`, `_command.Done`, `_command.table`.
**Produced:**

```python
Gh = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
@dataclass(frozen=True)
class Start:
    workflow: str                  # "run.yml", "verify.yml", "wheels.yml"
    inputs: Mapping[str, str]
def starts(task: str, words: Words, options: Sequence[str]) -> list[Start]
def run(task: str, words: Words, options: Sequence[str], root: Path, gh: Gh = ...) -> int
```

`starts`: a place and types give one `run.yml` start a place, inputs `place`,
`task`, `types` (space between), `depth`, `options`; `build ... package` is a
`wheels.yml` start of its own, and other types beside it keep theirs; `verify`
is one `verify.yml` start whose `places` are the words'. A run is started by
`gh api -X POST repos/{owner}/{repo}/actions/workflows/<file>/dispatches`, which
answers its id; waited for by `gh run watch <id> --interval 60 --exit-status`;
its rows read by `gh run download <id> --pattern 'table-*'`, each a JSON list
of `{"name", "said", "code", "seconds"}`.

- [ ] Tests on `starts`, as data: `test linux x64 python`; `test linux
  python` is two; `build macos module package` is a run and a wheel; `verify
  everywhere` is one with `macos-arm64 linux-x64 linux-arm64`; `preset=tsan`
  reaches `options`; a type that does not exist on a system is refused with
  `test leaks does not run on Linux: it exists on macOS.` and starts nothing.
- [ ] Tests on `run`, with a stand-in `gh` (a guard fails any test that starts
  the real one): uncommitted or unpushed work refuses as today; a detached HEAD
  refuses, naming a branch; `fmt`, `fetch`, `bench`, `clean` refuse any place
  but `local`; `dry=yes` prints each start and starts none; the addresses are
  printed before the wait; the closing table's names are
  `linux-x64_test_python`; a failed row is the exit code; Review Focus's first
  four lines, one test each.
- [ ] `_command.run` calls `_remote.run` for a place that is not `local`; the
  tests of `_elsewhere` are rewritten for it.
- [ ] Commit `feat: start a place's run from here (#92)`.

### Task 4: One piece on a runner

**Files:** Create `validation/_runner.py`, its test, `.github/actions/prepare/
action.yml`; modify `.github/workflows/run.yml`, `just/runner.just`,
`just/tools.just`.

**Interfaces, produced:** `just runner run` reads `SQ_PLACE`, `SQ_TASK`,
`SQ_TYPES`, `SQ_DEPTH`, `SQ_OPTIONS`; `just runner env <place>` appends the
place's `env` to `$GITHUB_ENV`. `_runner.run(env: Mapping[str, str], root:
Path, rows: Path) -> int` runs it and writes the rows. With `SQ_TASK=verify`,
`SQ_TYPES` is the machine's name and its stages run; any other task is one
stage. `run.yml`'s inputs are Task 3's, the same under `workflow_dispatch` and
`workflow_call`; its one job is named `${{ inputs.place }}_${{ inputs.task
}}_${{ inputs.types }}`, and `runs-on` is the place's runner out of a
`fromJSON` map.

- [ ] Tests on `_runner`, on a scratch justfile: each row's name, words, code
  and time; a failed piece does not stop its stage, and stops the next stage,
  whose pieces are rows saying `not run: <the failed stage> failed`; a failed
  `build module` stops at once; `SQ_TYPES='python; echo x'` is refused as a
  word and runs nothing; `deep` and `sweep` set `python=all` on
  `macos-arm64` alone, unless `python=` was given, and the floor elsewhere.
- [ ] Tests on the files: `run.yml`'s map of runners equals `_places`; the two
  triggers have equal inputs; no `${{ inputs` stands in a `run:`; `prepare`
  checks the machine before any tool, and installs tools before MSVC's
  environment and the cache's hash; a failed Windows job keeps its dumps; the
  rows are uploaded `if: always()` as `table-<place>-<task>-<types>` with
  spaces turned to `+`.
- [ ] `prepare` is today's `setup` without the cache's steps; `_tools-linux`
  takes the pinned ccache of §6.6's table, by its SHA-256, refusing any other
  (test: a stand-in `curl` that gives other bytes fails and unpacks nothing).
- [ ] Commit `feat: run one piece in one place (#92)`.
- [ ] **[run]** `just test linux x64 engine` from the branch: the first real
  answer to starting, waiting and the table. About 10 minutes, no cache.

### Task 5: The two layers

**Files:** Create `.github/actions/cache-restore/action.yml`,
`.github/actions/cache-save/action.yml`, `validation/_build_cache.py`, its
test; modify `run.yml`, `docs/architecture/stores.md`.

**Interfaces, produced:**

| Layer | Key | Folder | Restored | Saved |
| --- | --- | --- | --- | --- |
| DuckDB | `duckdb-<toolchain>-<hash>`, hash of `just runner cache-hash`; `<toolchain>` is the place, or `manylinux-x64`, `manylinux-arm64` | `$RUNNER_TEMP/ccache-duckdb` | its key exactly | on `main`, when it was not restored, by a passed run of the whole `proof` machine, or of the Linux wheels for theirs |
| sqlearn | `sqlearn-<place>-<slot>-<run id>-<attempt>` | `$RUNNER_TEMP/ccache` | the newest beginning `sqlearn-<place>-<slot>-` | on `main`, by a passed run of the whole machine, after `trim` |

With DuckDB's restored: `CCACHE_REMOTE_STORAGE=file:<folder> read-only=true`;
with none: the same without `read-only`, so this run fills it (sqlearn's few
hundred objects go in too, and stay unused). The slots are the machines' names
with `wheel` and `site`. Every
machine reads DuckDB's layer, and only `proof` fills it (the wheels, theirs):
the `sql` tests compile DuckDB a second time, in their own folder, and only
`proof` runs them. A machine that finds none keeps DuckDB in its own layer that
once, and the next run's trim takes it out.

`_build_cache.trim(store: Path, duckdb: Path) -> int` deletes from `store` each
object whose name, its path with the separators removed, `duckdb` has too, and
returns how many; `CACHEDIR.TAG`, `stats` and `tmp/` are never touched.
`cache-save` then runs `ccache --cleanup`, so its counted size is true.

- [ ] Tests on `trim`: a copy goes, an object of sqlearn's alone stays, no
  DuckDB store deletes nothing, a symbolic link is never followed. One test
  with the real ccache, skipped where there is none: fill a store, read it from
  a second, trim, compile again: every compile hits, and the second store holds
  its own objects alone.
- [ ] Tests on the files: a failed job saves neither; only `main` saves; the
      paths restored and saved are equal; a single piece's run saves neither;
      `slow` and `site` read DuckDB's layer and never save it; no slot begins
      another's; the empty-hash guard and the statistics' reset stay; the tests
      of `-partial` go with it (§9.4).
- [ ] Commit `feat: DuckDB's compiled files in a cache of their own (#91,
  #94)`.
- [ ] **[run]** A run of `linux-x64_verify_proof` from the branch, which saves
  nothing (a branch does not): that the folder fills, by its printed size and
  ccache's numbers. About 25 minutes. The warm answer exists only on `main`,
  after the merge: Task 11.

### Task 6: The cleaning

**Files:** Modify `validation/_github_caches.py`, its test,
`.github/workflows/clean.yml`, `docs/architecture/stores.md`.

**Interfaces, produced:** `plan(caches)` keeps its signature. On `main`: in each
`sqlearn-<place>-<slot>` the newest by creation stays; in each
`duckdb-<toolchain>` the last read stays; every cache of another ref goes; a
`build-` key goes only when a `sqlearn-` key of its system and processor
exists, so the nine old ones stay until new ones stand. `Cache` gains
`created`. Unknown keys are printed and left, as now.

- [ ] Tests for each sentence above, on lists of caches; two runs finished out
  of order keep the one created last; the nine keys of today, with no new one
  beside them, are all kept.
- [ ] `clean.yml` takes `workflow_dispatch` and `workflow_call`, is the one
  workflow with `actions: write`, and runs `just clean local caches`. Test:
  `verify.yml`, `release.yml` and `site.yml` call it last, `if: always()`, and
  give `actions: write` to that job alone.
- [ ] Commit `feat: the cleaning knows the new caches (#95)`.

### Task 7: The wheels

**Files:** Modify `.github/workflows/wheels.yml`, `pyproject.toml`
(`[tool.cibuildwheel.linux]`), tests; create `validation/linux_ccache.sh`.

Inputs: `place`, and `cold` (default false), which the wheels alone read: the
machines of a release take the cache as any run. macOS and Windows:
`just build local package deep`; Linux: cibuildwheel, whose `before-all` runs
the script with §6.6's two SHA-256, and whose ccache folders are the runner's
under `/host`. After it, `sudo chown` gives the folders back to the runner.
`cold` sets `CCACHE_DISABLE=1` everywhere, the container included, and restores
and saves nothing. `just release assets` and the upload stay as they are.

- [ ] Tests: the script refuses bytes of another digest and puts nothing on the
  `PATH`; `test_the_linux_wheels_are_built_cold` is replaced by one that holds
  the job to the pinned files; `cold` reaches the container
  (`CIBW_ENVIRONMENT_LINUX`); a cold run neither restores nor saves.
- [ ] Commit `feat: the Linux wheels take the build cache (#96)`.
- [ ] **[run]** `just build linux package` from the branch: the static ccache
  in the image on both processors, the files read back by the runner. About 25
  minutes each.

### Task 8: The checks that start by themselves

**Files:** Create `.github/workflows/checks.yml`, `weekly.yml`; modify
`validation/_hygiene.py`, its test, `validation/_places.py`.

`checks.yml`: on a push to any branch, `macos-arm64`, no cache, no DuckDB built:
the tools, the submodules (`links` follows links into them), `uv sync --locked`
with the four groups alone, `UV_NO_SYNC=1`, then `just check local` with §5.2's
thirteen types: `format lint spelling links lockfile secrets devdata` and
`docstrings commits attribution workflows leftovers files`.
A new push cancels the one before it. `weekly.yml`: Mondays, Ubuntu,
`just check local vulnerabilities`.

`_hygiene` reads `SQ_BASE`, the push's `github.event.before`: when it names a
commit that is here and before HEAD it is the base of `commits`, `attribution`
and the large files; else `origin/main` is, as now. On `main` `origin/main` is
HEAD, so without it nothing would be looked at.

- [ ] Tests: `SQ_BASE` of 40 zeros, of an unknown commit and of one that is not
  an ancestor each fall back; a bad message between `SQ_BASE` and HEAD is
  found when `origin/main` equals HEAD.
- [ ] Tests on the files: `checks.yml` starts on a push alone and has no path to
  a build (no `build` word, no cache action, `UV_NO_SYNC`); its types are
  §5.2's, written as a literal; what starts by itself is exactly `site.yml`,
  `checks.yml` and `weekly.yml`.
- [ ] Commit `feat: the checks run on each push (#92)`. From here each push of
  the branch starts them: **the push of this commit needs Tomas's word**, and
  is the runner's answer to §9's point 4.

### Task 9: The scan and the site

**Files:** Modify `scan.yml`, `site.yml`, tests.

- [ ] `scan.yml` is the `codeql` job as it is, `workflow_dispatch` and
  `workflow_call`. Its tests move with it: no cache, `CCACHE_DISABLE`,
  `trap-caching: false`, `security-events: write` there alone.
- [ ] `site.yml` takes `prepare` and the two layers with the slot `site`, and
  calls `clean.yml` last. Its triggers do not change.
- [ ] Commit `refactor: the scan and the site from the same pieces (#92)`.

### Task 10: The assemblies

**Files:** Modify `verify.yml`, `release.yml`; delete `release-tier.yml`,
`.github/actions/setup`, `.github/actions/save-cache`; modify
`just/release.just`'s comment, tests, docs.

- [ ] `verify.yml`, inputs `places`, `depth`, `cold` (default false): a job
  each for the machines of `_places`, by a matrix the first job prints with
  `just runner matrix "$SQ_PLACES"`; `fail-fast: false`, so one place's failure
  stops no other; the wheels of a place after every machine passed; `clean.yml`
  last. A wheel of a failed `verify` is never built.
- [ ] `release.yml`, input `tag`, required: `verify.yml` with `sweep` and
  `cold: true`, and `scan.yml`; then the `release` job as it is, with
  `check-tag` run first of everything. Started on the tag.
- [ ] Tests: the matrix of `everywhere` as a literal; Windows alone by its
  name; the release needs both; `check-assets` before `gh release create`; no
  job but the release has `contents: write`; every name of §9.4's table has
  its test or is listed there as replaced.
- [ ] Delete the old workflow and actions. Docs: `workflow.md`, `testing.md`,
  `stores.md`, `setup.md`, `traps.md`'s reference, ADR 0083's link, `CLAUDE.md`;
  `docs/plans/2026-11-30-windows.md`'s start command (`just verify windows`).
- [ ] `just verify local` passes; commit `feat: verify and release as
  assemblies (#92)`.

### Task 11: The proof and the merge

- [ ] A fresh reviewer reads the whole branch against the spec; its findings
  are fixed or written down.
- [ ] **[run]** `just verify everywhere` from the branch, `deep`: about 65
  minutes cold. Every failure named; fixed by the piece, then by the place,
  then all (§3.6).
- [ ] Tomas's word; both branches merged; a run on `main` saves the caches, a
  second shows how many compiles came from them and what decision 2 costs; the
  numbers go into `stores.md`. **[run]**, two.
- [ ] The nine old caches go by the cleaning itself. #91, #94, #95, #96 are
  closed with what was measured, #93 with the merge, #92 with a summary; this
  plan and the spec go to `archived/`.
