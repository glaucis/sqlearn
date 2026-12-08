---
type: plan
tags: [bazel, build-system, checks, clangd, compile-commands, sphinx, validation, full-tier, linux]
summary: "Plan of part 6b of the move to Bazel, the second half of the checks as targets: clangd's compile database from Bazel, the docs and their doctests as one test with MathJax fetched by a pinned repository rule, each validation runner a target with a run command that writes its results, the checks on Linux and in the full tier, and the part's pass mark, among it a docs-only change running the docs' checks alone. It depends on part 6a's main, aspect and mapping."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md, docs/adr/0016-validation-method.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/architecture/setup.md, docs/architecture/stores.md, docs/architecture/testing.md, docs/architecture/validation.md]
---
# The move to Bazel, part 6b: the database, the docs and the runners

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the second half of part 6 (spec §8's row 6): clangd's compile
database from Bazel's own compile lines; the docs and their doctests as one
test; each validation runner a target, its results written into the tree by
a run command; every check on both Linux places and in the full tier; the
part's pass mark.

**Depends on
[part 6a](2026-12-05-bazel-part-6a-the-checks-of-each-file.md)**, done first
on the same branch `bazel-part-6` in the same nested session: its main
(`engine/bazel/check_main.py`) and macro (`engine/bazel/checks.bzl`), its
aspect over a unit's `CppCompile` (`engine/bazel/tidy.bzl`) and its mapping of
the `_virtual_includes` paths (`engine/bazel/compile_lines.py`), the patterns
`//...` and the cover test (task 1 and 2). 6a's shared sections hold for this
plan as written there: "Global constraints", "Settled before this plan (for
6a and 6b)", "Not in this part", "What this part asks of the machine and the
network", "Review focus" and "The files". They are not repeated here. The
tasks keep 6a's numbering.

**Architecture:** the database is the tidy aspect's lines over every unit,
written by a `bazel run` target; the docs test is Sphinx from a copy of
`docs/` and `src/` with the module, MathJax a repository of its own; a runner
is a `py_test` of `python -m validation --out`, and its results reach the tree
through a run target that copies the last passed run's outputs. Then
`bazel.yml` and `full.sh` carry every check, and task 10 reads the mark.

**Tech stack:** as 6a's, and clangd 23.1.6 (the locked LLVM's), Sphinx and its
extensions from `uv.lock` through `@sqlearn_pypi` (myst-nb, numpydoc,
pydata-sphinx-theme, sphinxcontrib-bibtex, ipykernel), MathJax and its font
at `just/fetch.just`'s pins, mpmath and numpy for the runners.

**Spec:** as 6a's, and spec §6.8's rows "the docs and their doctests" and
"the validation runners", §9's "where clangd's `compile_commands.json` comes
from"; ADR 0016.

---

### Task 6: clangd's compile database, from Bazel

**Files:**

- Create: `engine/bazel/compile_commands.bzl` (the rule gathering each unit's
  line from 6a's aspect), `engine/bazel/compile_commands.py` (the run
  target's writer), its cases
- Modify: `engine/bazel/BUILD.bazel` (`:compile_commands`),
  `docs/architecture/setup.md` ("The editor tools": how to use Bazel's
  database now, beside CMake's, until part 7), `docs/architecture/stores.md`
  (the root `compile_commands.json` and clangd's `.cache/` beside it)

**Interfaces:**

- Produces: `tools/bin/bazel run //engine/bazel:compile_commands`: writes
  `compile_commands.json` at the checkout's root
  (`BUILD_WORKSPACE_DIRECTORY`; git ignores the file already), one entry a
  unit of 6a's tidy tests (the groups and their tests in `dev`, the bench,
  the bindings and the extension through the release transition), each with
  `directory` the execution root (found through the checkout's `bazel-out`
  link, else refused with `Fix: tools/bin/bazel build //...`), `file` the
  source's absolute path in the checkout, and `arguments` the unit's line
  through `compile_lines.py` (the group headers at their source paths). It
  writes nothing else, and refuses a unit the mapping cannot place.

- [x] **Step 1: Write the failing tests**: cases of the writer on a fixture
  of two units (the entry's three fields; the mapping applied; a run outside
  `bazel run` refused, with its `Fix:` line); an analysis case that the
  database's units are exactly the tidy tests' (one list, so the cover test
  holds both).
- [x] **Step 2: Run** `tools/bin/bazel test //engine/bazel:all` → the new
  cases fail.
- [x] **Step 3: Write** the rule, the writer and the target.
- [x] **Step 4: Run** step 2's command → pass; `tools/bin/bazel run
  //engine/bazel:compile_commands` → the file at the root, its entries'
  count the units'. Then the locked clangd, given it by flag so `.clangd`
  is not read for the database: `tools/.pixi/envs/default/bin/clangd
  --compile-commands-dir=. --check=<file>` for one source of each kind
  (`engine/src/core/error.cpp`, `engine/tests/raw/test_buffer.cpp`,
  `engine/bench/bench_linalg.cpp`, `engine/src/bindings/module.cpp`,
  `engine/extension/src/gram_function.cpp`) and one header
  (`engine/src/raw/buffer.hpp`) → each "All checks completed, 0 errors",
  each read with the entry the step wrote (its output names the command), a
  group header found at its `engine/src/` path. Write what each printed in
  the task's report. `git status` shows nothing new.
- [x] **Step 5: Break on purpose**: the mapping's `-Iengine/src` taken out
  of the writer → clangd's check of a raw header finds it under
  `bazel-out/.../_virtual_includes/` (the case of step 1 fails first); the
  checkout's `bazel-out` link removed → the run target refuses with its
  `Fix:` line. Put both back.
- [x] **Step 6: Commit**: `feat: clangd's compile database from Bazel
  (#106)`.

### Task 7: The docs and their doctests

**Files:**

- Create: `engine/bazel/toolchain/mathjax.bzl` (the repository rule, its
  pins), `engine/bazel/tests/mathjax_pins_test.sh`,
  `engine/bazel/tests/mathjax_layout_test.py`
- Modify: `MODULE.bazel` (`@sq_mathjax`), `MODULE.bazel.lock` if the rule
  enters it, the root `BUILD.bazel` (`docs_test`, and the filegroups it
  reads: `docs/` and `src/`), `engine/bazel/check_main.py` (the kind
  `docs`) or a main of its own if Sphinx's two builders need one,
  `docs/architecture/stores.md` (MathJax in the repository cache),
  `docs/architecture/libraries.md` only if its MathJax row names how it is
  fetched

**Interfaces:**

- Produces: `@sq_mathjax`, the two npm tarballs of `just/fetch.just`
  (MathJax and its font at `mathjax_version`, each checked by its
  `integrity`), laid out exactly as `_fetch-mathjax`'s `out/` tree:
  `tex-chtml.js` and `LICENSE`; MathJax's `input/`, `ui/` and `a11y/`
  folders whole; the font's `chtml/` under `fonts/mathjax-newcm-font/`;
  into Bazel's repository cache; `mathjax_pins_test` holds its pins equal to
  `just/fetch.just`'s, and `mathjax_layout_test` its file list equal to
  that of a `docs/_static/mathjax/` the recipe wrote (less its `.pinned`
  stamp).
- Produces: `//:docs_test`: from a copy of `docs/` (less what git ignores),
  `src/` and the settings, with `@sq_mathjax` placed at
  `docs/_static/mathjax/` and the module in its environment, `sphinx-build
  -W --keep-going --fresh-env -b html` then `-b doctest`, each into
  `TEST_TMPDIR`, as `_site-pages` runs them; tagged `check` and
  `check_docs`; by change. Nothing reaches the network (intersphinx reads
  the committed `docs/_inventories/`).

- [x] **Step 1: Write the failing tests**: `mathjax_pins_test` (the rule's
  version and two integrities against `just/fetch.just`'s);
  `mathjax_layout_test` (the repository's file list against the recipe's
  tree, read from `just/fetch.just`'s copy lines, a case with `a11y/` left
  out failing); `//:docs_test`
  itself; an analysis case that it declares every file of `docs/` the cover
  test takes for the root's docs folders and every file of `src/sqlearn`.
- [x] **Step 2: Run** `tools/bin/bazel test //:docs_test
  //engine/bazel/tests:mathjax_pins_test
  //engine/bazel/tests:mathjax_layout_test` → fail (no rule, no target).
- [x] **Step 3: Write** the rule (first fetch, told: two files, their sizes;
  `tools/bin/bazel mod deps --lockfile_mode=update` if the lock gains an
  entry, its diff read: `@sq_mathjax` alone), the target.
- [x] **Step 4: Run** step 2's command → pass, with the network off for the
  test (`--sandbox_block_network` on Linux's run; on this Mac the run after
  the fetch, the repository cache warm); write the cold and the warm time,
  and what a change to one `src/sqlearn` file reruns (the docs test with the
  module's importers). Set beside `just build local docs` on the same tree:
  both pass, the same warnings (none).
- [x] **Step 5: Break on purpose**: a doctest's expected output changed in a
  page under `docs/` → `//:docs_test` fails naming it; a link to a missing
  page in a toctree → it fails on Sphinx's warning; one integrity of
  `mathjax.bzl` changed → `mathjax_pins_test` fails, and the fetch refuses
  the file. Put each back.
- [x] **Step 6: Commit**: `test: the docs and their doctests under Bazel
  (#106)`.

### Task 8: The validation runners

**Files:**

- Modify: `validation/__main__.py` (`--out <folder>`: run the runners named,
  write each `<area>.results.json` and `environment.json` there, keep no
  record, exit 1 on a failed case; the old path unchanged),
  `validation/BUILD.bazel` (`:validate_gram_test`, `:validate_linalg_test`,
  `:results`), `engine/bazel/check_main.py` only if the run target lives
  there, `tests/validation/test___main__.py` only for new cases,
  `docs/architecture/validation.md` (the runners under Bazel, until part 7),
  ADR 0016 only if its text names the command that writes the results

**Interfaces:**

- Produces: `//validation:validate_<area>_test`, one a runner of
  `__main__.RUNNERS` (a runner added there without its target fails a case
  of `test___main__.py`), a `py_test` importing the module, mpmath, numpy
  and what `_cases.environment` reads, from a copy; it runs `python -m
  validation --out "$TEST_UNDECLARED_OUTPUTS_DIR" <runner>`, prints the
  counts, and fails on a failed case (ADR 0016); tagged `check` and
  `validate`; by change, so a C++ change reruns it with the module's other
  importers.
- Produces: `tools/bin/bazel run //validation:results -- <area> ...`: for
  each area, copies the results and the environment from that runner
  test's last outputs (`bazel-testlogs/validation/validate_<area>_test/`,
  its `test.outputs`, unzipped by the standard library) into
  `validation/sqlearn/<area>/<area>.results.json` and
  `validation/environment.json`; refuses, with `Fix: tools/bin/bazel test
  //validation:validate_<area>_test`, an area whose test has no outputs or
  whose last run failed (its `test.xml`).

- [x] **Step 1: Write the failing tests**: `test___main__.py`'s cases for
  `--out` (the files in the folder, no record written, exit 1 on a failed
  case of a stand-in runner) and the one-target-a-runner case; cases of the
  run target on a fixture of `bazel-testlogs` (a passed run copied; a
  failed one refused; none refused).
- [x] **Step 2: Run** `tools/bin/bazel test //tests/validation:test___main__
  //validation:all` → the new cases fail.
- [x] **Step 3: Write** the option, the targets and the run target.
- [x] **Step 4: Run** step 2's command → pass, both runners passing on the
  tree; write each cold time and its counts, beside `just validate local gram
  linalg deep`'s on the same tree (the same counts, the same results files
  less their run-dependent fields, if any: name them). `tools/bin/bazel run
  //validation:results -- gram linalg` → `git diff` on the two results
  files and `environment.json` shows only what the old command's run also
  changes. As built: gram's counts equal (anomaly 57, pass 251), its
  differences the `threads: default` cases the old run moves too; linalg's
  one case fewer (`cholesky` on `gram-duplicate`, refused under Bazel's
  numpy, OpenBLAS's `macosx_11_0_arm64` wheel, answered and `recorded`
  under `.venv`'s Accelerate one), and `environment.json`'s `blas`,
  `python` and `sqlearn` differ; rules_python 2.5.2 cannot take the
  14_0 wheel (the controller's ruling: keep the hub's; task 8's report).
- [x] **Step 5: Break on purpose**: one exact value of
  `validate_gram.py`'s cases changed → `validate_gram_test` fails naming the
  case, and `bazel run //validation:results -- gram` then refuses; a runner
  added to `RUNNERS` with no target → the case fails. Put both back and
  restore the results files (`git checkout -- validation/`).
- [x] **Step 6: Commit**: `test: the validation runners as targets (#106)`.

### Task 9: The checks on Linux and in the full tier

**Files:**

- Modify: `engine/bazel/full.sh` (every check in the `dev` row through
  `//...`; the runners and the docs test there too; the C++ checks in no
  sanitizer row), `engine/bazel/tests/full_rows_test.py` (every test tagged
  `check` is in a row of each place, or listed as macOS's alone),
  `engine/bazel/skipped_on_linux.txt` (each full row's new skips, with their
  reasons), `.github/workflows/bazel.yml` only if a step needs it,
  `tests/checks/test_workflows.py` only for new cases,
  `docs/architecture/testing.md` ("The checks under Bazel", until part 7)

**Interfaces:**

- Changes: `full.sh --place macos|linux`'s `dev` row runs every check
  afresh (`--nocache_test_results`), the full tier's meaning of a check
  (spec §5); `full_rows_test` fails when a test tagged `check` is in no row
  of a place where it is compatible.

- [x] **Step 1: Write the failing test**: `full_rows_test`'s new rule, with a
  stand-in check left out of every row.
- [x] **Step 2: Run** `tools/bin/bazel test
  //engine/bazel/tests:full_rows_test` → fails.
- [x] **Step 3: Write** the rows and the rule.
- [x] **Step 4: Run** `bash engine/bazel/full.sh --place macos` on this Mac →
  every row passes; write each row's time and load, and what the checks
  added to the `dev` row's.
- [x] **Step 5 [GitHub]**: dispatch both places by change on the branch's
  last commit, then with `tier=full` → green, every check run on Linux but
  include-what-you-use, each skip as the list has it; the docs test and the
  runners pass on both places (linalg's cases as today's Linux runs give
  them). Write the run ids, each place's time and the entry's size (past 2
  GB, stop and bring it to Tomas before the next save). A check failing on
  Linux alone is read before anything is changed (6a's checkpoint's rule).
- [x] **Step 6: Break on purpose [GitHub]**: a scratch commit (`test: break a
  check on purpose (#106)`) with a misspelt word in a page and an unused
  import in a test file → the by-change run fails on both places in those
  two tests alone; reverted, checked exact, and the next run green.
- [x] **Step 7: Commit**: `ci: the checks on Linux and in the full tier
  (#106)`.

As built: by change on `5a1bd53`, x64 47605055438 (14.0 min, 654 MiB) and
arm64 47605058137 (8.6 min, 603 MiB); the full tier, x64 47606217384 (20.9
min, 1.00 GiB) and arm64 47606219805 (22.7 min, 953 MiB), green, the skip
check exact on every row. Step 6's faults differ from the plan: the hook
refuses a misspelt word and an unused import, so a broken link in a page and
a misindented C++ line were planted (`21d3368`); its runs, x64 47608426731
and arm64 47608429052, failed in exactly `//:docs_test`,
`//tests/docs:test_links` and `//engine/tests/core:format`; reverted in
`3641031`, its runs x64 47608937291 and arm64 47608940154 green.

### Task 10: The pass mark, the measurements, and the pages

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 6a, as built" completed,
  "Part 6b, as built", the tick of row 6, "Part 6's pass mark, line by line",
  "Measured", "Waiting on Tomas", "Properties retired" or each property's
  new home, what parts 7 and 8 inherit), `docs/specs/bazel.md` (§6.8: what
  was built, as §6.9 has part 5's; §9's two items answered; §8's row 6 is
  not edited), `docs/specs/bazel-inventory.md` only for a fact found wrong,
  `docs/architecture/testing.md`, `docs/architecture/stores.md` (the new
  stores' sizes, measured), `HANDOFF.md` (by the main session)

- [x] **Step 1: Each check, line by line.** For each check of 6a's "Settled
  before this plan" (the pass mark's list), the task where it passed on the
  tree and failed on its planted fault, with the command or run. A check
  with no planted fault seen is the mark missed: stop.
- [x] **Step 2: A docs-only change runs the docs' checks alone.** On this
  Mac, after a passed `tools/bin/bazel test --test_tag_filters=-full //...`
  with nothing changed since, one word of a page under
  `docs/architecture/` changed → the same command with
  `--build_event_json_file`; `just runner bazel ran <bep>` (the tests
  executed, not answered from the cache) lists exactly the set 6a's
  "Settled before this plan" gives, every other test cached, and no compile
  or link action ran. Write the list and the time. A test outside the set
  is read: one that declares the page is in the set by its reason; one that
  does not is a declared input too wide, fixed, and the step run again.
  Then the word put back.
- [x] **Step 3: The full tier and Linux**: `bash engine/bazel/full.sh
  --place macos` on the branch's last code commit, and task 9's runs on
  that commit (dispatched again if the code moved after them). Write the
  times and loads.
- [x] **Step 4: Today's commands still judge**: `just check local all`,
  `just test local python`, `just test local engine`, `just validate local
  gram linalg`, `just build local docs`, and `tools/bin/bazel test
  --test_tag_filters=-full //...` → pass. Name each in the report.
- [x] **Step 5: The properties**: each row of the inventory's §5 that
  `test_tidy.py` and `test__tidy.py` pin (clang-tidy's raw `new` and pointer
  arithmetic, the raw layer's relaxation, every header alone with the
  bindings', our sources alone and none skipped), `test__layering.py`'s
  real-engine row and `test__checks.py`'s C++ row, with its Bazel home, or
  its line under "Properties retired" with why.
- [x] **Step 6: Write the pages**: "Part 6b, as built" with each departure
  from the plans and its reason, and the tick; "Measured" (the targets'
  count; the by-change no-op time before and after the checks; each kind's
  cold time; the docs test and the runners cold and warm; the full tier on
  each place; the entry's size); under "Waiting on Tomas" every ruling of
  6a's list and every finding (buildifier, a pinned release binary under
  Apache-2.0, the compile line on macOS,
  MathJax's fetch, the ninth `external` test, include-what-you-use's lines in
  the skip list); under "What each later part must settle" what this part
  leaves to 7 and 8 (`.clangd`, `just check` and `just validate` on Bazel
  by the tags `check_<kind>` and `validate`, the deletions of `_checks.py`,
  `_tidy.py`, `_record.py` and the files of fate D or R, Windows' checks).
- [x] **Step 7: Commit**: `docs: part 6 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch; `just verify
local` (his word of 2026-12-04 covers it, about 17 minutes); the merge into
`main` once the review is clean and the mark met; both plans, 6a and 6b,
archived in the work's last commit (`git mv` to `docs/plans/archived/`, the
index plan's links fixed); `HANDOFF.md` updated in the same commit; the
branch's GitHub caches left to `clean.yml`.

If a check cannot pass on the tree, or a planted fault passes, or the
docs-only change runs a test no declared input explains, and nothing found
explains it, part 6's pass mark is missed: stop, and write what was found
under "Waiting on Tomas" in the index plan.
