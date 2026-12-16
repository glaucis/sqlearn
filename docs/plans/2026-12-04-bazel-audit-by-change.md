---
type: task
tags: [bazel, audit, caching, ci, incremental-builds, verification, github-actions]
summary: "Agent brief for a post-Bazel-migration audit that probes everything that still runs twice or too widely, locally, in hooks and on GitHub, and reports findings classified by kind (Missed, Repeated, Too wide, Outside, Unasked)."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/architecture/stores.md, docs/agents/working-with-tomas.md, docs/architecture/testing.md, docs/architecture/workflow.md, docs/agents/triage-labels.md, CLAUDE.md, HANDOFF.md, engine/bazel/flags.bzl]
mdindex: [type=0ebb42, tags=a6ab66, summary=017560, related=82fc7c, qmd=3da1cb]
qmd: {metadata: {type: task, tags: [bazel, audit, caching, ci, incremental-builds, verification, github-actions], archived: false}}
---
# After the move to Bazel: the audit of what still runs twice

> **For agentic workers:** this is the brief of an audit, not of a build. You
> read, you probe with small changes that you put back, and you report. You fix
> nothing, commit nothing and push nothing. Section 11 says how the work
> splits among agents.

Status: written on 2026-12-04, before parts 2 to 7 of the move were built, at
Tomas's request. The design is the agent's. **Run it when part 7 is ticked in
[the index plan](archived/2026-12-03-bazel.md)**, not before: until the cut-over
the old commands still run and most of this has nothing to measure. Issue
[#106](https://github.com/glaucis/sqlearn/issues/106).

Every command and target named here is what
[the spec](../specs/archived/bazel.md) says it will be. Parts 2 to 7 may have
named things otherwise. Before a probe, check the name as built (`just --list`,
the root `justfile`'s comment, `docs/architecture/testing.md`), and use the
built one.

## 1. What is audited

Tomas, 2026-12-03:

- "all I want all is just based on changes to maximum. Why we have to check or
  test and etc same over and over again."
- "all full runs we would do only when it is requested by me."

And on 2026-12-04: the same on this Mac and on GitHub; no piece of work done
again when it was done on the same inputs; "if i have linted and formatted
code, run tests ... do i need to do it all again locally before commit?"

**The rule, in one sentence:** a piece of work (a compile, a link, a test, a
lint, a format check, a validation run, a docs build, a wheel) runs once for
each distinct set of the inputs it reads, wherever and however often it is
asked for, and everything in the full tier runs only on his word.

The audit looks for five kinds of failing. Name each finding by its kind.

| Kind | What it is | How bad |
|---|---|---|
| **Missed** | Something it reads changed, and it did not run again | the worst: a wrong pass |
| **Repeated** | The same inputs, and it ran again | wasted time, every time |
| **Too wide** | It ran again for a change to something it does not read | wasted time, often |
| **Outside** | It is not a cached target at all, with no written reason | wasted time, and nobody can tell |
| **Unasked** | A full-tier piece ran without his word | breaks his second rule |

## 2. Before you start

**Read first:** `CLAUDE.md` and `HANDOFF.md` as they are then;
[the spec](../specs/archived/bazel.md), §5 (the tiers, and the three limits of
"by change" it states), §6.8 (the checks) and §6.12 (what stays outside Bazel);
[the index plan](archived/2026-12-03-bazel.md), "Measured" and "Properties
retired";
[the stores page](../architecture/stores.md);
[how to answer Tomas](../agents/working-with-tomas.md).

**What needs his word**, asked once, with what it starts and about how long:

- any push, and any run on GitHub (§6 below needs four small ones);
- `just verify local deep` and `just verify local sweep` (§4.8, §4.7);
- a cold build of DuckDB's step (§4.5), about 20 minutes of every core;
- anything ADR 0072 calls a benchmark. Timing a check is not one, but write
  the 1-minute load (`uptime`) beside every time you record, and say when it
  was above the idle bound.

**Where to probe.** In a clone of your own at another path, never in the
checkout another session works in: `git clone --no-hardlinks` into your
scratch folder, then `just setup` there. That clone is itself probe N8 of
§4.3. Each probe is one change, one run, then the change put back; `git status`
is clean before the next. A mutation run, a sweep and a second Bazel command
all take the checkout to themselves.

**How to see what ran.** Do not trust a wall time alone. For every run keep:

- Bazel's closing line of processes (how many actions were disk cache hits,
  how many ran in the sandbox or locally) and each test's line, which says
  `(cached)` when it did not run;
- the build event file (`--build_event_json_file`) and, where two runs are
  compared, the execution log (`--execution_log_compact_file`);
- `just`'s closing table, which must agree with them.

Check each flag against the pinned Bazel (`tools/bin/bazel help <command>`,
context7 for its docs) before relying on it. To ask what should rerun before
running: `tools/bin/bazel query "rdeps(//..., <the file's label>)"`, then
`tests(...)` of the answer.

**Marks to measure against.** The spec's: `just verify local` under 30 s
after one changed line of a C++ test file, under 3 minutes after one changed
line of a group's source; a docs-only change runs the docs' checks alone; on
GitHub a second run with nothing changed runs no test. Three more, proposed
by the agent, his to set: `just verify local` with nothing changed and the
server warm under 3 s; a commit of a tree already verified under 5 s for the
whole hook; one changed Markdown page under 10 s.

## 3. The inventory: everything that can run

List every piece of work the repository can start, from every door:

- `just --list`, and each recipe under `just/` read to its last line;
- the three hooks in `.githooks/`;
- every workflow and action under `.github/`, each `run:` step;
- `tools/bin/bazel query 'tests(//...)'`, and every non-test target a recipe
  builds or runs;
- every place the tooling starts a process of its own (`validation/`,
  `tools/fetch.sh`), found with CodeGraph, not grep;
- what an agent is told to run: `CLAUDE.md`, the skills it names,
  `docs/architecture/workflow.md`, `docs/agents/`.

One row a piece:

| Piece | Started by | A Bazel target? | Tier | Inputs it declares | What it really reads | Seconds | Class |
|---|---|---|---|---|---|---|---|

Classes: **cached** (a target, by change); **full** (tagged `full`);
**outside, by the spec** (§6.8's last two rows and §6.12: name the line);
**outside, no reason** (a finding of the kind Outside). A piece started from
two doors (a hook and a recipe and a workflow) is one row with every door
named: §5 and §6 ask whether the doors repeat each other.

Then list every target that opts out of the cache or the sandbox, with the
reason written beside it in its BUILD file, or a finding: the tags `external`,
`no-cache`, `local`, `no-sandbox`, `exclusive`, `manual`, `no-remote`, and the
attribute `flaky`. Part 1 left one, `//engine/bazel/tests:pins_test`
(`external`: it reads git's state): ask whether the submodules' recorded
commits can be its declared input instead.

## 4. Local probes

### 4.1 Nothing changed

| # | Do | Must be true |
|---|---|---|
| Z1 | `just verify local` twice, nothing changed | the second: no action run, no test run; under the mark |
| Z2 | The same after `tools/bin/bazel shutdown` | no compile, no test run; only the server's start and the analysis |
| Z3 | The same after `tools/bin/bazel clean` (the disk cache kept) | no compile and no test run: everything from the disk cache |
| Z4 | Each other everyday command twice (`just check local all`, a single test type, `just dry=yes verify local`) | as Z1; and no command discards the analysis another built (Bazel says so when options changed) |
| Z5 | The commands of a working day in turn: test, check, dry run, a build, a query | no "discarding analysis cache", no server restart; every door uses the same start-up options |
| Z6 | Every test that ran in Z1 to Z3 | named, with the reason it cannot be cached, or a finding |

### 4.2 One change: what runs again

For each row: predict with `bazel query`, make the change, run
`just verify local`, compare. "Must not" is as important as "must".

| # | Change | Must run again | Must not run again |
|---|---|---|---|
| C1 | A comment in one group's `.cpp` | that file's compile and its per-file checks | any test, when the object's bytes are the same; any other group |
| C2 | One real line in one group's `.cpp` | that compile; what links it and their tests; the module; the SQL tests; the Python tests that import sqlearn (the spec's first limit) | groups that do not depend on it; the tooling's tests; the docs' checks; DuckDB's step |
| C3 | One line in a group's header | the compiles that include it, then as C2 | a file that does not include it |
| C4 | One line of one C++ test file | that program and its test | every other test; the module; any Python test |
| C5 | One `sqlearn_*` function's source in the extension | one compile, two links, that function's SQL file, the Python tests that import sqlearn; under 30 s to the SQL result | the groups' tests; DuckDB's step. Record which of the seven SQL files ran |
| C6 | One `.test` file | that file's target | the other six; any compile or link |
| C7 | One bindings source | its compile, the module, the Python tests that import sqlearn | the groups' tests; the SQL tests if their program holds no bindings |
| C8 | One file of `src/sqlearn/` | its per-file checks, typing, the docs; the Python tests that import sqlearn | any compile; the tooling's tests |
| C9 | One module of the tooling | its per-file checks; the tests that import it | sqlearn's tests; any compile |
| C10 | One Python test file | its target and its per-file checks | every other test |
| C11 | `conftest.py`, or a helper many tests load | every test that loads it: count them | any compile |
| C12 | One Markdown page under `docs/` | its format, lint, spelling, links; the docs' build | every C++ and Python test |
| C13 | Only a page's frontmatter (the docs tagger does this in the background) | as C12, no more | |
| C14 | A docstring in `src/sqlearn/` | the docstrings check, the doctests, the docs | any compile. Record what the Python tests cost here |
| C15 | A comment in a `BUILD.bazel` or `.bzl` file | that file's own format and lint | every compile, link and test: the actions are the same |
| C16 | A comment in `.bazelrc`, the `justfile`, a file under `just/` | the checks that read that file | every compile, link and test |
| C17 | One flag in `engine/bazel/flags.bzl` | every compile of ours and what follows | DuckDB's step, unless the flag is one it is given; third-party code, unless the flag is theirs |
| C18 | One tool's table in `pyproject.toml` (a ruff rule) | that tool's check, on every file | every other tool's check; every test; every compile |
| C19 | One package of `uv.lock` that one check alone uses | the targets that depend on that package | everything else |
| C20 | One locked tool that is no compiler (`actionlint` in `tools/pixi.lock`) | the workflows' check | every compile: if all of them rerun, the tools' identity is one digest of the whole lock, a finding of the kind Too wide |
| C21 | One workflow file | the workflows' check and the tests that read workflows | everything else |
| C22 | A new file where files are tested: a `.test` file, a Python test file, a corpus file, a C++ source | it runs, with no list edited by hand; or a check fails and names the list | |
| C23 | A file renamed or deleted | what read it fails or reruns | a pass from the cache with the old file |
| C24 | A file a check itself writes into the tree (a runner's results file, `validation/tests.json`) | only what declares it | a loop: run Z1 after any command that writes such a file |

### 4.3 Changes that are not changes

Nothing may run again after any of these:

| # | Do |
|---|---|
| N1 | `touch` every tracked file (new times, the same bytes) |
| N2 | A commit with no file changed; an amended message |
| N3 | A switch to another branch and back; `git stash` and `git stash pop` |
| N4 | A rebase or a merge that leaves the tree as it was |
| N5 | The same command from another folder of the checkout, another shell, another terminal width, another `LANG`, another `TMPDIR`, extra entries on the `PATH` |
| N6 | The same command through `just` and straight through `tools/bin/bazel` |
| N7 | The next day (no date or time may be an input) |
| N8 | The same commit in a clone at another path: count the disk cache's hits. A miss means an absolute path is in an action's key (`-isysroot`, the locked tools' folder, a `-L` or an rpath). GitHub's runners build at another path too |
| N9 | A second Bazel command while one runs (two sessions at once): how long the second waits, and whether it restarts the server |

One is by reading, not by waiting: the disk cache drops what was unused for
14 days (`.bazelrc`). After a fortnight away, is DuckDB's step compiled again
from nothing? Say what a longer age, or a kept copy of that one output, would
cost in disk.

### 4.4 Wide inputs

An input many targets read turns one small edit into a run of everything.
From `bazel query`, list the twenty source files with the most tests behind
them (`tests(rdeps(//..., <file>))`), each with the summed seconds of those
tests. For each, say whether every one of those targets really reads it, and
whether it can be split. Expect: the one binary (the spec's first limit:
accepted, but say what it costs a day); `pyproject.toml` (one table a tool);
`uv.lock`; a `conftest.py`; a shared test helper; a `glob` over a whole
folder given as `data`; the tools' identity; a `filegroup` of everything.

For the one binary, ask one thing more: which Python tests declare the module
and never import it, and which import sqlearn and touch only its Python?

### 4.5 DuckDB's step

- It runs for none of C1 to C24 but the rows that change what it is given.
  Prove each: its action is a cache hit.
- One command that names two flavours' worth of targets (the `dev` tests and
  the module) compiles DuckDB once, not once a flavour.
- List its declared inputs (`bazel aquery`). Is each one needed? Is anything
  it reads missing from them (Python's headers, numpy's, nanobind, the
  compiler, CMake and Ninja themselves)?
- Is it deterministic? Built twice from nothing, are its outputs the same
  bytes? If not, every rebuild changes the module and reruns every Python
  test. This needs two cold builds: ask first.
- With ccache under it, if ccache is still there: the time of a rerun after a
  one-line edit of its CMake project, against the same with ccache off. That
  number decides whether ccache stays (Tomas asked on 2026-12-04 whether
  Bazel's cache alone would do).

### 4.6 Repeatable bytes

A compile or a link that gives other bytes for the same inputs makes
everything after it run again. Build everything of ours twice from an empty
disk cache into two output bases, with execution logs, and compare each
action's outputs. Every difference is a finding, with the action and the file.
Our own code first (minutes); DuckDB's step only with §4.5's two cold builds.

### 4.7 Missed reruns

The dangerous kind. Four ways to look, from cheap to dear:

1. **Read the tests.** Every test that finds the repository by an absolute
   path, starts `git`, `just` or `uv`, reads the environment, the clock, the
   network or the home folder: does it declare what it reads? The spec's third
   limit says macOS's sandbox does not catch a read by an absolute path.
2. **Plant faults**, one at a time, and run only `just verify local`. It must
   go red each time, by the test that should catch it: a wrong result in each
   C++ group; a wrong expected value in a `.test` file; a lint error; a
   misspelt word; a broken link; a failing doctest; a type error; a
   must-not-compile case made to compile; a canary's sanitizer turned off; a
   licence row removed. A green run after a planted fault is a finding of the
   kind Missed.
3. **Linux's sandbox**, which does refuse an undeclared read: one run there
   (§6).
4. **The sweep** (`just verify local sweep`): everything by change, then
   everything afresh, and any test that passed from the cache and fails
   afresh is named. On his word; up to an hour.

### 4.8 The full tier

- List every test tagged `full`. Prove that `just verify local`, the hooks and
  every workflow that starts by itself run none of them.
- Is each rightly placed? A `full` test under 5 s that few changes touch could
  be by change. A by-change test over 30 s that every C++ change touches is a
  candidate for `full`, or for splitting. One table: test, seconds, tier, how
  many of the last 50 commits would have rerun it (§9).
- On his word, `just verify local deep` after a clean by-change pass: every
  test and check runs again, and no compile or link does. Its time.

## 5. The commit

- What the pre-commit hook runs, piece by piece, each timed, on three
  commits: one Markdown page; one C++ line; a tree `just verify local` has
  just passed with nothing changed since. The third is his question: it
  should cost the uncached git checks and nothing else.
- **The index against the working tree.** Today the hook exports the index
  and checks that. Bazel reads the working tree. Stage a file with a lint
  error, repair it in the working tree without staging, and commit: the
  commit must be refused. Then the other way round: a clean staged file and a
  broken working tree must not block it. Say how the hook as built gets both
  right without checking everything twice.
- Each check the spec leaves outside Bazel (lockfile, secrets, commits,
  attribution, leftovers, files): its time, what it reads, and whether it can
  run only when that changes (the lockfile check only when `pyproject.toml`
  or `uv.lock` is staged; the secrets scan over the staged difference alone).
- The tools' proof before each command: its time, and how many times one
  commit pays it.
- An amended message with the same tree, a merge commit
  (`pre-merge-commit`), a commit made by an agent in a clone: nothing checked
  twice.
- Does any door start the same piece twice in one commit (the hook, then a
  recipe the agent was told to run, then the hook again)?

## 6. GitHub

Read every workflow first; the runs below need his word, asked once.

| # | Do | Must be true |
|---|---|---|
| G1 | Push a commit that changes one Markdown page | only the docs' checks run; record each job's fixed cost before its first useful step (checkout, submodules, tools, cache restore) |
| G2 | Run the same commit's checks a second time | no test runs, no compile runs (the spec's mark for part 4) |
| G3 | Push one C++ line | what reruns is what C2 reran here, on each system |
| G4 | Push to a branch twice, the second with one more Markdown page | the second does not repeat the first: is the cache saved from a branch, or from `main` alone? |

By reading, with `gh`:

- **The fixed cost of a job is the floor.** For a run where every target is
  cached, what is left? Does a job fetch DuckDB's submodule (18,000 files) to
  learn that DuckDB's step is cached? Could the step's input be the pinned
  commit, so a cached job fetches nothing?
- **Once across the systems.** A check that reads no compiled thing (format,
  lint, spelling, links, the tooling's tests) should run on one runner, not
  on each of three.
- **A selection of our own beside Bazel's** is the spec's anti-goal: list
  every `paths:` filter, every `if:` on changed files, every hash made in
  shell for a cache key, and say what each saves and what it could get wrong.
- **What starts by itself:** `checks.yml` on every push, `site.yml` on every
  push to `main`, `weekly.yml` on Mondays. Does the site build and deploy
  when no page changed? Does anything of the full tier start without his
  word?
- **The caches:** their keys, sizes and ages (`gh cache list`) against
  GitHub's limits; what is evicted first; whether DuckDB's layer survives a
  quiet week; whether a failed run saves anything.
- **Superseded pushes:** is a run for a commit that a newer push replaced
  cancelled, on every branch but `main`?
- **This Mac and GitHub's Mac share nothing** (the spec's non-goal: no cache
  server). Say in seconds what a shared cache would have saved on G1 and G3,
  and what running one would ask, for him to decide. Do not build it.

## 7. How agents are told to work

His aim is more time planning and coding. An agent repeats work when its
instructions say so.

- Collect every instruction that tells an agent to run a check: `CLAUDE.md`
  (the project's and his global one), `docs/architecture/workflow.md`,
  `docs/agents/`, the skills they name (test-driven development,
  subagent-driven development, verification before completion, the review
  skills). After the cut-over each should name the one by-change command.
  List each that still names an old command, a wider one, or a full run.
- Count the doors one task passes: the implementer, its reviewer, the main
  session, the hook, GitHub. With the cache each repeat should cost about a
  second. Measure it: the same command a second time on the same tree, from
  another session.
- **Proof without a rerun.** A reviewer must be able to tell that a check
  passed on exactly this tree. Does the closing table say, for each piece,
  whether it ran or came from the cache, and on which inputs? Is a cached
  pass as good as a run? §4.7 answers that; say so in one line.
- What still makes an agent wait: Bazel's server starting, one server a
  checkout (N9), a clone or worktree starting cold, `just setup` in a new
  clone. Each with its seconds.

## 8. The stores

For Bazel's output root, its disk cache, its repository cache and (if kept)
DuckDB's ccache: the size now, the bound, the cleaner, and whether the
clean-up has ever been seen to run (finding 3 of part 1's review). Does a
bound evict something dear to rebuild before something cheap? Is any store of
the old build still on disk, or still on the stores page?

## 9. History replayed

No build is needed for this, only queries. Take the last 50 commits on
`main`. For each: its changed files (`git diff --name-only`), the tests and
checks Bazel's graph says would rerun, and the sum of their recorded times.
Report the distribution (the median commit, the worst five), and which input
caused each of the worst. This is the honest size of "by change" on real
work, and it ranks §4.4's hubs by what they cost in a month.

## 10. The report

One file, `docs/questions/<date>-audit-by-change.md`, and one issue a finding
that needs work, linked from #106, labelled as `docs/agents/triage-labels.md`
says. A finding:

| Field | What |
|---|---|
| Kind | Missed, Repeated, Too wide, Outside or Unasked |
| Where | the target, recipe, hook or workflow step |
| Proof | the probe's number, the command, the lines that show it |
| Cost | seconds each time, and how often (§9) |
| Way on | the smallest change that ends it; what it costs; whose ruling |

Order: every Missed first, then by cost in a month. Say what was not probed
and why. Then, for Tomas, as
[working with Tomas](../agents/working-with-tomas.md) asks: one plain answer
(is the rule kept, yes or no, with the three worst findings), each number
with the load it was measured under, what is built and what is only proposed,
and one question.

## 11. How the work splits

Six pieces, independent but for the clone each prober needs:

| Agent | Sections | Needs |
|---|---|---|
| A, the inventory | 3 | reading alone; CodeGraph for the tooling |
| B, the local probes | 4.1 to 4.4, 4.6, 5 | a clone of its own; serial inside |
| C, DuckDB's step | 4.5 | a clone of its own; his word for the cold builds |
| D, the missed reruns | 4.7, 4.8 | a clone of its own; his word for the sweep and the full run |
| E, GitHub | 6 | `gh`; his word for G1 to G4 |
| F, the instructions, the stores, the history | 7, 8, 9 | reading and queries |

Each agent's brief is its sections of this file and §1, §2 and §10. A fresh
agent then tries to break the three worst findings before they reach Tomas.
