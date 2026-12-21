---
type: task
tags: [native-engine, phase4, steps, diagnosis, errors, out-of-memory, adr, glossary, cpp, implementation-plan]
summary: "Part 4 implementation plan for native engine G3: the failing step located and reported, a built-in step's failure as an internal error, the out-of-memory messages, the refusals made consistent, the tests and small code Part 3's reviews left, ADR 0103 with the amended ADRs and the glossary, and G3's close."
related: [docs/plans/archived/2026-12-17-native-engine-g3.md, docs/plans/archived/2026-12-17-native-engine-g3-part-3.md, docs/specs/archived/native-engine-g3-steps.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0078-how-aggregates-learn.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, steps, diagnosis, errors, out-of-memory, adr, glossary, cpp, implementation-plan], archived: false}}
mdindex: [qmd=dc5d23]
---
# Native engine, G3, Part 4: the diagnosis and the close — plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a run fails, the user is told which step failed, what, why
and how to fix it; a built-in step's failure is an `InternalError` with what
reproduces it; running out of memory gives ADR 0078's message. The refusals
agree with one another, the tests and small code Part 3's reviews left are
done, ADR 0103 records G3's decisions, and G3 closes: its old Python deleted,
its spec and plans archived.

**Architecture:** As Parts 1 to 3 built it ([index
plan](2026-12-17-native-engine-g3.md)). The normal path stays as it is: one
statement a run, nothing extra read. Only after a failure does sqlearn find
the step (ADR 0075): a step's own method that raised is known where it is
called; a statement DuckDB refuses or that fails while running is found by
building, then running, the chain one step longer at a time until it fails
(Part 3's `bind_every` does the building half for apply). The diagnosis
reads DuckDB's error type and its extra info, never its text (spec §3).
Port the meaning of the old `old_python/src/sqlearn/_diagnose.py` and keep
its words where the case still exists, in the what/Why/Fix form.

**Tech Stack:** C++23, DuckDB 2.0's C++, nanobind, Catch2, RapidCheck,
pytest, Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g3-steps.md](../../specs/archived/native-engine-g3-steps.md)
(§4.4.1 the diagnosis, §5 records, §6 item 4); ADRs 0075 (a user's step's
diagnosis), 0078 (out of memory while learning), 0074, 0102.

**How it runs:** on a plain branch `g3-part-4` from `main` in the main
checkout, never a git worktree; one writing agent at a time, the tasks in
order; reviewers may overlap (`docs/agents/working-with-tomas.md`, "One
branch, one writer"). The merge and the push on Tomas's word.

## Global Constraints

The index plan's, all of them (C++23; ADR 0065's safety rules, every binding
body in `guarded`; the names of ADR 0102; no SQL text joined or searched,
trees walked with explicit stacks; a run is one statement and `apply` lazy; a
user's mistake a `SqlearnError` through `core::UserError`, a step's through
`core::StepError`, every old message's text kept with `Why:` and `Fix:`; no
Python value dropped under a C++ lock a GIL-holding thread may wait for;
behaviour inside the library tested in C++, through `sq.` in Python; the old
Python deleted in the task that replaces it; public names in
`tests/public_api.txt`; skip lists in the same commit, tests sized for
GitHub's slowest runner; no benchmark; British English). Plus:

- Interrupts (`core::Stop`, `duckdb::InterruptException`) and `std::bad_alloc`
  pass through every diagnosis; a diagnosis interrupted is abandoned.
- The reruns a diagnosis makes happen only after a failure, never on the
  normal path, and each is one of the chain's own statements cut short.
- `apply` handing back a relation stays lazy: a failure while the user reads
  it is DuckDB's own and reaches the user unchanged. Only what sqlearn runs
  itself (a learn, a file written, a frame or array handed over) is
  diagnosed.

## Review Focus

- **A user's step failing at each point sqlearn reaches it**: `to_learn`
  raising, `to_apply` raising, `to_apply` returning SQL DuckDB refuses, its
  learn stage failing while it runs (a cast of a text that is no number), its
  apply failing while a file is written: the message names the step and its
  position, says what and why, gives a `Fix:` that matches the cause, and
  chains the original Python exception. Owned by Task 1.
- **Two steps of one run, the second failing**: the second is named, not the
  first. Owned by Task 1.
- **A built-in step failing**: an `InternalError` naming the step, the
  versions and what reproduces it (its call, the input's column names and
  types, never the data), never a `StepError` blaming the user. Owned by Task
  2.
- **Out of memory while learning a median, and while learning a mode**: the
  median blamed and `approx=True` offered only in the first. Owned by Task 3.
- **An interrupt during a diagnosis's reruns**: it reaches the user as an
  interrupt. Owned by Task 1.

---

### Task 1: The failing user's step located and reported

**Files:**
- Create: `engine/src/compose/diagnose.hpp`, `diagnose.cpp` (and in
  `engine/src/compose/BUILD.bazel`'s lists, its include-what-you-use and tidy
  rows in `engine/bazel/skipped_on_linux.txt` as its siblings', the count in
  `tests/validation/test__bazel_runs.py`)
- Modify: `engine/src/compose/learn.cpp` (`run_statement`, `learn_chain`),
  `apply.cpp`, `stages.hpp` (`as_step`, `unless_refused`),
  `engine/src/step/step.hpp` (`Raised`), `engine/src/bindings/steps.cpp`
  (`PyStep`'s calls, `apply_steps`), `guard.hpp` (a cause chained)
- Create: `engine/tests/compose/test_diagnose.cpp` (both `srcs` lists)
- Modify: `tests/library/test_step.py`, `tests/library/test_chain.py`

**Interfaces:**
- Produces, in `sq::step`: `class Raised : public std::exception` thrown by a
  Python step's wrapper when its method raises an ordinary exception:
  `Raised(std::string method, std::string type, std::string message,
  std::exception_ptr original)`, with `method()` (`"to_learn"`,
  `"to_apply"`, `"after_learn"`, `"inputs"`), `type()`, `message()` (the
  first line), `original()`.
- Produces, in `sq::compose`:
  `std::size_t first_failing(duckdb::Connection &, const Input &,
  std::span<const step::Step *const>, std::span<const Known>, int run)`:
  rebuilds the failed statement with the first 1, 2, … of the run's steps
  and runs each (learn) or binds then runs each (apply to a file or frame)
  until one fails; returns its index. Interrupts pass through.
  `[[noreturn]] void refuse_failed(const Placed &, const duckdb::ErrorData &,
  bool running)`: the `StepError` below.
- Consumes: Part 3's `Walk`, `Known`, `Placed`, `detail::as_step`,
  `bind_every`, `refuse_missing`, `step::refuse_declared_static`.

The messages (the old `_user`'s, in the what/Why/Fix form; `{s}` the step's
name, `{p}` its position, `{d}` DuckDB's first line):
- refused while building: `"{s} (step {p}) builds SQL that DuckDB
  refuses."`, Why `"DuckDB says: {d}"`, Fix `"check that the step's to_learn
  and to_apply suit the columns it is given."`
- failed while running: `"{s} (step {p}) fails while running."`, Why
  `"DuckDB says: {d}"`, Fix `"check that the step's to_learn and to_apply
  suit the values in the data."`
- its own method raised: `"{s} (step {p}) failed in its {method}() with
  {type}: {message}."`, Why `"the step's own code raised it."`, Fix
  `"correct the step's code; sqlearn calls to_apply with SQL expressions for
  a static step and with Python values for a dynamic one."` The original
  exception is the `StepError`'s `__cause__`.
- a column missing: Part 3's `refuse_missing`, unchanged.

- [x] **Step 1: Write the failing tests.** Python (`test_step.py`), each
  asserting the exact message, `.step`, `.position` and, for a raise,
  `__cause__`'s type: `test_a_step_whose_to_learn_raises_is_named`,
  `test_a_step_whose_to_apply_raises_is_named`,
  `test_a_step_whose_learn_fails_while_running_is_named` (a `to_learn`
  of `sq.fn.cast(x, "DOUBLE")` on text `'a'`),
  `test_a_step_whose_apply_fails_while_writing_a_file_is_named`,
  `test_the_second_failing_step_of_a_run_is_named` (`test_chain.py`, two
  user steps learning in one run, the second's cast failing),
  `test_a_relation_handed_back_fails_in_duckdb_unchanged` (the lazy rule
  pinned: reading it raises DuckDB's own error). C++ (`test_diagnose.cpp`):
  `"the step whose prefix first fails is the one named"`, `"an interrupt
  during the reruns stops the diagnosis"`, `"unless_refused lets an internal
  error through"`.
- [x] **Step 2: Run** `just test local engine`, `just build local module`,
  `just test local python` → the new tests fail (DuckDB's bare error, or
  the raw Python exception).
- [x] **Step 3: Implement.** `PyStep` turns a Python exception that is an
  `Exception` (not an interrupt, Part 3's `stoppable`) into `step::Raised`;
  `detail::as_step` turns `Raised` into the `StepError` above with the
  placed name and position; `guarded` raises it from the original. In
  `run_statement` and `apply_steps`, a `UserError` from DuckDB starts the
  diagnosis; its result replaces the error. `unless_refused` rethrows
  `core::Error` (the index plan's carried item) and keeps swallowing only a
  step's own refusals during an inspection or a trial.
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python`, `just check local all` → PASS.
- [x] **Step 5: Commit** `feat: the failing step named, with why and fix
  (#82)`.

### Task 2: A built-in step's failure

**Files:**
- Modify: `engine/src/step/step.hpp` (`built_in`), `engine/src/steps/*`
  (nothing: the default), `engine/src/bindings/steps.cpp` (`PyStep`),
  `engine/src/compose/diagnose.cpp`, `engine/src/core/error.hpp` and
  `error.cpp` (the report's line, once)
- Modify: `engine/tests/compose/test_diagnose.cpp`

**Interfaces:**
- Produces: on `step::Step`, `[[nodiscard]] virtual bool built_in() const`
  (true; `PyStep` returns false); `[[nodiscard]] virtual std::string call()
  const` (the step's call as its `repr` prints it; a C++ step's from its
  settings, Part 1's `call_of` the model). In `sq::core`,
  `[[nodiscard]] std::string report_line()` (`"please report it at
  https://github.com/glaucis/sqlearn/issues"`), replacing the three copies
  of "please report" (the index plan's carried duplication).
- Produces: where Task 1 would raise a `StepError` for a step with
  `built_in()`, a `core::Error` instead (the bindings turn it into
  `sqlearn.errors.InternalError`): what `"{s} (step {p}) is a built-in step
  ({call}) and it failed: {d}"`, Why `"this is sqlearn's bug, not a mistake
  in your pipeline."`, Fix `"{report_line()} with the call, the columns and
  the versions: {call}; columns {name TYPE, ...}; sqlearn {v}, duckdb {v},
  Python {v}."` The versions come from the bindings (`sqlearn.__version__`,
  DuckDB's `DuckDB::LibraryVersion()`, `platform.python_version()`), passed
  down once a session; never the data or its learned values.

- [x] **Step 1: Write the failing tests** (C++): `"a built-in step that
  fails is sqlearn's bug"` (a C++ test step with `built_in()` true whose
  `to_learn` gives `error('boom')` while running: a `core::Error` with the
  exact what, the call, the columns and the versions); `"a built-in step's
  report holds no data"` (an input of one text value `'secret'`: not in the
  message).
- [x] **Step 2: Run** `just test local engine` → fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: a built-in step's failure as sqlearn's bug
  (#82)`.

### Task 3: Out of memory

**Files:**
- Modify: `engine/src/compose/learn.cpp` (`run_statement`: DuckDB's
  `ExceptionType::OUT_OF_MEMORY`), `diagnose.cpp`,
  `engine/src/bindings/steps.cpp` (the fixes, which depend on the session),
  `engine/src/bindings/session.*` (whether the connection is sqlearn's own)
- Create: `tests/library/test_memory_steps.py` (its `options` entry; its
  Windows twins as `test_chain`'s)
- Delete: `old_python/src/sqlearn/_diagnose.py` (ADR 0073)

**Interfaces:**
- Produces, in `sq::compose`: `class OutOfMemory : public std::exception`
  with `learning()` (the indices of the steps learning in the failed run),
  `sorts()` (whether one of them holds a pass whose reason is `"the exact
  quantiles' sort"`: Part 3's passes, no text read), `applying()` (true
  while a file or frame is written) and `duckdb()` (DuckDB's first line).
- Produces, in the bindings: the `SqlearnError` of ADR 0078 and the old
  `_out_of_memory` and `applying_out_of_memory`, word for word but for the
  forms: what `"DuckDB ran out of memory while learning {where}."` (`step
  '{s}' (step {p})`, `one of the steps '{s}' (step {p}), …`, or `a step`) or
  `"DuckDB ran out of memory while applying the steps."`; Why the old two
  (the median's sort with `docs/benchmarks/median-reach.md`, or `"DuckDB's
  memory_limit is too small for what the step learns."`), then the Parquet
  row groups' sentence when it applies; Fix the old list joined with
  `, or `: more memory (`sq.set_config(memory=...)` for sqlearn's own
  connection, `SET memory_limit` on a passed one), fewer threads (left out
  at one thread), smaller row groups (when the input reads Parquet files
  whose widest row group times the threads is over half the limit: the
  files as G2's read and #115's sources list them, their metadata by
  `parquet_metadata`, never the statement's text), `approx=True` for the
  median (only when `sorts()`); then `"DuckDB says: {d}"`.

- [x] **Step 1: Write the failing tests** (`test_memory_steps.py`), each
  under `SET memory_limit` small enough to fail fast, `threads = 1`, and
  spilling off (`max_temp_directory_size = '0B'`), on a table generated in
  the test from `range` (sqlearn ships no data; size it for GitHub's slowest
  runner and small memory): `test_a_median_out_of_memory_is_blamed`
  (`sq.impute.median`: the exact message, `approx=True` offered),
  `test_a_mode_out_of_memory_does_not_blame_a_median`
  (`sq.impute.mode`: no median line), `test_writing_a_file_out_of_memory_
  is_explained` (the applying message), `test_a_passed_connection_gets_set_
  statements` (the fixes for `sq.set_config(connection=...)`).
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Implement**; read the old `_diagnose.py` for the texts, then
  delete it.
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: out of memory explained, the median blamed
  only when it sorts (#82)`.

### Task 4: The refusals agree with one another

From the index plan's carried list, Part 4 (Parts 1 to 3), "Errors and
refusals" and Part 1's items.

**Files:** `engine/src/compose/apply.cpp`, `engine/src/steps/impute.*`,
`engine/src/bindings/settings.cpp`, `steps.cpp`, `agg.cpp` (the bool
reading), `src/sqlearn/_steps.py`; their tests.

- [x] **Step 1: Write the failing tests**, one each:
  `test_apply_refuses_in_learns_order` (two steps declaring both kinds:
  `apply` names the first, as `learn` does);
  `test_impute_suffix_with_no_value_names_its_step` (a `StepError` with
  `.position`, what `"impute has suffix='f' with keep=True, indicator=True
  and no value."`, Why `"with no value the imputer keeps the column and adds
  only its missing column, so the suffix names nothing."`, Fix `"drop
  suffix, or give a value to fill with."`);
  `test_keep_is_refused_unless_a_bool` (the `indicator` refusal's form);
  `test_numpy_bools_are_bools` (`keep=np.True_`, `indicator=np.False_`
  accepted); `test_a_copy_refused_with_no_step_named_says_so` (its Fix not
  about the folder); `test_a_copy_failing_while_running_has_its_own_fix`;
  `test_learned_read_before_learn_says_learned` (`.learned` worded, not
  `learn`); `test_a_missing_column_follows_duckdbs_case_rule` (`Age` asked,
  `age` present: found, as DuckDB finds it); C++ `"default_name keeps a
  lone surrogate out"` (the surrogate branch).
- [x] **Step 2: Run** → fail where the code lacks it; name each in the
  report.
- [x] **Step 3: Implement**; also, no behaviour changed: `default_name` and
  `call_of` build no C++ step a call; one `value_slot` and one `has_values`;
  `created_type` uses `article()`; the bindings' `kind_of(given)` renamed
  `type_kind`; the `.learned` table padded by code points; public
  signatures name `sqlearn` types, never `sqlearn._steps` or
  `sqlearn._native` (`tests/public_api.txt` updated).
- [x] **Step 4: Run** `just test local engine`, `just build local module`,
  `just test local python`, `just check local all` → PASS.
- [x] **Step 5: Commit** `fix: the refusals agree with one another (#82)`.

### Task 5: The tests and small code Part 3 left

**Files:** `engine/tests/compose/test_plan.cpp`, `test_learn.cpp`,
`engine/tests/steps/test_onehot.cpp`, `tests/library/test_step.py`,
`engine/src/compose/inspect.cpp`, `compose.hpp`.

- [x] **Step 1: Write the tests**, each seen failing under a deliberate
  breakage named in the report: the planner property checking `depends_on`
  and generating `keep`, `keeps_inputs`, `copies_inputs` and static steps
  that create columns, including a cast static step then a static step
  naming the same column (its `feed_run == count - 1` assert dropped);
  `test_an_instance_attribute_overrides_the_class_declaration` (class
  `static = True`, instance `dynamic = True`: dynamic); C++ `"nested lambdas
  keep their parameters and point their columns"`; C++ `"TIMESTAMPTZ and
  BLOB categories are named by DuckDB's text"`.
- [x] **Step 2: Implement**: an inspection started before `_reset_session`
  stores nothing into the new session (a session generation checked before
  the store); `Learning::passes`' comment says the passes of learning a
  mismatch discarded stay, as reads that happened.
- [x] **Step 3: Run** `just test local engine`, `just test local python` →
  PASS; the property under GitHub's slowest runner's time.
- [x] **Step 4: Commit** `test: the planner's property and Part 3's gaps
  (#82)`.

### Tasks C1 to C10: the step contract under every input (#126)

Added 2026-12-18 on Tomas's word ("Add it to Part 4", "send it all to that
session"): between Task 5 and Task 6, so ADR 0103 records what they found, in
a plan of their own:
[2026-12-18-native-engine-g3-part-4-contract.md](2026-12-18-native-engine-g3-part-4-contract.md)
(the gaps G1 to G7, the inspection by two sets of stand-ins with a level for
doubt, a user's step frozen at learn, the catalogue's groups A to H, a grammar
fuzzer and metamorphic properties, then Mull, on his go-ahead).

### Task 6: ADR 0103, the amended ADRs, the glossary

**Files:**
- Create: `docs/adr/0103-g3-steps-the-compositor-and-the-planner.md`;
  modify `docs/adr/index.md`, ADRs 0074, 0075 and 0078 (amended where they
  name the old mechanics and methods, an "Amended 2026-12-…" note each),
  `GLOSSARY.md` (**Step**, **Learned values**, **Stage**, **Compositor**,
  **Planner**, beside Part 3's terms), `docs/architecture/api.md` if a name
  moved

- [x] **Step 1: Write ADR 0103** (spec §5): the compositor on DuckDB's
  trees, constants that read back, the planner's runs and passes, a step
  alone, the diagnosis, the departures from the old Python, and every ruling
  the index plan lists under "For ADR 0103" (and Parts 1 and 2's), each with
  its reason, its cost if wrong, and "Tomas's to overrule"; the open calls
  named as questions (the dict imputer's empty `.learned` row; the
  inspections' bound; #122; #124).
- [x] **Step 2: Run** `just fmt local all`, `just check local links`,
  `just check local spelling` → PASS.
- [x] **Step 3: Commit** `docs: ADR 0103, G3's decisions (#82)`.

### Task 7: G3's close

**Files:**
- Delete: `old_python/src/sqlearn/_step.py`, `_compose.py` and any G3 row
  the inventory still lists (ADR 0073); `old_python` imports of them left
  (never run)
- Modify: `docs/architecture/engine-inventory.md` (G3's rows done),
  `tests/public_api.txt` checked against spec §5, `CLAUDE.md`, `HANDOFF.md`
- Move (`git mv`, links fixed): the spec to `docs/specs/archived/`, the index
  plan and the four part plans to `docs/plans/archived/`

- [x] **Step 1: Run** `just check local all`, `just validate local
  preprocessing`, `just verify local`, then `just loop` → PASS on the three
  platforms; name every failure.
- [x] **Step 2: Review** the whole branch (superpowers:requesting-code-review,
  the most capable model, with a differential fuzzer of chains as Part 3's);
  one fix wave, re-reviewed.
- [x] **Step 3: Commit** `docs: G3 built (#82)`; merge into `main`, his word
  2026-12-18 ("No. You merge"); the push waits on his word.
