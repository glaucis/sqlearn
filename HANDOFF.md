# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-07 · Branch: `bazel-part-7` (part 7 of the move to Bazel, the
cut-over, **stopped at task 9's checkpoint**: 7a's tasks 1 to 9 built and
reviewed, `cf3f34b` to this commit, pushed, not merged; `main` as on 2026-12-07,
part 8 merged) · Checks on the stop's tree: tasks 1 to 8's
`just check local all` passed (task 9 was docs alone; task 8's last on
`b06c4c6`, 20 rows), and the by-change tier on this Mac (1,010 tests, 963 pass,
47 skipped as incompatible); task 9's `just verify local` runs all passed (the
timings); Linux by change green on `b06c4c6` (47937911649, 47937917792), Linux
full on `264acb5` (47782155481, 47782165546), Windows by change on `a772daa`
(47777727041, 47777732143); this commit, docs alone,
`just check local links spelling` and the hook

Verify with: `just check local all` and the test types the work touches;
`just verify local` and `just verify local deep` only on Tomas's word (ADR
0090)

## In progress

**The build and the checks move to Bazel, before Phase 3b and Phase 4 (#106, ADR
0090; Tomas, 2026-12-03: "C", everything to Bazel now). Parts 1, 2 and 3 are
built, reviewed and merged into `main` (2026-12-04), each pass mark met; part 4,
Linux x64 and arm64 on GitHub, is merged (2026-12-05), its mark met as changed
(below). Part 5, the full tier's proofs, is merged (2026-12-05, `4ad560f`), its
mark met for every kind of proof. Part 6, every check a Bazel test target, is
merged (2026-12-06), its mark met. Part 8, Windows (#89's stages 1 and 2) under
Bazel, is merged (2026-12-07), its mark met. Part 7, the cut-over, **stopped on
2026-12-07 at task 9's checkpoint under the stop rule** (below, and "Waiting on
the user", the first item); its four plans were written and reviewed that day:
`docs/plans/2026-12-07-bazel-part-7a-the-commands-on-bazel.md` (tasks 1 to 9,
ending in a checkpoint that measures the pass mark's two timings before anything
is deleted), `docs/plans/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md`
(tasks 10 to 13), `docs/plans/2026-12-07-bazel-part-7c-the-deletions.md` (tasks
14 to 18) and
`docs/plans/2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md` (tasks 19 to
22, the mark and the merge); its twenty-seven rulings are 7a's "Settled before
this plan", his to overrule; a nested session built 7a on `bazel-part-7`, as
his word of 2026-12-05 says (below).** Read, in this order:
`docs/plans/2026-12-03-bazel.md` (the index: the nine parts, each one's pass
mark and state, what is measured, what waits on him), `docs/specs/bazel.md` (the
design, the agent's, on his word "I will approve ... if you can just do it"),
`docs/specs/bazel-inventory.md` (the build today, what becomes of each check,
module and test, the properties that must still hold, Bazel as read that day).
His rule for the checks: two tiers, by change at every commit ("all I want all
is just based on changes to maximum") and a full run only on his word. For the
weeks of the move `CLAUDE.md` has the rule: at a commit the tests of what it
touches, `just check local all` before work is called done, `just verify local`
only on his word. How the move is run: one part at a time on a branch
`bazel-part-<n>` of this checkout, subagents task by task with a fresh reviewer
each, the CMake build untouched until part 7, a missed pass mark stopped and
brought to him. Why, measured: `just verify local` took 17.4 minutes after three
changed lines of one C++ test (`docs/questions/archived/before-phase-4.md`).

**What each part built, settled and measured is in the index plan** ("Part 1,
as built", "Part 2, as built", "Part 3, as built", "Measured", "What each later
part must settle", "Part 4, as built", "Part 5a, as built", "Part 5b, as
built"); the plans are archived. Part 2 in one line: on macOS,
beside the untouched CMake build, Bazel builds DuckDB once by a CMake step of
our own rule, compiles the extension and the bindings, links the one binary and
DuckDB's test runner, and runs the seven SQL files as targets. Part 3 in one
line: every surviving Python test file is a target run from a copy of what it
declares, under Bazel's own Python 3.12, 3.13 and 3.14; Bazel packs the wheel
and the wheel's checks and the licence check read Bazel's graph. Part 3's pass
mark: 3.12 ran 1,673 passed, none skipped; 3.13 and 3.14 1,616 each; one engine
edit reruns 22 of 51 targets; the daily loop takes 75.6 s under Bazel against
312.5 s for `just test local python`.

**His word of 2026-12-04, for parts 4 onward**: "I want you to manage all of
it. So mes new session. It implements part 4. When all is done and good you
will spawn subagents to write plan for 5. Then nested new session to implement
it and so on. Do not use fable agents. If any issues or faults document all of
it. ... if you need permissions on GitHub like actions or change adr. Just do
it". Taken to allow, for each part: the pushes and GitHub runs its plan asks
for (the ask before part 4's task 4 is answered by it), ADR edits, `just
verify local` at the part's end, and the merge into `main` once the part's pass
mark is met and a fresh whole-branch review is clean; never benchmarks, and no
agent or session on a Fable model. A coordinating session (the one he spoke
to) starts one nested session per part, waits for it, checks its result, has
subagents write the next part's plan, then starts the next. Every fault or
missed pass mark is written into the index plan and this file.

**His word for the night of 2026-12-04**: "i give you full permission... use
github actions and etc... so use to maximum subagents so it saves your
context... and just keep going...". Taken to allow pushes, GitHub runs and
`just verify local`; not merges, until his later word ("when part 3 is done.
merge all to main... spawn agents to write part 4 plan and update handoff
update handoff. commit all and push."); never benchmarks.

**His word of 2026-12-05, for parts 6, 8 and 7**: "start a new nested session
that implements part 6 ... When it is done and good ... check its result
yourself, then spawn subagents to write the plan for part 8, with a fresh
subagent to review it, and commit it. Then a nested new session implements part
8, and the same again for part 7. Do not use Fable agents or sessions. If there
are any issues or faults, document all of them in the index plan and
HANDOFF.md. Take the plans' rulings as written and list them under 'Waiting on
Tomas'. No benchmarks. ... If you need permissions on GitHub, like pushes,
actions or runs, merging into main, or changing ADRs: just do it." Parts 6
and 8 ran so (merged 2026-12-06 and 2026-12-07); part 7's plans were written,
reviewed and committed (`9567bcd`), and its nested session built 7a until the
checkpoint stopped it (2026-12-07). How the
coordinating session worked: it starts one nested session per part (a fresh
context, `use_worktree: false`, a brief naming the plans, the branch, the
authorisations and what "done" means), stays out of the checkout while it
runs, relays each note to him in a line, then checks the merge itself
(`main` = `origin/main`, the plans archived, the row ticked, the faults written
here and in the index plan) before the next plan's subagents (one writer, then
a fresh reviewer, the findings sent back to the writer, the coordinator
committing the plans on `main`). A fault found in library code on the way
(part 8's `sqlearn_eigh`) is fixed test-first in its own commit with a fresh
reviewer, the property never loosened, and any change in what a `sqlearn_*`
function answers listed here for him.

**Part 7, where it stands** (the index plan's "Part 7a, as built" and
"Measured", "Part 7, the checkpoint"): started on his word of 2026-12-05 (the
same again for part 7, below), built by a nested session on `bazel-part-7`, cut
from `main` at `23999c2`, Opus implementers and reviewers, each task reviewed
and fixed. 7a's tasks 1 to 8 are built and reviewed: every Bazel type of `just`
runs through one Bazel run (`fmt` but `fmt bazel`, `fetch`, `clean`, `bench` and
the plain checks do not; the checks and the by-change tests in one query and one
`bazel test`; `validate`, `build engine`, `docs`, `package`, `site`, and the new
by-hand `build results` and `build database`; the full tier's types as
`full.sh`'s rows; `preset=` refused for `flavor=`); `checks.yml` runs Bazel's
checks on Linux; `uv sync` compiles nothing (our own build backend,
`engine/backend/`), and `just build local module` puts Bazel's module into
`build/module/`, which `.venv`'s `sqlearn.pth` names; `verify` is one by-change
Bazel run with the plain checks beside it, `deep` every `full.sh` row, `sweep`
both compared; the bench queue reads Bazel's identity; buildifier is in `fmt`
and the hook; clangd reads Bazel's database. Task 9 measured the pass mark's two
timings: after one changed line of a C++ test file `just verify local` took a
median 41.2 s against 30 s (missed), after one live line of core's `error.cpp`
98.6 s against 3 minutes (met). The stop rule fired: 7b (the workflows), 7c (the
deletions) and 7d (the docs, the mark, the merge) are not built, nothing is
deleted, nothing merged; the branch is pushed. The CMake build is still in the
tree beside Bazel. Faults found and fixed on the way: the backend's METADATA in
CRLF on Windows (`b44a2f9`); the Actions caches over 8 GB failing every clean
job (the merged `bazel-part-8`'s four entries deleted, 3.66 GB); Bazel 9.3.3's
`--check_tests_up_to_date` exiting 1 alike for out of date and a broken BUILD
(`28d200f`); a fresh check copy judged stale (`b06c4c6`). Found and worked
around, not fixed: the plan's own defect, ruling 1's source line not existing
and `parse_version.cpp` dead in the module (the timing taken on `error.cpp`).

**Part 8 in one paragraph** (plans
`docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md`
and
`docs/plans/archived/2026-12-06-bazel-part-8b-duckdb-the-module-and-the-python-tests.md`;
the index plan's "Part 8a, as built", "Part 8b, as built", "Part 8's pass mark,
line by line" and "Measured"): today's two green Windows stages are green under
Bazel on GitHub's `windows-2025` and `windows-11-arm`, by change and in the full
tier, no test lost. Windows is a place of the build; Bazel 9.3.3's release
binaries pinned in `tools/checksums.txt`; a rule-based MSVC toolchain of ours
(`@sq_msvc`, the image's Visual Studio, no flag of its own, `/Brepro`), MSVC's
flags in the one file, links declaring their `.pdb` and a cached one fetched
(`.bazelrc`'s `--remote_download_regex`); the groups' tests in `dev`, `debug`
and `release`; DuckDB's step `:step_msvc` (Ninja, `/MT`, ccache, 30 and 23
minutes cold, about a minute warm); the module `_duckdb.pyd` of the stable ABI,
linked in `release` alone; Bazel's Python 3.12 and today's Python tests
(`SQ_WINDOWS_SKIPPED`, `SQ_WINDOWS_NOT_BUILT`). No check runs on Windows, and
what CMake does not build there Bazel does not either. `full.sh --place windows`
is three rows; `bazel.yml -f place=windows-x64|windows-arm64`. By change 597
tests, 165 pass, 432 skipped as listed; the full tier `dev` 168, `debug` 145,
`release` 166. `just verify local` found a Phase 3a fault on the way (eigh's
unsorted eigenvalues on Accelerate), fixed in `f924519`.

**Part 6 in one paragraph** (plans
`docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md` and
`docs/plans/archived/2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md`;
the index plan's "Part 6a, as built", "Part 6b, as built", "Part 6's pass mark,
line by line" and "Measured"): every check is a Bazel test target, by change at
each commit and afresh in the full tier's `dev` row alone, beside the untouched
old commands. Format, lint and spelling one test a kind a directory
(`sq_checks()` in every BUILD file, `engine/bazel/check_main.py` from a copy,
the locked tools, buildifier 10.2.0 pinned for Bazel's files); docstrings,
typing, devdata, workflows and the libraries (which now read `MODULE.bazel`'s
`bazel_dep`s); clang-tidy and include-what-you-use one test a translation unit
(an aspect over Bazel's own compile line, the `_virtual_includes` paths mapped
back, iwyu on macOS alone); each header compiled twice in a unit of its own; the
layering's stale dependencies from Bazel's groups; `//:checks_cover_test` (every
file git lists taken by a check or named); clangd's database by
`bazel run //engine/bazel:compile_commands`; `//:docs_test` (Sphinx and doctest,
MathJax by `@sq_mathjax`); `//validation:validate_<area>_test` and
`bazel run //validation:results`. 397 checks; a docs-only change runs 13 tests
in 25 s, no compile. Tags `check` and `check_<kind>` are what part 7's
`just check` calls.

**Part 5 in one paragraph** (plans
`docs/plans/archived/2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md`
and
`docs/plans/archived/2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md`;
the index plan's "Part 5a, as built", "Part 5b, as built", "Part 5's pass mark,
line by line" and "Measured"): every proof of the full tier now runs under Bazel
and fails on a planted fault of its kind. The ten flavours' flags and tests;
every test through the launcher `engine/bazel/sanitizer_env.sh`; asan, ubsan,
tsan, lsan, tysan and llvm-dev with their canaries, in parity with CTest;
macOS's `leaks`; the sanitized DuckDB and the seven SQL twins on it; fuzzing by
our own driver; Mull through `@sq_mull` (528 mutants, every status equal to
CMake's); the C++ and Python coverage gates equal to today's; the benchmark
programs built. The full tier is one command until part 7,
`bash engine/bazel/full.sh --place macos` (11 rows, 15.6 to 17.1 minutes here),
and `bazel.yml -f tier=full` on Linux (18 to 25 minutes). On Linux the runner's
bookkeeping: the eight `external` tests `no-cache` (a second run saves nothing),
the skip check (`engine/bazel/skipped_on_linux.txt`), DuckDB's ccache 535 of 535
hits. Group tests are now `//engine/src/<g>:<g>_test`.

**How a part is run from now on.** Part 2 ran in a nested session of its own;
part 3 ran in the coordinating session, since the app refuses to start a session
on an automated turn. He asked which is better, and was answered: a fresh nested
session per part, with subagents inside it, since a coordinator's context grows
with every task. So part 4 onward runs that way, and Tomas starts each part's
session himself (or asks for it in his own words, in a turn of his).

**Part 4 in one line**: on GitHub's `ubuntu-24.04` and `ubuntu-24.04-arm`,
`bazel.yml` (started by hand, `gh workflow run bazel.yml --ref <branch> -f
place=linux-x64|linux-arm64`) fetches the locked tools, restores Bazel's disk
cache, the repository cache and DuckDB's ccache from one GitHub entry a place,
and Bazel builds OpenBLAS, DuckDB's step, the module and the manylinux wheel
with the locked Clang and runs the by-change tier and the wheel's checks; the
wheel is tried in the manylinux image (`_manylinux.py --tried`, no repair).
Cold, DuckDB's step took about 14 minutes on x64 and 7 on arm64; a warm run
about 9. Its plan is archived
(`docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md`); what it
built, measured and left is in the index plan ("Part 4, as built",
"Measured", "What each later part must settle", "Waiting on Tomas").

**His rule for work a later part owns** (relayed 2026-12-04 by the
coordinating session): "Build now improve later can be ambiguous... make
proper know. And when that part will come. We will proceed as normal. And if
it will find flaws and etc it will try to fix or improve. Otherwise leave as
it is." So a step a later part owns, needed now, is built properly now, and
listed (name, file, owning part) in the index plan; the owning part's plan
looks at it and fixes or improves it only where it finds flaws.

**Phase 3a (the linear algebra) is merged into `main` (Tomas, 2026-12-03: "merge
all to main"), all but its benchmark run, which he put off ("no do not run
benchmarks for now"); Phase 3b is next, not started ("Not now", 2026-12-03). No
agent or background task is alive (checked 2026-12-03).** Phase 3 is split
(Tomas, 2026-12-03: "Split as you want"): 3a is `sqlearn_eigh`,
`sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` on LAPACK, spec
`docs/specs/native-engine-phase-3a.md`, plan
`docs/plans/2026-12-03-native-engine-phase-3a.md` (every task done but Task 8's
run; the spec and plan stay unarchived until it runs), ADR 0089; 3b, the
distributions on Boost.Math, gets its own spec after; Spearman's ranks moved to
G8. His brief: "squeeze maximum performance. But accuracy is priority." Open in
the milestone: #81 (3b still on it), #84 (GPU kernels; the Ozaki idea is on
it), #85, #89 (Windows).

What Phase 3a is, in one paragraph: four DuckDB scalar functions in the sqlearn
extension, one matrix a row, a matrix a LIST of rows (`DOUBLE[][]`).
`sqlearn_eigh` gives `values` ascending, as computed (tiny negatives kept), and
`vectors[k]` the k-th eigenvector, its largest entry positive;
`sqlearn_cholesky` gives L; `sqlearn_solve(a, b)` gives `x` and `rcond` (the
equilibrated matrix's), b a vector or rows of right-hand sides, a NULL b NULL;
`sqlearn_inv` gives `inv` and `rcond` (A's). `rcond` is returned, not acted on.
Refused with `Why:`/`Fix:`: bad shapes, NULL, NaN or infinite elements, not
exactly symmetric (eigh, cholesky), not positive definite, exactly singular, b's
length, past 4,096 columns, an answer past a double's range, an `rcond` outside
(0, 1 + 4ε], an inverse with a subnormal entry. Drivers `dsyevd` (`dsyevr`
measured and not eligible: an orthogonality miss 1.7 times its bound,
`a42268f`), `dpotrf`, `dgesvx`, `dgetrf` + `dgetri` + `dgecon`. Accelerate on
macOS, OpenBLAS v0.3.34's LAPACK from C on Linux, 32-bit indices on both (ADR
0063 amended), single-threaded inside each DuckDB thread. Copies and workspace
from DuckDB's buffer allocator, refused before work when past `memory_limit`.
Validated against mpmath at 50 digits on macOS and Linux x64 and arm64; the
fuzzing found eigh's infinite answer, now refused. No `sq.` API: PCA returns
with its group (G7). Windows waits for #89.

The locked tools before it are done and #92 is closed (ADRs 0084, 0085, 0086).

What the locked tools are, in one paragraph: `tools/pixi.lock` names CMake,
Ninja, ccache, LLVM and the linters, each with its checksum; `bash
tools/fetch.sh` installs them into `tools/.pixi`, with links to the chosen ones
in `tools/bin`; every `just` command puts `tools/bin` first on the `PATH` and
proves the tools before it runs (`validation/_tools.py`, 0.37 s), Xcode's build
among them (`tools/expected.toml`, 27B52). On Linux the locked Clang compiles
everything, the wheel users install included. How a tool's version moves:
`docs/architecture/setup.md`. No bot moves one (ADR 0086).

- [verified] **The scan (`scan.yml`) last ran on 2026-12-01 at 05:26, before
  the compilers changed, and the weekly check (Mondays) has no run on record.**
  The weekly one fetches the tools now (Task 5), untried.
- [assumed] **A check reruns when a Clang package is rebuilt** (Task 7): never
  tried with one conda-forge really built again (the tests fake it), nor under
  MSVC.
- [verified] **A small old fault, left:** `just test linux ...` asks GitHub
  about a run it has just started and may take a 404 for the answer; the run
  goes on. Look at `gh run list` before saying a run started or failed.

## Waiting on the user

- **Part 7 stopped at its checkpoint: may the agent shorten the by-change
  tier's slowest tests, then measure again?** After one changed line of a C++
  test file `just verify local` took 41.2 s (median, load 10 to 11) against
  the pass mark's 30 s; after one live line of `error.cpp` 98.6 s against 3
  minutes (met). The C++ change itself spans 15 to 20 s; what holds the
  command is the `external` tests, run at every `verify` whatever changed,
  above all `//tests/githooks:test_commit_msg` (21.4 s alone, 25.5 to 30.4 s
  in the test-file runs), then `test_links`, `test__bazel` (7a's own) and
  `test_tools_by_path`. The agent recommends splitting or sharding
  `test_commit_msg` and narrowing the seven `external` tests of `//tests/...`
  to the files they read, so a C++ change no longer runs them, then taking the
  timing again before 7b: it cuts the path, and loosens nothing where the
  declared input lists are true (`sweep` catches a missing input only when it
  makes a test fail). It costs one or two tasks before 7b, overturns ruling
  21 (they stay `external`), loosens exactly as far as the lists are wrong
  (most of all `test__bazel`'s wide one), and meeting 30 s
  afterwards is an inference, not measured. The other ways (tag them `full`,
  a loosening; narrow part 4's six alone, borderline; and others) are weighed
  in the index plan's "Waiting on Tomas", its first item. (since 2026-12-07)
- **Part 7's rulings and findings, built, his to overrule** (the index plan,
  "Waiting on Tomas", its second item: the twenty-seven settled rulings, every
  task's rulings, the controller's, the findings, and the deferred minors
  routed to 7b, 7c and 7d). Above all: **rulings 1 to 8** (how the pass mark
  is read; one Bazel run a command; the module into `.venv` by our own
  backend; the types; the depths; `flavor=`; the rows; `verify`), **21** (the
  `external` tests stay `external`: the stop's question), **24** (the Linux
  wheel's AVX2 floor goes with CMake) and **27** (Windows outside
  `everywhere` and the release); **`gram.results.json` changes on every
  `just build local results`** (DuckDB's reference sums and the worst entry
  move, every verdict the same): pin the runner's threads, or accept a
  refresh?; **a page script's benchmark identity holds the module's bytes**,
  so any engine change makes every script due and `GROUPS` narrows nothing;
  **the merged `bazel-part-8`'s four Actions entries deleted** at task 5
  (`bazel-linux-arm64-47720516650-1`, `bazel-linux-x64-47720513677-1`,
  `bazel-windows-arm64-47714579608-1`, `bazel-windows-x64-47714572777-1`,
  3.66 GB), before ruling 20's task 13; **`dry=yes` lists 22 clang-tidy and
  include-what-you-use units** a real run takes from the cache;
  **`test__bazel` unsandboxed**, a second Bazel server at every `verify`.
  (since 2026-12-07)
- **Branch `bazel-part-7`**: pushed, not merged; it stays until part 7 is
  done. (since 2026-12-07)

- **Part 8's rulings and findings, built, his to overrule** (each in the index
  plan, "Waiting on Tomas", its first item). Above all:
  **ruling 9's departure**, the five Windows sources get no clang-tidy unit (no
  check runs on Windows; a clang-tidy of the image's Visual Studio untried: try
  it?); **the Windows Bazel checksums** taken from GitHub's digests and the
  release's `.sha256` files, not a local `shasum` (a compromised source would
  fool both); **the merged branches' cache entries deleted**, `bazel-part-4`'s
  (`bazel-linux-arm64-47471504003-1`, `bazel-linux-x64-47471501207-1`),
  `bazel-part-5`'s (`bazel-linux-x64-47550128448-1`,
  `bazel-linux-arm64-47550131789-1`) and, past the ruling's names,
  `bazel-part-6`'s (`bazel-linux-arm64-47614714787-1`,
  `bazel-linux-x64-47614712512-1`);
  **`sqlearn_eigh` now sorts eigenpairs LAPACK left unsorted** (`f924519`, ADR
  0089's clause in `92ff4c9`), sort chosen over refusal, untried on OpenBLAS
  beyond the green Linux runs; **the `.pdb` fetch regex** in `.bazelrc` (every
  cached `.pdb` downloaded); **a loss: Windows keeps no folder read-only**
  (`pytest_main_test`'s two read-only cases skipped there);
  **the module linked in `release` alone**; **`python3.lib`'s one source**
  rules_python's abi3 headers; **`DUCKDB_STATIC_BUILD` on every place**;
  **`_SILENCE_ALL_MS_EXT_DEPRECATION_WARNINGS` not given** to the extension,
  where CMake's DuckDB directory gives it;
  **ccache knows `cl` by its content alone** (`CCACHE_COMPILERCHECK=content`: a
  changed compiler DLL could be served stale objects);
  **`wrapper_test`'s TERM race** (47700385230), undiagnosed (a follow-up
  issue?); **today's Windows Python tests stop at collection errors**
  (`test__tools.py`, `test_linalg_benchmark.py`), written, not fixed;
  **the pre-commit hook runs no buildifier**; **the docs tagger** flips
  `docs/architecture/testing.md`'s `type` and wrote into a test fixture (exclude
  fixtures, pin the type?). The rest, briefly: the twenty rulings settled before
  the plans; MSVC's tools as `bin/`, the minimal environment, `/Brepro`, the
  identity `MSVC 19.52.37029.0`; `:step_msvc` in `<output base>/_duckdb` with no
  lock, `CMAKE_OBJECT_PATH_MAX 240`; `/Gw` on the extension;
  `MSYS2_ARG_CONV_EXCL`; the wheel package not Windows' until stage 3; Windows'
  three full rows, the Python tests run twice there; a broken crash handler
  passes by change on Windows; `msvc_profile_lines` never run; the stable ABI
  held by the DLL names alone; the reference run's count (821 skipped, not 816);
  task 11's review folded into the whole-branch review. (since 2026-12-07)
- **Branch `bazel-part-8`**: merged; on GitHub and here. Delete it, with the
  other `bazel-part-*` branches below? (since 2026-12-07)

- **Part 6's rulings and findings, built, his to overrule** (each in the
  index plan, "Waiting on Tomas", its first two items, part 6a's and 6b's).
  Above all: **Bazel's numpy is OpenBLAS's wheel where `.venv` has
  Accelerate's** (rules_python 2.5.2 takes the lowest macOS tag), so
  `validate_linalg_test` gives one case fewer than `just validate local linalg`
  and every Python test under Bazel runs on the other numpy: patch
  rules_python, a numpy repository of our own, or keep it?; **shellcheck is
  not locked**, so actionlint runs without it under Bazel (lock it?); **a
  header that defines macros alone can lose its `#pragma once` unseen** under
  both builds (a check for it?); **`.claude/settings.json` and
  `.mdindex/config.json` are not spell-checked under Bazel** (a loss at part 7);
  **the validation runners run by change**, about 42 s at every engine commit
  (keep, or `full`?). The rest, briefly: buildifier 10.2.0, a pinned release
  binary (Apache-2.0); the grain (a test a kind a directory, +0.3 to 0.5 s to a
  warm no-op run); clang-tidy's line on macOS is the flavour's (Xcode's clang),
  not the locked LLVM's; a ninth `external` test (`//:checks_cover_test`);
  include-what-you-use's 102 lines in the skip list (886 in all); clang-tidy's
  old Linux faults fixed in the tree (glibc's `bits/`, `time.h`, `stdlib.h` in
  `IgnoreHeaders`, macOS-only includes under `__APPLE__`, `<csignal>` kept by an
  IWYU pragma); a package without `sq_checks()` fails at analysis; layering's
  rule 7 stricter in the old command too; MathJax fetched by a new path
  (`@sq_mathjax`); the runners' `environment.json` under Bazel (version `0`,
  Python 3.12.16); `:results` reads the `dev` configuration; the committed
  results still come from `just validate`; clangd's database on macOS's
  default toolchain alone; Mull's survivors keyed by line (a follow-up?); the
  first symbolic macro (a finalizer guarding `:check_tests`); the planted
  faults that differ from the plans (lint and spelling not seen failing on
  Linux: the hook refuses them). (since 2026-12-06)
- **Branch `bazel-part-6`**: merged; on GitHub and here. Delete it, with the
  other `bazel-part-*` branches below? (since 2026-12-06)

- **Part 5's rulings and findings, built, his to overrule** (each in the
  index plan, "Waiting on Tomas", its first two items). Above all, **macOS's
  leak checks need `MallocNanoZone=0`**: Bazel sets it; CMake's lsan and
  llvm-dev presets pass today only because the agent's shell exports it (they
  fail under `env -i`): fix the presets now, or leave them to part 7? The
  rest, briefly: rules_fuzzing tried and not kept, our own driver kept; Mull
  fetched by a repository rule `@sq_mull` beside `just fetch local mull`, and
  its rule run in the Mac's by-change analysis (10.6 MB once a fresh cache);
  `test --build_tests_only` in `.bazelrc` (`bazel test` builds no non-test
  target); Linux's skip list at 133 lines in `[change]`, 774 in all: keep it,
  or a pattern for macOS-only packages?; group test labels renamed
  `//engine/src/<g>:<g>_test`; `tests/engine/test_package.py` and
  `tests/test_environment.py` edited outside the plan; the full tier's rows
  narrowed (release `//engine/...` alone, the sanitizer rows our C++ alone),
  no `debug` or `profile` row; a by-change run after a full one prunes the
  full rows' files, so the next full run recompiles minutes of them; the
  Python coverage gate runs every Python test a second time on 3.12 in the
  full tier (about 4 minutes); `no-cache` on the eight `external` tests;
  `--config=llvm` sharing the flavour's folder; the dSYM at link time. No new
  package: the new repositories are `@sq_mull` (Mull 0.39.1, the pins of
  `just/fetch.just`) and `@nanobench`, a local repository of its submodule.
  (since 2026-12-05)
- **Branch `bazel-part-5`**: merged; on GitHub and here. Delete it, with the
  other `bazel-part-*` branches below? (since 2026-12-05)

- **Phase 3a's benchmark run** (`just bench local linalg deep` and
  `just bench local bench_linalg deep`, about 20 to 25 minutes in all, 1 to 8
  cores, about 1.5 GB, up to 4 GB of temporary disk, the machine idle): his
  go-ahead? Not for now (Tomas, 2026-12-03: "no do not run benchmarks for
  now"). It decides Accelerate's threads for one large matrix and the cost
  of `dgesvx`; `docs/benchmarks/linalg.md` stays "not yet run" until then.
  After it, the spec and plan are archived.
  (since 2026-12-03)
- **Phase 3a's rulings for his review** (ADR 0089, the agent's): a NULL `b`
  gives NULL; `inv` refuses an inverse with a subnormal entry, so macOS and
  Linux agree; `cholesky` answers a rank-deficient matrix that rounding left
  positive definite, as LAPACK and numpy do: a pivot threshold instead?
  (since 2026-12-03)
- **numpy's place (ADR 0057)**, the agent's proposal in ADR 0089: no library
  computation uses numpy; it stays only for what the bindings hand to outside
  models, decided again in Phase 4's hand-over group. His word? (since
  2026-12-03)
- **Reference LAPACK's licence name**: recorded as `BSD-3-Clause`; SPDX's exact
  name is `BSD-3-Clause-Open-MPI`, which ADR 0066's allowed list (`ALLOWED_FOR`
  in `validation/_licences.py`) would need amending to take. (since 2026-12-03)
- **An idle rerun of the gram benchmark** (`just bench local gram`), the
  Claude app closed: the first run was under load 5 to 9.5. (since 2026-12-03)
- **Branches `phase-2-gram` and `phase-3a-linalg`**: merged; still on GitHub
  and here. Delete both?
  (since 2026-12-03)
- **Two findings of part 1's compile-line comparison, kept by the agent**:
  Bazel compiles the tests for macOS 27.0, as the wheel does, where CMake's
  test presets build for the SDK's 27.2; and the layering check's three extra
  arguments are on Bazel's line alone. His to overrule (the index plan,
  "Measured"). (since 2026-12-04)
- **Part 4's rulings, built, his to overrule** (the index plan, "Waiting on
  Tomas"): the pass mark read as changed (a second run reruns the eight
  `external` tests: the plan's six, `pins_test` and `sandbox_test`); that
  second run still saves its entry (`changed=true`; a remedy for part 5); the
  Linux wheel not repaired by auditwheel, and `--tried` taking auditwheel's
  tag for manylinux 2_n with n ≤ 28; the clean at the end of every run, with
  Bazel's newest entry kept on a branch; the AppArmor setting on the throwaway
  runner; uv pinned at 0.13.13 in `bazel.yml`; the six Linux `skips_on`
  entries; the stub `bazel.yml` put on `main` (`26e9a2e`), replaced at the
  merge. (since 2026-12-05)
- **Today's Linux wheel is compiled with `-march=x86-64-v3`** (an AVX2
  floor), found by part 4's review, where ADR 0062 says the safe CPU build;
  Bazel's Linux build has no `-march`. Which is right? (the index plan;
  since 2026-12-05)
- **Branch `bazel-part-4`**: merged; on GitHub and here. Delete it, with the
  others below? Its GitHub cache entries (about 1.5 GB) go by `clean.yml`'s
  rule after 7 days unread. (since 2026-12-05)
- **Part 2's rulings, built, his to overrule** (the index plan, "Part 2, as
  built" and "Waiting on Tomas"): Bazel's exec configuration's own `-g0` and
  `-Wl,-S` allowed in the exec test alone; the nanobind and numpy wheels'
  checksums held by `uv.lock`, not `MODULE.bazel.lock`; the hub named
  `@sqlearn_pypi`; the SQL tests' runner built in `release` alone; the tests of
  what ships reading `release` from any command. (since 2026-12-04)
- **Part 2's differences from today's wheel, left as built** (the index plan,
  "The compile lines beside CMake's, part 2"): no `-O3` on the module's link, so
  the module is 1.6 MB (3 %) larger, and Bazel's wheel carries it; cpptrace and
  the autoregister file compiled at the compiler's default, C++14, where CMake's
  wheel build gives C++17; DuckDB's three small files (the loader, the
  registration, the describe file) without `-mcpu=apple-m1`, two of them at
  `-O3` where CMake ends at `-Os`; the hardening define on cpptrace, which the
  wheel's lacks. (since 2026-12-04)
- **Part 3's rulings, built, his to overrule** (the index plan, "Part 3, as
  built" and "Waiting on Tomas"): the version flag `//engine:version` and its
  readers built now, ahead of part 7 (if deferred, `f1b5dc9` is dropped); `just`
  and `uv` in a test identity of their own (`@sq_test_tools`), so a moved uv
  reruns the Python tests and recompiles nothing; the wheel's smoke test
  installs it with an installer of our own (`validation/_wheel.py
  --site-packages`), not uv's; DuckDB's `third_party/catch` and `imdb` headers
  left undeclared in `duckdb_headers`; the generated `build_identity.hpp`
  counted as ours in `_licences.OURS`; the lock's scikit-learn and pytest-xdist
  fetched into the hub. (since 2026-12-04)
- **Part 3's five deselections, and the tests out of the counts** (the index
  plan, "Part 3: the tests that do not run as the others do"): the layering
  test of CMake's build, the real crash report (CMake's object paths), the
  gram and linalg queue tests (CMake's `sq_groups.json`), and the build-folder
  test of `test_tools_by_path`; each unrun under Bazel until part 7, the old
  commands still run them. (since 2026-12-04)
- **`//engine/wheel:wheel_test` and `installed_test` take seconds** (2.3 to
  2.5 s and 1.6 to 1.7 s, at load 6): keep them `full`, or run them by change?
  (since 2026-12-04)
- **`48244be`, another session's plan**
  (`docs/plans/2026-12-04-bazel-audit-by-change.md`), merged into `main` with
  part 2, as the index plan said it would unless he said otherwise: keep it?
  (since 2026-12-04)
- **Branches `bazel-part-1`, `bazel-part-2` and `bazel-part-3`**: merged; on
  GitHub and here. Delete them? (since 2026-12-04)

- **Branches to delete?** Merged into `main` (checked 2026-12-02):
  `actions-redesign`, `justfile-rewrite` and `main_python` (here and on GitHub),
  `balanced-scores`, `linux-wheel`, `remove-datasets` and `workflows-and-site`
  (here only). Not merged: `locked-linux` and `pixi-probe` (here and on GitHub),
  `tools-in-records` and `claude/bazel-prototype-266e9b` (here only; the
  prototype is the archived ADR 0080's evidence). `actions-redesign` and
  `justfile-rewrite` hold `.idea/` in their history. (since 2026-12-01)
- **`std::mdspan` and `std::flat_map`**: the rule against them came of GCC 14,
  which built the Linux wheels until 2026-12-01. May the C++ use them? Spec §3.8
  of `docs/specs/native-engine-phase-1.md`. (since 2026-12-02)
- **C++26**: the C++23 rule's condition was an agent's, not his; four options
  are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **The tooling is about fourteen times the engine's size and growing**: 14,980
  lines in `validation/` and 23,681 of Python tests, against 2,723 of C++ in
  `engine/src` (6,336 with its tests, benchmarks and fuzzers), counted
  2026-12-02.
  Offered: a review, piece by piece, of what each saves and costs. It follows
  the move to Bazel (#106), which replaces the selection and its memory (4,805
  lines, 292 tests). (since 2026-12-01)
- **clangd**: `docs/architecture/setup.md` now links `~/.local/bin/clangd` to
  the locked one; this Mac's link still leads to Homebrew's. Relink it? (since
  2026-12-01)
- **uv is held to 0.13 or later, not to one version**, and just to none on the
  Mac: both start everything else, so they are outside the lock. Tighten?
  (since 2026-12-01)
- **This file's size**: he allowed it past the handoff skill's 20,000
  characters. Write that into `CLAUDE.md`? (since 2026-12-01)
- **pixi 0.85.0 from Homebrew**, installed 2026-12-01 at 06:17 by no command of
  ours: his, or an update? Nothing of ours uses it. (since 2026-12-01)
- **The old workflow's scan results** (`release-tier.yml:codeql`) are still on
  GitHub beside the new ones. Two CodeQL alerts stay open on his word:
  cpptrace's `elf.cpp`, lines 94 and 289. (since 2026-12-01)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` is proposed. (since 2026-11-30)
- **bazelisk and Docker on this Mac**: still of use? ADR 0083 took Docker out of
  the plan. (since 2026-11-30)
- **`.DS_Store` in `.gitignore`?** It is ignored in this clone alone. (since
  2026-11-30)
- **Tests that read `build/<this Python's tag>`** (`_groups.WHEEL_BUILD`) skip
  on 3.13 and 3.14: `tests/engine/test_presets.py:134` and
  `tests/engine/test_sanitizers.py:372` still do. Switch them to
  `validation._groups.installed_build`? (since 2026-11-29)
- **An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS**:
  #87 is closed (`c9de20b`, a hook of our own with a test that fails once LLVM
  has one), but no issue is filed with LLVM. File one? First find which LLVM
  release, if any, has it. (since 2026-11-29)
- **The benchmarks still due** (ADR 0081): `bench_buffer` and its profile
  have never run (seconds each); `duckdb_builds`, `bench_hardening` and its
  profile ran on 2026-12-02 and are published, but each record is marked
  loaded (2.1 against the idle bound of 2.0, the Claude app's own load), so the
  queue keeps them due. Run `just bench local all` some time with the app
  closed? (since 2026-11-29)

## Next up

The order recommended. Each task: tests seen failing first, deliberate
breakages, a fresh reviewer before the commit, and the checks of `CLAUDE.md`
(at a commit, the tests of what it touches; `just check local all` before work
is called done; `just verify local` only on Tomas's word, ADR 0090). Pushes and
GitHub runs only on Tomas's word, asked once with what they start and cost
(the runners are free: the repository is public).

1. **The move to Bazel (#106)**: his answer on part 7's checkpoint (the first
   item of "Waiting on the user"), then the rest of part 7 on `bazel-part-7`,
   in a nested session: whatever his answer asks first (on the agent's
   recommendation, `test_commit_msg` split or sharded and the seven
   `external` tests of `//tests/...` narrowed, then task 9's timing taken
   again), then
   `docs/plans/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md` (tasks 10 to
   13: GitHub's commands through `bazel.yml`, macOS among its places, the site,
   scan and release on Bazel, the old workflows gone),
   `docs/plans/2026-12-07-bazel-part-7c-the-deletions.md` (tasks 14 to 18:
   every property of the inventory's §5 homed or retired, then the deletions)
   and `docs/plans/2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md`
   (tasks 19 to 22: the pages, the ADRs, `CLAUDE.md`, the timings, the mark,
   the review, the merge). 7a (tasks 1 to 9) is built
   (`docs/plans/2026-12-07-bazel-part-7a-the-commands-on-bazel.md`); the
   ledger, with each deferred minor's owner, is
   `.superpowers/sdd/2026-12-07-bazel-part-7a-the-commands-on-bazel/` (not
   committed; the minors are also in the index plan). Its rulings are 7a's
   "Settled before this plan", his to overrule. Windows' stages 3 and 4 (#89)
   stay paused. #103 is the idea it carries out. Then the audit of what still
   runs twice (`docs/plans/2026-12-04-bazel-audit-by-change.md`, on his word)
   and the review of the tooling's size.
2. **Phase 3b (#81), the distribution functions**: the normal, t, chi² and F
   distributions, Boost.Math tried first, each validated against mpmath; they
   unlock the p-value selectors. Its own spec first (brainstorming, then the
   spec, then the plan), with the first exact references in C++ (#102). Phase
   3a's benchmark run, the spec's and plan's archive moves after it, on his
   word. Follow-ups filed: #104 (the review's later items, a constant `a`
   factorised once), #105 (a check that `mull.yml` parses).
3. **Phase 4 (#82), G1 to G12, one spec each**, in the inventory's order: G3
   brings `scale.standard`, `impute` and `encode.onehot` with it (the agent's
   call, left to it by Tomas, 2026-12-03). Before G1's spec, his word on C++26
   and `std::mdspan` (below). The seams for G2's and G3's specs are on #82,
   #99 and #100.

Later, in no order: #89 Windows (stage 3, then 4, paused; stages 1 and 2 are
under Bazel since part 8; `docs/plans/2026-11-30-windows.md`);
#91 (a cold run compiles DuckDB twice); a sweep, the first since the justfile
rewrite (`just verify local sweep`, up to an hour on every core, on his word);
the module's fingerprint taken once a command (6 to 13 s each type); the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (the archived ADR
0080: not to be started until he says so); the first GPU kernel (#84) needs
Metal on the runner. Ideas filed 2026-12-03 from a side chat: #99 (exact and
fast aggregates of sqlearn's own, `sqlearn_sum`, `sqlearn_avg`, on the CPU and
GPU, plain `SUM` rewritten by an optimizer rule, default or opt-in his ruling
later; his ruling: "if gpu does not support that data type = auto fallback to
cpu"; benchmarks first, on his go-ahead); #100 (a whole pipeline in two passes,
learn then apply, the apply pass "the boost"); #101 (NVIDIA as an optional
add-on, `sqlearn[cuda]`, its seam put in with #84's first Metal kernel; cuBLAS's
licence his ruling then); #102 (validation in two layers, exact references in
C++ first; test-only libraries under the conditions listed there). From the same
chat: DuckDB stays built from source with ccache ("then lets compile it"), and
the Bazel check-in stands.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. He decided Clang for Linux and was asked again: do not
reopen what he has ruled.

- **A line dead-stripped from the module measures nothing of its
  dependents**: the module links with `-Wl,-dead_strip`, so a changed line of
  `parse_version.cpp` (every symbol of its own, `sq::core::*`, `<<dead>>` in
  `build/module/_duckdb.map`)
  left `_duckdb.abi3.so` byte-identical, and part 7's first "group source"
  timing paid nothing of the module's tests. Check the map before timing a
  change, and the module's digest after. (2026-12-07)
- **Bazel 9.3.3's `--check_tests_up_to_date` exits 1 for a test out of date
  and for a broken BUILD file alike**, with or without `--keep_going`, and
  its events tell them apart in neither: run `bazel build --nobuild` over the
  same labels first, which exits 0 clean and 1 on a broken package
  (`28d200f`). `bazel test --nobuild` exits 1 even when clean. (2026-12-07)
- **Bazel 9.3.3 has no `analyze-profile`**: read `command.profile.gz`
  (written by default) as a Chrome trace with a script. (2026-12-07)
- **The hook checks the index, not the tree**: a planted fault staged while
  the real work sat unstaged was committed (`43bd01f`, never pushed), since
  the hook's export held `HEAD`'s justfile without the new check. Stage the
  work before proving a hook on it. (2026-12-07)
- **A `continue-on-error` hides a failure on one place**: the analysis step's
  hid an arm64-only failure (rumdl and typos have no win_arm64 wheel) for four
  tasks, while x64's log was read as the answer. Read both places' logs, and
  make a step a gate as soon as it can be. (2026-12-07)
- **A full run after a by-change run restores a pruned entry**: each place
  keeps one Actions entry, and a by-change run prunes the full rows' files
  from it, so the next full run recompiles them. (2026-12-07)
- **A failed `bazel.yml` run still saves its cache entry** (`always()`): a
  later run's "cached" results may come from a failed run that executed them.
  (2026-12-07)
- **Windows' actions run unsandboxed**, so a tool looks above its folder up to
  the execroot: a child pytest with no config of its own took the execroot as
  its root (`03cdbdd`). Give such a tool its own config. (2026-12-07)
- **Git's bash turns `/W4`-style arguments into paths** (MSYS2's conversion):
  an MSVC flag passed through a shell script needs `MSYS2_ARG_CONV_EXCL`
  (`b8c7f73`). (2026-12-07)
- **A cached MSVC link comes without its `.pdb`** unless the link declares it
  (`generate_pdb_file`) and the command fetches it (`.bazelrc`'s
  `--remote_download_regex`); only the full tier's fresh runs see it.
  (2026-12-07)
- **`bazel test --test_tag_filters=-full` still builds a filtered test's
  data**, and every non-test target the patterns name: it built the sanitized
  DuckDB in the by-change tier until `.bazelrc` gained `test
  --build_tests_only`. A target that must still be built under `bazel test`
  needs a `build_test` (the fuzz objects have one). (2026-12-05)
- **A `uv run` outside `just` reconfigures `build/cpython-*` with Homebrew's
  CMake**: one bare `uv run python`, meant only to read a file, pointed
  `build/cpython-312/CMakeCache.txt` at Homebrew's cmake and ninja before the
  tools' check stopped the configure. The cure is `just build local module`
  (part 7's task 1, when it recurred): `just test local python` runs under
  Bazel on `bazel-part-7` and repairs nothing. On that branch `uv sync` builds
  sqlearn by our own backend, which compiles nothing (`b9d33d6`), so the trap
  is `main`'s alone until part 7 merges. For a throwaway script use
  `/usr/bin/python3`, or go through `just`. (2026-12-04, again 2026-12-07)
- **`start_session` is refused on an automated turn**: the app starts a nested
  session only on a turn of Tomas's own, not on a turn a nested session's note
  or a subagent's report began, even within his own coordinating conversation.
  Part 3 ran in the coordinating session for that reason; parts 8 and 7 waited
  for his reply "start part N". Ask him in one line, with the plans committed
  first. (2026-12-04, again 2026-12-07)
- **Two controllers must never run in one checkout**: when part 2 started, the
  session that started the work and the one it started each ran a task-1
  implementer, and both wrote the same files. One checkout, one controller: a
  session that hands work over stops its own first. (2026-12-04)
- **An analysis test made with skylib's `config_settings` reads its target in
  a configuration of its own** (`…-ST-<hash>`, "evaluating for analysis
  test"), not the one that is built: it analysed DuckDB's step a second time.
  A test that must read the built target reaches it through the transition
  itself (`engine/bazel/actions.bzl`'s aspect). (2026-12-04)
- **DuckDB's test runner exits 0 for a file with no assertion, and for one
  wholly skipped** ("All tests were skipped"): Bazel's SQL tests ask for "All
  tests passed" with at least one assertion; CTest's of today do not, until
  part 7. (2026-12-04)
- **`just verify macos` (any `<where>` but local) refuses an uncommitted
  tree, and the docs tagger edits frontmatter in the background**, so the tree
  can turn dirty between two commands. Commit the tagger's edits first (check
  every `related:` path exists: it writes paths of files a plan only names, and
  names like "ADR 0002"), or `git stash` just before the command. Never leave a
  `git stash pop` waiting behind a long command: it pops on whatever branch is
  out then. (2026-12-02)
- **The bench queue's idle bound is a quarter of the cores (2.0 here), and the
  Claude app alone holds the load near 2.1**, so every run in a session is
  recorded as loaded. Run benchmarks with the app closed, or publish with the
  load stated, as the step 4 pages do. (2026-12-02)
- **A dry run of ninja is blind in a build with CMake globs**: it predicts
  CMake running again and stops. `validation/_bench.py` settles the build
  files, then dry-runs a copy of `build.ninja` (`2824eb9`). (2026-12-02)
- **A test that builds a subprocess's environment from scratch drops
  `DEVELOPER_DIR`**, and on the runner the default Xcode (27.1) is refused:
  pass it on (`2edcac4`). A failed job saves no cache. (2026-12-02)
- **A subagent "waiting on its own background work" resends its report**: once
  its work is committed and reviewed, stop it. (2026-12-02)
- **`just test linux ...` refuses while `validation/tests.json` is refreshed
  and uncommitted**, though it is the checks' own output: look that the run has
  started (`gh run list`) before saying so. (2026-12-01)
- **A failing command chained with `;` lets the next one run**: join dependent
  steps with `&&`. A broken script was pushed so, and once a commit was tried
  after a failed check. (2026-12-01)
- **`just build local all` builds the site into `_site/`**, which git does not
  ignore: the spelling and files checks then fail, and `git add -A` takes it.
  (2026-12-01)
- **A pipeline's `grep` can hide pytest's collection error**: filter for
  `ERROR` too, or read the exit code. A broken test file looked green so.
  (2026-12-01)
- **A reviewer's `until ! pgrep -f <name>` loop matches itself** and never ends.
  Look for alive tasks before handing over. (2026-12-02)
- **The locked `clang` is a 190 KB starter of a 72 MB library**: its version and
  bytes need not move when its package is rebuilt; its packages are what names
  it (`sq_compiler_packages`, `engine/cmake/ccache.cmake`). (2026-12-01)
- **ccache gives a program named `clang++` Clang's options**: a test that puts
  GCC behind that name fails on Linux alone. (2026-12-01)
- **A version's uncommitted date** (`0.1.dev5+g1234.d20261201`) once moved the
  module's fingerprint, and the checks write files themselves: `_groups` cuts
  it now. (2026-12-01)
- **CMake remembers the tools it once found**, and `--fresh` alone does not
  change the objects' commands: look into `build.ninja`, not at the exit code.
  (2026-12-01)
- **uv hands back the wheel it built before**: for a byte comparison, an empty
  `UV_CACHE_DIR` each, `CCACHE_DISABLE=1` and `SETUPTOOLS_SCM_PRETEND_VERSION`.
  (2026-12-01)
- **conda's clang** reads a settings file on Linux even with
  `clang-no-conda-cfg`; release links want `-pthread`; an activated environment
  puts conda's `ld`, `ar` and `ranlib` first: never activate it. (2026-12-01)
- **`auditwheel repair` needs `patchelf`**, which the lock has not: it runs in
  the manylinux image (`validation/_manylinux.py`). (2026-12-01)
- **pixi's record of a link to another package's file holds the SHA-256 of
  nothing**, and pixi writes the folder's path into files: a copied checkout
  runs the first one's tools. (2026-12-01)
- **A mutation run rewrites the files it mutates**: run nothing else on them,
  and give a reviewer a frozen copy (`git clone --no-hardlinks` into the scratch
  folder). (2026-12-01)
- **Background work writes to `tasks/*.output`**: a command that reads "the
  newest" finds its own output. Name the file. (2026-11-30)
- **The pre-commit hook needs the built module**: a worktree without it cannot
  commit; work on a branch of this checkout. (2026-11-30)

## Just finished

- **Part 8 of the move to Bazel, Windows (#89's stages 1 and 2), merged into
  `main`** (2026-12-07, branch `bazel-part-8`, `3dc15d1` to `342b0e6`; plans
  archived,
  `docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md`
  and
  `docs/plans/archived/2026-12-06-bazel-part-8b-duckdb-the-module-and-the-python-tests.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in four slices (0 Critical, 2
  Important: no Linux full run on the branch, then run on `7f94c8e`; row 8 stale
  and a commit misnamed, fixed in `e4e4a25`; the re-review clean). Faults found
  and fixed on the way: the analysis of `//...` failing on `windows-11-arm` from
  task 7 to 11 behind `continue-on-error` (`0b8bdcc`); a cached MSVC link
  without its `.pdb` (`1d15798`, `fdc4ce3`); Git's bash turning `/W4` into a
  path (`b8c7f73`); LNK4217 on every module link, `DUCKDB_STATIC_BUILD` missing
  since part 2 (`7398f8f`); today's Linux `today` job running no Python test
  since part 6 (`89dcfac`); the child pytest's root rising to the execroot on
  Windows (`03cdbdd`). `just verify local` failed on `e4e4a25`: fuzzing found
  `sqlearn_eigh` passing on eigenvalues Accelerate's `dsyevd` left unsorted, a
  Phase 3a fault, fixed in `f924519` and `92ff4c9`; it then passed on `92ff4c9`.

- **Part 6 of the move to Bazel, merged into `main`** (2026-12-06, branch
  `bazel-part-6`, `cd7749a` to `c36530c`; plans archived,
  `docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md` and
  `docs/plans/archived/2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in three slices (0 Critical, 2
  Important, both docs that had turned false, fixed in `36700be`; the re-review
  clean). Faults found and fixed on the way: eight clang-tidy units failing on
  Linux, old faults of the tree today's analysis never ran there (`17dd55b`);
  the cover test refused on a fresh checkout with nothing excluded (`f1e873b`);
  `just test local python` broken by the database's stores rows (`98b1341`);
  Mull's survivors moved by a line (`67b04e3`); a plan premise wrong (clang-tidy
  reads the unit's own settings for every header, so raw's relaxation is proved
  by raw's units, not by a raw header). `just verify local` passed on
  `c36530c`'s tree.

- **Part 5 of the move to Bazel, merged into `main`** (2026-12-05, branch
  `bazel-part-5`, `2bca056` to `197234b`, merge `4ad560f`; plans archived,
  `docs/plans/archived/2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md`
  and
  `docs/plans/archived/2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md`),
  run on his word of 2026-12-04 by a nested session with subagents, each task
  reviewed and fixed; the whole branch reviewed in two halves (0 Critical, 2
  Important, fixed in `f88a2df` and `144d644`, the re-review clean). Faults
  found and fixed on the way: DuckDB's 51 ccache misses on Linux (nanobind read
  through the repository cache's random folder; copied into the step's build
  folder, 535 of 535 hits); AddressSanitizer's reports without file and line on
  macOS (a dSYM at link time); the sanitized step's ccache keyed by the
  compiler's `--version` (now by the lock's packages); Catch2's exit-file race
  under mull-runner; a Mull run with no mutant passing (now refused); the Mac's
  by-change command building the sanitized DuckDB (`test --build_tests_only`).
  `just verify local` passed on `144d644`'s tree.

- **Part 4 of the move to Bazel, merged into `main`** (2026-12-05, branch
  `bazel-part-4`, `2ed80f7` to `8e4e2fa`; plan
  `docs/plans/archived/2026-12-04-bazel-part-4-linux-on-github.md`), run on
  his word of 2026-12-04 ("I want you to manage all of it ... Just do it") by
  a nested session with subagents, each task reviewed and fixed. Linux x64
  and arm64 green under Bazel on GitHub; the mark met as changed; faults
  found and fixed on the way: a race in `tools/fetch.sh` (a signal before
  pixi started left it running, then a `set -u` abort; `acd8060`,
  `b15ee82`), the commits check refusing git's own reverts (`f97b3f9`), the
  prune after a narrow run emptying the cache (`a183a4f`), the map checks
  lost on Linux (`e603903`). `just verify local` passed on `8e4e2fa`.

- **Parts 2 and 3 of the move to Bazel, merged into `main`** (2026-12-04,
  `9b3291e` and `2f694b1`, on his word: "when part 3 is done. merge all to
  main... spawn agents to write part 4 plan and update handoff update handoff.
  commit all and push."; plans
  `docs/plans/archived/2026-12-04-bazel-part-2-duckdb-and-module.md` and
  `docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md`).
  Part 2 (`0d87127` to `c0e7076`): DuckDB's step, the extension and the
  bindings, the module, the seven SQL files, 147 targets; its full run passed
  on `ab68e69`. Part 3 (`bc4e6ce` to `e74735f`): the Python tests one target a
  file on 3.12, 3.13 and 3.14, the wheel and its checks, the licence check from
  Bazel's graph, the flake of the shared pytest folders fixed (`faf4ee0`), the
  whole-branch review's fixes (`27602ba`); `just verify local` passed on
  `e74735f` after one failure on a docs anchor link. Both branches pushed. What
  they settled, measured and left to later parts: the index plan.

- **Part 1 of the move to Bazel, merged into `main`** (2026-12-04, `61c38c8`
  to `393c033` and the commit that archived its plan; plan
  `docs/plans/archived/2026-12-03-bazel-part-1-foundations.md`). Bazel 9.3.3
  in the pinned tools, two toolchains with no flag of their own, the flags in
  one file, the five groups and their tests, the must-not-compile cases, the
  canaries and the replays; 108 tests, every CTest test of `dev` and
  `release` with its twin. What it settled, measured and left to later parts:
  the index plan.

- **Phase 3a, merged into `main`** (2026-12-03, `02b77dc` onwards; spec
  `docs/specs/native-engine-phase-3a.md`, plan
  `docs/plans/2026-12-03-native-engine-phase-3a.md`, ADR 0089). His words:
  "Split as you want", the spec "Yes", subagent-driven, "yes use lapack on
  linux finish this phase", "no do not run benchmarks for now", "merge all to
  main". The final review found and fixed cholesky's NaN pivot on Linux, the
  infinite rcond of Linux's dgecon and the missing thread bound; dsyevr was
  measured not eligible (`a42268f`). Follow-ups #104, #105.

- **Phase 2, merged into `main`, #80 closed** (2026-12-02 to 2026-12-03,
  `431f682` onwards). His answers on 2026-12-03: every ruling kept, the
  one-column tie accepted, bit for bit on the GPU, "Merge to main". His rulings:
  subagent-driven; option B, per-block sums with a memory check at bind ("Yes");
  the planner chooses by itself ("By itself", ADR 0087); "maximum performance,
  but not sacrifice accuracy" (the shift per state); the pushes, the Linux runs
  and the benchmark ("Yes", "Yes to all"). Issues filed: #97 (past 4,096
  columns, the planner, integer and double-double kernels), #98 (fresh datasets
  in validation); the Ozaki idea on #84.

- **Phase 2's spec and plan** (2026-12-02, `7afe276`, `7bb0abd`). His rulings:
  the function alone first ("Kernel first"), the centring inside in one pass
  ("b"), the bar DuckDB's SQL ("fine, agreed"), one argument per column
  ("ok b"), OpenBLAS picking its code per processor ("a"), the spec approved
  ("Approve it"). The agent's calls are listed in the spec.

- **Phase 1 step 4, done** (2026-12-02, `4db6e2d` to this commit; plan
  `docs/plans/archived/2026-12-02-phase-1-review-and-measurements.md`). The
  libraries' review (`docs/architecture/libraries.md`, `just check local
  libraries`); sqlearn's DuckDB level with the official 2.0.1
  (`docs/benchmarks/duckdb-builds.md`); the hardened library's cost, 4 to 6 %
  on a kept check's tight loop (`docs/benchmarks/hardened-library.md`), and
  his ruling "Keep it as is" (ADR 0065). The bench queue now sees a program's
  real work in a build with CMake globs (`2824eb9`).

- **DuckDB's macOS layer for Xcode 27.2, saved** (2026-12-02, `2edcac4`, run
  46861386859, 58 minutes, every piece passed). The proof of `bf187bb` (run
  46837428121) had failed in a test whose `_prove` dropped `DEVELOPER_DIR`;
  fixed with a test of its own.

- **The locked tools, issue #92 closed** (2026-12-02, `4edb6f3` to `48eeb91`).
  Every developer tool comes from `tools/pixi.lock`, proved before each command;
  macOS takes them by path (Task 4); Clang alone compiles on Linux (Task 5) and
  builds the Linux wheel (Task 6, `7a55eff` to `972d9f3`, ADR 0085); a check
  reruns when a locked tool moves (Task 7); the runners' tools cache was built,
  measured slower by 1 to 14 s a job, and taken out (Task 8, `766c670` then
  `aba1e84`; that run refilled DuckDB's Linux layers); Xcode is held to 27B52 on
  the Mac and the runner (Task 9, `393c710`, run 46803443194); the docs say how
  a version moves (Task 10, `2bb311b`), and `just verify local deep` passed on
  it in 17 minutes. No bot opens update pull requests (ADR 0086, `48eeb91`).
  Every run and number is on #92.
