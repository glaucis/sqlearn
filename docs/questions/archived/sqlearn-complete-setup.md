---
type: question
tags: [justfile, tooling, ci, github-actions, matrix, caching, duckdb, bazel]
summary: "An archived question and guide for completing sqlearn's tooling: the just verbs/targets/axes restructuring, modular GitHub Actions, running `just done` on every push, pinned tools, update PRs, and DuckDB version as an axis, with open decisions for Tomas."
related: [CLAUDE.md, docs/agents/working-with-tomas.md, HANDOFF.md, justfile, docs/questions/archived/bazel-prototype.md, docs/architecture/testing.md, engine/cmake/pins.cmake, tests/checks/test_workflows.py]
mdindex: [type=1f5087, tags=1cda70, related=83d337, qmd=6d4176, summary=1fe216]
qmd: {metadata: {type: question, tags: [justfile, tooling, ci, github-actions, matrix, caching, duckdb, bazel], archived: true}}
---
# sqlearn: the complete setup

Archived on 2026-12-08: every decision ruled or superseded: the tools locked by
pixi (ADR 0084), no update bot (ADR 0086), one DuckDB (ADR 0061), and Bazel
adopted (ADR 0090) in place of CMake and the home-made selection.

A brief, an explanation and a guide in one file, written on 2026-11-29. Paste
all of it into a prompt for an agent working in the sqlearn repository.

## Read this first

**What this is.** Tomas wants sqlearn's tooling finished before the rewrite
starts: every tool, workflow, action and task configured, so that afterwards he
only writes code. This file holds what a design conversation found and decided,
and the work in order.

- **Part A** is the picture, the decisions, the explanations and the proposals.
  Its designs were not built or run, except where a line says so.
- **Part B** is a step-by-step guide for the justfile. Its snippets were run
  on a copy of the real justfile, away from the repository (section B11 says
  how).

It was written by an assistant that could read the repository and not run it.
Everything in it is a proposal. Tomas has ruled on none of section A4's
decisions in so many words; A4 says where each stands.

| Section | Holds |
| --- | --- |
| A1 to A5 | the aim as four jobs, an example, the options, the decisions, the order of work |
| A6, A7 | who owns each axis of the matrix, and how to make the matrix small |
| A8 | the caches: what is remembered, where, and what is not |
| A9, A10 | GitHub Actions in small pieces; `just done` on every push |
| A11 to A13 | the justfile in short; DuckDB's version as an axis; pinned tools and update PRs |
| A14 to A16 | the research to do first; what must keep passing; what this rests on |
| B1 to B7 | the justfile: what you get, the idea, the rules, what the repository pins, the files, the names |
| B8 | the twelve steps |
| B9 to B14 | what changes, growing the matrix, what was tested, pitfalls, later, old and new commands |

**How to use it, for the agent it is pasted to.**

1. `CLAUDE.md` and `docs/agents/working-with-tomas.md` rule. This file changes
   none of the repository's rules. Where it disagrees with the repository, the
   repository is right: say where.
2. Research first (section A14). Check every claim about a tool against its
   present documentation and every claim about the repository against the
   tree, which moves: the justfile gained a recipe while this was written.
   Measure before claiming a speed-up. No benchmark without Tomas's go-ahead.
3. Then make it better. Where you find a simpler or more accurate way than a
   proposal here, propose it with what it costs. Do not anchor on this file or
   on the code that exists.
4. Put each open decision of section A4 to Tomas: an example first, a short
   table of the options with their costs, a recommendation, one plain question.
5. Write the spec in `docs/specs/` and the plan in `docs/plans/`. They belong
   to HANDOFF's "The preparation before the rewrite" and to #90; say so in
   both, and update `HANDOFF.md` in the same commit as the work.
6. Build in the order of section A5, test first, one step a commit, `just done`
   before saying a step is done.

**Tomas's aim, in his words** (tidied from the conversation):

> I want to make a proper complete setup: configure all tools, workflows,
> actions, tasks. So later I can be just coding, and run tasks: it automates
> and does what I need, with no thinking what and how to run, select and set
> up. Even later add a different DuckDB version if needed.

And on the shape of it:

> Different OS, different OS versions, compilers: all have to have their own
> tasks, but I do not want hundreds of tasks. Arrange it by passing arguments.
> A proper pick and mix, from most atomic to all in one go. The same with
> GitHub Actions: modular, no big actions, all separate and individual, and
> when needed I can run all in one go.

## Part A: the picture, the decisions, the proposals

### A1. Four jobs

The aim is four jobs. The names are this file's, not Tomas's.

| Job | Meaning | Built today | Missing |
| --- | --- | --- | --- |
| Select | after a change, run only what it affects | `just done`, on the Mac | nothing |
| Everywhere | the same on every platform, compiler, Python and DuckDB | by hand: the release tier, whole or one job by name | no check runs by itself (only the site builds on a push to `main`); a new place starts from nothing, because the records live in `.git` |
| Set up | one command gives a machine the right tools | `just setup`, `just ci-tools-*`, the setup action | tool versions are not pinned (`brew install llvm`); the Linux loop and Windows are planned in HANDOFF, not built |
| Stay current | a version bump arrives already checked | `just upgrade-dependencies`, by hand | nothing proposes a bump |

A *place* is the repository's word: the Python, the platform and the machine a
check runs in (`_place()` in `validation/_checks.py`). A *cell* is this file's
word for one combination of platform, compiler, Python and DuckDB version.

### A2. An example: DuckDB 2.1 comes out

Tomas wants to keep shipping on 2.0.1 and see whether 2.1 works.

Today he has to think about five things:

1. Move the `engine/duckdb-python` submodule, with the DuckDB inside it, and
   three lines of `engine/cmake/pins.cmake` together.
2. Hold one version at a time: `sq_check_pins` refuses any other commit.
3. Run `just done` here.
4. Remember which Linux jobs to start by hand.
5. Read several runs to know where he stands.

In the complete setup he adds one line ("also DuckDB 2.1"), pushes, and reads
one table: every platform, both versions.

### A3. The options that were weighed

| | What it is | What it costs | Reaches the aim |
| --- | --- | --- | --- |
| A. Finish what exists | just, CMake and the home-made selection stay. Added: one home for the matrix, `just done` on every push in every place with its own records, pinned tools, update PRs | Tomas keeps owning `validation/_checks.py`; an undeclared read stays uncaught until a sweep; two rules change (A4) | yes, for every check |
| B. Bazel as the base | Bazel selects, caches and holds the matrix | by the prototype's report: every check but the C++ tests needs rules written; DuckDB is one opaque step of about 18,000 files; the library is not yet the same as CMake's; Linux and Windows were never tried | for the C++ tests now; the rest only when the rules exist |
| C. Task or mise instead of just | another runner, skipping by the checksums of listed files | coarser than today's selection; 88 recipes rewritten | no better on any of the four jobs |

The recommendation was A. The reason is not ADR 0080: the three missing jobs
are the same work under A or B (the workflows, the matrix, the pins, the update
PRs), and B adds a migration on top and is weakest where sqlearn is strictest,
that the shipped library is the tested one.

ADR 0080 names three moments to look at Bazel again: a sweep finds a missed
rerun, the selection becomes a burden, or Phase 4 is about to start. If the
rewrite that HANDOFF prepares for is that phase, the moment is now. So the
question is open on purpose: put it to Tomas (A4, decision 2) before building
on A.

### A4. Decisions

| # | Decision | State on 2026-11-29 |
| --- | --- | --- |
| 1 | just stays the one entry point (ADR 0008) | Tomas asked "so keep using just? yes?", was told yes, and next asked for the just tasks in separate files. Nothing rules otherwise |
| 2 | CMake and the home-made selection stay; Bazel is not adopted now (ADR 0080's check-in) | recommended; Tomas has not said yes. Ask. |
| 3 | The rule "no CI runs by itself before 1.0.0" (spec §3.5; `test_the_release_tier_starts_only_by_hand` holds the release tier to it) is dropped for `just done` on a push. The release tier stays by hand | Tomas's to rule. Without it, job 2 cannot be automatic |
| 4 | "One pinned DuckDB" (ADR 0061) becomes a list of pinned versions with one default, the one that ships | ruled, 2026-12-01: one version for now, a list later (ADR 0061). A12 is not built |
| 5 | The Linux release wheels: cached, or built cold on purpose | open (A8) |
| 6 | How tool versions are pinned: versioned Homebrew formulae, mise, or tools taken from `uv.lock` | ruled, 2026-12-01: pixi, with a check of our own (ADR 0084) |
| 7 | Update PRs opened by a bot. They too run by themselves | ruled, 2026-12-02: no bot; every pin moves by hand (ADR 0086) |
| 8 | The recipes' new names: rename and keep the old as hidden aliases (Part B), or keep the old names and add the new as aliases | open. 210 lines outside the justfile say an old name, and tests pin several (section B5), so the second is cheaper. But `just --summary` lists no alias, so the menu of step 10 would not show those targets, and the names would stay irregular in every list |

### A5. The order of work

| Step | What | Where | Needs |
| --- | --- | --- | --- |
| 1 | The justfile: verbs, targets, axes, tiers, in several files | Part B | decision 8 |
| 2 | GitHub Actions in small pieces | A9 | the workflow tests rewritten first |
| 3 | The cache's gaps | A8 | #90; decision 5 |
| 4 | `just done` on every push, each place with its records | A10 | decision 3 |
| 5 | Pinned tools | A13 | decision 6 |
| 6 | Update PRs | A13 | ruled, 2026-12-02: none (ADR 0086) |
| 7 | The Linux loop in Docker, Windows in Parallels | HANDOFF, "Next up" | already planned there |
| 8 | DuckDB's version as an axis | A12 | decision 4 |

Steps 1 and 2 change no rule and almost no behaviour (section B9 lists what
step 1 changes). They come first because every later step is smaller once the
names and the workflow pieces are regular.

### A6. Who owns each axis

No task runner manages a matrix. Each axis has a tool that owns it; the runner
only passes the value on.

| Axis | Owner | In sqlearn on 2026-11-29 |
| --- | --- | --- |
| Compiler, flags, sanitizers | CMake presets and a toolchain file | `engine/CMakePresets.json`, `engine/cmake/toolchain-llvm.cmake`: built |
| C++ libraries compiled in | pinned source, built by sqlearn's own compiler and flags | git submodules, `engine/cmake/pins.cmake`: built. A package manager (vcpkg, Conan) is not needed at five submodules |
| Python version | uv for the environments; the stable ABI so one wheel serves every version | `uv.lock`, `wheel.py-api = "cp312"`: built |
| The wheel for each system and processor | cibuildwheel on Linux, `uv build` on macOS | `[tool.cibuildwheel]`, `just build-package`: built |
| System, and its version | where a job runs: the runner's label, a container image, a virtual machine | `release-tier.yml`'s runners: built. Docker and Parallels: planned |
| Tool versions | a pin file | not built: `brew install` takes the newest |
| The commands | just | built |

### A7. Make the matrix small before managing it

The full product of system, version, compiler, Python and DuckDB is mostly not
real work.

- **The system's version** is not a build. Build once against the oldest
  supported (macOS's deployment target, the manylinux baseline) and newer
  versions get a test run at most. sqlearn does this, with
  `CMAKE_OSX_DEPLOYMENT_TARGET` and `manylinux_2_28`.
- **Python** is not a build either. With the stable ABI one wheel a platform
  serves every later Python, and only the tests repeat. sqlearn does this:
  `cp312-abi3`.
- **The compiler**: one ships on each system (Apple clang, the manylinux GCC).
  The others are test presets.
- **Formatting and linting** give the same answer everywhere: one place is
  enough.

So what ships is one wheel for each system and processor, and what is tested
is a chosen list of cells in which every value appears at least once, not the
product.

### A8. The caches

A cache is a notebook that says "this exact thing was done, here is the
result". It helps only for work that is exactly the same as before.

| Notebook | Remembers | Saves | On the Mac | On GitHub |
| --- | --- | --- | --- | --- |
| The build folders (`engine/build/<preset>`, `build/<tag>`) | which files are compiled | compiling an unchanged file | by itself | put back by the setup action |
| ccache | each compiled result | compiling the same thing twice: an undo, another branch, a clean build | by itself (`engine/cmake/ccache.cmake`) | put back by the setup action |
| The records (`sqlearn-checks/`, `sqlearn-validation/` in git's common directory) | which check passed on which inputs | a check whose inputs did not change | by itself, in `just done` | not kept |
| The passed tree (`sqlearn-passed`, there too) | whole trees that passed | running anything | by itself | not kept |

Measured, from HANDOFF: `macos-checks` took 99 minutes in run 10 and 41 in run
11, when the build cache was found for the first time.

Not cached on GitHub:

1. **A job that fails saves nothing**, so the next round is cold. HANDOFF, #90:
   split `actions/cache` into `restore` and `save`, and save always.
2. **`restore-keys` can put back build folders of an older compiler** (a review
   finding in HANDOFF): the exact key only, for the build folders.
3. **The Linux release wheels.** cibuildwheel copies the project into its
   container, so the cache put back on the runner never reaches the compiler,
   and `[tool.cibuildwheel]` neither installs ccache nor names a cache folder.
   The fix is small: install ccache in the image (`before-all`, with `dnf` on
   `manylinux_2_28`) and point `CCACHE_DIR` at the runner's folder through
   `/host`, where the container sees the runner's disk. Or leave them cold on
   purpose: a release wheel built from nothing is a defensible rule
   (decision 5).
4. **The records.** They do not matter while only the release tier runs there,
   which runs everything in full on purpose. They matter for A10.

Three rules of GitHub's cache that grow in weight with the matrix (read
2026-11-29):

- An entry not used for seven days is removed. The release tier is started by
  hand: more than a week between runs, and that run is cold.
- 10 GB a repository are free, and beyond that the entries used longest ago go
  first. More can be bought; HANDOFF notes that the $0 Actions budget blocks
  that today. HANDOFF has 6.41 GB in use. Each cell adds an entry of its own,
  so storage is the limit met first.
- A run reads the caches of its own branch and of the default branch, not
  another branch's. A run on `main` warms every branch.

### A9. GitHub Actions in small pieces

**What exists.** One workflow, `release-tier.yml`, with seven jobs and a `jobs`
input to run one of them; `site.yml`; and one composite action, `setup`, with
twelve steps.

**The proposal.** One file for each job, which runs alone or is called; and
short files that only assemble them. This is the same shape as the justfile's
targets and tiers.

```text
.github/workflows/
  job-macos-checks.yml     one job each: started alone (workflow_dispatch)
  job-macos-engine.yml       or called by another workflow (workflow_call)
  job-macos-mutate.yml
  job-linux.yml
  job-codeql.yml
  job-wheels.yml
  job-done.yml             `just done` in one place (A10)
  release-tier.yml         assembles the job files, then releases
  checks.yml               assembles job-done for every place, on a push (A10)
  site.yml                 as now
.github/actions/
  setup/                   assembles the small actions below, as now for its callers
  tools/                   uv, just, check-platform, the platform's tools
  sources/                 the submodules
  build-cache/             ccache's folder and the build folders: restore
  build-cache-save/        the same folders: save, pass or fail
```

A job file:

```yaml
# One job of the release tier. Started alone from the Actions tab
# (workflow_dispatch), or by release-tier.yml (workflow_call).
name: "Job: macos-checks"

on:
  workflow_dispatch:
  workflow_call:

permissions:
  contents: read

defaults:
  run:
    shell: bash

env:
  # A caller's env does not reach a called workflow: each job file sets its own.
  UV_PYTHON: "3.12"

jobs:
  macos-checks:
    runs-on: xcode-27
    timeout-minutes: 360
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - uses: ./.github/actions/setup
      - run: just verify-checks 2>&1 | tee verify.log
      - name: The skipped tests, in the run's summary
        if: always()
        run: grep -h '^SKIPPED' verify.log >> "$GITHUB_STEP_SUMMARY" || true
```

The assembler, shortened to three of the six job files and two of `release`'s
five steps:

```yaml
# The release tier: every job file, in one run. Each job also runs alone,
# from its own file.
name: Release tier

on:
  workflow_dispatch:
    inputs:
      tag:
        description: A release tag, vX.Y.0, to attach the wheels and maps to; none for a run without a release
        required: false
        type: string

permissions:
  contents: read

concurrency:
  group: release-tier-${{ github.ref }}
  cancel-in-progress: false

jobs:
  macos-checks:
    uses: ./.github/workflows/job-macos-checks.yml
  linux:
    uses: ./.github/workflows/job-linux.yml
  codeql:
    uses: ./.github/workflows/job-codeql.yml
    # A called workflow can only narrow the caller's permissions: the wider one is granted here.
    permissions:
      contents: read
      security-events: write
  release:
    needs: [macos-checks, linux, codeql]
    if: inputs.tag != ''
    runs-on: ubuntu-24.04
    permissions:
      contents: write
    env:
      TAG: ${{ inputs.tag }}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - run: just check-release-assets "$TAG" assets
```

What it gives:

- One job alone is its own file's "Run workflow" button, so the `jobs` choice
  and every job's `if: inputs.jobs == ...` go away.
- All in one go is `release-tier.yml`, a list.
- A new platform is one new job file and one line in each assembler.
- The wheels' artifacts still reach `release`: artifacts belong to the run,
  and called workflows are part of the caller's run.

What it costs:

- The Actions tab lists each job file as a workflow of its own.
- What the jobs share (the checkout's depth, `UV_PYTHON`, the shell) is
  written in every file. A test can hold the copies to one value.
- The workflow tests are rewritten first (below).

Rules of GitHub's that shape it (read 2026-11-29):

- A reusable workflow sits directly in `.github/workflows/`; subfolders are
  not read. Hence the `job-` prefix, not a folder.
- A run may nest reusable workflows ten deep and call fifty in all (since
  November 2025; four and twenty before).
- A caller's workflow-level `env` does not reach the called workflow.
- Permissions only narrow on the way down: the caller's job must grant what
  the called job needs (CodeQL's `security-events: write`).
- Inside a called workflow `github.workflow` is the caller's name. A
  concurrency group built from it in both would cancel the caller.
- A composite action has no step that runs after the job. Saving a cache at
  the end, pass or fail, is therefore a step of its own with `if: always()`
  (`actions/cache/save`), not part of `setup`.

What must change with it, test first: `tests/checks/test_workflows.py` has 24
tests of the workflows as they are. Three are about the `jobs` choice, which
goes away: `test_a_run_takes_every_job_or_one`,
`test_each_job_runs_when_every_job_or_itself_is_chosen` and
`test_a_run_of_one_job_does_not_wait_for_a_whole_run`. Their successor is the
rule that every job file starts alone and is called by the tier. The rules
that stay must read every file, the called ones too: the release tier starts
only by hand, every action is pinned to a commit, every job names its
permissions, every `run` is one line, every pytest run reports its skips,
CodeQL builds without the build cache, every job checks its machine before it
builds, and `release` waits for every other job.

The sketches above pass actionlint 1.7.12 (with `xcode-27` declared as a
runner label). They were never run on GitHub. The small actions under
`.github/actions/` are a proposal in words: none was written.

### A10. `just done` on every push, in every place

Decision 3 first.

**The idea.** The same command as on the Mac, in each place, with that
place's records put back before it and kept after it. Then a push skips, in
each place, what already passed there.

Why it can work: a place is the Python's full version, `platform.platform()`
and `platform.machine()`. Read from the code, that stays the same from run to
run on one runner image. It changes when the image does (`platform.platform()`
carries the kernel's version), which reruns everything: the safe direction. A
record from an older commit cannot pass a check wrongly, because a record is
matched by the digest of the check's inputs. Both statements are read from the
code, not tried on a runner: try them.

```yaml
# `just done` in one place, with that place's records put back first and
# kept afterwards, pass or fail.
name: "Job: done"

on:
  workflow_dispatch:
    inputs:
      runner:
        description: The runner to check on
        type: choice
        default: ubuntu-24.04
        options: [xcode-27, ubuntu-24.04, ubuntu-24.04-arm]
  workflow_call:
    inputs:
      runner:
        required: true
        type: string

permissions:
  contents: read

defaults:
  run:
    shell: bash

env:
  UV_PYTHON: "3.12"

jobs:
  done:
    runs-on: ${{ inputs.runner }}
    timeout-minutes: 120
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      # The records of what passed, of this place: the newest saved by any run.
      - uses: actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0
        with:
          path: |
            .git/sqlearn-checks
            .git/sqlearn-passed
            .git/sqlearn-validation
          key: records-${{ runner.os }}-${{ runner.arch }}-${{ github.run_id }}-${{ github.run_attempt }}
          restore-keys: |
            records-${{ runner.os }}-${{ runner.arch }}-
      - uses: ./.github/actions/setup
      - run: just done
      - uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0
        if: always()
        with:
          path: |
            .git/sqlearn-checks
            .git/sqlearn-passed
            .git/sqlearn-validation
          key: records-${{ runner.os }}-${{ runner.arch }}-${{ github.run_id }}-${{ github.run_attempt }}
```

```yaml
# On every push: `just done` in every place.
name: Checks

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: checks-${{ github.ref }}
  cancel-in-progress: true

jobs:
  done:
    strategy:
      fail-fast: false
      matrix:
        runner: [xcode-27, ubuntu-24.04, ubuntu-24.04-arm]
    uses: ./.github/workflows/job-done.yml
    with:
      runner: ${{ matrix.runner }}
```

Open, for the research:

- Which pushes: every branch, or `main` and pull requests as sketched.
- If `xcode-27` is a machine of Tomas's own, a public repository must not run
  a stranger's pull request on it: GitHub's setting for approving runs from
  forks decides that.
- The save step can take its key from the restore step's `cache-primary-key`
  output, which `actions/cache` recommends; the sketch repeats the key.
- What `just done` does on Linux today. `verify-linux` exists; `done` was
  written on the Mac, and some tasks may need macOS's tools.
- Whether a branch's records should be read on `main` and the other way
  (GitHub's branch rule for caches decides part of it).
- Whether to start a place at all for a change that cannot affect it (a
  docs-only push): a first job that asks `just affected`, or path filters.
- What a failing run saves. The records keep passes; make sure a failure
  cannot be taken for one.
- The cost: each place starts a runner and puts back the build cache even
  when nothing reruns. Measure one empty round in each place.
- `just sweep` on a schedule, as the check that the selection missed nothing.

### A11. The justfile

Part B. In short: one recipe for each tool and target, named
`<verb>-<target>`; a verb that runs the targets named (`just test engine sql`);
tiers that are lists; axes (`preset`, `python`) read from the environment and
exported, so `just preset=tsan test engine` and a CI cell's `SQ_PRESET` mean
the same; `each` to repeat a recipe over an axis's values; one name on every
system (`ci-tools`, `verify`) with a recipe for each; and the recipes in
`just/*.just`, imported into one namespace.

The split into files is what Tomas asked for ("separate files, easier to
manage, not all in one"). It is `import`, not `mod`: section B4.

Reading the repository added two things, both in section B5:

- The selection counts `justfile` among the inputs of every task. The new
  files must join that list in the commit that makes them, or a recipe edited
  there reruns nothing.
- The tests hold the justfile to its present shape: fixtures that copy it
  alone, tests that read a recipe's text, stand-ins by the old names. The
  table gives each one the step it changes with, test first.

### A12. One home for each list, and DuckDB's version as an axis

**Lists.** Today each list of the matrix has a home already: the Pythons in the
justfile (`matrix`), the runners in the workflow, the presets in
`CMakePresets.json`, the pins in `pins.cmake`, the images in `pyproject.toml`.
Two ways to make "add a value" one edit:

| Way | What it is | Cost |
| --- | --- | --- |
| One data file | a small JSON or TOML file that the justfile, the workflows (through `fromJSON`) and the tests read | a reader in three places; CMake's presets and `pyproject.toml` cannot read it, so copies remain |
| Each list in its tool's own file, a test comparing the copies | as `tests/engine/test_pins.py` and `test_build.py` do today | a test for each pair of copies; nothing new to learn |

The second is how sqlearn already works. Prefer it unless the research finds
the copies multiplying.

**DuckDB's version.** Decision 4 first. A proposal, not built:

- The pins become a table: a version, DuckDB's commit, duckdb-python's commit.
  One row is the default, and it alone ships.
- The default stays the submodules. Another version is a second checkout,
  fetched by a recipe at its pinned commits and checked like the first
  (`sq_check_pins`), so that still nothing is fetched while configuring.
- CMake takes the version as a setting and reads that checkout.
- An axis in the justfile, `duckdb`, like `preset`: read from `SQ_DUCKDB`,
  exported, among uv's `cache-keys`, and part of the build folder's name, so
  two versions never share objects.
- A CI cell for each version beyond the default, in `checks.yml`'s matrix.

Open: where the second checkout lives; how scikit-build-core's `build-dir`
takes the version; whether the place, or the records' digests, already tell
two DuckDB versions apart (`testing.md` counts the submodules' commits among
the inputs of `tidy`; check the others). And one test holds the single
version by name: `test_duckdb_python_pins_duckdb_v2_0_1` in
`tests/engine/test_pins.py`.

### A13. Pinned tools, and update PRs

**Pinned tools.** HANDOFF's review findings: `brew install llvm` is unpinned
(`llvm@23`), and so is apt.llvm.org's key. Three ways, to research
(decision 6):

| Way | What it is | Cost |
| --- | --- | --- |
| Versioned formulae | `llvm@23` and a `Brewfile` | Homebrew versions few formulae; CMake, Ninja and ccache stay "the newest" |
| mise | one `mise.toml` names each tool's version, for the Mac and for CI. Its registry held cmake, ninja, ccache, clang-format, clang (from conda-forge), just, python and sccache on 2026-11-29 | a new tool; its clang is conda-forge's, not Homebrew's LLVM that the sanitizer presets expect |
| From `uv.lock` | CMake and Ninja are on PyPI (the Linux job already runs `uv tool install cmake`), so a locked group can carry them | covers only what PyPI packages; LLVM stays Homebrew's or apt.llvm.org's |

The shipping compilers are not something a pin file installs: Apple clang
comes with the runner's Xcode, GCC with the manylinux image, LLVM 23 on Linux
from apt.llvm.org by name.

**Update PRs.** Ruled on 2026-12-02: no bot, every pin by hand (ADR 0086); what
follows is the research that came before. Decisions 3 and 7 first. On 2026-11-29
Dependabot's list of supported kinds held git submodules, GitHub Actions (it
follows a commit pin with its version comment) and uv. Not on it: the lines of
`engine/cmake/pins.cmake` (a submodule bump must change them in the same commit,
or `tests/engine/test_pins.py` fails), the Mull and MathJax pins in the
justfile, and Homebrew's formulae. Research whether another bot's custom rules
cover those, or whether a small recipe run by the PR's workflow should write the
pin lines.

### A14. Research to do first

For each: read the present documentation, try it where it can be tried, and
bring Tomas the result as an example and a cost.

1. **just.** The newest release and its changelog since 1.59.0. Whether lists
   and the dependency that runs once for each element are still unstable (they
   would replace `each` inside the file). Whether anything in Part B has a
   plainer form now.
2. **The renames** (decision 8). Count what each direction costs in tests and
   docs, using section B5's table and step 12's.
3. **`just done` in other places.** Run it in the Linux container once the
   loop exists. List what fails for want of macOS.
4. **The place on a runner.** Print `just place` in two runs of the same job a
   day apart. Does it hold?
5. **The records as a cache.** Size, how many entries a week of pushes makes,
   what the seven-day rule and the branch rule do to them.
6. **The build cache.** For each job: the entry's size, the time to put it
   back, the time saved. Is one DuckDB build shared by jobs of one compiler
   and flavour worth its coupling (#90)?
7. **cibuildwheel and ccache** (decision 5): does ccache through `/host` work
   in `manylinux_2_28` on both processors, and what does it save?
8. **Reusable workflows.** Try one job file called and started alone. Confirm
   the limits, the `env` and permissions rules and the artifacts across called
   workflows on the present GitHub.
9. **actionlint.** `just doctor` lists it as optional, and HANDOFF holds its
   install for Tomas's yes. With more workflow files, should a check run it?
10. **Pinning** (decision 6): which of the three ways covers which tool, on
    the Mac, on the Linux runners and, later, on Windows.
11. **Update PRs** (decision 7, ruled 2026-12-02: none, ADR 0086): what
    Dependabot does with a nested submodule and with actions pinned to a commit;
    what writes `pins.cmake`.
12. **The DuckDB axis** (decision 4): the smallest change to CMake, to
    `pyproject.toml` and to the selection that lets two versions build side by
    side.
13. **Windows** (#89). The justfile sets bash as its shell, and its long
    recipes are bash scripts: on Windows that means Git for Windows's bash.
    Which recipes need a `[windows]` variant, and whether the runner's image
    has that bash on `PATH`.
14. **Bazel** (decision 2), only if Tomas wants it weighed again: the items
    the prototype left untried, which are Linux, every check that is not a
    C++ test, and the library made identical.

### A15. What must keep passing

- Every rule of `CLAUDE.md`. Those this work meets most: uv only; every task
  through `just`; British English in prose, American in identifiers; no
  benchmark without Tomas's go-ahead; `just done` before saying work is done;
  specs, plans and ADRs in their folders; the state of work in `HANDOFF.md`;
  no AI or tool attribution anywhere in the history; nothing kept in an
  agent's own memory.
- `tests/checks/test_workflows.py`: the rules named at the end of A9.
- The tests that read, copy or stand in for the justfile (section B5).
- The selection's own promise: a change reruns everything it can affect. A
  new file that recipes or workflows are read from is an input of something;
  say of what, in `validation/_checks.py`.
- `tests/engine/test_pins.py`: `pins.cmake` and the submodules agree.
- The hooks: `.githooks/pre-commit` runs `just pre-commit` on an export of the
  index, so `just/` must be tracked before the first commit that needs it.
- `just done`, and before a release `just verify`.

### A16. What Part A rests on

Read, without changing anything, on 2026-11-29 between 14:00 and 15:10 UTC
(commit `435619c` at the last look):

- the justfile, `CLAUDE.md`, `HANDOFF.md`, `docs/agents/working-with-tomas.md`,
  ADRs 0008 and 0080, `docs/questions/archived/bazel-prototype.md`, and the
  selection's parts of `docs/architecture/testing.md`;
- `.github/workflows/*.yml`, `.github/actions/setup/action.yml`, `.githooks/`,
  `pyproject.toml`, `.gitmodules`, `engine/CMakePresets.json`,
  `engine/cmake/ccache.cmake` and `engine/cmake/pins.cmake`;
- `SETTINGS`, the tasks' steps and `_place()` in `validation/_checks.py`;
- the tests that copy, read or stand in for the justfile
  (`tests/checks/test_tasks.py`, `tests/checks/test_passed_tree.py`, and the
  parts of `tests/engine/test_build.py`, `test_coverage.py`,
  `test_sanitizers.py`, `tests/validation/test__checks.py`, `test__sweep.py`
  and `test__fuzz.py` that name it), the first half of
  `tests/checks/test_workflows.py` and the names of all its tests.

Everything else in the repository was not read. Where this file is silent
about a file, it knows nothing of it.

The tree moved during the day. By 14:35 UTC the justfile had gained
`check-platform` and the setup action a step that runs it; at the last look
two docs files held another session's uncommitted changes. Part B was rebuilt
and rerun on the newer justfile.

Tried: the workflow sketches of A9 and A10 with actionlint; everything in
Part B as section B11 says. Not tried: anything on GitHub, on macOS, on
Windows, or in the repository itself.

The facts about tools were read on the same day, from the pages under
"References". Tools named and set aside, with the reason:

| Tool | What it is for | Why not here |
| --- | --- | --- |
| Task | a runner that skips a task whose listed files did not change, with its own shell, so no bash is needed on Windows | sqlearn's selection is finer; worth a look only if Windows must work without Git Bash |
| mise | pins tool versions, and runs tasks | useful beside just for the pins (A13); not as the runner |
| Mage | tasks as Go functions, not shell | sqlearn already keeps its logic in `validation/*.py`, called by just |
| Dagger | every task in a Linux container | cannot run the macOS jobs: Apple clang, Homebrew LLVM's sanitizers, `leaks`, Mull |
| Earthly | Docker-backed builds | its makers ended active maintenance in 2025 |
| pixi | compilers, Pythons and build tools from one locked conda-forge environment | its compilers are conda-forge's; the wheels that ship come from Apple clang and the manylinux image's GCC, so it could serve test builds at most |
| Bazel | selection, caching and the matrix in one build system | A3, option B |

## Part B: the justfile guide

Restructuring the justfile into verbs, targets, axes and tiers: how to turn
the `justfile` (88 recipes in one 997-line file on 2026-11-29) into a small
set of commands that take arguments, in several files, without changing what
any recipe runs.

Do the steps in order. Each step ends with a check of the justfile itself. In
the repository a step is done only when `just done` passes, and several tests
pin the justfile as it is now: section B5 lists them with the step each
belongs to, so that a step and its tests go into one commit, test first.

The just snippets here were run with just 1.59.0. Section B11 says exactly what
was tested and what was not.

### B1. What you get

```sh
just                                  # the menu: ten everyday recipes, and every verb's targets
just setup

just fmt                              # format everything
just fmt python engine                # only these
just check                            # the checks of every commit
just check types tidy iwyu            # any check-* recipes
just test                             # the tests that changed
just test engine sql hooks            # any test-* recipes
just build engine docs
just fetch mathjax mull

just preset=tsan test engine          # the same recipe on another build
SQ_PRESET=tsan just test engine       # the same, from the environment (a CI job)
just each preset=dev,tsan test engine # once per value
just each python test-python          # once per Python of the matrix
just each python each preset=dev,release test engine    # nested: a matrix

just pre-commit                       # tiers: fixed sets of the above
just done
just verify                           # one name; its own recipe on macOS and on Linux
```

Every recipe still runs by its own name, which is how one takes arguments:
`just test-engine release`, `just test-sql --all`. Every old name keeps working
until you remove it (step 4).

The number of recipes does not go down (`just --list` shows 89 after, 87
before): each tool still needs its recipe. What goes down is the number you
type and remember, ten. What stops is the growth: a new system, version,
compiler or build flavour becomes a value, not a recipe.

### B2. The idea

| Part | What it is | In the file |
| --- | --- | --- |
| Target | one tool on one thing | a recipe named `<verb>-<target>`: `fmt-python`, `test-engine` |
| Verb | one kind of work on the targets named | a one-line recipe that runs `<verb>-<target>` for each |
| Tier | a fixed set, from every commit's to the release's | a recipe that is only a list of dependencies |
| Axis | where or how: the preset, the Python, later the compiler | a variable read from the environment and exported; `each` repeats a recipe over its values |

The names are the registry. `just test leaks` works because a recipe is named
`test-leaks`; no list has to be kept in step with it.

### B3. Rules

Keep to these when you add anything later. They are what stops the file from
growing back.

1. A name says what is done, never where. No system, version, compiler or
   preset in a recipe's name: those are axis values or per-system variants.
2. One recipe per tool and target, named `<verb>-<target>`.
3. A verb holds no logic. It runs the targets named, or its usual ones.
4. An axis is a variable whose default comes from `SQ_<NAME>` in the
   environment and which is exported again under that name. A recipe parameter
   that picks a point on an axis defaults to the axis.
5. Anything repeated over values goes through `each`. No hand-written loop over
   presets or versions.
6. A difference between systems is a variant of the same recipe (`[macos]`,
   `[linux]`) or a value per system, never a second name.
7. A tier is a list of dependencies. If it needs a shell body, the logic
   belongs in a target.
8. One spelling for a recipe calling just: `{{ just }}`.
9. The comment line directly above a recipe is its text in `just --list`. For
   the menu's recipes keep that line short and put the detail in the comment
   lines above it.
10. A rename leaves the old name behind as a hidden alias until nothing calls
    it.

### B4. Why `import`, not `mod`

Modules (`mod test`) would give `just test engine` for free, but in just 1.59
a module cannot use another module's recipes or variables, each module has its
own settings, and a module's variable can only be overridden by its path
(`test::preset=tsan`). So an axis could not be shared, and `test-engine` could
not depend on `build-engine`. `import` splits the file while keeping one
namespace, which is what axes and dependencies need.

### B5. Before starting

just 1.56 or later is needed:

| Used here | Needs just |
| --- | --- |
| `[macos]` / `[linux]` on a variable or an alias | 1.56 |
| `set minimum-version` | 1.55 |
| `just --list --group` (the menu) | 1.47 |

Record the starting point, so every step can be compared with it:

```sh
just --version                                    # 1.56.0 or later
git switch -c justfile-verbs
mkdir -p /tmp/jb/show
just --summary | tr ' ' '\n' | sort > /tmp/jb/names
for r in $(just --summary); do just --show "$r" > "/tmp/jb/show/$r"; done
```

Throughout: move a recipe by cutting and pasting it with the comment and
attribute lines above it. Do not retype a body. A body changes only where a
step lists the edit.

In CI the setup action installs just with `extractions/setup-just`, with no
version named. Check which version that gives, since step 3 sets a minimum.

#### What the repository pins

The justfile is not only run. It is read: by the selection, by tests and by
the workflows. This table was read from the tree on 2026-11-29 (commit
`435619c`); make it again before starting, with
`git grep -n justfile -- tests validation .githooks .github`.

| # | Where | What it holds to | Step | What to do |
| --- | --- | --- | --- | --- |
| 1 | `SETTINGS` in `validation/_checks.py`, its copy in `tests/validation/test__checks.py`, and the sentence in `docs/architecture/testing.md` | "the recipes" are one file, `justfile`: a change to it reruns every task | 1 | add `just/*.just`. Without it a recipe edited there reruns nothing: a missed rerun |
| 2 | five fixtures that copy `justfile` alone into a scratch repository: `scratch` in `tests/checks/test_tasks.py`, `make_repo` in `tests/checks/test_passed_tree.py`, `_leaks_engine` in `tests/engine/test_sanitizers.py`, `_stamp` in `tests/engine/test_build.py`, and `test_the_tree_is_the_checkable_one_else_heads` in `tests/validation/test__sweep.py` | the justfile is one file | 1 | copy `just/` beside it, through one shared helper. Without it: `error: could not find source file for import` |
| 3 | tests that find a recipe in the justfile's text: `_recipe` in `tests/engine/test_build.py` and in `tests/engine/test_coverage.py`, two tests of `tests/engine/test_sanitizers.py`, and the inventory's address in `tests/docs/test_conf.py` | every recipe's text is in `justfile` | 1 | read it with `just --show <recipe>`, which finds a recipe in whichever file it is, as `_recipe_text` in `tests/checks/test_tasks.py` does already |
| 4 | the pre-commit hook, which runs `just pre-commit` on an export of the index | the files are tracked | 1 | `git add just` before the first commit |
| 5 | the stand-in recipes of `tests/checks/test_passed_tree.py`: `audit-groups`, `sanitize`, `leaks-engine`, `fuzz`, `coverage-engine`, `mutate-engine` | the tiers call these names | 4 | the new names, in the same commit. A stand-in and a hidden alias of one name do not load (``alias `fuzz` ... is redefined as a recipe``), and a tier calls the new name, which an old stand-in would not catch |
| 6 | `tests/engine/test_build.py` (`check-lockfile` and `upgrade-dependencies` depend on `build-tools`), `tests/engine/test_coverage.py` (`coverage-engine`, and the line `mutate-engine: fetch-mull (build-engine "mutate")`), `tests/engine/test_sanitizers.py` (the text after `leaks-engine:`) | the old names, as text | 4 | the new names |
| 7 | the `tidy` task's steps in `validation/_checks.py` (`just tidy-engine`, `just iwyu-engine`, `just headers-alone`) with `tests/validation/test__checks.py`; `just leaks-engine` in `tests/engine/test_sanitizers.py`; `just --show fuzz` in `tests/validation/test__fuzz.py` | the old names, as commands | 4 | nothing at once: each runs through its alias (`--show` prints the alias's line, then the recipe). Change them together when wanted |
| 8 | `test_every_recipe_that_runs_checks_writes_the_compiler_stamp_first` in `tests/checks/test_tasks.py` | the recipe `test` depends on `compiler-stamp` | 5 | name `test-changed`: the verb has no dependency, its usual target has it |
| 9 | `test_just_sanitize_runs_every_sanitizer_preset` in `tests/engine/test_sanitizers.py` | the words `for preset in dev tsan lsan tysan`, `validation._ctest` and `--all` in the recipe | 6 | the loop is `each` and the presets are the `sanitizers` list: assert on `just --evaluate sanitizers` and on the recipe's one line |
| 10 | `tests/checks/test_passed_tree.py` | `test-python-versions` runs once in `verify-checks` | 6 | `test-python` runs once for each Python; a stand-in that logs `{{ python }}` shows which |
| 11 | `tests/checks/test_passed_tree.py`, which runs `just verify` on whichever system the tests run on, the Linux jobs included | `verify` is the Mac's tier everywhere | 7 | expect each system's own tier; or keep the name `verify-linux` (decision 8 of A4) |
| 12 | `.github/workflows/release-tier.yml` (`just verify-linux`) and `.github/actions/setup/action.yml` (`just ci-tools-macos`, `just ci-tools-linux`) | the old names, as commands | 7 | nothing at once: the aliases. Change them with A9 |
| 13 | the stand-in `full task:` of `tests/checks/test_passed_tree.py` | `full` takes exactly one task, and the release tier calls it once for each | 8, 9 | the stand-in takes any number (`full *names=tasks:`), since the tier asks for all at once |
| 14 | messages, comments and docs that name a recipe: about 210 lines outside the justfile (step 12's two greps), of which about 80 in `docs/plans` and `docs/questions` and about 45 in `docs/architecture` and `docs/specs` | the old names, as prose | 12 | at leisure; `CLAUDE.md`'s rule on docs decides how soon |

Three more things to know:

- Nothing to do for the tests that run the real justfile by its path
  (`just --justfile <repo>/justfile ...`), in
  `tests/checks/test_workflows.py`,
  `tests/githooks/test_pre_commit_secrets.py` and
  `tests/validation/test__wheel.py`: an import is found from the file that
  names it. Nor for `test_the_compiler_is_stamped_before_anything_builds`,
  which reads `setup`, `done` and `verify` in the root, where they stay.
- `validation/_sweep.py` runs just on a tree's `justfile` by path (`_just`).
  Check how that tree is made, so that `just/` is in it.
- `validation/tests.json` lists the tests by name: a test renamed with its
  recipe changes that file too.

### B6. The files

```text
justfile              settings, imports, axes, the menu, setup, the verbs, each, the tiers
just/setup.just       doctor, compiler-stamp, sync-build-tools
just/check.just       fmt-* and check-*
just/test.just        test-*, and fetch-mull with the Mull pins
just/build.just       build-*, fetch-mathjax and fetch-inventories with the MathJax pins
just/tasks.just       checks, tasks, the task recipes, full, and what done is made of
just/maintain.just    bench*, profile, probe-cxx26, crash-report, upgrade-dependencies, clean
just/release.just     check-release-tag, check-release-assets, release-assets, check-platform, ci-tools
just/compat.just      the old names
```

The root comes to about 250 lines and reads top to bottom as the list of what
can be typed. No other file passes 200.

The split is the one optional part. `import` is flat, so the same recipes work
in a single file, and nothing else in this guide depends on it.

Order inside the root: `set shell`, `set minimum-version`, the imports, the
axes, the shared values (`just`, `llvm_root`, `llvm`), `default`, `setup`, the
verbs, `each`, the tiers.

### B7. The names

Renamed (the old name stays as a hidden alias, step 4):

| Old | New | Reason |
| --- | --- | --- |
| `lint-python` | `check-python` | reachable as `just check python` |
| `lint-markdown` | `check-markdown` | same |
| `tidy-engine` | `check-tidy` | same |
| `iwyu-engine` | `check-iwyu` | same |
| `headers-alone` | `check-headers` | same |
| `fuzz` | `test-fuzz` | reachable as `just test fuzz` |
| `sanitize` | `test-sanitize` | same |
| `leaks-engine` | `test-leaks` | same |
| `coverage-engine` | `test-coverage` | same |
| `audit-groups` | `test-audit` | same |
| `mutate-engine` | `test-mutate` | same |
| `test` (the recipe) | `test-changed` | `test` becomes the verb; `just test` alone still runs this |
| `test-python-versions` | `test-python` with `each` | the loop becomes `just each python test-python` |
| `stubs` | `build-stubs` | reachable as `just build stubs` |
| `api-snapshot` | `build-api-snapshot` | same |
| `benchmarks-due` | `bench-due` | beside `bench-engine`, `bench-queue` |
| `build-tools` | `sync-build-tools` | it is setup, and `build-*` now means a build target |
| `ci-tools-macos`, `ci-tools-linux` | `ci-tools` | one name, a recipe per system |
| `verify-linux` | `verify` | same |
| `matrix` (the variable) | `pythons` | the list `just each python` looks for |

Where each recipe lives, by its final name:

- `justfile`: `default`, `setup`, `fmt`, `check`, `test`, `build`, `fetch`,
  `each`, `pre-commit`, `done`, `verify` (two), `verify-checks`,
  `_verify-checks`, `verify-engine`, `verify-mutate`
- `just/setup.just`: `doctor`, `compiler-stamp`, `sync-build-tools`
- `just/check.just`: `fmt-python`, `fmt-markdown`, `fmt-engine`,
  `check-python`, `check-types`, `check-types-mypy`, `check-markdown`,
  `check-spelling`, `check-lockfile`, `check-docstrings`,
  `check-docstring-args`, `check-tidy`, `check-iwyu`, `check-headers`,
  `check-stubs`, `check-no-devdata`, `check-secrets`, `check-licences`,
  `check-wheel`
- `just/test.just`: `test-changed`, `test-hooks`, `test-all`, `test-python`,
  `test-engine`, `test-engine-changed`, `test-sql`, `test-fuzz`,
  `test-sanitize`, `test-leaks`, `test-coverage`, `test-audit`, `fetch-mull`,
  `test-mutate`
- `just/build.just`: `build-engine`, `build-package`, `build-stubs`,
  `build-api-snapshot`, `fetch-inventories`, `fetch-mathjax`, `build-docs`,
  `build-site`
- `just/tasks.just`: `format`, `lint`, `links`, `docstrings`, `types`, `tidy`,
  `sql`, `docs`, `validate`, `validate-all`, `full`, `affected`, `sweep`,
  `sweep-stale`, `checkable-tree`, `place`, `remember-tree`
- `just/maintain.just`: `bench-engine`, `bench-due`, `bench`, `bench-queue`,
  `profile`, `probe-cxx26`, `crash-report`, `upgrade-dependencies`, `clean`
- `just/release.just`: `check-release-tag`, `check-release-assets`,
  `release-assets`, `check-platform`, `ci-tools` (two)

### B8. The steps

#### Step 1. Split into files, change nothing else

1. `mkdir just`.
2. Move each recipe, under its present name, into the file section B7 gives it.
3. Move the MathJax pins (`mathjax_version`, `mathjax_integrity`,
   `font_integrity`) to `just/build.just`, the Mull pins to `just/test.just`,
   and `checks` to `just/tasks.just`. `set shell`, `matrix`, `llvm_root` and
   `llvm` stay in the root.
4. In the root, under `set shell`:

```just
import 'just/setup.just'
import 'just/check.just'
import 'just/test.just'
import 'just/build.just'
import 'just/tasks.just'
import 'just/maintain.just'
import 'just/release.just'
```

Imported files share one namespace with the root: variables, recipes and
`set shell` are seen everywhere, recipes still run in the root's directory, and
`justfile()` is still the root.

Check: both commands print nothing.

```sh
just --summary | tr ' ' '\n' | sort | diff /tmp/jb/names -
for r in $(just --summary); do just --show "$r" | diff -q "/tmp/jb/show/$r" -; done
```

In the repository: rows 1 to 4 of section B5's table belong to this step, row
1 before anything else. Until `SETTINGS` names the new files, a recipe edited
in `just/` is invisible to `just done`.

#### Step 2. One way to call just

The file calls just from a recipe in three spellings. Add one value to the
root and use it everywhere:

```just
# How a recipe runs another: this just, on this justfile
just := quote(just_executable()) + " --justfile " + quote(justfile())
```

| Where | Present spelling | Becomes |
| --- | --- | --- |
| `setup` (twice), `full` | `"{{ just_executable() }}" --justfile "{{ justfile() }}"` | `{{ just }}` |
| `remember-tree`, `done`, `verify`, `_verify-checks`, `verify-engine` | the line `j=(just --justfile '{{ justfile() }}')`, then `"${j[@]}"` | delete the line; `{{ just }}` for every `"${j[@]}"` |
| `verify-mutate`, `verify-linux`, `check-release-assets` | `just --justfile '{{ justfile() }}'` | `{{ just }}` |
| `bench`, `bench-queue`, `profile`, `upgrade-dependencies` | a bare `just` starting a command | `{{ just }}` |
| `default` | `@just --list` | `@{{ just }} --list` |

A bare `just` is whichever just is first on `PATH`, looking for a justfile from
the current directory. `{{ just }}` is the just that is running, on this file.

Check: `just -n bench bench_buffer` shows the full path of just in its `case`
line; `just done` behaves as before.

#### Step 3. The axes

In the root: the setting goes under `set shell`, the rest where `matrix` was.

```just
# The oldest just this file runs on: a value per system ([macos], [linux] on an assignment or an alias) came in 1.56
set minimum-version := "1.56.0"

# An axis is a setting that every recipe reads and any run can change:
#
#     just preset=tsan test engine             for this run
#     SQ_PRESET=tsan just test engine          the same from the environment, as a CI job's matrix sets it
#     just each preset=dev,tsan test engine    once per value
#
# It is exported under its SQ_ name, so that it holds when a recipe calls just again. A new axis (a compiler,
# a target system) is the same two lines, with a list named <axis>s if `just each <axis>` should know its values.

# The CMake preset the C++ recipes configure, build and test
preset := env("SQ_PRESET", "dev")
export SQ_PRESET := preset

# The Python versions the package is tested on, and the one a recipe runs on: the first, unless another is named
pythons := "3.12 3.13 3.14"
python := env("SQ_PYTHON", replace_regex(pythons, '\s.*', ''))
export SQ_PYTHON := python

# The sanitizer presets this system has, for test-sanitize: TypeSanitizer stays on macOS (#87)
[macos]
sanitizers := "dev,tsan,lsan,tysan"
[linux]
sanitizers := "dev,tsan,lsan"
```

Three recipe headers change, so that the parameter defaults to the axis. The
bodies keep `{{ preset }}`:

```just
build-engine preset=preset:
test-engine preset=preset: (build-engine preset)
test-engine-changed preset=preset *flags:
```

`preset=preset` reads oddly and is right: the parameter `preset` defaults to
the variable `preset`.

In `test-python-versions`, `{{ matrix }}` becomes `{{ pythons }}` for now.

In `just/tasks.just`, `checks` gets the same treatment, because `test` is
about to become a verb, and a verb calls just again (step 5):

```just
# How a task runs only when its inputs changed (the tasks' tests set it on a scratch repository); exported, so that it holds when a recipe calls just again
checks := env("SQ_CHECKS", "uv run --locked python -m validation._checks")
export SQ_CHECKS := checks
```

Why the export: a value given on the command line (`just preset=tsan ...`,
`just checks=... test`) is known only to that just. A recipe that calls just
again starts a new one, which reads the default again. The export carries the
value across.

In the repository: the tasks' tests give the helper with
`just --set checks ...`. That keeps working, through a verb too: on a scratch
repository built the way `tests/checks/test_tasks.py` builds one,
`just --set checks 'echo CHECKS' test` printed `CHECKS test`.

Check:

```sh
just -n build-engine                  # cd engine && cmake --preset dev
just -n preset=tsan build-engine      # ... --preset tsan
SQ_PRESET=lsan just -n build-engine   # ... --preset lsan
just -n build-engine release          # ... --preset release
```

#### Step 4. Rename, and keep the old names

Rename the recipes of section B7's table, except `test` (step 5),
`test-python-versions` (step 6), `ci-tools-*` and `verify-linux` (step 7).

Edits that go with the renames:

- A dependency cannot name an alias (just reports an unknown dependency), so
  three headers take the new names now. Shell lines that call just with an old
  name keep working through the alias until step 9.

  ```just
  check: check-python check-types check-markdown check-spelling check-docstring-args check-no-devdata
  check-lockfile: sync-build-tools
  upgrade-dependencies: sync-build-tools
  ```

- `test-leaks`: its five messages say `leaks-engine`; make them `test-leaks`.
  Its comment `(the lsan preset, just sanitize)` becomes `just test-sanitize`.

- `check-stubs`: `` `just stubs` `` in its comment and `Fix: just stubs` in its
  message become `just build-stubs`.

- `check-iwyu`: `as tidy-engine` in its comment becomes `as check-tidy`.

Create `just/compat.just` and import it last in the root
(`import 'just/compat.just'`). An attribute cannot share a line with `alias`.

```just
# The names these recipes had before the verbs. No list shows them and each still runs, for the hook, the
# workflows, the validation runners and old habits. Remove one when nothing calls it (grep its name in
# .githooks, .github, validation, tests and docs); the file can go when it is empty.

[private]
alias lint-python := check-python

[private]
alias lint-markdown := check-markdown

[private]
alias tidy-engine := check-tidy

[private]
alias iwyu-engine := check-iwyu

[private]
alias headers-alone := check-headers

[private]
alias fuzz := test-fuzz

[private]
alias sanitize := test-sanitize

[private]
alias leaks-engine := test-leaks

[private]
alias coverage-engine := test-coverage

[private]
alias audit-groups := test-audit

[private]
alias mutate-engine := test-mutate

[private]
alias stubs := build-stubs

[private]
alias api-snapshot := build-api-snapshot

[private]
alias benchmarks-due := bench-due

[private]
alias build-tools := sync-build-tools
```

Check: `just --summary | tr ' ' '\n' | sort | diff /tmp/jb/names -` shows the
renames and nothing else; `just -n lint-python` and `just -n fuzz` still work.

In the repository: rows 5, 6 and 7 of section B5's table. Row 5 cannot wait:
with the aliases in place, the scratch justfile of
`tests/checks/test_passed_tree.py` no longer loads until its stand-ins take
the new names.

#### Step 5. The verbs

Rename the recipe `test` to `test-changed` (it keeps its comment, its
`compiler-stamp` dependency and its body). Delete the recipes `fmt` and
`check`: their dependency lists become the usual targets below, in the same
order. Then, in the root:

```just
# Each runs the recipes named <verb>-<target> in the order given, one just for each: in a single just, a
# target that takes arguments (check-docstring-args *files, test-engine preset) would take the next target as one.

# Format the Python, the Markdown, then the C++ and CMake files, or only the targets named
# Format everything, or the targets named: just fmt python engine
[group('main')]
[no-exit-message]
fmt *targets="python markdown engine":
    @for target in {{ targets }}; do {{ just }} "fmt-$target"; done

# The checks that run on every commit: the check verb's usual targets
every_commit := "python types markdown spelling docstring-args no-devdata"

# Run every commit's checks, or the check-* recipes named: just check types spelling
[group('main')]
[no-exit-message]
check *targets=every_commit:
    @for target in {{ targets }}; do {{ just }} "check-$target"; done

# Run the tests that changed since a passed run (test-changed), or the test-* recipes named
# Run the tests that changed, or the test-* recipes named: just test engine sql
[group('main')]
[no-exit-message]
test *targets="changed":
    @for target in {{ targets }}; do {{ just }} "test-$target"; done

# Build the build-* recipes named: just build engine docs
[group('main')]
[no-exit-message]
build +targets:
    @for target in {{ targets }}; do {{ just }} "build-$target"; done

# Fetch the pinned downloads named, the fetch-* recipes: just fetch mathjax mull
[group('main')]
[no-exit-message]
fetch +targets:
    @for target in {{ targets }}; do {{ just }} "fetch-$target"; done
```

What each part is for:

- The loop, one just per target. Do not shorten it to a single
  `just fmt-a fmt-b`: a recipe with an optional or variadic parameter takes the
  next word as its argument. `check-docstring-args *files` took
  `check-no-devdata` as a file when this was tried, and `test-engine` would
  take `test-sql` as its preset.
- `[no-exit-message]`: the target has already printed its error; the verb adds
  no second one. The exit code is the target's.
- `*targets="..."` for a verb with usual targets, `+targets` for one that must
  be told (`just build` alone is an error that prints the usage).
- A mistyped target is reported by just itself:
  ``justfile does not contain recipe `check-nope` ``.

Check:

```sh
just -n fmt python          # the loop line, with fmt-$target
just check nope             # the error above, exit 1
just pre-commit             # as before
```

In the repository: row 8 of section B5's table. The tests' stand-in recipe
named `test` replaces the verb as it replaced the recipe, so `done` on a
scratch repository still logs `test` in its place.

#### Step 6. `each`, and the two loops it replaces

In the root:

```just
# `just each preset=dev,tsan test engine` runs `just test engine` with the preset axis set to dev, then to
# tsan; `just each python test-python` takes every value of the list named pythons. The value is exported as
# SQ_<AXIS>, which the axis reads, and also stands in for any {} among the recipe's words (just each
# preset=dev,tsan test-engine-changed {} --all). The first failure stops it; with -k or --keep-going first,
# every value runs and the first failure's code is the exit. It nests: just each python each preset=dev,tsan ...
# Run a recipe once per value of an axis: just each preset=dev,tsan test engine
[group('main')]
[no-exit-message]
[positional-arguments]
each +words:
    #!/usr/bin/env bash
    set -euo pipefail
    keep=false
    case "$1" in -k | --keep-going) keep=true; shift ;; esac
    if [ $# -lt 2 ]; then
        echo "each: an axis and a recipe are needed." >&2
        echo "Fix: just each [-k] <axis>[=<a>,<b>] <recipe> [arguments], such as just each preset=dev,tsan test engine" >&2
        exit 2
    fi
    axis="${1%%=*}"
    if [ "$axis" = "$1" ]; then
        # no values named: the list the justfile calls <axis>s
        values="$({{ just }} --evaluate "${axis}s")" || {
            echo "Fix: name the values (just each $axis=<a>,<b> ...), or give the justfile a list named ${axis}s" >&2
            exit 2
        }
    else
        values="${1#*=}"
    fi
    shift
    variable="SQ_$(printf '%s' "$axis" | tr 'a-z-' 'A-Z_')"
    first=0
    for value in ${values//,/ }; do
        case "$value" in
            *[!A-Za-z0-9._+:/@-]*)
                echo "each: '$value' is not a value an axis can take (letters, digits, . _ + : / @ -)." >&2
                exit 2
                ;;
        esac
        words=()
        for word in "$@"; do words+=("${word//\{\}/$value}"); done
        echo "each: $axis=$value: just ${words[*]}" >&2
        code=0
        env "$variable=$value" {{ just }} "${words[@]}" || code=$?
        if [ "$code" -ne 0 ]; then
            if [ "$keep" = false ]; then exit "$code"; fi
            if [ "$first" -eq 0 ]; then first=$code; fi
        fi
    done
    exit "$first"
```

It is the only new program in the file, and the only loop over values there
should ever be.

`test-python-versions` becomes a recipe for one Python. The loop's lines move
out of the loop unchanged, with `{{ python }}` for `$v`:

```just
# Run the package's tests on one Python of the matrix, the python axis (just python=3.13 test python), in an environment of its own, .venvs/py<version>; `just each python test-python` runs every Python in turn
[group('test')]
test-python:
    #!/usr/bin/env bash
    set -euo pipefail
    # UV_PYTHON too, for the uv a test starts: without it that uv takes
    # .python-version's 3.12 and remakes this environment mid-run.
    export UV_PROJECT_ENVIRONMENT=.venvs/py{{ python }} UV_PYTHON={{ python }}
    # Exactly the lock first: uv run leaves a package the lock no longer
    # has, such as an official duckdb over sqlearn's.
    uv sync --locked
    uv run --locked pytest -m "" --ignore=tests/githooks
```

`test-sanitize` loses its loop:

```just
# Build each sanitizer preset this system has and run every C++ group's tests and its canaries under it: dev (AddressSanitizer, UndefinedBehaviorSanitizer), tsan, lsan and, on macOS, tysan (the sanitizers list; validation/_ctest.py, --all); every preset runs, a failing one included, and the first failure's code is the exit
[group('test')]
test-sanitize:
    {{ just }} each --keep-going preset={{ sanitizers }} test-engine-changed {} --all
```

Add to `just/compat.just` (a recipe, since an alias cannot carry arguments):

```just
# The loop over the matrix is `each` now
[private]
test-python-versions: (each "python" "test-python")
```

Check, running nothing real:

```sh
just each preset=dev,tsan --dry-run build-engine   # the cmake lines, once per preset
just each python --evaluate python                 # 3.12, 3.13, 3.14
just -n test-sanitize                              # the each line, with this system's presets
```

In the repository: rows 9 and 10 of section B5's table.

#### Step 7. One name per system

`ci-tools-macos` and `ci-tools-linux` both become `ci-tools`. Only the
attribute and the name change:

```just
[group('release')]
[macos]
ci-tools:
    brew install llvm cmake ninja ccache include-what-you-use gitleaks

[group('release')]
[linux]
ci-tools:
    #!/usr/bin/env bash
    ...
```

`verify` gets `[macos]`. `verify-linux` becomes the `[linux]` `verify`; its
loop over presets is `test-sanitize` now, which takes its presets from the
`sanitizers` list of step 3:

```just
# Run the release tier on Linux: the C++ tests under each compiler and sanitizer, then every Python test
[group('main')]
[linux]
verify: compiler-stamp check-lockfile
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    run {{ just }} test-engine release
    run {{ just }} test-sanitize
    run uv run --locked pytest -m ""
    exit "$first"
```

Keep `verify-linux`'s long comment as the line above the short one.

Add to `just/compat.just`:

```just
# One name on every system now: ci-tools and verify each have a recipe per system
[macos, private]
alias ci-tools-macos := ci-tools

[linux, private]
alias ci-tools-linux := ci-tools

[linux, private]
alias verify-linux := verify
```

Check: `just --show verify` and `just --show ci-tools` print this system's
recipe. The other system's does not exist here; see section B12.

In the repository: rows 11 and 12 of section B5's table. Row 11 is the one
change of this guide that a test meets on Linux and not on the Mac: there
`just verify` becomes the Linux tier, which calls `test-engine release`,
`test-sanitize` and pytest, and remembers no tree.

#### Step 8. The tasks

In `just/tasks.just`, one list that `done`, `full` and the release tier share:

```just
# The tasks, in the order `just done` runs them. Each is a recipe below of the same name, but test: that is the verb, whose usual target is the task (test-changed, in test.just)
tasks := "format lint links docstrings types tidy test sql validate docs"
```

`full` takes any number of tasks, and all of them when none is named:

```just
# Run tasks all through, whatever their records say, and record each pass (validation/_checks.py): every task unless some are named (just full lint types), stopping at the first that fails; `validate` runs every runner (validate-all), its records being its own. Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is checked
[group('tasks')]
full *names=tasks: compiler-stamp
    #!/usr/bin/env bash
    set -euo pipefail
    for task in {{ names }}; do
        if [ "$task" = validate ]; then
            {{ just }} validate-all
        else
            {{ checks }} "$task" --all
        fi
    done
```

The task recipes themselves (`format`, `lint`, `links`, `docstrings`, `types`,
`tidy`, `sql`, `docs`, `validate`) stay as they are: each is already one line
on `{{ checks }}`.

Check: `just -n full lint` and `just -n full` show the loop over one task and
over ten.

In the repository: `validation/_sweep.py` runs `just full <task>` with one
task, which still works. Row 13 of section B5's table comes with step 9.

#### Step 9. The tiers

`done` and the macOS `verify` keep their bodies, with the edits of step 2 and,
in `done`, the list:

```sh
for check in check-no-devdata {{ tasks }}; do
```

The rest become lists of dependencies, in the order the shell lines ran them:

```just
# Run what the pre-commit hook runs
[group('main')]
pre-commit: check check-lockfile check-secrets

# The release tier's checks: ... (the present comment)
[group('verify')]
verify-checks: compiler-stamp check-lockfile _verify-checks

# verify-checks after the lockfile check, which verify makes before it reads the tree. test-audit comes after validate-all (full validate): the groups' claims, by coverage
[private]
_verify-checks: check-no-devdata full test-audit check-licences test-all (each "python" "test-python")

# The release tier's C++ tools: ... (the present comment)
[group('verify')]
verify-engine: test-sanitize test-leaks (test-fuzz "60") test-coverage

# The release tier's mutation testing (the release workflow's macos-mutate job)
[group('verify')]
verify-mutate: test-mutate
```

This is the "from the smallest piece to everything in one go" ladder, readable
in five lines: targets, then verbs, then `pre-commit`, `done`, `verify-*`,
`verify`.

Check: `just -n verify-engine 2>&1 | head` shows the `each` line of
`test-sanitize` first, then the release build of `test-leaks`; `just done`
behaves as before.

In the repository: row 13 of section B5's table. On a scratch repository
built the way `tests/checks/test_passed_tree.py` builds one, with stand-ins by
the new names, the tiers logged these calls:

| Run | Logged, in order |
| --- | --- |
| `just verify-checks` | `check-lockfile`, `check-no-devdata`, `full-<task>` for the ten tasks, `test-audit`, `check-licences`, `test-all`, `test-python` three times |
| `just verify-engine` | `test-sanitize`, `test-leaks`, `fuzz-60`, `test-coverage` |
| `just verify-mutate` | `test-mutate` |
| `just done` | `check-lockfile`, `check-no-devdata`, then the ten tasks; the tree was remembered |
| `just done` again | `check-lockfile` alone: "already passed" |

#### Step 10. The menu

Replace `default`:

```just
# List the everyday recipes, then every verb's targets, read from the recipes' names; `just --list` shows every recipe
default:
    @{{ just }} --list --unsorted --group main --list-heading $'Everyday recipes (every recipe: just --list)\n'
    @printf '\nTargets, as in `just test engine sql`:\n'
    @for verb in fmt check test build fetch; do printf '    %-7s%s\n' "$verb" "$({{ just }} --summary | tr ' ' '\n' | sed -n "s/^$verb-//p" | tr '\n' ' ')"; done
```

The targets are read from the recipes' names, so the menu cannot go stale.

Then three small things make it read well:

- Move `setup` into the root, before the verbs. With `--unsorted`, the root's
  recipes list before imported ones, and `setup` should be first.
- Give the menu's recipes the group `main`: `setup`, the five verbs, `each`,
  `pre-commit`, `done`, `verify`.
- Give `setup`, `done` and `verify` a short last comment line; the present
  long comment stays as the line above it:

```just
# Point git at .githooks, check the toolchain (... the present comment ...); exits 1 when a tool is missing
# Make a fresh checkout ready: hooks, toolchain check, submodules, environment
[group('main')]
setup:
```

```text
done           # Run every check on what changed since it passed, unless this tree already passed here
verify (macOS) # Run the release tier on this Mac: every check in full, then the C++ tools and mutation testing
```

Open the root with the shape of a command, so that the file explains itself:

```just
# sqlearn's recipes. Every one is run in the same shape:
#
#     just <verb> [target ...]             one kind of work on the targets named: just fmt python, just test engine sql
#     just <verb>                          on the verb's usual targets: just fmt, just check, just test
#     just <tier>                          a fixed set of them: just pre-commit, just done, just verify
#     just <axis>=<value> <recipe>         a recipe on another value of an axis: just preset=tsan test engine
#     just each <axis>=<a>,<b> <recipe>    once per value: just each preset=dev,tsan test engine
#
# A verb's target is the recipe named <verb>-<target> (fmt-python, test-engine), in just/*.just: adding such a
# recipe adds the target. Each also runs by its own name, which is how it takes arguments (just test-engine
# release, just test-sql --all). `just` alone lists the verbs, the tiers and every verb's targets.
```

Regroup the rest so that `just --list` reads by family:

| Group | Recipes |
| --- | --- |
| `fmt`, `check`, `test`, `build`, `fetch` | the recipes with that prefix (`check-wheel` moves to `check`, `fetch-mull` to `fetch`, `build-docs` and `build-site` to `build`) |
| `tasks` | the task recipes, `validate-all`, `full` |
| `done` | `affected`, `sweep`, `sweep-stale`, `checkable-tree`, `place`, `remember-tree` |
| `verify` | `verify-checks`, `verify-engine`, `verify-mutate` |
| `bench` | `bench`, `bench-engine`, `bench-due`, `bench-queue`, `profile` |
| `setup`, `maintain`, `release` | as now |

Check: `just` prints this (targets shortened here):

```text
Everyday recipes (every recipe: just --list)
    [main]
    setup                                 # Make a fresh checkout ready: hooks, toolchain check, submodules, environment
    fmt *targets="python markdown engine" # Format everything, or the targets named: just fmt python engine
    check *targets=every_commit           # Run every commit's checks, or the check-* recipes named: just check types spelling
    test *targets="changed"               # Run the tests that changed, or the test-* recipes named: just test engine sql
    build +targets                        # Build the build-* recipes named: just build engine docs
    fetch +targets                        # Fetch the pinned downloads named, the fetch-* recipes: just fetch mathjax mull
    each +words                           # Run a recipe once per value of an axis: just each preset=dev,tsan test engine
    pre-commit                            # Run what the pre-commit hook runs
    done                                  # Run every check on what changed since it passed, unless this tree already passed here
    verify                                # Run the release tier on this Mac: every check in full, then the C++ tools and mutation testing

Targets, as in `just test engine sql`:
    fmt    engine markdown python
    check  docstring-args docstrings headers iwyu licences lockfile markdown no-devdata python ...
    test   all audit changed coverage engine engine-changed fuzz hooks leaks mutate python sanitize sql
    build  api-snapshot docs engine package site stubs
    fetch  inventories mathjax mull
```

A recipe that needs an argument is listed among the targets too (`wheel`,
`platform`, `release-tag` under `check`). Asked for through the verb it stops
with just's own message, ``recipe `check-wheel` got 0 positional arguments but
takes 1``, and its usage; run it by its own name.

#### Step 11. One fix found on the way

`check-release-tag` has two comment lines, and `just --list` shows the second,
the note about `$1`, as its description. Swap them, so the description is the
line nearest the recipe:

```just
# The tag is the script's argument ($1), never pasted into its text: a tag is the workflow's input.
# Refuse a tag that is not a release: a release is a major or minor version tag, vX.Y.0, and a patch runs no release tier (spec §3.4)
[group('release')]
[positional-arguments]
check-release-tag tag:
```

#### Step 12. The callers, then the old names

What had to change with a step is in section B5's table and is done by now.
What is left is every place that still says an old name and works only
through `just/compat.just`. Find them:

```sh
old='lint-python|lint-markdown|tidy-engine|iwyu-engine|headers-alone|leaks-engine|coverage-engine'
old="$old|audit-groups|mutate-engine|test-python-versions|api-snapshot|benchmarks-due|build-tools"
old="$old|ci-tools-macos|ci-tools-linux|verify-linux"
git grep -nwE "$old" -- . ':!just/compat.just'
git grep -nwE 'just (fuzz|sanitize|stubs)' -- . ':!just/compat.just'
```

On the working tree of 2026-11-29, before any step, the two found 210 lines
outside the justfile:

| Where | Lines | What they are |
| --- | --- | --- |
| `docs/plans`, `docs/questions` | 80 | plans and questions, archived ones among them |
| `docs/architecture`, `docs/specs` | 47 | the present docs, `testing.md` and `setup.md` among them |
| `tests/` | 27 | the pins of section B5, docstrings, and the words of a skip or a "Fix:" |
| `validation/` | 19 | the `tidy` task's three steps, and messages |
| `engine/`, `pyproject.toml`, `.clangd` | 19 | comments |
| `HANDOFF.md`, `CLAUDE.md` | 10 | prose |
| `.github/` | 6 | the workflow and the setup action |
| `old_python/` | 2 | the old package's tests |

Change one kind at a time:

1. The commands: the `tidy` task's steps in `validation/_checks.py` with
   their test, the workflow, the setup action.
2. The messages (`Fix: just ...`) and the comments.
3. The present docs. An archived plan or question is history: whether its
   names are rewritten is the repository's rule to say, not this guide's.

No test passed a `matrix=...` override on that day; if one appears, the
variable is `pythons`.

When a name no longer appears outside history, delete its line in
`just/compat.just`. Delete the file and its import when it is empty.

### B9. What changes in behaviour

Everything else runs the same commands in the same order with the same exit
codes. The complete list of what does not:

1. `test-sanitize` on Linux runs dev, tsan and lsan. `sanitize` ran tysan
   there too, which the Linux tier already left out.
2. `just verify` on Linux is the Linux tier. It was the Mac's, whose leak check
   needs macOS's `leaks`.
3. The release tier writes the compiler stamp once, not again before each of
   the ten tasks. The stamp only rewrites the file when the compiler changed,
   so the result is the same.
4. `each` prints one line per value on standard error.
5. `SQ_PRESET`, `SQ_PYTHON` and `SQ_CHECKS` are in every recipe's environment,
   and `checks` reads `SQ_CHECKS`.
6. A verb runs each target in its own just. A variable given on the command
   line reaches the targets only if it is one of the three exported ones; run
   a target by its own name for any other (`just llvm_root=... fmt-engine`).
   And if two targets of one verb ever share a dependency, it will run once
   for each. None do today.
7. The messages of `test-leaks` and `check-stubs` name the new recipes.
8. `full` takes no task, meaning all, or several.
9. `just --list` is grouped differently, and `just` alone prints the menu.

### B10. Growing the matrix

This is the part that keeps the file from reaching hundreds of recipes.

| What is new | What you add |
| --- | --- |
| A thing to format, check, test or build (say, Rust) | recipes `fmt-rust`, `check-rust`, `test-rust`; a word in a verb's usual targets if it belongs there |
| A build flavour | a CMake preset; nothing in the justfile |
| A Python version | a word in `pythons` |
| A compiler | a word in `compilers`, below |
| A system whose commands are the same | nothing |
| A system whose commands differ | a variant of the recipes that differ, and its own value in the per-system lists |
| A version of a system | a row in the CI matrix, or a container image: it is where a recipe runs, not what it does |
| A new kind of work | a verb: one recipe in the root, and its targets |

A value per system needs a line for every system the file is used on (one
`[unix]` line can cover several). A recipe that reads a variable with no line
for this system stops the whole justfile from loading here, whichever recipe
was asked for.

A new axis is the same lines as `python`. A compiler, with the list each
system has:

```just
# The C++ compilers this system has, and the one a recipe builds with: the first, unless another is named
[macos]
compilers := "apple-clang llvm"
[linux]
compilers := "gcc-14 llvm"
compiler := env("SQ_COMPILER", replace_regex(compilers, '\s.*', ''))
export SQ_COMPILER := compiler
```

That alone gives `just compiler=llvm test engine`,
`just each compiler test engine`, and the whole matrix as
`just each compiler each preset=dev,release test engine`. Where the value is
used is the build's business, and there are two ways: a preset per compiler,
picked by name in `build-engine`, or one toolchain file per compiler, picked by
`{{ compiler }}`. Either way the build directory needs the compiler in its
name, or two compilers overwrite each other's objects. Today the presets carry
the compiler (release is Apple clang on the Mac and GCC on Linux, by the
recipes' own comments), so this axis is for the day one preset must build with
two.

A version of a system is not something a recipe can choose from inside: the
recipe runs where it is started. Two ways to start it elsewhere, both leaving
the recipes alone.

In CI, the matrix sets the axes and every cell runs the same line. A fragment
of a job (sections A9 and A10 hold whole workflows):

```yaml
strategy:
  fail-fast: false
  matrix:
    include:
      - { os: xcode-27,     preset: release }
      - { os: ubuntu-24.04, preset: release }
      - { os: ubuntu-24.04, preset: tsan }
runs-on: ${{ matrix.os }}
env:
  SQ_PRESET: ${{ matrix.preset }}
steps:
  - run: just ci-tools
  - run: just test engine
```

DuckDB's version would be one more axis of the same kind (`duckdb`,
`SQ_DUCKDB`): section A12 says what the build needs first.

Locally, for Linux versions, a recipe that runs just in a container:

```just
# Run a recipe in a container image: just in ubuntu:24.04 test engine
[positional-arguments]
in image +words:
    #!/usr/bin/env bash
    set -euo pipefail
    image=$1; shift
    docker run --rm -v "$PWD:/src" -w /src -e SQ_PRESET -e SQ_PYTHON "$image" just "$@"
```

With `each` it covers versions:
`just each image=ubuntu:22.04,ubuntu:24.04 in {} test engine`. Treat this one
as a sketch. It was run against a stand-in for docker, not Docker itself; the
image must already hold just and the toolchain (what `ci-tools` installs); and
the build directory must have the system in its name before a container shares
the checkout with the host.

### B11. What was tested, and what was not

Tested, with just 1.59.0 on Linux and bash 5.2, on a copy of the justfile
away from the repository:

- The whole restructured tree was built from the justfile of 2026-11-29 (997
  lines, `check-platform` among them) and parses; all 88 recipes are accounted
  for.
- 88 runs were compared, old spelling against new, with every external tool
  (uv, cmake, ctest, git's submodule calls, gitleaks, brew, curl and the rest)
  replaced by a stand-in that logs its command line. 86 gave the same commands
  in the same order with the same exit code. The other two are `verify-checks`
  and the macOS `verify`, which differ only by change 3 of section B9. (Two
  pipelines log their two halves in either order from run to run:
  `curl ... | sudo gpg` in `ci-tools` on Linux, and ctest's listing piped to uv
  in `test-leaks`. The commands are the same.)
- The runs covered every verb, every task, `full`, `done` (twice, the second
  finding the tree remembered), the tiers, `each` stopping and keeping going,
  failures passing through a verb, and every old name.
- The macOS recipes were run by swapping the `[macos]` and `[linux]`
  attributes in a copy.
- The tests' way of running the real recipes was tried by hand: a scratch
  repository whose justfile holds stand-in recipes and imports the real one.
  With `just/` copied beside it, the restructured tree loads there;
  `--set checks` reaches a task through a verb (step 3); the tiers call the
  stand-ins in the order of step 9's table; and the stand-ins of
  `tests/checks/test_passed_tree.py` under their present names do not load
  (row 5 of section B5).

Not tested:

- The repository's own tests. They were read (section B5), not run. Nothing
  here was run in the repository, and nothing in it was changed.
- The real tools.
- macOS itself, and its own bash 3.2. `each` uses nothing newer than bash 3.1
  on purpose, but it has only run on 5.2. Run step 6's checks on the Mac.
- `in`, beyond the stand-in.

To repeat the comparison in the repository, before and after:

```sh
mkdir -p /tmp/stubs
for tool in uv cmake ctest gitleaks; do
    printf '#!/bin/sh\necho "%s $*" >> "$TRACE"\n' "$tool" > "/tmp/stubs/$tool"
    chmod +x "/tmp/stubs/$tool"
done
git worktree add /tmp/before main      # the branch you started from
(cd /tmp/before && TRACE=/tmp/before.log PATH="/tmp/stubs:$PATH" just check)
TRACE=/tmp/after.log PATH="/tmp/stubs:$PATH" just check
diff /tmp/before.log /tmp/after.log && echo same
```

### B12. Pitfalls

All of these were met while testing.

- Several targets in one just. `just a b` gives `b` to `a` as an argument when
  `a` has an optional or variadic parameter. This is why a verb loops, and why
  `just test-engine test-sql` on the command line is wrong while
  `just test engine sql` is right.
- An override does not cross a nested just. `just preset=tsan x` is known to
  that just alone. Only the exported variables carry.
- An alias cannot be a dependency. On a command line it works.
- An attribute cannot share a line with `alias`.
- Only the last comment line above a recipe is its `--list` text.
- A `[macos]` recipe does not exist on Linux, and the other way round:
  `--list`, `--show` and `--summary` know only this system's. Asking for a
  recipe with no variant here says the justfile does not contain it.
- A `[macos]` variable does not exist on Linux either, and that is worse: a
  recipe that reads it stops the whole file from loading (section B10).
- Recipe options. just can declare `--flags` for a recipe (`[arg(..., long)]`,
  1.46), but a recipe that declares one then refuses every flag it does not
  know, unless it comes after `--`. `each` must pass words like `--all`
  through, so it reads `-k` itself and declares nothing.
- `just -n <verb>` shows the verb's loop, not what the targets would run. Dry
  run a target by its own name.
- `mod`: see section B4.

### B13. Later, if wanted

- The long shell recipes (`test-fuzz`, `test-leaks`, `probe-cxx26`,
  `fetch-mathjax`, `doctor`) are programs kept in a justfile. Moved into script
  files beside the runners that `validation/` already has, each recipe becomes
  one line and the program can be linted and tested. This is the largest
  simplification left, and it is independent of everything above.
- `[script]` (stable since 1.44), with `script-interpreter` set to bash and
  its three flags, would drop the two opening lines of every shebang recipe.
  It was left out to keep every body unchanged.
- The ten task recipes could become one `changed *names` in the image of
  `full`. They were left alone: each is one line already, each carries its own
  description, and other code calls them by name.
- just 1.53 has lists behind `set unstable` and `set lists`, with a dependency
  that runs once per element. When that is stable it can replace `each` for
  loops written inside the file. Not before: the manual says it will change.

### B14. Old command, new command

| Before | After |
| --- | --- |
| `just fmt-python fmt-engine` | `just fmt python engine` |
| `just lint-python check-types` | `just check python types` |
| `just tidy-engine iwyu-engine headers-alone` | `just check tidy iwyu headers` |
| `just test-engine`, then `just test-sql` | `just test engine sql` |
| `just test-engine tsan` | the same, or `just preset=tsan test engine` |
| `just sanitize` | `just test sanitize` |
| `just fuzz 120` | `just test-fuzz 120` |
| `just leaks-engine coverage-engine` | `just test leaks coverage` |
| `just test-python-versions` | `just each python test-python` |
| one Python only (not possible before) | `just python=3.13 test python` |
| `just build-package`, `just stubs` | `just build package stubs` |
| `just fetch-mathjax fetch-mull` | `just fetch mathjax mull` |
| `just full lint`, then `just full types` | `just full lint types` |
| every task in full (a loop in `_verify-checks`) | `just full` |
| `just ci-tools-macos` / `just ci-tools-linux` | `just ci-tools` |
| `just verify` / `just verify-linux` | `just verify` |
| `just lint`, `just types`, `just done`, `just bench <name>` | unchanged |

## References

Read on 2026-11-29. Each is the page a claim above came from; read it again
before relying on the claim.

just:

- The manual: <https://just.systems/man/en/>
- The readme and changelog of just 1.59.0, which the version numbers in Part B
  come from: <https://github.com/casey/just>

GitHub Actions:

- Reusable workflows, their limits and what a called workflow inherits:
  <https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations>
- Ten nested levels and fifty calls a run, since November 2025:
  <https://github.blog/changelog/2025-11-06-new-releases-for-github-actions-november-2025>
- The cache's keys, its branch rule and its removal after seven days:
  <https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching.md>
- The cache above 10 GB a repository, paid, since November 2025:
  <https://github.blog/changelog/2025-11-20-github-actions-cache-size-can-now-exceed-10-gb-per-repository/>
- Saving a cache when the job failed, with `actions/cache/restore` and
  `actions/cache/save`:
  <https://github.com/actions/cache/tree/main/save#always-save-cache>
- What Dependabot updates (git submodules, GitHub Actions, uv among them):
  <https://docs.github.com/en/enterprise-cloud@latest/code-security/dependabot/ecosystems-supported-by-dependabot/supported-ecosystems-and-repositories>
- actionlint, which checked the sketches: <https://github.com/rhysd/actionlint>

Wheels and tools:

- cibuildwheel on Linux: the project copied into the container, the runner's
  disk at `/host`, `dnf` on `manylinux_2_28`:
  <https://cibuildwheel.pypa.io/en/stable/platforms/>
- cibuildwheel's options (`before-all`, `environment`):
  <https://cibuildwheel.pypa.io/en/latest/options/>
- One abi3 wheel built once and tested on every later Python:
  <https://cibuildwheel.pypa.io/en/stable/faq/>
- mise's registry of tools: <https://mise.jdx.dev/registry.html>
- mise with C++ and CMake (it installs CMake, not a compiler):
  <https://mise.jdx.dev/mise-cookbook/cpp.html>

Task, Mage, Dagger, Earthly and pixi were read on their own sites the same
day; those addresses were not kept.
