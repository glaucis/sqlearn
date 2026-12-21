---
type: task
tags: [native-engine, phase4, hand-over, models, numpy, trial, cpp, nanobind, duckdb]
summary: "Part 1 of the G4 plan: the trial of reading and converting batches without pyarrow on three machines, the numpy matrix filled by C++, its memory estimate, the private hand-over, sq.Model, and numpy leaving the required packages."
related: [docs/plans/2026-12-21-native-engine-g4.md, docs/specs/native-engine-g4-hand-overs.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0066-permissive-licences-never-copyleft.md]
qmd: {metadata: {type: task, tags: [native-engine, phase4, hand-over, models, numpy, trial, cpp, nanobind, duckdb], archived: false}}
mdindex: [qmd=4f444e]
---
# Native engine, G4, Part 1: the trial, the matrix and `sq.Model`

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A prepared query becomes a numpy matrix and its target, filled by C++;
`sq.Model` is public; sqlearn requires no package.

**Architecture:** The index plan's. This part makes `engine/src/feed` with the
matrix, `engine/src/bindings/feed.cpp` with the private hand-over, and
`engine/src/bindings/models.cpp` with what `sq.Model` needs.

**Tech Stack:** The index plan's.

**Spec:**
[docs/specs/native-engine-g4-hand-overs.md](../specs/native-engine-g4-hand-overs.md)

## Global Constraints

The [index plan](2026-12-21-native-engine-g4.md)'s, all of them.

## Review Focus

- A prepared query ending in `ORDER BY`: the matrix and the target keep its
  order, with many threads (Task 2).
- Column names with quotes, spaces, or differing only in case from the target's:
  the right column is read (Task 2).
- The array outlives the relation, the connection and the session: its memory
  stays valid and is writable (Task 4).
- A Ctrl-C while the matrix fills: `KeyboardInterrupt`, and the connection
  works after (Task 4).
- An estimator that is a class, not an instance
  (`sq.Model(LogisticRegression)`): refused, saying to call it (Task 5).

---

### Task 1: The trial

Throwaway code on a branch `trial-g4` from `g4-hand-overs`, deleted after; only
the findings are kept. Questions, each shown by a run on macOS, Linux arm64
(`just test linux-vm`) and Windows arm64 (`just test windows-vm`):

- **T1.** A C++ binding reads a relation's query in chunks (a streaming result)
  on the session's connection while a second connection of the same instance
  creates and appends to a table in `__sqlearn_feed`.
- **T2.** A set of rows C++ holds (`duckdb::ColumnDataCollection` in a
  `ColumnDataRef`, registered by `DuckDBPySeam::RegisterTableRef`) reads back as
  a relation on that second connection, and `.df()` and `.fetchnumpy()` convert
  it with pyarrow blocked. Does `RegisterTableRef` link under MSVC? If not, the
  same through a small table in `__sqlearn_feed`.
- **T3.** Inside a user's `BEGIN`, after one read of `__sqlearn_feed`, is a
  table made there by the second connection seen? (The spec refuses predicting
  there.)
- **T4.** During the open read, a thread runs a query on the connection being
  read: does the next fetch fail with an error, never a hang or wrong rows? And
  the same thread, with `RunConnection` marking it?
- **T5.** With `ORDER BY` in the query and `SELECT … FROM (<query>)` around it,
  is the order kept over 1,000,000 rows and all threads?
- **T6.** A `std::vector<double>` handed to numpy through `nb::ndarray` and a
  capsule: writable, C-contiguous, freed once.

**Files:**
- Create, on `trial-g4` only: `engine/src/bindings/trial.cpp`,
  `tests/library/test_trial.py`
- Modify, on `g4-hand-overs`: this plan (a section "The trial's findings"), the
  spec where a finding changes it

- [x] **Step 1:** Write one test a question in `test_trial.py`, each asserting
  the answer the spec needs, and the private binding they call.
- [x] **Step 2:** `just test local python`, then
  `just test linux-vm python`, then `just test windows-vm python`. Record each
  answer and each place's output, a failure included.
- [x] **Step 3:** On `g4-hand-overs`, write the findings T1 to T6 here, each in
      a line or two with the way chosen for holding rows (T2). **If T1, T4 or T6
      fails, or T2 fails both ways, stop: the design goes back to Tomas** (spec
      §6).
- [x] **Step 4:** Delete `trial-g4`; commit `docs: the trial of G4 (#82)`.

#### The trial's findings

Run on 2026-12-21 on macOS (8 threads), Linux arm64 (7) and Windows arm64 (6);
the answers are the same on all three. Linux x64 and Windows x64 were not tried.

- **T1: yes.** A stream (`Connection::Submit`, then `QueryResultStream`) read in
  batches of 65,536 rows while a second connection makes and fills a table in
  `__sqlearn_feed`: 1,000,000 rows, none lost, in order. A query of 10¹² rows
  gives its first batches at once and closes when the callback raises. The
  stream is closed with the GIL released.
- **T2: yes, both ways.** `RegisterTableRef` links under MSVC on arm64, and
  `.df()` equals DuckDB's direct conversion with pyarrow blocked, for 11 types,
  text, `ENUM` and nested ones among them. **The way chosen: the registered
  collection**, held by a `shared_ptr` (DuckDB copies a uniquely owned one at
  each lookup); the small table works too.
- **T3: not seen** after one read of `__sqlearn_feed` in the transaction
  (`CatalogException`); seen when the transaction had not read it yet. So the
  refusal stands.
- **T4: never a deadlock in the way chosen, never a wrong row**, over 13 calls
  from a joined thread, a looping thread and the callback's own thread. DuckDB
  refuses the other call and the read goes on; `interrupt()` is not refused and
  ends the read with an error. How the connection is held decides it:
  - **Its `ConnectionLockGuard` held while the model runs hangs** a joined
    thread that calls `con.execute()`. It must be let go before the model's
    code.
  - The lock taken for each fetch alone: no hang, but another thread's call may
    make the next fetch fail, and `con.close()` ends the read.
  - duckdb-python's `ConnectionClaim` held for the read: every call but
    `interrupt()`, `query_progress()` and `cursor()` is refused at once,
    `close()` included, and the read is not disturbed. The better way; it links
    on Windows. `RunConnection` cannot be made under it (its `GetConnection()`
    refuses): mark with a `CallbackScope` on the context taken before.
  - A thread that calls `learn` in a loop with no pause, each call refused,
    starved the main thread of the GIL: one read took 18 s, another had not
    ended after 45 s. It is no deadlock, and a loop with no DuckDB in it does
    the same to Python; with a pause of 0.5 ms the read finishes as usual.
  - Kept without raw output (the review, 2026-12-21): the starvation, seen on
    macOS alone, and its timings; the refusal of `RunConnection` under the
    claim; `query_progress()`; that a uniquely owned collection is copied. Part
    2 proves again what it relies on: how the thread is marked under the claim,
    a looping thread without a pause on Linux and Windows, and that a test's
    block of pyarrow really blocks it.
- **T5: yes**, in the stream and in `fetchnumpy`, with
  `preserve_insertion_order` on and off. **But a batch read back is not in order
  when the user has set `preserve_insertion_order = false`** (a global setting):
  registered or in a table, up to every batch came back shuffled. So whatever
  C++ holds and DuckDB converts, a batch or the target set aside, carries a row
  number and is read with `ORDER BY` it: in order every time.
- **T6: yes.** Writable, C-contiguous, the vector's own address (no copy), freed
  once, after the last view; also with no rows or no columns.

### Task 2: The matrix, in C++

**Files:**
- Create: `engine/src/feed/BUILD.bazel` (as `engine/src/session/BUILD.bazel`'s
  `:session`), `engine/src/feed/feed.hpp`, `engine/src/feed/matrix.cpp`
- Create: `engine/tests/feed/BUILD.bazel` (a program and its sanitized twin, as
  `engine/tests/session/BUILD.bazel`), `engine/tests/feed/test_matrix.cpp`
- Modify: `engine/bazel/skipped_on_windows.txt`, `skipped_on_linux.txt`,
  `skipped_on_macos.txt` (wherever `session_test`'s rows are);
  `docs/architecture/layout.md`

**Interfaces:**
- Consumes: `sq::select::is_numeric(std::string_view)`
  (`engine/src/select`), `sq::core::UserError`.
- Produces, in `namespace sq::feed` (`feed/feed.hpp`):
  - `struct Matrix { std::vector<double> values; std::size_t rows; std::size_t
    columns; };` — row-major, `values.size() == rows * columns`.
  - `struct Taken`: `Matrix features;` and
    `duckdb::unique_ptr<duckdb::ColumnDataCollection> aside;` — `aside` null
    when no column was asked aside; else its columns, then `row_column`, a
    BIGINT numbering the rows from 0 in the matrix's order.
  - `inline constexpr std::string_view row_column = "__sqlearn_row";`,
    lengthened with underscores while a column asked for has the name, ignoring
    case; `Taken::row` holds the name used.
  - `void refuse_not_numbers(duckdb::Connection &con, std::string_view sql,
    std::span<const std::string> columns);`
  - `Taken take(duckdb::Connection &con, std::string_view sql,
    std::span<const std::string> columns, std::span<const std::string> aside,
    std::uint64_t expected_rows);` — runs the query once; calls
    `refuse_not_numbers` first; an `ENUM` aside is cast to `VARCHAR`;
    `expected_rows` only reserves.

The refusal, exactly:
`column 'city' reaches the model as VARCHAR, not as a number.` Why:
`a numpy matrix holds numbers only.` Fix:


```text
encode it with a step (sq.encode.onehot()), hand the model text as categories
(feed="pandas"), or leave it out of the data.
```

(one line, broken here for the page).

- [x] **Step 1: Write the failing tests** in `test_matrix.cpp`:
  - `a matrix is row by row, in the columns' order`: `SELECT * FROM (VALUES
    (1, 2.5), (3, 4.5)) v(a, b)`, columns `{"b", "a"}` → `{2.5, 1, 4.5, 3}`,
    2 × 2.
  - `every numeric type and BOOLEAN is DuckDB's cast to DOUBLE`: one column each
    of TINYINT to UHUGEINT at its largest value, `DECIMAL(38, 10)`, FLOAT `0.1`,
    BOOLEAN; each value's bits equal `CAST(column AS DOUBLE)`'s, read by a query
    of its own.
  - `a NULL is NaN, and NaN, -0.0 and infinities stay`: checked by
    `std::isnan`, `std::signbit`.
  - `no rows is a matrix of no rows`: rows 0, columns 2.
  - `the rows counted may be too few or too many`: 5,000 rows with
    `expected_rows` 0, 10 and 1,000,000 → 5,000 rows each.
  - `the order of ORDER BY is kept`: 1,000,000 rows of `range` sorted
    descending → each value one less than the one before.
  - `quoted names and names differing in case`: columns `a b` and `say "hi"`
    read; the target `Y` beside a feature named `y "x"`.
  - `text, dates and lists are refused, naming the column and its type`: the
    exact message above for `city`; `DATE`, `INTEGER[]` in the same form; the
    query is not run (a query whose rows would raise an error, not reached).
  - `a column set aside comes from the same run`: `random()` as both feature and
    aside (one subquery) → equal in every row.
  - `an ENUM set aside is text`.
  - `the rows set aside are numbered as the matrix's`: with
    `preserve_insertion_order = false` and 500,000 rows, each aside value equals
    the feature of its row number; a column named `__sqlearn_row` is still read.
  - `a query DuckDB refuses while it runs is a UserError with its reason`.
- [x] **Step 2:** `tools/bin/bazel test --config=release
  //engine/tests/feed:all` → fails to build (no `feed.hpp`).
- [x] **Step 3: Implement** `take`: `SELECT CAST(<column> AS DOUBLE), …, <aside>
  FROM (<sql>) AS t` with quoted identifiers, a streaming result, each chunk's
  vectors read through `UnifiedVectorFormat` into the rows appended; the aside
  vectors appended to the collection.
- [x] **Step 4:** the same command → PASS, the sanitized twin included.
- [x] **Step 5: Commit** `feat: the hand-over's matrix, filled by C++ (#82)`.

### Task 3: The numpy estimate

**Files:**
- Modify: `engine/src/memory/memory.hpp`, `memory.cpp` (`estimate`),
  `engine/src/session/session.hpp`, `estimate.cpp`
- Test: `engine/tests/memory/test_memory.cpp`,
  `engine/tests/session/test_estimate.cpp`, `tests/library/test_memory.py`

**Interfaces:**
- Produces:
  `session::estimate(con, from_sql, features, aside, feed)`, `features` and
  `aside` each a `std::span<const std::string>`,
  and `session::check` with the same added `aside`;
  `_memory_check(relation, columns, feed, aside=[])`. For `"numpy"` and
  `"stream"` a feature is 8 bytes a value, once; an aside column is counted as
  today (twice, and a mask byte). The other forms are unchanged, aside counted
  as a feature.
- `check` returns what `estimate` read, as `struct Size`: `std::uint64_t
  bytes;` and `std::uint64_t rows;`, the rows for `take`'s `expected_rows`, so
  the data is counted once.

- [x] **Step 1: Change the tests first**: 1,000 rows of two numbers are
      `1000 * 2 * 8` for numpy and the stream, `1000 * 2 * 16` for pandas and
      Arrow; with one of them aside, numpy is `1000 * (8 + 17)`; no rows and no
      columns stay 0; `rows` is 1,000.
- [x] **Step 2:** run both C++ programs and `test_memory.py` → the new numbers
  fail.
- [x] **Step 3: Implement.**
- [x] **Step 4:** the same → PASS.
- [x] **Step 5: Commit**
      `feat: a numpy hand-over counts its features once (#82)`.

### Task 4: The private hand-over

**Files:**
- Create: `engine/src/bindings/feed.cpp`, `engine/src/bindings/feed.hpp`
  (`void add_feed(nanobind::module_ &m);`)
- Modify: `engine/src/bindings/BUILD.bazel`, `module.cpp`
- Test: `tests/library/test_feed.py`, `tests/library/BUILD.bazel`

**Interfaces:**
- Consumes: Task 2's `feed::take`, Task 3's `session::check`, `InterruptWatch`,
  `ConnectionLockGuard`, `RunConnection`, the trial's way for rows held (T2).
- Produces:
  `_native._hand_over(relation, feed, columns, target, named=None)`, giving
  `(X, y)`, `y` None without a target (`columns` a list of str, `target` and
  `named` a str or None);
  in this part `feed` is `"numpy"`, any other known form raising the engine's
  internal error until Part 2.

The missing target, exactly: `the target 'churned' is missing in 2 row(s).` Why:
`a model learns only from rows whose answer is known.` Fix:
`leave those rows out of the data passed to train.` It names `named` when given.

- [x] **Step 1: Write the failing tests** in `test_feed.py`:
  - `test_the_features_are_one_float_matrix`: `X.dtype == "float64"`,
    `X.flags.c_contiguous`, `X.flags.writeable`, `X.shape == (rows, columns)`.
  - `test_the_target_is_duckdbs_array`: an integer, DOUBLE, BOOLEAN, VARCHAR and
    ENUM target; dtypes `int64`, `float64`, `bool`, `object`, `object`; never a
    masked array; ENUM with pandas blocked, in a child process.
  - `test_a_missing_target_is_refused_naming_it` (the exact text) and
    `test_a_nan_target_is_not_missing`.
  - `test_data_that_does_not_fit_is_refused_before_it_is_read`: budget 30 MB,
    3,000,000 rows of one DOUBLE → `SqlearnError` naming `feed="stream"`.
  - `test_the_array_outlives_the_relation_and_the_session`: delete both,
    `_reset_session()`, `gc.collect()`, then write and read the array.
  - `test_the_target_stays_beside_its_row_whatever_the_users_settings`:
    `SET preserve_insertion_order = false`, 500,000 rows, the target equal to
    the feature → equal in every row.
  - `test_a_ctrl_c_while_the_matrix_fills_leaves_the_connection_usable`: a child
    process, as `test_contract_interrupts.py` does.
  - `test_without_numpy_the_refusal_says_to_install_it`: a child with numpy
    blocked → `uv add numpy`, before the query runs.
  - `test_the_matrix_is_duckdbs_own_values` (Hypothesis): any table of 1 to 5
    numeric or BOOLEAN columns, NULLs included; `X`'s bytes equal the matrix
    built from `CAST(column AS DOUBLE)` fetched by `fetchall`.
- [x] **Step 2:** `just build local module`, then
  `tools/bin/bazel test //tests/library:test_feed` → fails (no `_hand_over`).
- [x] **Step 3: Implement**, the GIL released while DuckDB runs, the vector
      handed to numpy through a capsule; the rows set aside registered as the
      trial's T2 chose and read with `ORDER BY` their row number, always (T5).
- [x] **Step 4:** the same → PASS.
- [x] **Step 5: Commit** `feat: prepared rows handed over as numpy (#82)`.

### Task 5: `sq.Model`

**Files:**
- Create: `engine/src/feed/model.hpp`, `model.cpp` (a target `:model` needing
  core alone, as `//engine/src/session:facts`),
  `engine/tests/feed/test_model.cpp`
- Create: `engine/src/bindings/models.cpp`, `models.hpp`
  (`void add_models(nanobind::module_ &m);`), `src/sqlearn/_model.py`,
  `docs/reference/model.md`
- Modify: `src/sqlearn/__init__.py`, `_native.pyi`, `docs/reference/index.md`,
  `tests/public_api.txt`; delete `old_python/src/sqlearn/_model.py` and
  `old_python/tests/src/sqlearn/test__model.py`, whose users in `old_python/`
  are never run
- Test: `tests/library/test_model.py`

**Interfaces:**
- Produces:
  `sq.Model(estimator, feed="numpy", *, rows, megabytes, epochs, shuffle, seed)`,
  the defaults None, None, 1, True and 0, with those attributes, read-only, and
  `repr`; `sq::feed::Stream` (the five settings) and
  `void sq::feed::check_settings(std::string_view feed, const Stream &)`;
  `_native._as_model(obj)`, `_is_model(obj) -> bool`,
  `_is_trained(obj) -> bool`, `_copy_model(model)`, by the rules of the old
  functions of those names, whose docstrings are the behaviour to keep.

- [x] **Step 1: Write the failing tests**:
  - the refusals, one a case, each message naming what was passed and ending in
    a `Fix:`: no `fit`, no `predict`, neither; `feed="torch"` (lists the five);
    each stream setting with `feed="numpy"`; `rows=` with `megabytes=`; `rows`,
    `megabytes`, `epochs` of `0`, `-1`, `1.5`, `True`; a class in place of an
    instance (`Fix:` says to call it, `LogisticRegression()`).
  - `test_the_repr_shows_what_differs_from_the_defaults`:
    `"Model(SGDClassifier(), feed='stream', rows=500)"`,
    `"Model(LogisticRegression(C=0.1))"`.
  - `test_a_model_is_trained_by_its_own_rule`: scikit-learn before and after
    `fit`; an object with only `is_fitted()`; one with a `coef_` attribute; one
    with only `_private_`.
  - `test_a_copy_is_untrained_with_the_same_settings`: a fitted
    `LogisticRegression(C=0.1)` with `feed="polars"`; a meta-estimator
    (`BaggingClassifier(LogisticRegression(C=0.1))`), whose inner model is
    another object; one without `get_params` deep-copied.
  - `test_a_model_wrapped_twice_is_itself`: `_as_model(m) is m`.
- [x] **Step 2:** run → fails (`sqlearn` has no `Model`).
- [x] **Step 3: Implement.** The docstring is the old one, without the pipeline,
  which G5 brings.
- [x] **Step 4:** `just test local python`, `just test local engine`,
  `just build local docs` → PASS.
- [x] **Step 5: Commit** `feat: sq.Model (#82)`.

### Task 6: sqlearn requires no package

**Files:**
- Modify: `pyproject.toml` (`dependencies = []`, its comment; numpy stays in
  `test` and `docs`), `uv.lock`, `validation/_licences.py` and its tests (the
  `NUMPY` allowance and the check of its expression gone), `THIRD_PARTY.md`,
  `docs/architecture/libraries.md`, `docs/architecture/overview.md`, `CLAUDE.md`
  (the dependency rule)
- Create: `docs/adr/0104-the-hand-overs-in-cpp.md` (the numpy decision now, the
  rest in Part 3); move `docs/adr/0057-…` to `docs/adr/archived/`; amend the
  status lines of ADRs 0005, 0061, 0066; `docs/adr/index.md`
- Test: `tests/library/test_no_packages.py`, the wheel's metadata test

- [x] **Step 1: Write the failing tests**:
      `test_sqlearn_needs_no_other_package`: a child process with `numpy`,
      `pandas`, `polars` and `pyarrow` blocked imports sqlearn, learns and
      applies `sq.scale.standard()`, `sq.impute()` and `sq.encode.onehot()`,
      writes a Parquet file, and ends with none of the four in `sys.modules`;
      `test_the_wheel_requires_nothing`: its metadata has no `Requires-Dist`.
- [x] **Step 2:** run → the second fails, naming numpy.
- [x] **Step 3:** Make the change; `uv lock` offline.
- [x] **Step 4:** `just check local all`, `just test local python` → PASS.
- [x] **Step 5: Commit** `feat!: sqlearn requires no package (#82)`.

### Task 7: Part 1's close

- [x] **Step 1:** A fresh reviewer reads the whole part against the spec; its
  fixes are re-reviewed.
- [x] **Step 2:** `just check local all`, `just verify local`, then `just loop`
  on macOS, Linux arm64 and Windows arm64 → all pass.
- [x] **Step 3:** Tick this plan and the index, update `HANDOFF.md` and #82;
  commit `docs: G4 Part 1 built (#82)`.
- [ ] **Step 4:** Write Part 2's plan from the code as built.
