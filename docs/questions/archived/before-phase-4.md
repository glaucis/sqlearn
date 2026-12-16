---
type: question
tags: [bazel, testing, validation, build-system, phase-4, planning, performance, ci]
summary: "An archived planning question and its answers: how to speed up checks with tiered runs, whether to move the whole build to Bazel (Tomas chose everything now), and the order of Phase 4's groups."
related: [docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/specs/archived/bazel.md, docs/architecture/engine-inventory.md, docs/adr/archived/0080-the-engine-stays-on-cmake-for-now.md, docs/questions/archived/bazel-prototype.md, validation/_command.py]
mdindex: [type=1f5087, tags=ab132c, summary=aad9be, related=6abfad, qmd=69c7de]
qmd: {metadata: {type: question, tags: [bazel, testing, validation, build-system, phase-4, planning, performance, ci], archived: true}}
---
# What is built next: before, in and after Phase 4

Answered on 2026-12-03 by Tomas (the answers are at the end), and recorded in
[ADR 0090](../../adr/0090-the-build-and-the-checks-move-to-bazel.md), the
[spec of the move to Bazel](../../specs/archived/bazel.md) and
[the inventory](../../architecture/engine-inventory.md). Asked by him the same
day, Phase 3a merged: one decision on what to
build next, in what order and how, taking in the ideas filed since Phase 2 (#99
to #103). His aim for now, in his words: "we need to design a proper testing
and validation workflows... as i want it to be way faster then it is now... and
all full runs we would do only when it is requested by me... all the rest is
just based on code or any other changes". During the session he added: "i
suggest lets move it all to bazel... i had enough of all of this... bazel will
be beneficial in long term".

This file builds nothing. Each answer is written under "Answers" and where it
lasts (an ADR, a spec, an issue), and the file is archived when all are in.
Everything marked "estimate" is the agent's and not measured.

## The recommendation, in short

1. **First, the checks in three tiers** (a day, estimate): what a commit runs,
   what "done" runs, and a full run that starts only on Tomas's word. It ends
   most of the waiting under any build system (section 3).
2. **Then Bazel by a proof, not at once** (three to four days, estimate): the
   parts the prototype never tried, against numbers set beforehand. The whole
   move follows only if it passes (section 4).
3. **Then Phase 3b**, the distributions, with the first exact references in C++
   (#102).
4. **Then Phase 4 in the inventory's order, with one change**: the compositor's
   group (G3) brings three real steps with it, so it is designed around a user
   (section 7).
5. **After Phase 4**: the GPU (#84, #77, #99's GPU part), NVIDIA (#101) when
   Tomas says, Windows (#89) when he lifts its pause (section 8).

## 1. Measured: where the time goes

Every `just` command ends with a table of each piece's seconds and keeps the
ten newest in `sqlearn-checks/logs/` of git's common directory. These are the
tables of 2026-12-03 on this Mac, read and not run again. No benchmark was
run. `validation/tests.json` keeps no times, though #103 says it does.

Two runs of `just verify local`, each after a small change to the engine. The
second, on `0e44bec`, followed three changed lines of one C++ test, a list of
kept mutants, two fuzz inputs and a results file.

| What ran | after `bfedbd6` | on `0e44bec` |
|---|---|---|
| the C++ tests of the engine (`test engine`) | 4.1 s | 9.2 s |
| the Python tests (`test python`) | 203.9 s | 234.9 s |
| `test coverage`: every Python test again, and the C++ coverage build | 227.3 s | 209.9 s |
| the release proofs: `fuzz`, `sanitize`, `leaks`, `mutate`, `package` | 490.7 s | 492.2 s |
| what the change touched besides: `sql`, both runners, `docs` | 156.0 s | skipped |
| pieces that only said "unchanged since a passed run" | 33.6 s | 85.0 s |
| every other check and build | 15.2 s | 14.5 s |
| **all** | **18.8 minutes** | **17.4 minutes** |

What stands behind the rows:

- **The pieces run one after another**, each in a process of its own
  (`validation/_command.py`).
- **Saying "unchanged" costs 12.3 to 13.1 s a piece** wherever the piece reads
  the module's fingerprint (`typing`, `docstrings`, `sql`, each runner,
  `docs`): the fingerprint is taken again by each. `format` takes 7.6 to 9.7 s
  to skip, and `commits` 8.3 to 9.3 s every time.
- **The Python tests are one set**, `tooling`: 2,209 tests, of which 2,032
  (92 %) test the tooling itself (1,557 `tests/validation`, 418
  `tests/checks`, 57 `tests/githooks`), 160 the engine's build and package,
  and none the library yet (`tests/src/` is empty). The set's inputs hold all
  of `engine/` as text, so any edit there, a comment included, reruns all of
  them. Tomas ruled "Keep it" on 2026-11-28 (#85), when it cost about a
  minute, as `validation/_pytest_sets.py` and the testing page still say. It
  is 204 to 235 s now.
- **`coverage` runs all of them a second time**, and with `leaks`, `fuzz` and
  `mutate` it is one whole task: a change to one C++ group reruns each of them
  for every group, though the justfile spec's §7.1 says by group.
- **Before a commit** the rule asks for `just check local all` (117 s after a
  C++ change, of which `analysis` 53.0 and `includes` 21.3; 59 s for a
  docs-only commit) and `just test local python engine sql` (220 to 285 s
  after an engine edit, from the rows above). That is 5.6 to 6.7 minutes a
  commit. 2026-12-03 had 42 commits between 06:27 and 16:53.
- **On GitHub nothing is remembered**, so each run is whole: the checks of a
  push 3 to 5.5 minutes, `linux test engine sql` 18 to 19, with `python` 24
  to 29, `validate linalg` 5.5 to 7.

The sizes, counted on 2026-12-03: `validation/` 14,799 lines; the Python tests
25,080 lines; the C++ 15,658 lines, 5,193 of them in `engine/src`. The
selection and its memory are ten modules of `validation/`, 4,805 lines, with
292 tests in 3,612 lines. Of the 630 commits since 2026-11-21, 241 touch
`validation/`, 261 `tests/` and 45 `engine/src`.

## 2. Why it waits: four causes

Shares of the 17.4 minutes:

1. **47 %: the release proofs run at every "done".** Agreed on 2026-11-30
   (justfile spec §7 and §7.1): `verify` means everything, and the slow tools
   skip while their C++ is unchanged. That held while the work was tooling and
   Python. In Phases 3 and 4 nearly every change is C++, so they never skip.
2. **43 %: the tooling tests itself, twice**, for a change that cannot reach
   it.
3. **8 %: saying "unchanged"**, seven times.
4. **1 %: the tests of the code that changed.**

A build system changes causes 2 and 3. Only a rule changes cause 1.

## 3. The checks in three tiers

Tomas's rule of 2026-12-03, above: a full run only on his word, everything
else by what changed. It replaces the agreement of 2026-11-30 that `verify`
always means everything.

| Tier | When | What runs | Time after a C++ edit |
|---|---|---|---|
| Commit | every commit | the hook's checks on the files committed, as today; the C++ tests of the groups whose programs changed (the `dev` build, so under the address and undefined-behaviour sanitizers); their SQL test files; the Python tests that read what changed | under a minute (estimate) |
| Done | before work is called done, and before a merge to `main`: `just verify local` | every check, test, runner and build whose inputs changed, without the release proofs | 3 to 4 minutes (estimate) |
| Full | only on Tomas's word: `just verify local deep` | everything, nothing skipped: the thread, leak and type sanitizers, the SQL tests under sanitizers, `leaks`, fuzzing, mutation, both coverage gates, the wheel and its checks, every Python | 20 minutes or more here (estimate); on GitHub's runners 27 minutes warm and 63 cold for the whole run, with this Mac free |

An agent asks for a full run, saying what it costs, at three moments: before a
group or a phase merges, before a release, and after a change to the build's
flags or tools.

What has to be built for it:

| | Change | Survives a move to Bazel |
|---|---|---|
| a | The rules rewritten together (`CLAUDE.md`, the testing and workflow pages, the plans' task template, an ADR) | yes |
| b | `verify` leaves the release proofs to `deep` | yes, as tags |
| c | The `tooling` set split by what each test reads, so an engine edit reruns only the tests that read the engine; this lifts "Keep it" | no: Bazel does it by itself |
| d | Coverage measured in the full tier's own run of the tests, not in a second run | yes |
| e | The module's fingerprint taken once a command | no |
| f | Later, as the engine grows: `analysis` and `includes` by changed file | no |

Before (c), one run of the Python tests that prints each test's time (about
four minutes on every core): the tables give the set's time, not which tests
hold it. It needs Tomas's go-ahead.

Applied to the 17.4 minutes: (b) and (d) take out 702 s, leaving 5.7 minutes
(measured rows, subtracted); (c) brings `python` from 235 s to well under a
minute (estimate), and (e) takes about 60 s more.

**What it gives up:** a data race, a leak, a surviving mutant or coverage
under the floor is found at the next full run, not at the commit that brought
it. A group's worth of commits is then looked through.

**What would make it wrong:** full runs that fail often on something an
earlier commit brought. That proof then moves back into `verify` for the
groups it reads.

## 4. Bazel: the check-in ADR 0080 asked for

[ADR 0080](../../adr/archived/0080-the-engine-stays-on-cmake-for-now.md) names
three signs to look again. Two hold today: Phase 4 is about to start, and the
selection's own code has become a burden. Until now the criterion was accuracy,
not speed (Tomas, 2026-11-28); speed is a criterion now, and the
[prototype](bazel-prototype.md) holds no timings.

**What Bazel would not change**, from the measurements and the prototype:

- the release proofs take as long under it (47 % of the wait);
- DuckDB stays one CMake build inside it, rebuilt whole when a flag changes
  (17 minutes); today ccache lets a warm run compile none of it;
- every Python test that imports sqlearn depends on the one binary, so any C++
  change reruns them all;
- on macOS its sandbox catches an undeclared read by a relative path only, and
  46 of 68 test files read the repository by an absolute one.

**What it would change:**

- the selection and its memory (up to 4,805 lines and 292 tests) give way to a
  tool whose whole work this is, so skipping stops being ours to keep right;
- clang-tidy, include-what-you-use and the type checkers by file or target:
  today each runs on the whole engine, 74 s on 15,658 lines of C++, and Phase
  4 writes most of the engine;
- one cache that GitHub's runners can use, where every run is whole today.

**What nobody has tried**, and the proof would:

1. sqlearn's extension and bindings compiled by Bazel file by file, outside
   DuckDB's step. In the prototype the extension sat inside it, so an edit of
   a `sqlearn_*` function would build the step again;
2. DuckDB built once for the module and for the SQL tests' program (#91);
3. the Python tests as Bazel's targets;
4. one check of each kind: clang-tidy, a type checker, a per-file check, the
   docs;
5. Linux on GitHub with the locked Clang and a cache;
6. the list of differences in the product brought to none for our flags (ADRs
   0065 and 0071).

Its pass marks are set before it starts. For example: one `sqlearn_*` source
edited, then built and its tests run in under 30 s with DuckDB untouched;
nothing changed, under 5 s; our flags equal, by a test; Linux x64 green.

| | Option | Relief from the waiting | Cost (estimates) | What can go wrong |
|---|---|---|---|---|
| A | The tiers on today's tools; Bazel stays parked under ADR 0080's signs | this week | a day or two | the selection keeps growing: by-file analysis is next |
| B | The tiers first, then the proof, then the whole move only if it passes | this week | a day, four days, then three to four weeks | the proof fails: four days gone, the reasons in ADR 0080 |
| C | Everything to Bazel now | none until the move ends | three to five weeks with no library work | an untried part is found in the middle |

**Recommended: B.** The tiers are needed under either, and take a day. The
long-term case for Bazel is real, but it stands on parts nobody has tried, and
four days of proof are little against a move of weeks that could stop at
DuckDB. Waiting costs little: a group under Bazel is one short file (13 to 29
lines in the prototype), and what a move costs (DuckDB, the wheel, the
toolchains, the checks, the workflows) Phase 4 does not grow.

**What would make B wrong:** the tiers alone make the waiting small enough
that the selection's upkeep stops mattering (then A); or the proof's parts are
judged safe without trying (then C).

## 5. The tooling's size

The review `HANDOFF.md` offers depends on section 4. If Bazel passes its
proof, the selection goes whole and the review is of what is left. If not, the
review is next, piece by piece: with full runs on request, some pieces lose
part of their reason (the audit, never run in earnest; the tree's memory; the
fingerprints with comments stripped).

## 6. Into Phase 4: where each idea goes

| Issue | Part | Place |
|---|---|---|
| #103 | the tiers, the rules rewritten | before Phase 4: section 3, the first thing built |
| #103 | Python tests picked by a coverage map | not built: pytest-testmon was tried and taken out on 2026-11-22 for the holes #103 would meet again |
| #102 | layer 1, exact references in C++ | starts with Phase 3b; then each group's spec lists its own (sums, means and scaling as exact fractions with Boost.Multiprecision; eigenvalues stay with mpmath in layer 2). It is the commit tier's validation |
| #102 | the ADR for test-only LGPL libraries | not yet: nothing needs GMP or MPFR |
| #99 | stage 1, the benchmark | waits for Tomas's go-ahead (no benchmark for now) |
| #99 | stage 2, `sqlearn_sum` and `sqlearn_avg` on the CPU | a small phase of its own after the benchmark; it does not hold Phase 4 back, given the seam below |
| #99 | stage 3, sqlearn's steps use them | one change in the compositor (G3) once stage 2 has landed |
| #99 | stage 4, plain `SUM` rewritten | after Phase 4; default or opt-in is Tomas's ruling then |
| #99 | stage 5, the GPU | Phase 6 |
| #100 | the planner counts passes; a level's aggregates fuse into one scan | G3's spec |
| #100 | the algebra (scaling and PCA from one Gram pass) | planner rules after G7; needs Tomas's ruling on ADR 0078's "no algebraic rewriting" |
| #100 | the CPU and the GPU on one plan | Phase 6 |
| #97 | past 4,096 columns | G7's spec, with ADR 0087's planner |
| #98 | validation on fresh data | the full tier, after the tiers exist |
| #91 | one DuckDB build | inside the Bazel proof; else decided by a measurement |
| #104 | Phase 3a's follow-ups | G7 (finite inputs for PCA); the rest after the benchmark |
| #105 | `mull.yml` parses | with the tiers' work: small |
| #75 | Spearman's first scan | G8 |

## 7. The order of Phase 4's groups

The inventory's order (G1 to G12) follows the old Python's imports, and is the
agent's, not ruled by Tomas position by position. One fault in it: G3 (the
step contract, the compositor, the planner), G4 and G5 would merge with no
built-in step to run, since no step stays Python during the rewrite (ADR
0060). A compositor would be designed with nothing to compose, and the
whole-pipeline validation ADR 0016 asks for could not pass before G6.

**Recommended: the same order, with one change.** G3's spec brings three steps
from G6 with it, one of each kind: `scale.standard` (learns), `impute` (learns,
and feeds the next) and `encode.onehot` (dynamic). Example: the pipeline
impute, scale, one-hot then learns and applies through `sq.` when G3 merges,
its pass count is tested, and G1's aggregates have a runner that can pass.

| Order | Group | Note |
|---|---|---|
| 1 | G1 expressions and names | |
| 2 | G2 session and inputs | reserves the `device` setting |
| 3 | G3 steps, compositor, planner, with three steps of G6 | #100's passes, #99's seam; its spec may split it |
| 4 | G4 hand-overs | numpy's place is ruled here |
| 5 | G5 pipeline and store | |
| 6 | G6 the rest of preprocessing | |
| 7 | G7 selection and PCA | needs Phase 3b; #97 |
| 8 | G8 exploration | free after G3: may move up |
| 9 | G9 metrics | free after G3: may move up |
| 10 | G10 model selection | |
| 11 | G11 saving | its security review |
| 12 | G12 the package | |

**What would make it wrong:** G3 with three steps is too large for one spec.
Its spec may then split it into numbered parts, as the inventory allows.

## 8. After Phase 4

- **The GPU** (#84, #77, #99's stage 5, #100's shared plan): Phase 6, except a
  kernel a model of Phase 5 needs. Apple silicon alone has a GPU for now;
  every other system runs on the CPU (Tomas, 2026-12-03).
- **NVIDIA** (#101): left until Tomas takes it up (2026-12-03). Its one seam
  is in section 9.
- **Windows** (#89): paused on his word of 2026-11-30. Each group adds C++
  that MSVC has never compiled, so the pause grows the work it puts off.

## 9. The seams to build now

1. **One place renders an aggregate** (G3): a step asks for a mean or a sum
   and the compositor writes `favg`, or `sqlearn_avg` once it exists. #99's
   stage 3 is then one change, not a visit to every step.
2. **A step declares what it learns as aggregates over expressions**, not as
   SQL text (G3; ADR 0075 already has the two parts). The planner can then
   fuse a level's aggregates into one scan now and add #100's algebra later,
   with no step rewritten.
3. **The planner counts passes and says why each is needed** (G3), beside the
   runs ADR 0074 counts.
4. **`device` is a reserved setting** (G2): `"auto"`, `"cpu"`, `"gpu"`,
   falling back to the CPU where the GPU cannot (Tomas, 2026-12-03). Nothing
   reads it until the first Metal kernel. Its name needs an ADR.
5. **Each kernel is called through one function that owns how it runs**
   (threads, passes, device; ADR 0087). `sqlearn_gram` and the linear algebra
   are the only call sites today, so this is written with the first kernel
   that has two ways, and #101's backends join there.

## 10. The questions only Tomas can answer

Asked one at a time, in this order:

1. Bazel: A, B or C (section 4). Answered: C.
2. The tiers as section 3 has them, in force from today, so the move's own
   commits do not wait on the old rule.
3. The go-ahead for one timed run of the Python tests (four minutes, every
   core). Dropped with answer 1.
4. The order of section 7.

Asked later, each at the spec that needs it: C++26 and `std::mdspan` (before
G1's spec, since they set the language of everything after); numpy's place
(G4); #100's algebra against ADR 0078 (G3); #99's benchmark and its default;
the name `device` (G2).

## Found on the way

- #103 holds three statements that are not so: `tests.json` keeps no times;
  pytest-testmon was already tried and dropped; the Python tests rerun on any
  text change under `engine/`, not only when the module relinks.
- The two selection plans in `docs/plans/` are built and merged, with no box
  ticked and neither archived; `docs/specs/selection-by-group.md` still says
  "draft".
- #82 and the native-engine spec still give Phase 4's gate as "not slower
  than the Python", which ADR 0073 replaced.
- #85 has not been updated since 2026-11-28.
- The sweep's warning falls due on 2026-12-05; none has run since the
  justfile was rewritten.

## Answers

1. **Bazel: C, everything to Bazel now** (Tomas, 2026-12-03: "C"). The agent
   had recommended B. What follows from it:
   - The move comes before Phase 3b and Phase 4. It gets a spec of its own, an
     index plan and one plan a part.
   - ADR 0080 is superseded by the ADR written with that spec, which records
     this ruling and what "everything" covers.
   - Changes (c), (e) and (f) of section 3 are not built: Bazel does them. The
     timed run of the Python tests (question 3) is no longer needed.
   - The agent's calls, to be confirmed or corrected in the spec: the parts
     nobody has tried go first, and a part that misses its pass mark is
     brought to Tomas at once; DuckDB stays a CMake build inside Bazel; `just`
     stays the one way in (ADR 0008), its recipes short calls of Bazel; the
     tools stay locked by pixi (ADR 0084), Bazel among them; `main` stays
     green, the CMake build deleted in the move's last part.
2. **The tiers: two, by change to the maximum** (Tomas, 2026-12-03: "all I
   want all is just based on changes to maximum. Why we have to check or test
   and etc same over and over again"; and before it, "all full runs we would
   do only when it is requested by me"). He asked what "done" is for when
   every test has run and passed: it re-tests nothing, and with selection by
   file it has nothing of its own, so it is no tier. What follows:
   - **By change**, at every commit: everything the change touches and nothing
     that passed on the same inputs. The grain is as fine as Bazel gives: a
     test file, a C++ file for the analysis, a group for each proof.
   - **Full**, only on his word: everything, the release proofs included.
   - Where "by change" has a limit, the spec says so: every Python test that
     imports sqlearn depends on the one binary, so any C++ change reruns them;
     a new compiler or tool reruns everything; a test that reads a file it
     does not declare is not rerun when that file changes, and the full run is
     the net for it.
   - The agent's call for the weeks of the move, for the spec: an agent runs
     the tests of what it touches at a commit, and today's whole-engine pieces
     (the analysis, the runner, the docs) once a piece of work.
3. **The timed run of the Python tests:** dropped with answer 1.
4. **The order of Phase 4's groups: left to the agent** (Tomas, 2026-12-03:
   "I will leave for you. You select what is best way"). The agent's call is
   section 7's: the inventory's order, G3 bringing `scale.standard`, `impute`
   and `encode.onehot` with it. It is written into
   [the inventory](../../architecture/engine-inventory.md), and stays the
   agent's call, not his ruling.

Where each answer lasts: answers 1 and 2 in ADR 0090 and the spec of the move to
Bazel; answer 4 in the inventory. The issues carry each idea's place
(#82, #99, #100, #102,
#103).
