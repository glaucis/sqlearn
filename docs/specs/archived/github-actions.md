---
type: spec
tags: [github-actions, ci, workflows, caching, ccache, build, justfile, wheels]
summary: "Archived spec redesigning GitHub Actions into small composable pieces (steps, jobs, assemblies) named after justfile commands, with push-time checks, a two-layer ccache strategy for DuckDB and sqlearn, and a Linux wheel cache plan."
related: [docs/architecture/stores.md, docs/architecture/setup.md, tests/checks/test_workflows.py, engine/duckdb-python/cmake/duckdb_loader.cmake, engine/extension/src/sqlearn_extension.cpp]
mdindex: [type=d4f02e, tags=2729fa, summary=ec84d7, related=bd47ed, qmd=5a9fdb]
qmd: {metadata: {type: spec, tags: [github-actions, ci, workflows, caching, ccache, build, justfile, wheels], archived: true}}
---
# GitHub Actions: small pieces, named as the commands they run

Status: built, and merged into `main` on 2026-11-30 (Windows is left for #89);
what it came to is in `docs/architecture/stores.md`. Where the plan decided
otherwise, its "Decided here" says so. Archived on 2026-12-01.
[Issue #92](https://github.com/glaucis/sqlearn/issues/92). It is the second of
two specs: `docs/specs/justfile.md` is the first, and the two are reconciled
before anything is built (that spec's §2). Each point is marked **agreed**
(Tomas said yes, with the date), **proposed** (the agent's, not yet answered) or
**open**.

It draws on `docs/questions/sqlearn-complete-setup.md` (its sections A8 to
A10) and on what #90 measured,
`docs/questions/caches-what-works-and-what-fails.md`.

## 1. Why

Today GitHub Actions is one workflow of eleven jobs, `release-tier.yml`,
started by hand with one job's name or `all`, and `site.yml`, which builds and
publishes the docs on a push to `main`. Each job prepares a runner and calls
one recipe of the justfile.

Three things the justfile's grammar promises exist only through the actions,
and today's workflow can do none of them:

- a place other than `local`: `just test linux x64 python`;
- `just verify everywhere`;
- `fast` on a runner, which needs the runner to remember what passed.

Tomas, 2026-11-30: "i want to redesign actions also"; "my proposal for actions
is similar like justfile"; "all actions are smaller pieces, where they like
puzzle pieces makes one big image". And in the brief, earlier: "modular, no big
actions, all separate and individual, and when needed I can run all in one go".

## 2. What GitHub does today

By kind of work, not by platform.

The work itself:

| # | What | In detail |
| --- | --- | --- |
| 1 | Check | every check in full; on the macOS runner alone |
| 2 | Compile | sqlearn's C++ alone; and the Python module, DuckDB compiled with sqlearn's C++ |
| 3 | Test | the C++ tests, the Python tests (three Pythons on macOS, one elsewhere), the SQL tests |
| 4 | Test with the slow tools | sanitizers, the leak check, fuzzing, the coverage gate, mutation testing; mostly macOS |
| 5 | Validate | the validation runners; none exist today |
| 6 | Security scan | CodeQL reads the C++ and reports to GitHub |
| 7 | Build the wheels | one for each system and processor, each checked |
| 8 | Build the docs | the site, its examples run as tests, its links checked |

Publishing:

| # | What | In detail |
| --- | --- | --- |
| 9 | Publish the site | to GitHub Pages; the one thing that runs by itself, on a push to `main` |
| 10 | Make a release | checks the tag and the wheels, then attaches the wheels and their linker maps; only with a tag |

Around the work:

| # | What | In detail |
| --- | --- | --- |
| 11 | Prepare the runner | uv, just, the C++ tools, the check that the machine is the one asked for, DuckDB's source |
| 12 | Restore and save the build cache | ccache's folder and the build folders |
| 13 | Keep files | the wheels for the release job; crash dumps when a Windows job fails; 7 days |
| 14 | Report | the skipped tests and ccache's numbers, in the run's summary |
| 15 | Clean the caches | at a run's end; fails above 8 GB |

Rows 1 to 5, 7 and 8 are the justfile's tasks in another place. Rows 6, 9, 10
and 11 to 15 are GitHub's alone.

Measured by #90 (2026-11-29): a whole run is 23 to 26 minutes warm and about
65 cold; the macOS checks job is the longest either way; the Linux job is 6 to
7 minutes warm and 22 cold. Runner speed varies about twofold from run to run.

## 3. The pieces

**Agreed** (Tomas, 2026-11-30): the actions are small pieces that assemble,
like the justfile.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
three kinds.

| Kind | What it is | Examples |
| --- | --- | --- |
| Step | a small shared action a job uses | prepare the runner; restore the cache; save the cache; fetch DuckDB's source |
| Job | one piece of work in one place; its name is the command it runs | `linux-x64_build_module`, `macos-arm64_test_python` |
| Assembly | a list of jobs, with no logic of its own | `linux-x64`, `verify`, `release` |

Each job starts alone. An assembly names the pieces it wants. The same shape
as the justfile: types, tasks, `verify` on top.

### 3.1 The names

**Agreed** in substance (Tomas's form, 2026-11-30:
`<platform>_<what>_<detail>`, as `linux-x64_compile_engine`; the agent's
change, to which he said "we can do as you suggest": the justfile's own
words).

```text
<system>-<processor>_<task>_<type>
```

| Job | Runs on that runner |
| --- | --- |
| `linux-x64_build_engine` | `just build local engine` |
| `linux-x64_build_module` | `just build local module` |
| `linux-x64_test_python` | `just test local python` |
| `linux-x64_build` | every build of that place |
| `linux-x64` | everything of that place |

`build`, not `compile`: one thing has one name everywhere. So a job's name is
the command it runs, and `just test linux x64 python`, typed on the Mac,
starts the job `linux-x64_test_python` with nothing to translate.

The places:

| Place | GitHub's runner today |
| --- | --- |
| `macos-arm64` | `xcode-27` |
| `linux-x64` | `ubuntu-24.04` |
| `linux-arm64` | `ubuntu-24.04-arm` |
| `windows-x64` | `windows-2025` |
| `windows-arm64` | `windows-11-arm` |

### 3.2 A piece is not a machine

**Agreed** in substance (Tomas, 2026-11-30, "fine", to steps on one machine
and places side by side, §3.4).

Every job starts on an empty machine. Two jobs share nothing but what goes
through the cache or is kept as a file. So each job pays, before any work: a
minute or two to start and install the tools, about a minute to restore a
build cache of 400 MB or more, and whatever it must build that the cache does
not hold. Ten small tests as ten jobs would pay that ten times, and each test
job would first need the module another job built.

So the two are kept apart:

- A **piece** is something that can be named and run alone
  (`linux-x64_test_python`).
- An **assembly** may run several pieces on one machine, one after another,
  when they need the same build: `linux-x64` builds the module once, then runs
  the Python, C++ and SQL tests on that runner.
- A piece that is long and needs no one else's build gets a machine of its
  own and runs beside the others: mutation testing, fuzzing, the wheels.

Which pieces share a machine is decided from the minutes #90 measured, not
guessed (§9, point 1).

### 3.3 Many names, few files

**Agreed** (Tomas, 2026-11-30, who feared "hundreds of actions").

Five places, eight tasks and their types give many names. A name is not a
file: one workflow takes the place, the task and the types as its inputs, as
one recipe of the justfile takes words, and GitHub shows each run under the
name those inputs make.

```text
.github/workflows/
  run.yml         one piece in one place: takes the place, task, types, depth, options
  verify.yml      every place: calls run.yml once for each
  release.yml     verify, then the wheels, then the release
  site.yml        the docs site
  scan.yml        the security scan
  clean.yml       the caches' cleaning
.github/actions/
  prepare/        the tools, the machine's check, DuckDB's source
  cache-restore/
  cache-save/
```

About six workflows and three or four step actions. The files' names are the
agent's proposal.

### 3.4 A chain with branches

**Agreed** (Tomas, 2026-11-30: "a chained reaction, one follows another").

A job can wait for another and start only when it passed. What needs
another's result follows it; what is independent runs beside it, so a run
lasts as long as its slowest branch and not the sum of all.

```text
            ┌─ macos-arm64:    build → test → the slow tools ─┐
            ├─ linux-x64:      build → test ──────────────────┤
start ──────┼─ linux-arm64:    build → test ──────────────────┼──→ wheels → release
            ├─ windows-x64:    build → test ──────────────────┤
            └─ windows-arm64:  build → test ──────────────────┘
```

- In one place, what needs another's result is a step on the same machine,
  one after another (§3.2).
- The places, and long work that needs no one else's build, are jobs side by
  side.
- What needs everything waits at the end: the release.

### 3.5 What a failure stops

**Agreed** (Tomas, 2026-11-30: "i agree to finish all tests, so we know all
that fails, but next step?"; then "fine").

| Where | A failure means |
| --- | --- |
| among the types of one stage (the tests) | the others still run, so one run names everything broken; then the stage has failed |
| after a failed stage | everything that follows is skipped: no wheel is built from code whose tests fail |
| a failed build | stops at once: nothing can be tested without it |
| one place failing | the other places run to their end, to show whether the fault is that place's alone; the release, which needs all, does not happen |

### 3.6 One place alone

**Agreed** (Tomas, 2026-11-30).

Each place runs by itself, and each piece of a place by itself, so that a
fault in one is worked on without running the rest:

> all is fine, but windows is failing... we fix, check windows, fails? ok,
> fix and debug again... windows passed? awesome! now we can run all
> platforms.

```text
just test windows x64 engine      one piece of one place, while fixing it
just verify windows               that system whole, when the piece passes
just verify everywhere            every place, at the end
```

What a place needs of its own (its compiler, its tools, its settings) is in
the `prepare` step, said once for each place, so a run of one place installs
and configures only that place's.

## 4. How a command here starts work there

**Proposed.**

`just test linux x64 python`, typed on the Mac:

1. refuses when the work is not pushed, since a runner runs what is pushed
   (the justfile spec, §5.7);
2. starts one workflow with the words as its inputs: the place, the task, the
   types, the depth and the options;
3. prints the run's address and waits for it;
4. ends with the same closing table as a local command, read from the run.

The workflow it starts is one entry that takes those inputs and runs the
matching job. It needs `gh`, logged in, on the Mac.

`just verify everywhere` starts the assembly `verify`: every place, side by
side.

## 5. What runs on GitHub, and when

### 5.1 What starts by itself

**Agreed** (Tomas, 2026-11-30).

| What | Starts | Tomas's words |
| --- | --- | --- |
| the checks, on the files of the commit | on every commit | "lint, format and etc... better double checked... would be good to run just on committed files" |
| the docs site | on a push to `main`, as today | "documents - agree" |
| every build | by hand alone, for now | "building on every commit or push is nonsense"; "we can make it auto later" |
| `verify` | by hand alone | "same is for verify" |

The build and `verify` workflows exist and are complete, and nothing starts
them but a person: each has the by-hand trigger alone (`workflow_dispatch`).
Making one start by itself later is one line added to its trigger, with
nothing else changed.

So the rule of the Phase 1 spec, that nothing but the site runs by itself
before `1.0.0`, holds for builds and `verify`, and a test goes on holding
those workflows to the by-hand trigger.

### 5.2 The checks on each push

**Agreed** (Tomas, 2026-11-30: "i want code to be superb and ultimate";
"agreed" to the list below).

On this machine the commit hook already runs the checks on the files going
into a commit (`just pre-commit`): the first check. The second, Tomas's
"double check", is a small workflow on a push, over the files the push
changed. It runs only what needs no build, so it takes a couple of minutes
and no build cache.

| Runs on each push | What it catches | Today |
| --- | --- | --- |
| `format`, `lint`, `spelling`, `links`, `lockfile`, `secrets`, `devdata` | as the justfile spec's §6.2 says | each exists |
| `docstrings` | a missing or wrong docstring, or one that does not match its function | exists; that it runs with no build is to confirm on a runner |
| `commits` | a commit message that breaks the project's form | in the commit hook alone |
| `attribution` | a `Co-Authored-By` or "Generated with" line, which the project's rules forbid | nothing checks it |
| `workflows` | a mistake or a security weakness in a workflow file, before the workflow runs (actionlint, zizmor) | nothing checks it; missed all through #90 |
| `leftovers` | a `[DEBUG-...]` log line left in after a debugging session | nothing checks it |
| `files` | merge-conflict markers, very large files, `.DS_Store`, stray whitespace | in part |

The last five are new types of `check` in the justfile (its §6.2), so that
each is a command here too and the job's name is the command it runs. Their
names are the agent's.

| Does not run on a push | Why |
| --- | --- |
| `typing` | must resolve imports of the built module; possibly with the dependencies alone, to try |
| `analysis`, `includes`, `headers`, `stubs` | need a C++ build or the built engine |
| the docs' build and its examples, every test | import the module |

Those run here, by `just verify local`, and on GitHub when `verify` is
started by hand. The push checks keep the code tidy and catch slips; what
shows the code correct is the deep layer, which needs builds: the push checks
are a floor, and `verify` is the proof.

Once a week, by itself (**agreed**): `vulnerabilities`, which looks up every
locked dependency in the public lists. It needs no build, and what it finds
changes with the outside world, not with a commit. The tool is uv's own,
`uv audit` (§6.7): nothing new to install.

Later: a lint of shell scripts, once the long recipe bodies are script files
(the justfile spec's §8). Not taken, and noted for the day it is wanted:
sqlearn's own C++ without DuckDB builds in under two minutes on a runner and
its tests take two or three more, a real test on each push for about five
minutes, against the rule that no build starts by itself.

This replaces the earlier ruling of the same day that no check runs on GitHub
on an ordinary run.

### 5.3 `fast` on a runner

**Open.** `fast` skips what passed on the same inputs, by records kept in the
checkout's `.git`. A runner starts with none, so today everything there runs
whole. For `fast` to mean something on GitHub, a place's records are restored
before the run and saved after it, as the build cache is.

With builds and `verify` started by hand alone (§5.1) it matters little
today: a run by hand is wanted whole. It is kept as a question for the day a
build starts by itself. To settle then: what a failed run saves, so that a
failure is never taken for a pass, and how many cache entries a week of
pushes makes.

## 6. The builds and their caches

### 6.1 DuckDB's compiled files, kept apart

**Agreed** (Tomas, 2026-11-30: DuckDB "would live in cache as compiled...
code never changes"; "why we can not take duckdb source code as it is and
compile and that way have it as a cache? and when we have it, we reuse it").

Today the module is one build: DuckDB, its Python layer and sqlearn's C++,
compiled together and linked into one binary. The cache hides most of the
cost: a warm run compiles 1 to 4 files of about 1,600. Three weak spots stay,
each with its issue:

| Weak spot | Effect | Issue |
| --- | --- | --- |
| DuckDB is compiled twice, for the module and for the SQL tests' program, and the two share nothing | a cold run pays for DuckDB twice | #91 |
| the cache is one lump, DuckDB with sqlearn; a change of sqlearn's build settings, or one poor cache saved, throws DuckDB's objects away | cold runs that need not be | #91, #94 |
| the Linux wheels are built with no cache | 16 to 25 minutes each time | #96 |

"Compiled DuckDB" can mean two things, and the plan is the first:

| | What is kept | How it is reused |
| --- | --- | --- |
| A. the compiled files | each of DuckDB's about 1,600 sources, compiled | the build asks whether this exact file was compiled before, and takes the answer from the cache (ccache) |
| B. a finished library | all of them joined into one file | the build is told to use that file and compile no DuckDB |

**A is the plan.** It is Tomas's proposal as he made it: DuckDB's source as
it is, compiled once, kept, reused. Nothing is edited and the build is wired
as it is today. What changes is where the compiled files are kept (§6.5):
DuckDB's in a store of their own, named after DuckDB's commit, the compiler
and the place, and so compiled again only when one of those changes, a few
times a year. sqlearn's own files are compiled when they change. Only the
final link, which joins everything into one binary, is done on each run:
seconds to about a minute.

B was the agent's wording ("a separate library"), set aside after reading the
build. DuckDB's Python layer does not take a ready-made DuckDB: its build
asks for the path to DuckDB's source and compiles DuckDB as part of itself
(`engine/duckdb-python/cmake/duckdb_loader.cmake`). And sqlearn is not added
to a finished DuckDB: it is one of DuckDB's built-in extensions, which
DuckDB's own build compiles in, from a list fixed when that build is
configured (`LINK_EXTENSIONS`, with `core_functions`, `json`, `parquet`,
`icu` and `sqlearn`). There is no moment at which DuckDB is finished and
sqlearn is added after. B would mean rewiring that, part of it in sources the
project does not edit (ADR 0061), for nothing A does not already give.

What holds either way:

- Everything is **linked** into one binary. sqlearn's functions read DuckDB's
  data directly because they are in the same binary and the same process,
  however and whenever the parts were compiled.
- The DuckDB that is tested is the one that ships.
- DuckDB is built with the same safety flags as sqlearn.

To confirm on a runner (§9, point 2): that ccache reads from two stores, one
of them read-only.

### 6.2 Link-time optimisation

**Agreed** (Tomas, 2026-11-30): later, as a workflow of its own, "clear pure
separation".

It is off today, on purpose (`engine/cmake/hardening.cmake`). It lets the
compiler optimise across files at the final link; to reach across sqlearn and
DuckDB, both must be compiled for it by the same compiler, and the link then
redoes much of DuckDB's optimisation, which is slow. sqlearn's functions work
on a batch of values a call, so the gain is expected small; only a benchmark
says, and that needs Tomas's go-ahead (ADR 0072).

When tried, it is one more assembly: the same jobs with an option on (as
`preset=` is one) and a cache of its own. Nothing else changes.

### 6.3 Parts that exist on one system

**Agreed** that it is wanted (Tomas, 2026-11-30: GPU engines and custom CPU
extensions for macOS, "compiled in macos version, but in windows they do not
show up at all").

The build chooses by system which files are compiled; some Windows-only files
exist today that the Mac never compiles.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
the code differs by system and the names do not. A function has the same name on
every system; on macOS it may use the GPU, elsewhere the CPU, so the same SQL
runs everywhere and only the speed differs. This is what ADR 0064 already rules
(the GPU runs by itself only when its answer is bit for bit the CPU's) and ADR
0002 (each function keeps a plain twin).

Tomas's plan (2026-11-30), which is the project's already (ADR 0062, 0063,
0064): every platform runs on the CPU; the GPU is for Apple silicon alone,
through Metal, by data type, and only where a benchmark shows it worth it;
where it can, CPU and GPU at once.

What was established in that talk, kept here since the builds must allow it:

- **sqlearn's functions are DuckDB's own kind.** A function is handed
  DuckDB's `DataChunk` and `Vector`, references to DuckDB's memory: no Arrow,
  no protocol, no copy (`engine/extension/src/sqlearn_extension.cpp`).
  `sqlearn` stands in the same list of built-in extensions as
  `core_functions`, where DuckDB's own `sum` and `avg` live, so it is called
  by the one path DuckDB has. The cost is one call for a batch of about 2,048
  values.
- **No edit of DuckDB is needed for this.** Functions, aggregates, types,
  casts, optimiser rules and operators are added through the extension
  interface.
- **A function of sqlearn's has sqlearn's name.** Where DuckDB has the
  function already (`sum`), sqlearn's is `sqlearn_sum` beside it, chosen by
  the SQL sqlearn builds, and only where a benchmark shows it faster.
  DuckDB's own name is never taken: the DuckDB shipped is the user's too (ADR
  0046), and a sum on the GPU adds in another order, so its last digits
  differ.
- **Every core is used without sqlearn writing threads.** DuckDB runs a
  per-row function on many threads at once, and gives each thread its own
  partial result for an aggregate, merged at the end by sqlearn's code.
- **DuckDB's batch size stays.** It is fixed when DuckDB is compiled and
  tuned to the processor's cache. A function that wants large blocks, for a
  matrix routine or the GPU, gathers batches in its own state and works on a
  block of the size it chooses.
- **Metal has no 64-bit floating point.** The GPU serves 32-bit floats and
  integers; 64-bit stays on the CPU, on Accelerate. The GPU is for heavy work
  for each value (matrix products, distances), not for a sum, which waits on
  memory.

### 6.4 Editing DuckDB's sources

Tomas asked (2026-11-30) whether the licence allows it, also for a paid
version. DuckDB and its Python layer are MIT: the licence text in the
repository grants the rights to "use, copy, modify, merge, publish,
distribute, sublicense, and/or sell", and asks that the copyright notice and
the licence text go with what is shipped, which `THIRD_PARTY.md` does. The
agent's reading, not a lawyer's: for a paid product a lawyer confirms it. The
name "DuckDB" is a trademark, which the licence does not cover, and DuckDB
holds other libraries under their own licences, which the project tracks.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
the project's rule stays (ADR 0061: the submodules are never edited). It is the
project's rule and not the law's; its reason is that every upgrade of DuckDB
would mean redoing the edits, and DuckDB's own way to add to it without editing,
the extension, is the one sqlearn uses.

### 6.5 The caches: two layers, kept by one rule

**Agreed** (Tomas, 2026-11-30: "if all passes and green, overwrite old; if
not, keep old"; "if the move was good we keep it, otherwise a fallback to the
previous one").

Tomas left the caches for review because the Windows runs kept rebuilding.
The Windows findings give three causes, each of the bring-up: the build used
Visual Studio's own generator, which does not pass through ccache (fixed: the
jobs use Ninja); a run that failed early saved a small cache, and since a
GitHub cache is never overwritten, every later run got that one back; and
each change of the build settings changed the cache's name, which starts
empty. Once a run was green, 1,154 of 1,156 compiles came from the cache. The
second cause is the one to design away, on every system.

Today everything is one lump: DuckDB's 1,600 compiled files with sqlearn's
few hundred. They change at different speeds, so one rule cannot suit both.

| Layer | Holds | Changes | Rule |
| --- | --- | --- | --- |
| 1. DuckDB | DuckDB compiled, one for each place | a few times a year: an upgrade of DuckDB, a compiler update | built once, kept until one of those changes |
| 2. sqlearn | sqlearn's own compiled files, one for each job | every day | saved again after every run that passed; the one before it deleted |

The rule, run by the jobs themselves with nothing done by hand:

1. A run restores the newest cache of its job.
2. A run that **passed** saves a new cache, then deletes the one it replaces.
3. A run that **failed** saves nothing over the good one. The good cache
   stays, the next run starts as warm as this one did, and nothing is lost.

Never the other order: the old goes only once a newer good one is saved.

A GitHub cache cannot be overwritten, so "overwrite" is done as two steps:
the new cache is saved under a name that holds the run's number, and the
earlier one is deleted. A run asks for the newest of its job by the name's
beginning. As today, only a run on `main` saves; a branch reads `main`'s.

What it gives: DuckDB is never compiled again for a change in sqlearn; two
caches with their own names and rules; one cache for each job and one DuckDB
for each place, so the clutter goes as the work goes; and small storage,
which ends the 9 GB that paused Windows. It answers #91 (DuckDB compiled
twice), #94 (a cache never refreshed) and #95 (the caches of jobs that are
gone). #96, the Linux wheels built with no cache, is §6.6; #93, uv's
cached builds on the Mac, is the justfile spec's §6.8.

How layer 1 is made (§6.1): ccache reads from two stores, DuckDB's read-only
and named after DuckDB's commit, the compiler and the place, sqlearn's the
ordinary one. A setting of ccache, with no change to the build. To confirm on
a runner (§9, point 2).

The new job names are new cache names: every job is cold once, and the old
caches are deleted by hand or by the cleaning job taught the new names.

### 6.6 The Linux wheels' cache

**Agreed** (Tomas, 2026-11-30: "if linux needs one more tool: get it. i
believe that tool will be needed just while building, and it will not go into
wheel... so get it ASAP").

He is right: ccache only stands in front of the compiler while the wheel is
built, and nothing of it goes into the wheel.

Today the Linux wheels are built with no cache, 16 to 25 minutes each time
(#96). They are built inside the `manylinux_2_28` image, so that they run on
every Linux; the only ccache that image offers is 3.7.7, from EPEL 8, and
with the image's GCC 14 every compile fails with it. A test holds the job to
"cold" today (`test_the_linux_wheels_are_built_cold`).

The tool, chosen and pinned (read from the release on GitHub on 2026-11-30,
nothing downloaded): ccache 4.14.3, the version the Mac and the Windows
runners already use, as the project's own static builds, which need nothing
of the image's system libraries:

| Processor | File | SHA-256 |
| --- | --- | --- |
| x64 | `ccache-4.14.3-linux-x86_64-musl-static.tar.xz` | `d553fac006ed93a37342cee9228cf4e13dd66690fa1a8075c54c7bace9b72ae6` |
| arm64 | `ccache-4.14.3-linux-aarch64-musl-static.tar.xz` | `f13e56bdb02f62b6f08f54ac527a0a7674dff22ea607167f33621fe2f2ded37b` |

How it is wired, **proposed**:

- A short script, run once in the container before the build (cibuildwheel's
  `before-all`), downloads the file for the container's processor, refuses it
  unless its SHA-256 is the pinned one, and puts `ccache` on the `PATH`, where
  `engine/cmake/ccache.cmake` finds it.
- ccache's folder is on the runner's disk, which the container sees under
  `/host`, so the job restores and saves it as every other job does, in the
  two layers of §6.5.
- The test that holds the job to "cold" is replaced first, by one that holds
  it to the pinned file and its digest.

To confirm on a runner: that the static build runs in the image on both
processors; that files the container writes as root are saved and restored by
the runner; how many compiles then come from the cache. Built with the
actions (§10, step 4), and proven only on `main`, since only a run there
saves a cache.

**Agreed** (Tomas, 2026-11-30: "Yes, from nothing"): a run that makes a
release (one given a tag) builds
every wheel from nothing, on every system, the cache turned off. The cache
then speeds the everyday builds of wheels, and what users install is compiled
from source alone, with nothing an earlier run left. Today the macOS wheel
takes the cache even for a release.

### 6.7 The tools

**Agreed** (Tomas, 2026-11-30: "if there is any more tools you need or might
require to assist you or improve performance, accuracy, speed, quality...
get it now").

Got on the Mac that day, with Homebrew:

| Tool | Version | What it is for |
| --- | --- | --- |
| actionlint | 1.7.12 | finds mistakes in workflow files before a run does; `just doctor` listed it as optional, awaiting Tomas's yes |
| zizmor | 1.33.1 | finds security weaknesses in workflow files |
| hyperfine | 2.0.0 | times a command, for the plan's measurements of the recipes themselves |

Already there and now with a use: shellcheck 0.11.0 (actionlint runs it over
each `run:` line; later the shell scripts' own check), yamllint, jq.

Needing no install:

| Already in | What it gives |
| --- | --- |
| uv 0.13.10 | `uv audit`, the `vulnerabilities` check; uv calls it experimental, so its output may change with uv's version |
| just 1.59.0 | `just --dump --dump-format json`, the justfile as data: the tests read that, not the files' text |
| `uv.lock` | hypothesis, for tests of the module that reads a command's words over every order and slip of words, not a few examples |

What they found on today's files, each an input to the plan:

| Tool | Found | What follows |
| --- | --- | --- |
| actionlint | 4 findings, all one: the runner label `xcode-27` is not one it knows | a small config file names the label; nothing else is wrong |
| zizmor | 56 findings: 12 medium, each a checkout that leaves GitHub's token in the checkout's git settings; 3 medium, `setup-just` with no version, so a runner takes whichever just is newest; 1 high of low confidence, a write to the job's environment file, which writes fixed text; 19 low, of style | the new workflows check out with `persist-credentials: false` and name just's version |
| `uv audit` | 1 known vulnerability in 148 packages: tornado 6.6, an open redirect, fixed in 6.6.1. It comes with the `docs` group alone (ipykernel, for the notebooks in the docs); the runtime is numpy | `uv lock --upgrade-package tornado`, in the build's first step |

One timing of how a recipe starts Python, since the module that reads the
words is Python (a single run of each, not a benchmark): `uv run --locked
python` took 0.05 s, and 5.1 s the first time after a commit, when uv
rebuilds sqlearn's install because the version holds the commit. So the
module costs a command nothing that is felt.

The whole inventory, taken on 2026-11-30 at Tomas's asking, so that nothing
the work needs is found missing half way:

| What the work needs | On this Mac |
| --- | --- |
| the project itself, after that day's clean-up | `import sqlearn` runs; DuckDB 2.0.1; every submodule is in step |
| the C++ tools of `just doctor` | all present: CMake 4.5.1, Ninja 1.13.2, ccache 4.14.3, LLVM 23.1.6, include-what-you-use, gitleaks, samply |
| Pythons for the three versions tested | 3.12.13, 3.13.11 and 3.14.10, in uv's own store |
| just | 1.59.0, the newest Homebrew has; the number to name on the runners |
| commitlint | 21.2.4, from Homebrew; `docs/architecture/setup.md` names it and `just doctor` does not: to add, with the `commits` check |
| `gh`, signed in | its token may change workflow files and start runs (the `workflow` scope) |
| the C++ language server for the agent | clangd 23.1.6 through the clangd plugin: tried, and it answers on the engine's sources |
| a Python language server for the agent | pyright, installed by Tomas later that day: tried, and it answers on the tooling's Python. His ruling of 2026-11-27 stands for what it is used for: ty and mypy alone say whether the types are right, and pyright is for finding things (Tomas, 2026-11-30: "leave pyright") |
| C++ libraries for tests and measurements | Catch2, rapidcheck (tests over generated inputs), nanobench, cpptrace, as submodules |
| the tools for the two specs' new checks | actionlint, zizmor, shellcheck, `uv audit`, commitlint: all present |

So nothing the two specs need is missing on this Mac. What is missing is
needed later, and is below.

What the agent could not get:

- Nothing is left of this list: see "Xcode and Metal" below.
- **CLion's connection** was refused for most of the session and came up
  after Tomas reloaded the plugins; its tools are listed and were not tried.

shfmt, the formatter for shell scripts, was installed by Tomas the same day,
for the step that moves the long recipe bodies into script files.

Xcode and Metal, done on 2026-11-30. Tomas installed Xcode 27.2, made it the
active developer folder and accepted its licence; the agent downloaded
Apple's Metal toolchain with Xcode's own tool (`xcodebuild -downloadComponent
MetalToolchain`, 839 MB, no password). `xcrun metal --version` answers (Apple
metal 32023.922) and `metallib` is found, so ADR 0063's kernels, Metal
compiled ahead of time, can be built here. To know for the builds:

- Xcode's compiler is the version the command line tools had (Apple clang
  21.0.0, clang-2100.4.1.1) in another folder, which the compiler stamp
  records, so uv rebuilt sqlearn's install: 9 seconds, and `import sqlearn`
  runs. Nothing was compiled again: the build folders name the compiler as
  `/usr/bin/c++`, which now leads to Xcode's, and no source changed. What is
  compiled from now on takes Xcode's SDK (27.2).
- The first use of `metal` in a build is new work: a CMake rule for the
  kernels, on macOS alone, and the same toolchain on GitHub's macOS runner,
  which is not yet checked.

Small tools not installed, since nothing agreed needs one yet (each a
`brew install` when it does): minisign, to check ccache's own signature on
the two pinned files when the Linux cache is wired; lychee, for the check of
links that leave the site; mise, if it is chosen for pinning tool versions.

Installed and perhaps no longer needed, Tomas's to say: bazelisk, from the
Bazel prototype, whose worktree was removed that day; Docker, which ADR 0083
took out of the plan.

Looked at and not taken now, each for a decision or a measurement:

- A faster linker on Linux (mold or lld). With §6.5 the link is the one step
  every run repeats. It changes how the shipped binary is linked, so it is
  measured first (ADR 0072).
- A check of the links that leave the site (lychee), weekly, like
  `vulnerabilities`.
- British spelling held in the Markdown by typos, which today reads every
  file as plain English (`locale = "en"`).
- How tool versions are pinned (§9): Homebrew gives each tool at its newest,
  the three got today included.

## 7. GitHub's own work

**Proposed.** Each is a piece like any other.

| Piece | What it does | Today |
| --- | --- | --- |
| the security scan | CodeQL over the C++, on one Linux runner, with no build cache | the `codeql` job |
| the site | builds the docs and publishes them to GitHub Pages | `site.yml` |
| the release | after `verify` everywhere and the wheels: checks the tag and the wheels, attaches them and their maps | the `release` job |
| the cleaning | deletes the caches no rule keeps | the `clean-caches` job |

## 8. The recipes only a workflow calls

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
their names, left to this spec by the justfile's (§6.10), are those under the
table.

| Today | What it does |
| --- | --- |
| `ci-tools-macos`, `ci-tools-linux`, `ci-tools-windows` | install the runner's C++ tools |
| `ci-msvc-env` | puts MSVC's environment into a Windows job |
| `check-platform` | refuses to go on unless the machine is the runner asked for |
| `cache-hash` | prints the build cache's hash |
| `check-release-tag`, `check-release-assets`, `release-assets` | the release's checks, and the map beside each wheel |

One prefix says whose they are, and none holds a system:

```text
just runner tools            install this runner's C++ tools
just runner check            refuse unless the machine is the one asked for
just runner msvc             put MSVC's environment into a Windows job
just runner cache-hash       print the build cache's hash
just release check-tag       refuse a tag that is not a release
just release check-assets    refuse wheels that do not match the tag
just release assets          copy the crash report's map beside each wheel
```

## 9. Open

1. **Which pieces share a machine** (§3.2): answered, §9.1.
2. **DuckDB's compiled files in a store of their own** (§6.1, §6.5): confirm
   on a runner that ccache reads from two stores, one read-only, and what
   fills DuckDB's store the first time.
3. **`fast` on a runner** (§5.3): for the day a build starts by itself.
4. **The checks on a push** (§5.2): confirm on a runner that `docstrings`
   needs no build, and try `typing` with the dependencies alone. On this Mac
   `uv run` takes `--only-group`, which leaves the project out: to try as the
   way a check runs with no build of sqlearn.
5. **What each system runs**: answered, §9.2.
6. **The Linux wheels' cache** (§6.6): the three things to confirm on a
   runner.
7. **The old caches** (§10): when the nine kept are deleted.
8. **Windows** (#89), paused after stage 2: its three jobs take the new names
   and shapes when it resumes.
9. **GitHub's rules that shape the files**: read again, §9.3.
10. **What the tests hold the workflows to**: answered, §9.4.
11. **The brief's decisions not yet put to Tomas**
    (`docs/questions/sqlearn-complete-setup.md`, A4). Both specs are built on
    its decision 2 (just, CMake and the project's own selection stay; Bazel
    is not adopted now), which he has not been asked in so many words.
    Decision 4, DuckDB's version as a list with one default; decision 6, how
    tool versions are pinned, on the Mac and on the runners; decision 7,
    update pull requests opened by a bot, for the pins this work adds to
    (ccache's three, actionlint, zizmor, just).

### 9.1 Which pieces share a machine

Found on 2026-11-30 from #90's minutes
(`docs/questions/caches-what-works-and-what-fails.md`, its §7 and Appendix D).
The grouping is the agent's, **proposed**. A machine costs about 2.4 minutes
before any work on macOS (checkout and setup, warm), the price of each split.

| Machine | Pieces | Today, warm | Today, cold |
| --- | --- | --- | --- |
| `macos-arm64`, the proof | the checks, the module, `python`, `engine`, `sql`, the docs | 22.9 | 65.1 |
| `macos-arm64`, the slow tools | `sanitize`, `leaks`, `fuzz`, `coverage`, `mutate` | 4.7 and 5.6 on two machines | 17.9 and 19.8 |
| `linux-x64`, `linux-arm64` | one machine each, everything | 7.0, 6.9 | 22.6, 21.8 |
| `windows-x64`, `windows-arm64` | one machine each, until #89 resumes | not measured here | not measured here |
| each wheel | a machine each, after the tests | 3.9 to 16.7 | 15.9 to 24.9 |
| the security scan | a machine of its own: it must see each compile, so it takes no cache | 5.9 | 4.9 |

The two macOS machines of the slow tools become one: added, they are about 8
minutes warm and 35 cold, still far under the proof's 23 and 65, so the run is
no longer and one setup and one cache fewer are paid. Runners vary about
twofold, so these are sizes, not predictions.

### 9.2 What each system runs

Read from today's recipes and workflows on 2026-11-30; not a decision.

| Type of `build` | macOS | Linux | Windows |
| --- | --- | --- | --- |
| `engine` | yes | yes | yes |
| `module` | yes | yes | yes |
| `package` | yes | yes, by cibuildwheel in its container | written, not run green (#89) |
| `docs`, `site` | yes | yes | not tried |
| `stubs`, `api` | yes | not tried | not tried |

`check` runs on macOS, here and on its runner; `fmt` and `bench` have run on
this Mac alone, `validate` has no runner yet, and `fetch mull` has macOS's
files alone. A pair that does not exist says, the agent's
words: `test leaks does not run on Linux: it exists on macOS.`

### 9.3 GitHub's rules, read on 2026-11-30

From GitHub's documentation (reuse workflows, reusing workflow
configurations, workflow syntax, limits, events that trigger workflows).

Confirmed in the pages:

- A called workflow sits directly in `.github/workflows/`: no subfolder.
- The caller's workflow-level `env` does not reach the workflow it calls.
- The token's permissions can only narrow on the way down.
- Ten levels in all, the top caller among them; fifty called workflows a file.
- A job that calls a workflow may use a matrix, and takes only these keys:
  `name`, `uses`, `with`, `secrets`, `strategy`, `needs`, `if`, `concurrency`,
  `permissions`, `cache-mode`. So no `runs-on` and no `env` there.
- `run-name` may read `inputs`.
- A run by hand takes at most 25 inputs and 65,535 characters, and needs its
  workflow file on the default branch: the second branch's new workflow files
  cannot be started by hand until they are on `main`.
- A called workflow sees its caller's name in `github.workflow`, so a
  concurrency group built from that name alone would be shared by the two.

Established the same day, from GitHub's contexts and REST pages: a job's `name`
and `runs-on` may read `inputs`, and starting a run answers with its id and its
address. The plan's "Facts this rests on" has them, with what was tried of
ccache's two stores and of the push's checks on the Mac.

The default-branch rule meets §10's step 3: a run on GitHub of a new file needs
that file on `main` first, or the run goes through `release-tier.yml`, whose
name `main` already has.

### 9.4 What the tests hold the workflows to

Read on 2026-11-30 from the names of the tests in
`tests/checks/test_workflows.py` and from the two workflow files; the bodies
are read when the actions' plan is written.

| Rule | In the new files |
| --- | --- |
| every action pinned to a commit; every job names its permissions; every `run` is one line | stays, over every file, the called ones too |
| every job checks its machine before it builds | stays, on the `prepare` step |
| no job keeps uv's download cache; the scan keeps no cache and builds without one | stays |
| a tag cannot run its own code; the assets are checked before publishing; a wheel is the tag's commit's and version's | stays |
| artifacts are kept seven days; only the cleaning job may delete caches | stays; §6.5 makes a passed job delete the cache it replaces, so the second is rewritten |
| only a run on `main` saves; saved under the paths restored from; the statistics are the run's own | stays |
| the cache's key has the form the cleaning knows; restored by its hash alone; a full one saved once, a partial by a failed job | replaced by §6.5's rule |
| started by hand only | stays for the builds and `verify`; the checks and the site start by themselves |
| a run takes every job or one; the staged jobs; the release waits for every job | replaced by the assemblies |
| the Linux wheels are built cold, and install no unused tool | the first replaced by §6.6, the second stays |
| new, from zizmor | no checkout keeps GitHub's token; every tool a job installs has its version named |

## 10. What comes next

**Agreed** (Tomas, 2026-11-30: "i believe we can start implementing all of
it").

1. The facts of §9 that need no runner: points 1, 5, 9 and 10.
2. A plan for the justfile in `docs/plans/`, step by step, a test for each
   step; then it is built on `justfile-rewrite`. Everything `local` is built
   and tested on the Mac.
3. The facts of §9 that need a runner (points 2, 4 and 6): each a run on
   GitHub, with Tomas's go-ahead.
4. A plan for the actions; then they are built on a second branch.
5. One whole `verify everywhere` before the merge, with Tomas's go-ahead.

The old caches. Tomas asked whether to delete every GitHub cache now and
start clean, which would also show whether the new cleaning works. The
agent's advice, **proposed**:

- Delete now the four Windows caches made with debug information (6.4 GB).
  They are of no use, their names do not change with the fix, and they hold
  storage near the 10 GB at which the cache turns read-only. Tomas kept them
  for the caches' review, which §6.5 has now done.
- Keep the others (macOS, Linux, the site: about 2.3 GB) until the new
  workflows have saved caches of their own. It is §6.5's own rule, the old
  goes once a newer good one is saved. Deleted today, every run of the
  present workflows is cold until the new ones exist: about an hour for a
  whole run, and 15 to 21 minutes for the site on each push to `main`.
- The old caches are also the test of the new cleaning: it must find caches
  under the old names and delete them. With storage wiped first, that is
  never tried.

Deleting a cache cannot be undone; it costs one cold run to have it again.

Done on 2026-11-30, on Tomas's word ("remove what is not needed... as you
said = windows"): the four Windows caches and the two empty partial caches of
the Linux wheels' dead slot (#95) were deleted by hand. Storage went from
8.94 GB to 2.67 GB, in nine caches, all kept for now.
