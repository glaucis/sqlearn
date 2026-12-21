# sqlearn

An alternative to the scikit-learn ecosystem whose computation runs as SQL
inside DuckDB, so it works on data larger than memory and a whole pipeline can
execute as one query. Independent of scikit-learn. With it come documentation,
a learning site, and later two local applications (data exploration, a
node-based workflow editor). The foundation (package skeleton, checks, hooks,
site) and the library core (steps, pipeline, learning store, search) are
built.

- **The map:** `docs/architecture/overview.md` (the parts and their order).
  **How work runs:** `docs/architecture/workflow.md`. **Decisions:**
  `docs/adr/`. **Done:** the library core (part 3.2): spec
  `docs/specs/archived/library-core.md`, decisions ADRs 0012–0033, summary and
  deferred findings in issue #8. The library breadth (part 3.3) goes one spec
  per area. Its first area, preprocessing, is built: spec
  `docs/specs/archived/library-preprocessing.md`, plan
  `docs/plans/archived/2026-11-06-library-preprocessing.md`, ADRs 0034–0038,
  summary in issue #30. Its second, model selection, is built: spec
  `docs/specs/archived/library-model-selection.md`, plan
  `docs/plans/archived/2026-11-07-library-model-selection.md`, ADRs 0039–0041,
  summary in issue #33. Its third, metrics (precision, recall, F1), is built:
  spec `docs/specs/archived/library-metrics.md`, plan
  `docs/plans/archived/2026-11-09-library-metrics.md`, ADR 0042, summary in
  issue #34. Its fourth, datasets, was built and then moved out of the package:
  sqlearn ships none, and `devdata/` kept them for development only (ADR 0053,
  issue #61; now in `old_python/devdata/`, ADR 0073). Its fifth, saving a
  pipeline (`sq.save`, `sq.load`), is built: spec
  `docs/specs/archived/library-saving.md`, plan
  `docs/plans/archived/2026-11-11-library-saving.md`, ADR 0047, summary in
  issue #57. Its sixth, more metrics (`fbeta`, `average_precision`,
  `confusion_matrix`, `classification_report`, `roc_curve`,
  `precision_recall_curve`), is built: spec
  `docs/specs/archived/library-more-metrics.md`, plan
  `docs/plans/archived/2026-11-13-library-more-metrics.md`, ADR 0049, summary in
  issue #58. Its seventh, balanced scores (`balanced_accuracy`, `mcc`, `brier`),
  is built: spec `docs/specs/archived/library-balanced-scores.md`, plan
  `docs/plans/archived/2026-11-19-library-balanced-scores.md`, issue #62. Its
  eighth, regression metrics, is built: spec
  `docs/specs/archived/library-regression-metrics.md`, plan
  `docs/plans/archived/2026-11-19-library-regression-metrics.md`, ADR 0054,
  summary in issue #63. Its ninth, feature selection (`sq.select.variance`,
  `best`, `percentile`), is built: spec
  `docs/specs/archived/library-feature-selection.md`, plan
  `docs/plans/archived/2026-11-19-library-feature-selection.md`, ADRs 0055–0056,
  summary in issue #65. Its tenth, decomposition (PCA, `sq.decompose.pca`), is
  built: spec `docs/specs/archived/library-decomposition.md`, plan
  `docs/plans/archived/2026-11-20-library-decomposition.md`, ADRs 0057–0058,
  summary in issue #66. Part 3.6's first piece, the exploration module
  (`sq.explore`: `profile`, `histogram`, `top`, `missing`, `correlations`), is
  built: spec `docs/specs/archived/library-exploration.md`, plan
  `docs/plans/archived/2026-11-20-library-exploration.md`, ADR 0059, issue #74.
  The native engine (part 3.10: sqlearn as a C++ library embedding DuckDB,
  Python its bindings): spec `docs/specs/native-engine.md`, ADRs 0060–0072, the
  rewrite's inventory `docs/architecture/engine-inventory.md`, milestone "Native
  engine" (#78 to #84). Phase 0 is done; Phase 1's steps 1 (the checks), 2 (the
  build), 3 (the workflows and the site) and 4 (the review and the measurements,
  ADR 0065's ruling of 2026-12-02) are merged. Phase 2, `sqlearn_gram` (XᵀX of
  centred columns as a DuckDB aggregate, BLAS under it), is built: spec
  `docs/specs/archived/native-engine-phase-2.md`, plan
  `docs/plans/archived/2026-12-02-native-engine-phase-2.md`, ADRs 0087–0088,
  issue #80. Phase 3b, the distribution functions (the normal, t, chi² and F, 64
  `sqlearn_*` functions within 4 ULPs of mpmath's on five places, two corners
  ruled by Tomas), is built and merged into `main` (`2bbc762`, 2026-12-14), not
  pushed: spec `docs/specs/native-engine-phase-3b.md`, plans
  `docs/plans/2026-12-13-native-engine-phase-3b.md` (part 1, the index) and
  `docs/plans/2026-12-13-native-engine-phase-3b-part-2.md`, ADR 0096, issue #81;
  its push and benchmark run wait on Tomas's word. The library is rewritten in
  C++ (ADR 0070, superseding 0067), from scratch: the old Python, its tests and
  runners are in `old_python/`, never run (ADR 0073), and the rewrite comes
  before any new area. sqlearn's own models are a goal, built in the engine;
  outside models stay supported (ADR 0017, 0068). The Actions and caches work is
  built: spec `docs/specs/archived/actions-and-caches.md`, plan
  `docs/plans/archived/2026-11-29-actions-and-caches.md`, ADR 0082, the page
  `docs/architecture/stores.md`, issue #90; Linux and Windows are developed and
  proven on GitHub alone (ADR 0083). The justfile's one grammar and GitHub's
  actions as its pieces are built: specs `docs/specs/archived/justfile.md` and
  `docs/specs/archived/github-actions.md`, plans in `docs/plans/archived/`,
  issue #92. The build and the checks are on Bazel (#106, ADR 0090, spec
  `docs/specs/archived/bazel.md`, the index plan
  `docs/plans/archived/2026-12-03-bazel.md` and one plan a part, all archived):
  parts 1 to 8 are built, the cut-over (part
  7) built 2026-12-07 to 2026-12-08 and merged 2026-12-08, and CMake builds none
     of our code. The build loop and its caches (spec
     `docs/specs/archived/build-loop.md`, index plan
     `docs/plans/archived/2026-12-10-build-loop.md`, ADRs 0091 to 0095), all
     seven parts built: parts 1 to 3 are built and merged (one cache folder, the
     never-cached tests cached, Linux arm64 on the Mac in Apple's `container`);
     part 4, Windows arm64 in Parallels
     (`docs/plans/archived/2026-12-11-build-loop-part-4-windows-arm64.md`), is
     built and merged (2026-12-11); part 5, DuckDB built by Bazel in its unity
     groups, ccache gone
     (`docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md`, ADR
     0093), is built and merged (2026-12-12); part 6, `just loop`, the record of
     passes and the hooks trusting it
     (`docs/plans/archived/2026-12-12-build-loop-part-6-loop-and-hooks.md`, ADR
     0094), is built and merged (2026-12-12); part 7, GitHub on each push
     (`docs/plans/archived/2026-12-12-build-loop-part-7-github.md`, ADR 0095),
     is built, run on GitHub and merged (2026-12-12). Phase 3b is pushed (green
     on five places); its benchmark run waits on Tomas's word. Phase 4's first
     group, G1 (expressions and names: the errors, the helpers, the naming rule,
     `sq.cols`, `sq.fn`, `sq.agg`, on DuckDB's own trees), is built, merged into
     `main` and pushed (2026-12-15), the weekly full tier green on five places:
     spec `docs/specs/archived/native-engine-g1-expressions-and-names.md`, plans
     `docs/plans/archived/2026-12-14-native-engine-g1*.md`, ADRs 0098–0099,
     issue #82. Phase 4's G2 (the session and inputs: `sq.set_config`, the
     memory budget, every input DuckDB reads, the data keys) is built and merged
     into `main` (2026-12-16): spec
     `docs/specs/archived/native-engine-g2-session-and-inputs.md`, plans
     `docs/plans/archived/2026-12-15-native-engine-g2*.md`, ADR 0100. #115
     (knowing that data changed without a hash: a write count and file facts,
     parts 1 to 6) is built: spec `docs/specs/archived/change-detection.md`,
     plan `docs/plans/archived/2026-12-16-change-detection.md`, ADR 0101,
     issue #115. Phase 4's G3 (#82; steps, the compositor, the planner:
     `sq.Step`, `sq.scale.standard`, `sq.impute`, `sq.encode.onehot`, `sq.out`)
     is built, Parts 1 to 4 and the step contract's work (#126): spec
     `docs/specs/archived/native-engine-g3-steps.md`, index plan
     `docs/plans/archived/2026-12-17-native-engine-g3.md` and its part plans in
     `docs/plans/archived/`, ADRs 0102 (the API's names) and 0103 (G3's
     decisions, rulings and questions); Parts 1 to 3 merged into `main` and
     pushed (2026-12-18), Part 4 built on `g3-part-4` and merged into `main` at
     `180395fb` and pushed (2026-12-21, his "No. You merge", "Loop and push";
     green on the five places at `43192163`). Phase 4's G4 (#82; the hand-overs:
     prepared rows to an outside model and its predictions back, `sq.Model`, no
     required package): spec `docs/specs/native-engine-g4-hand-overs.md`, index
     plan `docs/plans/2026-12-21-native-engine-g4.md`, ADR 0104 (incomplete
     until Part 3); Parts 1 and 2 built and merged into `main` (2026-12-21,
     `bdf50441` and `5f5c504a`), not pushed. **Next:** the push, and G4 Part 3
     (training in pieces and the close), each on Tomas's word; the audit of what
     still runs twice (`docs/plans/2026-12-04-bazel-audit-by-change.md`) and the
     review of the tooling's size between phases, on Tomas's word; from
     `HANDOFF.md`'s "Next up".

Rules from the ADRs:

- Python packaging uses **uv**: `uv add`, `uv run`. Never use pip or a bare
  `python` (0001).
- sqlearn is a C++ library embedding DuckDB. Python is thin nanobind
  bindings with no logic of their own, as it will be at the end of the
  rewrite (0070); users' own steps stay writable in
  Python. Other languages bind later, through a C layer when they need
  one. The C++ API is internal: only `sq.` is public (0060).
- Computation runs inside DuckDB: the SQL the library builds, and
  sqlearn's C++ functions (`sqlearn_*`) registered in it (0002, 0060).
  Apply SQL may call them where a benchmark shows it faster; each keeps a
  plain-SQL twin where one exists. XᵀX of centred columns is
  `sqlearn_gram`, one aggregate with one argument per column (0088).
- No limit of sqlearn's own on what a user builds: trees are walked with an
  explicit stack, never by recursion. DuckDB's `max_expression_depth` stays:
  sqlearn's expressions over many operands are balanced trees, and a user's
  own expression past the limit is a `SqlearnError` naming the setting (0098).
- The API follows scikit-learn conventions; any departure needs its own ADR
  (0003). The verbs are sqlearn's own: `learn`/`apply` for steps,
  `train`/`predict` for models (0013).
- sqlearn runs on its own DuckDB build: the `duckdb` module, built from
  DuckDB's source at a pinned release (git submodules under `engine/`, never
  edited), the same DuckDB the C++ library runs in. One package: the wheel
  `sqlearn` holds `sqlearn/`, `duckdb/` and the one binary with sqlearn's
  C++ inside. It requires no package: numpy, pandas, Polars and pyarrow are
  used only when the user asks for a form made with them, refused with
  `uv add <name>` when missing. A required package needs a written reason
  (0005, 0060, 0061, 0104).
- The C++ is C++23 until all three compilers have C++26; `std::mdspan` and
  `std::flat_map` allowed (0097). It is built by Bazel under `just`: Apple clang
  for the release and everyday builds, the LLVM pixi locks for clang-tidy,
  clangd, the sanitizers Apple clang lacks, fuzzing, coverage and Mull; on
  Linux, the Clang pixi locks for everything, the release wheel included (0008,
  0084, 0085, 0090, spec §3.8 of
  `docs/specs/archived/native-engine-phase-1.md`). Our flags are in one file,
  `engine/bazel/flags.bzl`; DuckDB is built by Bazel's own rules, in its unity
  groups, with its own flags, the `SQ_DUCKDB_*` family there (0093; its
  `-march=x86-64-v3` on Linux x64, Tomas's open question beside ADR 0062's safe
  build).
- Runtime code carries only permissive licences approved by the OSI (MIT,
  BSD, Apache-2.0, PSF, Boost, zlib, Unicode, ISC), never copyleft, each
  listed in the third-party file (0004, 0066). Three exceptions, by name:
  libstdc++ and libgcc (the GPL with GCC's runtime exception) and glibc's
  start files (the LGPL with their own permission), all 0066.
- Nothing needs the network: no telemetry, no cloud, data never leaves the
  machine. sqlearn's DuckDB never downloads an extension by itself; one the
  user installs works (0006, 0061).
- Apple silicon first: macOS 27 or later gets the tuned build (CPU, matrix
  units, GPU); Linux and Windows get the safe CPU build, with general
  optimisations; no Intel Macs, and no musl for now (0062).
- float64 runs on the CPU: Accelerate on macOS, OpenBLAS elsewhere. No MLX. GPU
  kernels are Metal, compiled ahead of time; Phase 6 tries Mojo beside it, and
  it becomes the kernels' language if it matches Metal (0063). Never
  `-ffast-math` (0063). FMA contraction is off: a kernel fuses only by
  calling `std::fma` (Metal's `fma()`), validated; contraction is turned
  on for one target or kernel only when its benchmark shows a gain and
  the validation passes (0071).
- The C++ follows the safety rules from its first commit: RAII, no raw
  `new` or `delete`, one thin layer for raw memory, warnings as errors,
  clang-tidy and the static analyser, sanitizers and fuzzing in
  `just verify local deep`, in the weekly workflow and in workflows started by
  hand (0095), a hardened standard
  library, and no crash reaching the user (0065).
- The library is rewritten from scratch in C++ one inventory group at a
  time, with `main` green, each group designed for C++, not translated
  from the Python; Python only where C++ cannot do it. The old Python, its
  tests, runners, `devdata/`, examples and API docs are in `old_python/`:
  reference only, never run, imported or checked, each piece deleted when
  what replaces it lands (0073). A group merges when its C++ tests and its
  own validation runners pass. Behaviour inside the library is tested in
  C++, behaviour seen through `sq.` in Python. Before `1.0.0` the `sq.` API
  may change in the commit that needs it, recorded in
  `tests/public_api.txt`; only a departure from scikit-learn's
  conventions needs an ADR. Files saved before the rewrite need not load
  after it; `sq.load`'s security rules hold (0070).
- No check runs a benchmark. Ask Tomas before any benchmark: which one,
  about how long, how heavy; run it only on his go-ahead, with the load
  recorded. One go-ahead may run `just bench local all`, every due benchmark
  and profile, measuring only on an idle machine; otherwise one page or
  group at a time, only those the change touches. Pages measured under
  load are rerun when their group is rewritten (0072, 0081).
- Every cache and build folder has an owner, a bound and a cleaner, listed
  on `docs/architecture/stores.md`; a new one joins the page in the commit
  that creates it (0082).
- No bot opens update pull requests: the tools, `uv.lock`, the actions' pins
  and the submodules move by hand, in their own commits (0086).
- The Mac builds and tests macOS, Linux arm64 (in Apple's container) and
  Windows arm64 (in Parallels); Linux x64 and Windows x64 on GitHub's runners
  (0083, 0091, 0092).
- Python 3.12 is the floor (0007). Every task runs through `just` (0008).
- British English in prose, American spelling in identifiers (0010).
- sqlearn ships, generates and fetches no datasets: the user brings their
  own. Development data never ships, `src/` never imports it, and
  published docs do not use it (0053; the old `devdata/` is in
  `old_python/`, 0073).
- sqlearn never changes on its own what the user asked for: it keeps the
  default, warns with a `Fix:` line, and the user opts in (0046). Two
  exceptions: on Apple silicon a kernel runs on the GPU by itself when its
  answer is bit for bit the CPU's (0064); and sqlearn chooses by itself how a
  computation runs (threads, passes, kernel) when every way gives the same
  answer within the validation's bounds, warning when the way it chose costs
  much more (0087).

Superpowers skills save specs to `docs/specs/` and plans to `docs/plans/`
here, not `docs/superpowers/`.

## Working with Tomas

How to explain choices to him and keep track of the work:
`docs/agents/working-with-tomas.md`. Nothing of a session runs once its work is
done: no polling loops in subagents, every background task stopped before a
report, and the controller's check for leftovers after each task and at the end
(`docs/agents/background-work.md`, put in every subagent's brief). Keep nothing
in Claude's auto-memory: everything a later session needs goes into the
repository (rules here and in the ADRs, the state of work in `HANDOFF.md`,
decisions on the issues).

## Current state of work

@HANDOFF.md

`HANDOFF.md` is the current state of work: in progress, waiting on me, next
up, dead ends. The `/handoff` skill creates and updates it, and it lives in
the repository only, never in memory files.

- Start every session from it, and re-check each item marked [assumed] before
  relying on it.
- When you finish an item it lists, update it in the same commit as the work:
  move the item to "Just finished" with its commit or issue, and remove what
  no longer applies.

## Commit conventions

This repository's history must contain no AI or tool attribution.

- Never add `Co-Authored-By:` trailers for Claude, Anthropic, or any AI tool.
- Never add "Generated with Claude Code", `Claude-Session:` links, or similar
  lines to commit messages, PR titles, or PR descriptions.
- Commit messages end after the body. Add a trailer only when I ask for one.
- Do not add "generated by AI/Claude" notes in code comments, file headers,
  docs, or changelogs.
- Leave git author/committer configuration as it is.

### Every new repo carries this itself

`~/.claude/` is not loaded by Claude Code web sessions: they clone a repo and
get nothing else. So when scaffolding or first committing to a new repository,
commit both of these into it, without being asked:

1. `.claude/settings.json` containing:

   ```json
   {
     "attribution": { "commit": "", "pr": "", "sessionUrl": false }
   }
   ```

2. The section above in the repo's own `CLAUDE.md`.

## Checks

- **Once per clone, run `just setup`.** It installs the git hooks, checks the
  locked tools (`bash tools/fetch.sh`, ADR 0084) and proves them
  (`just doctor`), fetches the submodules and Bazel's repositories, syncs the
  environment, which compiles nothing, and builds the module with Bazel into
  `build/module/` (`just build local module`; DuckDB's compile takes minutes the
  first time). Run `just build local module` again after a C++ change, or
  `.venv` imports the old binary. Homebrew gives just and uv alone; every other
  tool is the lock's, and Xcode's build is `tools/expected.toml`'s. How a tool's
  version moves: `docs/architecture/setup.md`.
- **One grammar:**
  `just [options] <task> <where> <what ...> [fast | deep | sweep]`, as
  `just test local python engine`. The tasks are `check`, `test`, `validate`,
  `build`, `fmt`, `fetch`, `bench` and `clean`, and `verify` is everything; a
  `<where>` other than `local` runs what is pushed on GitHub; the root
  `justfile`'s comment explains all of it, and each file under `just/` its own
  task. `fast`, the default, skips what passed on the same inputs; `deep` skips
  nothing; `sweep` proves the skipping.
- **The checks run in two tiers (ADR 0090), by change and full, and when each
  runs is one table: "When each tier runs" in `docs/architecture/testing.md`.**
  Read it before a commit and before you call work done; in short, the table
  being the rule: at a commit, the hook and the tests of what the commit touches
  (`just test local engine`, `sql`, `python`, or `just check local <type>`; for
  a package no type of `just test local` selects, such as `//engine/module`,
  `//engine/sqllogic`, `//engine/bazel/duckdb`, `//engine/wheel`, `//:` or
  `//validation`,
  `tools/bin/bazel test --test_tag_filters=-full <its package>/...` or
  `just verify local`); when work is done, `just check local all`, the test
  types it touches, `just validate local <area>` where its numbers move (ADR
  0016), and `just verify local`, the by-change tier; `just verify local deep`,
  the full tier, only on Tomas's word, asked for with its cost. Name each
  command that ran and passed; a reviewer's verdict says which ran.
- **Bazel's caches are the only memory of results**: `fast`, the default, takes
  a test's cached result when nothing it reads changed; `deep` reruns every
  test, with compiles and links from the cache; `sweep` proves the skipping. A
  test that reads a file it does not declare is not rerun when that file
  changes. `just dry=yes verify local` shows what would run, and runs nothing.
  How it works: `docs/architecture/testing.md`.
- **`just loop` before a push**: the Mac's stages in order, then the Linux
  arm64 machine's, then Windows arm64's, stopping at the first failure; each
  platform that passed is recorded for the working tree's content in
  `.git/sqlearn-checks/passes/`, a record the hooks alone read, never to skip a
  test (ADR 0094). A dirty submodule refuses it; a machine down fails it, with
  no override. `just dry=yes loop` lists the stages and starts nothing. It adds
  to `just verify local`, which keeps its meaning. How it works:
  `docs/architecture/testing.md`, "The loop".
- **The hooks**: the pre-commit hook runs `just pre-commit` (lint, ty, the
  spelling, the docstrings' signatures, the lockfile, buildifier's format,
  gitleaks) over the files going into the commit and refuses the commit when it
  fails; when `just loop` passed exactly the staged content on macOS, it runs
  the secrets scan alone. The pre-push hook refuses a push unless each pushed
  tip's content passed `just loop` on macOS, Linux arm64 and Windows arm64, then
  runs `pins_test`. On GitHub each branch push then runs `bazel.yml` by change
  on the five places at once (`push.yml`), and each Monday the full tier runs
  there (`weekly.yml`, ADR 0095). The commit-msg hook runs commitlint. Never
  `--no-verify`. Run `just fmt local all` before you commit: it wraps the
  Markdown at 80 columns and formats the Python, the C++, the CMake and the
  Bazel files, and nothing else reformats your files.
- **The committed validation results** under `validation/` are written by `just
  build local results` (the runners in `.venv`); `just validate local <area>`
  is the gate and writes nothing.
- **`just --list` names every command**, and `just <task> local` its types. Each
  command ends with a table of what passed, failed or was skipped, and why.
- **The conventions are in `docs/architecture/`**: the layout, the Python
  versions, how documentation and tests are written. Read the page for the
  work in hand.

## Skills and routine work

- TDD: follow superpowers test-driven-development. Watch each test fail for
  the right reason, then run the suite of what the change touches (the checks
  above) and name every failure. Test
  through public seams in vertical slices (one test, then its code), and name
  tests in `GLOSSARY.md` terms. When mattpocock implement or implement-spec
  calls `tdd`, follow this line instead.
- Bugs: use mattpocock diagnosing-bugs. Before any fix, have one fast command
  that fails on this exact bug. Tag debug logs `[DEBUG-xxxx]` and remove them
  at the end. After 3 failed fixes, stop and rethink; if the bug still
  resists, offer a workflow with parallel hypotheses.
- Before each commit: the commit's checks above, and name every failure.
- GitHub: keep issues, milestones, labels and board status in sync as you work
  (github-pm skill).
- Docs: when behaviour changes, update the docs that describe it; `/docs-sync`
  does a full pass.

## Project tools

- **Finding things:** code (how it works, who calls it, what a change
  touches) → `codegraph_explore` first, naming the symbols; docs (why, what
  was decided, where it is written) → qmd's `query` on the collection
  `sqlearn`, which holds live docs alone; history (`archived/`, `old_python/`)
  → its links, grep or `git log`; text you know exactly → grep;
  DuckDB's code → grep its tree. A subagent sees neither tool's guidance, so
  its brief names them. How to ask each, what each leaves out, the brief's
  wording: `docs/agents/finding-things.md`.
- **Docs layout:** `docs/adr/` (decisions), `docs/architecture/` (how it works),
  `docs/specs/` (what to build), `docs/plans/` (how to build it),
  `docs/questions/` (open questions). New decision → new ADR. Answered question
  → move the answer into the right doc. **Archiving:** what is done moves with
  `git mv` to an `archived/` folder beside it, never deleted: a plan when it is
  implemented, in the work's last commit; a spec when what it describes is built
  or replaced; a question when it is answered (its answer moved into the right
  doc); an ADR when it is superseded or its subject is gone, its status line
  saying why, listed under "Archived" in `docs/adr/index.md`. ADR numbers and
  file names never change; an archived file is not edited, except its status
  line and any link a move broke. `just check local links` checks every link.
- **The docs index:** mdindex tags every live doc (frontmatter `type`,
  `tags`, `summary`, `related` and a `qmd:` line) and keeps qmd's collection
  `sqlearn` current through its hooks (`.mdindex/config.json`). Its edits
  are committed, never left in the tree: check that every `related:` path
  exists, then commit them on their own as `docs: refresh the docs index
  frontmatter`; edit `summary` and `tags` by hand when needed, never the
  `mdindex:` or `qmd:` line. Off: delete `.mdindex/` and run
  `qmd collection remove sqlearn`; for CodeGraph, `codegraph uninit`.
- **Matt Pocock setup:** see `docs/agents/` for the issue tracker and the domain
  doc rules.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues for glaucis/sqlearn, managed with the `gh`
CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Uses the five default triage labels: `needs-triage`, `needs-info`,
`ready-for-agent`, `ready-for-human`, `wontfix`. See
`docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See
`docs/agents/domain.md`.
